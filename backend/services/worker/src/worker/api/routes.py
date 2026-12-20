"""Endpoint P1: Product → PKB → script → job. Hợp đồng: `docs/specs/p1-pipeline-db-contract.md`.

Quyền:
- Owner (token Supabase): tạo product, tạo job crawl và video, sinh script, đọc dữ liệu của mình
  (RLS), duyệt PKB/script, tải MP4 của job.
- Service (X-Service-Token, n8n/worker): tạo PKB version, script revision, cập nhật job, và làm
  lại các việc của owner.
Ghi luôn đi qua RPC `service_role`; quyền sở hữu khi duyệt do RPC kiểm bằng `p_actor`.
"""

from __future__ import annotations

import shutil
from copy import deepcopy
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query, Request, Response
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool

from worker.api.db import Database, Row
from worker.api.deps import (
    Owner,
    Service,
    current_owner,
    get_db,
    get_script_generator,
    get_settings,
    owner_or_service,
    require_service,
)
from worker.api.errors import ApiError, DatabaseError
from worker.api.generator import GeminiScriptGenerator, ScriptGenerationError, ScriptGenerator
from worker.api.local_db import LocalDatabase
from worker.api.m2_input import build_m2_input, input_context
from worker.api.runner_wakeup import schedule_runner_wakeup
from worker.api.schemas import (
    ComposerScriptRequest,
    CrawlRequest,
    DesignSuggestRequest,
    DiscoveryPreflightOut,
    EditorialScriptRequest,
    JobCreated,
    JobPatch,
    KineticScriptRequest,
    LoginFinishOut,
    LoginOpen,
    LoginStatusOut,
    ModularScriptRequest,
    MusicMvScriptRequest,
    PkbCreate,
    PkbResearchOut,
    PkbResearchRequest,
    PkbRevise,
    ProductCreate,
    ProductOut,
    Review,
    ReviewOut,
    RevisionCreated,
    ScriptCreate,
    ScriptGenerate,
    StompScriptRequest,
    SwissScriptRequest,
    TemplateRecommendationRequest,
    VersionCreated,
    VideoRequest,
)
from worker.api.storage import (
    CRAWL_ASSETS_BUCKET,
    RENDERED_VIDEOS_BUCKET,
    StorageError,
    make_storage,
)
from worker.auth.browser import LoginWindows
from worker.m1.llm import make_llm
from worker.m1.pkb.validate import validate_pkb
from worker.m1.research import ResearchError, research_enrich_pkb
from worker.m1.url import InvalidUrlError, normalize_product_url
from worker.m2.assets_match import build_asset_catalog
from worker.render.asset_paths import resolve_page_asset_path
from worker.settings import Settings

router = APIRouter()


@router.get("/templates")
def render_templates() -> dict[str, Any]:
    """Public templates available in this API build; no user data or credentials."""
    from worker.render.catalog import TEMPLATES

    return {"templates": TEMPLATES}


Db = Annotated[Database, Depends(get_db)]
OwnerDep = Annotated[Owner, Depends(current_owner)]
ServiceDep = Annotated[Service, Depends(require_service)]
AnyoneDep = Annotated[Owner | Service, Depends(owner_or_service)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


@router.post("/products/{product_id}/template-recommendations")
async def template_recommendations(
    product_id: UUID, body: TemplateRecommendationRequest, who: AnyoneDep, db: Db
) -> dict[str, Any]:
    from worker.render.creative_registry import recommend_templates

    await run_in_threadpool(_product, db, who, product_id)
    rows = await run_in_threadpool(
        _read,
        db,
        who,
        "product_knowledge",
        {"product_id": f"eq.{product_id}", "version": f"eq.{body.pkb_version}"},
    )
    row = _one(rows, "PKB version")
    data = row.get("data")
    return await recommend_templates(data if isinstance(data, dict) else {})


def _db_call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Gọi database và đổi `DatabaseError` thành `ApiError` theo SQLSTATE."""
    try:
        return fn(*args, **kwargs)
    except DatabaseError as e:
        raise e.to_api_error() from e


def _read(db: Database, who: Owner | Service, table: str, filters: dict[str, str]) -> list[Row]:
    """Owner đọc bằng token của họ (RLS); service đọc toàn bộ."""
    jwt = who.jwt if isinstance(who, Owner) else None
    return _db_call(db.select, table, filters, jwt)


def _one(rows: list[Row], what: str) -> Row:
    if not rows:
        raise ApiError(404, f"không thấy {what}")
    return rows[0]


def _product(db: Database, who: Owner | Service, product_id: UUID) -> Row:
    return _one(_read(db, who, "products", {"id": f"eq.{product_id}"}), "product")


@lru_cache
def _login_windows() -> LoginWindows:
    return LoginWindows()


def _local_auth_path(settings: Settings, product_id: UUID) -> Path:
    return Path(settings.local_auth_dir).resolve() / str(product_id) / "storage_state.json"


def _require_local_login(settings: Settings) -> None:
    if not (settings.local_p1_mode or settings.allow_local_login_browser):
        raise ApiError(
            404,
            "đăng nhập qua cửa sổ chỉ được bật khi chạy local "
            "(đặt ALLOW_LOCAL_LOGIN_BROWSER=1 hoặc LOCAL_P1_MODE=1)",
        )


def _storage_response(
    settings: Settings,
    bucket: str,
    object_path: str,
    *,
    range_header: str | None = None,
    filename: str | None = None,
    media_type_fallback: str | None = None,
) -> Response:
    storage = make_storage(settings)
    if storage is None:
        raise ApiError(404, "không thấy file trên máy render và chưa bật Storage")
    try:
        stream = storage.fetch_object(bucket, object_path, range_header=range_header)
    except StorageError as exc:
        if exc.status == 404:
            raise ApiError(404, "không thấy file trên Storage") from exc
        raise ApiError(502, str(exc)) from exc
    headers: dict[str, str] = {}
    if stream.content_range:
        headers["Content-Range"] = stream.content_range
    if stream.accept_ranges:
        headers["Accept-Ranges"] = stream.accept_ranges
    if filename:
        headers["Content-Disposition"] = f'inline; filename="{filename}"'
    return Response(
        content=stream.body,
        status_code=stream.status,
        media_type=media_type_fallback or stream.content_type,
        headers=headers,
    )


@router.get("/products")
def list_products(owner: OwnerDep, db: Db) -> list[dict[str, Any]]:
    """Danh sách dự án của owner kèm tóm tắt tiến độ mới nhất (đọc qua RLS)."""
    products = _read(db, owner, "products", {"order": "created_at.desc"})
    if not products:
        return []
    jobs = _read(
        db,
        owner,
        "generation_jobs",
        {"order": "created_at.desc", "select": JOB_COLUMNS},
    )
    pkbs = _read(
        db,
        owner,
        "product_knowledge",
        {"order": "version.desc", "select": "product_id,version,status,data,created_at"},
    )
    scripts = _read(
        db,
        owner,
        "script_revisions",
        {
            "order": "revision.desc",
            "select": "product_id,revision,knowledge_version,status,created_at",
        },
    )
    jobs_by_prod: dict[str, list[Row]] = {}
    for job in jobs:
        jobs_by_prod.setdefault(str(job.get("product_id") or ""), []).append(job)
    pkb_by_prod: dict[str, list[Row]] = {}
    for pkb in pkbs:
        pkb_by_prod.setdefault(str(pkb.get("product_id") or ""), []).append(pkb)
    scripts_by_prod: dict[str, list[Row]] = {}
    for script in scripts:
        scripts_by_prod.setdefault(str(script.get("product_id") or ""), []).append(script)

    items: list[dict[str, Any]] = []
    for prod in products:
        pid = str(prod["id"])
        p_jobs = jobs_by_prod.get(pid, [])
        p_pkbs = pkb_by_prod.get(pid, [])
        p_scripts = scripts_by_prod.get(pid, [])
        crawl_jobs = [j for j in p_jobs if j.get("job_type") == "crawl"]
        video_jobs = [j for j in p_jobs if j.get("job_type") == "video"]
        completed_videos = [
            j
            for j in video_jobs
            if j.get("status") == "completed"
            and ((j.get("result_manifest") or {}).get("qa") or {}).get("passed")
        ]
        latest_crawl = crawl_jobs[0] if crawl_jobs else None
        latest_video = (
            completed_videos[0] if completed_videos else (video_jobs[0] if video_jobs else None)
        )
        latest_pkb = p_pkbs[0] if p_pkbs else None
        latest_script = p_scripts[0] if p_scripts else None
        pkb_name = ""
        if latest_pkb and isinstance(latest_pkb.get("data"), dict):
            ident = latest_pkb["data"].get("identity")
            if isinstance(ident, dict):
                name_fact = ident.get("name")
                if isinstance(name_fact, dict) and isinstance(name_fact.get("value"), str):
                    pkb_name = name_fact["value"].strip()
        project_name = str(prod.get("name") or "").strip() or pkb_name or None
        saved_at = (
            (latest_video or {}).get("finished_at")
            or (latest_video or {}).get("created_at")
            or (latest_script or {}).get("created_at")
            or (latest_pkb or {}).get("created_at")
            or (latest_crawl or {}).get("created_at")
            or prod.get("created_at")
        )
        items.append(
            {
                "product_id": pid,
                "url": prod.get("website_url"),
                "project_name": project_name,
                "status": prod.get("status"),
                "crawl_job_id": str(latest_crawl["id"]) if latest_crawl else None,
                "pkb_version": int(latest_pkb["version"])
                if latest_pkb
                else prod.get("current_knowledge_version"),
                "script_revision": int(latest_script["revision"]) if latest_script else None,
                "script_approved": bool(
                    latest_script and latest_script.get("status") == "approved"
                ),
                "video_job_id": str(latest_video["id"]) if latest_video else None,
                "video_count": len(completed_videos),
                "saved_at": saved_at,
            }
        )
    return items


@router.get("/products/{product_id}/history")
def get_product_history(product_id: UUID, who: AnyoneDep, db: Db) -> dict[str, Any]:
    """Toàn bộ lịch sử PKB, kịch bản và jobs (crawl + video) của 1 product."""
    product = _product(db, who, product_id)
    pid_filter = {"product_id": f"eq.{product_id}"}
    pkb_versions = _read(db, who, "product_knowledge", {**pid_filter, "order": "version.desc"})
    script_revisions = _read(db, who, "script_revisions", {**pid_filter, "order": "revision.desc"})
    jobs = _read(
        db,
        who,
        "generation_jobs",
        {
            **pid_filter,
            "order": "created_at.desc",
            "select": f"{JOB_COLUMNS},input_snapshot",
        },
    )
    return {
        "product": product,
        "pkb_versions": pkb_versions,
        "script_revisions": script_revisions,
        "jobs": jobs,
    }


@router.delete("/products/{product_id}", status_code=204)
def delete_local_product(
    product_id: UUID, owner: OwnerDep, db: Db, settings: SettingsDep
) -> Response:
    _product(db, owner, product_id)
    crawl_objects: list[str] = []
    video_objects: list[str] = []
    existing_jobs = _read(
        db,
        owner,
        "generation_jobs",
        {"product_id": f"eq.{product_id}", "select": "id,job_type,result_manifest"},
    )
    for job in existing_jobs:
        manifest = job.get("result_manifest") or {}
        if manifest.get("storage_bucket") == RENDERED_VIDEOS_BUCKET and manifest.get(
            "storage_path"
        ):
            video_objects.append(str(manifest["storage_path"]))
        for asset in manifest.get("assets") or []:
            if (
                isinstance(asset, dict)
                and asset.get("storage_bucket") == CRAWL_ASSETS_BUCKET
                and asset.get("storage_path")
            ):
                crawl_objects.append(str(asset["storage_path"]))

    if isinstance(db, LocalDatabase):
        job_ids = _db_call(db.delete_product, str(product_id))
    else:
        raw_ids = _db_call(
            db.rpc,
            "delete_product_cascade",
            {"p_product_id": str(product_id), "p_actor": owner.id},
        )
        job_ids = [str(item) for item in (raw_ids or [])]

    storage = make_storage(settings)
    if storage is not None:
        storage.delete_objects(CRAWL_ASSETS_BUCKET, crawl_objects)
        storage.delete_objects(RENDERED_VIDEOS_BUCKET, video_objects)

    video_root = Path(settings.video_output_dir).resolve()
    page_root = Path(settings.page_store_dir).resolve()
    for job_id in job_ids:
        uid = str(UUID(job_id))
        for root in (video_root, page_root):
            target = (root / uid).resolve()
            if target.parent == root and target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
    auth_root = Path(settings.local_auth_dir).resolve()
    auth_target = (auth_root / str(product_id)).resolve()
    if auth_target.parent == auth_root and auth_target.is_dir():
        shutil.rmtree(auth_target, ignore_errors=True)
    return Response(status_code=204)


@router.post("/products", response_model=ProductOut, status_code=201)
def create_product(
    body: ProductCreate, response: Response, owner: OwnerDep, db: Db, settings: SettingsDep
) -> Any:
    try:
        url = normalize_product_url(body.website_url)
    except InvalidUrlError as e:
        raise ApiError(422, f"website_url: {e}") from e
    merchants = _db_call(db.select, "merchants", {"user_id": f"eq.{owner.id}", "select": "id"})
    merchant = _one(merchants, "hồ sơ merchant của tài khoản này (đăng ký merchant trước)")
    row = {"merchant_id": merchant["id"], "website_url": url}
    if body.name:
        row["name"] = body.name.strip()
    try:
        return _db_call(db.insert, "products", row)
    except ApiError as e:
        if e.status == 409:
            if settings.local_p1_mode:
                try:
                    existing = _read(
                        db,
                        owner,
                        "products",
                        {
                            "merchant_id": f"eq.{merchant['id']}",
                            "website_url": f"eq.{url}",
                        },
                    )
                except ApiError:
                    existing = []
                if existing:
                    response.status_code = 200
                    return existing[0]
            raise ApiError(409, "website_url đã tồn tại") from e
        raise


@router.get("/products/by-url", response_model=ProductOut)
def get_product_by_url(
    website_url: Annotated[str, Query(min_length=1, max_length=2048)],
    owner: OwnerDep,
    db: Db,
) -> Any:
    """Tiếp tục Product của cùng owner khi FE nhập lại URL đã có."""
    try:
        url = normalize_product_url(website_url)
    except InvalidUrlError as exc:
        raise ApiError(422, f"website_url: {exc}") from exc
    merchants = _read(db, owner, "merchants", {"user_id": f"eq.{owner.id}", "select": "id"})
    merchant = _one(merchants, "hồ sơ merchant của tài khoản này (đăng ký merchant trước)")
    rows = _read(
        db,
        owner,
        "products",
        {"merchant_id": f"eq.{merchant['id']}", "website_url": f"eq.{url}"},
    )
    return _one(rows, "product theo website_url")


@router.get("/products/{product_id}", response_model=ProductOut)
def get_product(product_id: UUID, who: AnyoneDep, db: Db) -> Any:
    return _product(db, who, product_id)


@router.post("/products/{product_id}/crawl", response_model=JobCreated, status_code=202)
def create_crawl_job(
    product_id: UUID,
    body: CrawlRequest,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
    background_tasks: BackgroundTasks,
) -> Any:
    product = _product(db, who, product_id)
    snapshot: dict[str, Any] = {"website_url": product["website_url"]}
    if body.owner_context:
        snapshot["owner_context"] = body.owner_context
    if body.creative_preferences:
        snapshot["creative_preferences"] = body.creative_preferences
    if body.auth_session_id is not None:
        if (
            body.auth_session_id != product_id
            or not _local_auth_path(settings, product_id).is_file()
        ):
            raise ApiError(422, "phiên đăng nhập không hợp lệ hoặc đã bị xóa")
        snapshot["auth_session_id"] = str(body.auth_session_id)
    if body.enable_research:
        snapshot["enable_research"] = True
        if body.research_focus and body.research_focus.strip():
            snapshot["research_focus"] = body.research_focus.strip()
        clean_urls = [u.strip() for u in body.research_urls if u.strip()]
        if clean_urls:
            snapshot["research_urls"] = clean_urls
    try:
        job_id = _db_call(
            db.rpc,
            "create_generation_job",
            {
                "p_product_id": str(product_id),
                "p_job_type": "crawl",
                "p_idempotency_key": body.idempotency_key,
                "p_input_snapshot": snapshot,
                "p_n8n_execution_id": body.n8n_execution_id,
            },
        )
    except ApiError as exc:
        if exc.status != 409 or "generation_jobs_one_active_crawl" not in str(exc.detail):
            raise
        active_jobs = _read(
            db,
            who,
            "generation_jobs",
            {
                "product_id": f"eq.{product_id}",
                "job_type": "eq.crawl",
                "status": "in.(queued,running)",
                "order": "created_at.asc",
                "limit": "1",
            },
        )
        if not active_jobs:
            raise
        job_id = active_jobs[0]["id"]
    schedule_runner_wakeup(background_tasks, settings, db, str(job_id), "crawl")
    return {"job_id": job_id}


@router.post("/products/{product_id}/discovery/preflight", response_model=DiscoveryPreflightOut)
async def discovery_preflight(product_id: UUID, owner: OwnerDep, db: Db) -> Any:
    """Mở thử URL bằng Chromium; không gửi nội dung hay thông tin đăng nhập cho AI."""
    product = _product(db, owner, product_id)
    try:
        result = await run_in_threadpool(_login_windows().probe, str(product["website_url"]))
    except Exception as exc:  # noqa: BLE001 - lỗi trình duyệt được đổi thành lỗi API ngắn gọn
        raise ApiError(502, f"không kiểm tra được trang sản phẩm: {type(exc).__name__}") from exc
    return {
        "requires_login": result.requires_login,
        "login_url": result.login_url,
        "reason": result.reason,
    }


@router.post("/products/{product_id}/login/browser", response_model=LoginStatusOut)
async def open_login_browser(
    product_id: UUID, body: LoginOpen, owner: OwnerDep, db: Db, settings: SettingsDep
) -> Any:
    _require_local_login(settings)
    _product(db, owner, product_id)
    try:
        login_url = normalize_product_url(body.login_url)
        await run_in_threadpool(_login_windows().open, str(product_id), login_url)
    except InvalidUrlError as exc:
        raise ApiError(422, f"login_url: {exc}") from exc
    except Exception as exc:  # noqa: BLE001
        raise ApiError(502, f"không mở được cửa sổ đăng nhập: {type(exc).__name__}") from exc
    return {"status": "browser_open"}


@router.get("/products/{product_id}/login/browser", response_model=LoginStatusOut)
def login_browser_status(product_id: UUID, owner: OwnerDep, db: Db, settings: SettingsDep) -> Any:
    _require_local_login(settings)
    _product(db, owner, product_id)
    return {"status": _login_windows().status(str(product_id))}


@router.post("/products/{product_id}/login/finish", response_model=LoginFinishOut)
async def finish_login(product_id: UUID, owner: OwnerDep, db: Db, settings: SettingsDep) -> Any:
    _require_local_login(settings)
    _product(db, owner, product_id)
    try:
        result = await run_in_threadpool(
            _login_windows().finish, str(product_id), _local_auth_path(settings, product_id)
        )
    except Exception as exc:  # noqa: BLE001
        raise ApiError(409, str(exc)) from exc
    if not result["ok"]:
        return {"authenticated": False, "final_url": result["final_url"]}
    return {
        "authenticated": True,
        "auth_session_id": product_id,
        "final_url": result["final_url"],
    }


@router.post("/products/{product_id}/videos", response_model=JobCreated, status_code=202)
def create_video_job(
    product_id: UUID,
    body: VideoRequest,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
    background_tasks: BackgroundTasks,
) -> Any:
    from worker.render.catalog import SUPPORTED_IDS

    requested = body.options.get("template")
    # render_profile also accepts legacy ratio/profile strings used by /pipeline.
    if requested is not None and (not isinstance(requested, str) or requested not in SUPPORTED_IDS):
        raise ApiError(
            422, "Template chưa được backend hỗ trợ. Tải lại catalog hoặc cập nhật backend."
        )
    if requested and body.render_profile in SUPPORTED_IDS and requested != body.render_profile:
        raise ApiError(422, "Template và render_profile không khớp.")
    if isinstance(who, Owner):
        _product(db, who, product_id)  # owner chỉ tạo job cho product của mình (RLS)
    job_id = _db_call(
        db.rpc,
        "create_generation_job",
        {
            "p_product_id": str(product_id),
            "p_job_type": "video",
            "p_idempotency_key": body.idempotency_key,
            "p_input_snapshot": {
                "pkb_version": body.pkb_version,
                "script_revision": body.script_revision,
                "render_profile": body.render_profile,
                "options": body.options,
            },
            "p_pkb_version": body.pkb_version,
            "p_script_revision": body.script_revision,
            "p_n8n_execution_id": body.n8n_execution_id,
            "p_render_profile": body.render_profile,
        },
    )
    schedule_runner_wakeup(background_tasks, settings, db, str(job_id), "video")
    return {"job_id": job_id}


JOB_COLUMNS = (
    "id,product_id,job_type,status,error,attempts,pkb_version,script_revision,render_profile,"
    "n8n_execution_id,result_manifest,cost_usd,cost_breakdown,created_at,finished_at"
)


@router.get("/jobs/{job_id}")
def get_job(job_id: UUID, who: AnyoneDep, db: Db) -> Any:
    return _one(
        _read(db, who, "generation_jobs", {"id": f"eq.{job_id}", "select": JOB_COLUMNS}), "job"
    )


@router.post("/jobs/{job_id}/cancel")
def cancel_job(job_id: UUID, who: AnyoneDep, db: Db) -> Any:
    """Cho phép chủ sở hữu dừng ngay một job đang `queued` hoặc `running`."""
    job = _one(
        _read(db, who, "generation_jobs", {"id": f"eq.{job_id}", "select": JOB_COLUMNS}), "job"
    )
    if job.get("status") in {"completed", "failed"}:
        return job
    rows = _db_call(
        db.update,
        "generation_jobs",
        {"id": f"eq.{job_id}"},
        {
            "status": "failed",
            "error": "Đã dừng bởi người dùng",
            "finished_at": datetime.now(UTC).isoformat(),
        },
    )
    return _one(rows, "job")


@router.get("/jobs/{job_id}/video")
def get_job_video(
    job_id: UUID,
    request: Request,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
    ratio: str = "16:9",
) -> Response:
    """Phát MP4 của job `video` đã xong (hỗ trợ Range). Hỗ trợ `outputs[]` (HyperFrames),
    `video_path` cục bộ và Supabase Storage (`storage_bucket` / `storage_path`)."""
    job = _one(
        _read(db, who, "generation_jobs", {"id": f"eq.{job_id}", "select": JOB_COLUMNS}), "job"
    )
    manifest = job.get("result_manifest") or {}
    local_video_path = manifest.get("video_path")
    storage_bucket = str(manifest.get("storage_bucket") or "")
    storage_path = str(manifest.get("storage_path") or "")
    if local_video_path is None and not manifest.get("outputs"):
        candidate = (
            Path(settings.video_output_dir).resolve() / str(job_id) / "video.mp4"
        ).resolve()
        if candidate.is_file():
            local_video_path = str(candidate)
    if (local_video_path is not None or (storage_bucket and storage_path)) and not manifest.get(
        "outputs"
    ):
        if job.get("status") != "completed" or not (manifest.get("qa") or {}).get("passed"):
            raise ApiError(409, "video chưa hoàn tất QA")
        if local_video_path is not None:
            root = Path(settings.video_output_dir).resolve()
            target = Path(str(local_video_path)).resolve()
            if target.is_relative_to(root) and target.is_file():
                return FileResponse(
                    target,
                    media_type="video/mp4",
                    content_disposition_type="inline",
                    filename=f"p1-{job_id}.mp4",
                )
        if storage_bucket and storage_path:
            return _storage_response(
                settings,
                storage_bucket,
                storage_path,
                range_header=request.headers.get("range"),
                filename=f"p1-{job_id}.mp4",
                media_type_fallback="video/mp4",
            )
        raise ApiError(404, "không thấy file video")
    if job.get("job_type") != "video" or job.get("status") != "completed":
        raise ApiError(409, "job không phải video hoặc chưa hoàn tất")
    outputs = manifest.get("outputs") or []
    out = next(
        (o for o in outputs if o.get("ratio") == ratio and o.get("ok") and o.get("mp4")), None
    )
    if out is None:
        raise ApiError(404, f"job không có MP4 tỉ lệ {ratio}")
    root = (Path(settings.video_store_dir) / str(job_id)).resolve()
    path = Path(str(out["mp4"])).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ApiError(404, "file MP4 không còn trên máy render")
    return FileResponse(
        path,
        media_type="video/mp4",
        content_disposition_type="inline",
        filename=f"{job_id}-{ratio.replace(':', 'x')}.mp4",
    )


@router.get("/jobs/{job_id}/assets/{index}")
def get_job_asset(
    job_id: UUID, index: int, request: Request, who: AnyoneDep, db: Db, settings: SettingsDep
) -> Response:
    """Xem trước asset đã thu; ưu tiên đĩa cục bộ, fallback về Supabase Storage."""
    job = _one(
        _read(db, who, "generation_jobs", {"id": f"eq.{job_id}", "select": JOB_COLUMNS}),
        "job",
    )
    assets = (job.get("result_manifest") or {}).get("assets") or []
    if index < 0 or index >= len(assets):
        raise ApiError(404, "không thấy tư liệu")
    asset = assets[index]
    media_types = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".mp4": "video/mp4",
        ".webm": "video/webm",
        ".mov": "video/quicktime",
    }
    raw_path = str(asset.get("path") or "")
    if raw_path:
        root = Path(settings.page_store_dir).resolve()
        target = resolve_page_asset_path(raw_path, root)
        if target is not None:
            media_type = media_types.get(target.suffix.lower(), "application/octet-stream")
            return FileResponse(target, media_type=media_type)
    storage_bucket = str(asset.get("storage_bucket") or "")
    storage_path = str(asset.get("storage_path") or "")
    if storage_bucket and storage_path:
        ext = Path(storage_path).suffix.lower()
        return _storage_response(
            settings,
            storage_bucket,
            storage_path,
            range_header=request.headers.get("range"),
            media_type_fallback=media_types.get(ext),
        )
    raise ApiError(404, "không thấy file tư liệu")


@router.patch("/jobs/{job_id}")
def patch_job(job_id: UUID, body: JobPatch, _: ServiceDep, db: Db) -> Any:
    patch = body.model_dump(exclude_unset=True)
    if not patch:
        raise ApiError(422, "không có trường nào để cập nhật")
    rows = _db_call(db.update, "generation_jobs", {"id": f"eq.{job_id}"}, patch)
    return _one(rows, "job")


@router.post("/products/{product_id}/pkb", response_model=VersionCreated, status_code=201)
def create_pkb(product_id: UUID, body: PkbCreate, _: ServiceDep, db: Db) -> Any:
    version = _db_call(
        db.rpc,
        "create_pkb_version",
        {"p_product_id": str(product_id), "p_data": body.data, "p_sources": body.sources},
    )
    return {"version": version}


@router.get("/products/{product_id}/pkb/{version}")
def get_pkb(product_id: UUID, version: int, who: AnyoneDep, db: Db) -> Any:
    filters = {"product_id": f"eq.{product_id}", "version": f"eq.{version}"}
    return _one(_read(db, who, "product_knowledge", filters), "PKB version")


@router.post("/products/{product_id}/pkb/{version}/revise", response_model=VersionCreated)
def revise_pkb(product_id: UUID, version: int, body: PkbRevise, owner: OwnerDep, db: Db) -> Any:
    """Tạo PKB version mới; không sửa bản cũ và không biến creative brief thành fact."""
    _product(db, owner, product_id)
    current = _one(
        _read(
            db,
            owner,
            "product_knowledge",
            {"product_id": f"eq.{product_id}", "version": f"eq.{version}"},
        ),
        "PKB version",
    )
    data, sources = deepcopy(current["data"]), deepcopy(current["sources"])
    if data.get("schema_version") != "0.3":
        raise ApiError(422, "chỉ sửa owner field trên PKB v0.3")
    edited_at = datetime.now(UTC).isoformat()
    identity = data["identity"]
    for field, value in (("name", body.name.strip()), ("description", body.description.strip())):
        previous = identity.get(field)
        owner_fact: dict[str, Any] = {
            "value": value,
            "origin": "owner",
            "edited_by": owner.id,
            "edited_at": edited_at,
        }
        if isinstance(previous, dict) and previous.get("origin") == "crawled":
            owner_fact["previous"] = {
                "value": previous.get("value", ""),
                "source_id": previous["source_id"],
                "evidence": previous["evidence"],
            }
        identity[field] = owner_fact
    try:
        validate_pkb(data, sources)
    except ValueError as exc:
        raise ApiError(422, f"PKB owner edit không hợp lệ: {exc}") from exc
    new_version = _db_call(
        db.rpc,
        "create_pkb_version",
        {"p_product_id": str(product_id), "p_data": data, "p_sources": sources},
    )
    return {"version": new_version}


@router.post("/products/{product_id}/pkb/{version}/research", response_model=PkbResearchOut)
async def research_pkb(
    product_id: UUID,
    version: int,
    body: PkbResearchRequest,
    owner: OwnerDep,
    db: Db,
    settings: SettingsDep,
) -> Any:
    """Chạy Research Lần 2 bổ sung cho PKB; luôn ưu tiên giữ nguyên dữ liệu đã cào trực tiếp."""
    product = await run_in_threadpool(_product, db, owner, product_id)
    current = await run_in_threadpool(
        lambda: _one(
            _read(
                db,
                owner,
                "product_knowledge",
                {"product_id": f"eq.{product_id}", "version": f"eq.{version}"},
            ),
            "PKB version",
        )
    )
    if (current.get("data") or {}).get("schema_version") != "0.3":
        raise ApiError(422, "chỉ hỗ trợ Research bổ sung trên PKB v0.3")

    crawl_dir: Path | None = None
    if body.crawl_job_id is not None:
        cand = Path(settings.page_store_dir) / str(body.crawl_job_id)
        if cand.is_dir():
            crawl_dir = cand
    else:
        crawl_rows = await run_in_threadpool(
            _read,
            db,
            owner,
            "generation_jobs",
            {"product_id": f"eq.{product_id}", "job_type": "eq.crawl", "status": "eq.completed"},
        )
        if crawl_rows:
            store_dir = str((crawl_rows[-1].get("result_manifest") or {}).get("store_dir") or "")
            if store_dir and Path(store_dir).is_dir():
                crawl_dir = Path(store_dir)

    try:
        llm = make_llm(role="extract")
    except ValueError as exc:
        raise ApiError(503, f"chưa cấu hình LLM Research: {exc}") from exc

    try:
        result = await research_enrich_pkb(
            direct_pkb=current["data"],
            direct_sources=current["sources"],
            website_url=str(product["website_url"]),
            llm=llm,
            crawl_dir=crawl_dir,
            extra_urls=body.research_urls,
            research_focus=body.research_focus,
        )
    except ResearchError as exc:
        raise ApiError(502, str(exc)) from exc

    new_version = await run_in_threadpool(
        _db_call,
        db.rpc,
        "create_pkb_version",
        {
            "p_product_id": str(product_id),
            "p_data": result.data,
            "p_sources": result.sources,
        },
    )
    return {
        "version": new_version,
        "report": result.report,
        "warnings": result.warnings,
        "cost_breakdown": result.cost_breakdown,
    }


@router.post("/products/{product_id}/pkb/{version}/review", response_model=ReviewOut)
def review_pkb(product_id: UUID, version: int, body: Review, owner: OwnerDep, db: Db) -> Any:
    _db_call(
        db.rpc,
        "review_pkb",
        {
            "p_product_id": str(product_id),
            "p_version": version,
            "p_actor": owner.id,
            "p_decision": body.decision,
            "p_note": body.note,
        },
    )
    filters = {"product_id": f"eq.{product_id}", "version": f"eq.{version}", "select": "status"}
    return _one(_db_call(db.select, "product_knowledge", filters, owner.jwt), "PKB version")


@router.post("/products/{product_id}/scripts", response_model=RevisionCreated, status_code=201)
def create_script(product_id: UUID, body: ScriptCreate, _: ServiceDep, db: Db) -> Any:
    revision = _db_call(
        db.rpc,
        "create_script_revision",
        {
            "p_product_id": str(product_id),
            "p_knowledge_version": body.knowledge_version,
            "p_content": body.content,
            "p_idempotency_key": body.idempotency_key,
            "p_parent_revision": body.parent_revision,
            "p_report": body.report,
            "p_cost_breakdown": body.cost_breakdown,
        },
    )
    return {"revision": revision}


@router.post(
    "/products/{product_id}/scripts/generate", response_model=RevisionCreated, status_code=201
)
async def generate_script(
    product_id: UUID,
    body: ScriptGenerate,
    response: Response,
    who: AnyoneDep,
    db: Db,
    generator: Annotated[ScriptGenerator | None, Depends(get_script_generator)],
) -> Any:
    """Sinh script (M2) từ PKB `approved` rồi lưu thành revision `draft`. Chạy đồng bộ (LLM)."""
    pid = str(product_id)
    if isinstance(who, Owner):  # owner chỉ sinh script cho product của mình (RLS)
        await run_in_threadpool(_product, db, who, product_id)
    # Cùng key trả revision cũ, không gọi LLM lần nữa (idempotent, tiết kiệm quota).
    prior = await run_in_threadpool(
        _db_call,
        db.select,
        "script_revisions",
        {"product_id": f"eq.{pid}", "idempotency_key": f"eq.{body.idempotency_key}"},
    )
    if prior:
        response.status_code = 200
        return {"revision": prior[0]["revision"]}
    if generator is None:
        raise ApiError(503, "bộ sinh script (M2) chưa được cấu hình")

    rows = await run_in_threadpool(
        _db_call,
        db.select,
        "product_knowledge",
        {"product_id": f"eq.{pid}", "version": f"eq.{body.knowledge_version}"},
    )
    pkb = _one(rows, "PKB version")
    if pkb["status"] != "approved":
        raise ApiError(422, f"PKB version {body.knowledge_version} chưa được duyệt")
    m2_input = build_m2_input(
        pid, body.knowledge_version, pkb, body.permitted_assets, body.content_context
    )
    asset_catalog: dict[str, dict[str, str]] = {}
    if body.permitted_assets and isinstance(generator, GeminiScriptGenerator):
        crawl_rows = await run_in_threadpool(
            _db_call,
            db.select,
            "generation_jobs",
            {"product_id": f"eq.{pid}", "job_type": "eq.crawl", "status": "eq.completed"},
        )
        crawl_assets = (
            (crawl_rows[-1].get("result_manifest") or {}).get("assets") or [] if crawl_rows else []
        )
        asset_catalog = build_asset_catalog(body.permitted_assets, crawl_assets)
    try:
        qa = [f.model_dump(exclude_none=True) for f in body.qa_feedback]
        if isinstance(generator, GeminiScriptGenerator):
            script = await generator(
                m2_input, qa or None, asset_catalog=asset_catalog, language=body.language
            )
        else:
            script = await generator(m2_input, qa or None)
    except ScriptGenerationError as e:
        status = 422 if e.invalid else 502
        suffix = " (có thể thử lại)" if e.retryable else ""
        raise ApiError(status, f"sinh script thất bại: {e.message}{suffix}") from e

    revision = await run_in_threadpool(
        _db_call,
        db.rpc,
        "create_script_revision",
        {
            "p_product_id": pid,
            "p_knowledge_version": body.knowledge_version,
            "p_content": script.content,
            "p_idempotency_key": body.idempotency_key,
            "p_parent_revision": body.parent_revision,
            # Lưu phần input không suy ra được từ PKB để runner video kiểm lại kịch bản.
            "p_report": {
                **script.report,
                **({"output_language": body.language} if body.language != "vi" else {}),
                "input": input_context(body.permitted_assets, body.content_context),
            },
            "p_cost_breakdown": script.cost_breakdown,
        },
    )
    return {"revision": revision}


@router.get("/products/{product_id}/scripts/{revision}")
def get_script(product_id: UUID, revision: int, who: AnyoneDep, db: Db) -> Any:
    filters = {"product_id": f"eq.{product_id}", "revision": f"eq.{revision}"}
    return _one(_read(db, who, "script_revisions", filters), "script revision")


@router.post("/products/{product_id}/scripts/{revision}/review", response_model=ReviewOut)
def review_script(product_id: UUID, revision: int, body: Review, owner: OwnerDep, db: Db) -> Any:
    _db_call(
        db.rpc,
        "review_script_revision",
        {
            "p_product_id": str(product_id),
            "p_revision": revision,
            "p_actor": owner.id,
            "p_decision": body.decision,
            "p_note": body.note,
        },
    )
    filters = {"product_id": f"eq.{product_id}", "revision": f"eq.{revision}", "select": "status"}
    return _one(_db_call(db.select, "script_revisions", filters, owner.jwt), "script revision")


@router.post("/products/{product_id}/scripts/{revision}/design-suggest")
async def design_suggest(
    product_id: UUID,
    revision: int,
    body: DesignSuggestRequest,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
) -> Any:
    """AI phân tích website, ảnh chụp và kịch bản để gợi ý tiêu đề cảnh + bảng màu template."""
    from worker.language_utils import resolve_video_language
    from worker.render.design import suggest_template_design

    product = await run_in_threadpool(_product, db, who, product_id)
    script_rows = await run_in_threadpool(
        _read,
        db,
        who,
        "script_revisions",
        {"product_id": f"eq.{product_id}", "revision": f"eq.{revision}"},
    )
    script_row = _one(script_rows, "script revision")
    pkb_version = script_row.get("knowledge_version")
    pkb_rows = await run_in_threadpool(
        _read,
        db,
        who,
        "product_knowledge",
        {"product_id": f"eq.{product_id}", "version": f"eq.{pkb_version}"},
    )
    pkb_row = _one(pkb_rows, "PKB version")

    asset_paths: list[Path] = []
    asset_root = Path(settings.page_store_dir).resolve()
    job_filters: dict[str, str] = (
        {"id": f"eq.{body.crawl_job_id}"}
        if body.crawl_job_id
        else {"product_id": f"eq.{product_id}", "job_type": "eq.crawl", "status": "eq.completed"}
    )
    crawl_jobs = await run_in_threadpool(_read, db, who, "generation_jobs", job_filters)
    if crawl_jobs:
        manifest = crawl_jobs[-1].get("result_manifest") or {}
        for asset in manifest.get("assets") or []:
            raw_path = asset.get("path") if isinstance(asset, dict) else None
            if not isinstance(raw_path, str) or not raw_path:
                continue
            resolved = resolve_page_asset_path(raw_path, asset_root)
            if resolved is not None:
                asset_paths.append(resolved)

    script_content = script_row.get("content") or {}
    script_language = resolve_video_language({}, script_content, script_row.get("report"))
    result = await suggest_template_design(
        product=product,
        pkb=pkb_row,
        script=script_content,
        template=body.template,
        asset_paths=asset_paths,
        language=script_language,
    )

    from worker.render.layouts import plan_scene_layouts
    from worker.render.p1_variation import (
        P1_VARIATION_TEMPLATES,
        choose_p1_design_palette,
        extract_p1_history_from_jobs,
        load_local_p1_history,
        pick_p1_variation,
    )

    if body.template in P1_VARIATION_TEMPLATES and isinstance(result, dict):
        recent_p1: list[dict[str, Any]] = []
        try:
            past_jobs = await run_in_threadpool(
                _read,
                db,
                who,
                "generation_jobs",
                {
                    "product_id": f"eq.{product_id}",
                    "job_type": "eq.video",
                    "order": "created_at.desc",
                    "limit": "20",
                },
            )
            recent_p1 = extract_p1_history_from_jobs(past_jobs, template=body.template)
        except Exception:  # noqa: BLE001
            recent_p1 = []
        local_p1 = load_local_p1_history(
            str(product_id).lower(),
            template=body.template,
            store_dir=settings.video_output_dir,
        )
        combined_hist = [*recent_p1, *local_p1]
        p1_plan = pick_p1_variation(
            template=body.template,
            variation_seed=1,
            recent_history=combined_hist,
        )
        raw_pals = result.get("palettes")
        merged_pals, rec_pal_id = choose_p1_design_palette(
            template=body.template,
            plan=p1_plan,
            existing_palettes=raw_pals if isinstance(raw_pals, list) else [],
            has_history=bool(combined_hist),
            current_recommended_id=str(result.get("recommended_palette_id") or ""),
        )
        result["palettes"] = merged_pals
        result["recommended_palette_id"] = rec_pal_id
        script_content = script_row.get("content") or {}
        raw_scenes = script_content.get("scenes") if isinstance(script_content, dict) else []
        suggested_scenes = result.get("scenes")
        if isinstance(raw_scenes, list) and isinstance(suggested_scenes, list) and raw_scenes:
            by_id = {
                str(s.get("scene_id") or ""): s for s in suggested_scenes if isinstance(s, dict)
            }
            synth_prepared = []
            for idx, sc in enumerate(raw_scenes):
                if not isinstance(sc, dict):
                    continue
                sid = str(sc.get("scene_id") or f"s{idx + 1:02d}")
                sug = by_id.get(sid, {})
                segs = sc.get("narration_segments") or []
                narr = " ".join(
                    str(sg.get("text") or "") for sg in segs if isinstance(sg, dict)
                ).strip()
                synth_prepared.append(
                    {
                        "id": sid,
                        "scene": sc,
                        "override": {"highlights": sug.get("highlights") or []},
                        "role": str(sc.get("role") or "feature"),
                        "headline": str(sug.get("headline") or ""),
                        "narration": narr,
                        "asset": asset_paths[idx % len(asset_paths)] if asset_paths else None,
                    }
                )
            if synth_prepared:
                planned = plan_scene_layouts(
                    synth_prepared, template=body.template, variation_plan=p1_plan
                )
                motion_cycle = p1_plan.motion_cycle()
                for idx, (prep_item, lay_plan) in enumerate(
                    zip(synth_prepared, planned, strict=True)
                ):
                    sug = by_id.get(str(prep_item["id"]))
                    if isinstance(sug, dict):
                        sug["layout"] = lay_plan.layout
                        sug["motion"] = motion_cycle[idx % len(motion_cycle)]
                result["variation"] = p1_plan.to_dict(layout_sequence=[p.layout for p in planned])
        else:
            result["variation"] = p1_plan.to_dict()
    return result


def _detect_website_brand_color(asset_paths: list[Path]) -> str | None:
    """Trích màu thương hiệu thật từ ảnh chụp màn hình website (None nếu ảnh đơn sắc/trống)."""
    if not asset_paths:
        return None
    from worker.render.design import extract_brand_colors

    detected_accents = extract_brand_colors(asset_paths).get("detected_accents") or []
    return str(detected_accents[0]) if detected_accents else None


@router.post("/products/{product_id}/modular-script")
async def create_modular_script(
    product_id: UUID,
    body: ModularScriptRequest,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
) -> Any:
    """AI sinh kịch bản riêng + biến thể cho template Modular SaaS trực tiếp từ PKB đã cào."""
    from worker.render.modular_script_gen import generate_modular_script

    product = await run_in_threadpool(_product, db, who, product_id)
    pkb_rows = await run_in_threadpool(
        _read,
        db,
        who,
        "product_knowledge",
        {"product_id": f"eq.{product_id}", "version": f"eq.{body.pkb_version}"},
    )
    pkb_row = _one(pkb_rows, "PKB version")
    raw_pkb_data = pkb_row.get("data")
    pkb_data: dict[str, Any] = raw_pkb_data if isinstance(raw_pkb_data, dict) else {}

    asset_paths: list[Path] = []
    asset_root = Path(settings.page_store_dir).resolve()
    job_filters: dict[str, str] = (
        {"id": f"eq.{body.crawl_job_id}"}
        if body.crawl_job_id
        else {"product_id": f"eq.{product_id}", "job_type": "eq.crawl", "status": "eq.completed"}
    )
    crawl_jobs = await run_in_threadpool(_read, db, who, "generation_jobs", job_filters)
    if crawl_jobs:
        manifest = crawl_jobs[-1].get("result_manifest") or {}
        for asset in manifest.get("assets") or []:
            raw_path = asset.get("path") if isinstance(asset, dict) else None
            if not isinstance(raw_path, str) or not raw_path:
                continue
            resolved = resolve_page_asset_path(raw_path, asset_root)
            if resolved is not None:
                asset_paths.append(resolved)

    from worker.render.motion_variation import (
        extract_motion_history_from_jobs,
        load_local_motion_history,
    )

    recent_history: list[dict[str, Any]] = []
    try:
        video_jobs = await run_in_threadpool(
            _read,
            db,
            who,
            "generation_jobs",
            {
                "product_id": f"eq.{product_id}",
                "job_type": "eq.video",
                "order": "created_at.desc",
                "limit": "20",
            },
        )
        recent_history = extract_motion_history_from_jobs(video_jobs, template="modular-saas")
    except Exception:  # noqa: BLE001
        recent_history = []
    local_hist = load_local_motion_history(
        str(product_id).lower(), template="modular-saas", store_dir=settings.video_output_dir
    )
    if local_hist:
        recent_history = [*recent_history, *local_hist]

    brand_color = _detect_website_brand_color(asset_paths)
    return await generate_modular_script(
        product=product,
        pkb=pkb_data,
        story_angle=body.story_angle,
        format_length=body.format_length,
        variation_seed=body.variation_seed,
        previous_summary=body.previous_summary,
        detected_brand_color=brand_color,
        recent_history=recent_history,
        exclude_fingerprints=body.exclude_fingerprints,
    )


@router.post("/products/{product_id}/kinetic-script")
async def create_kinetic_script(
    product_id: UUID,
    body: KineticScriptRequest,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
) -> Any:
    """AI sinh kịch bản từ ngắn (short-word power beats) cho Kinetic Promo trực tiếp từ PKB."""
    from worker.render.kinetic_script_gen import generate_kinetic_script

    product = await run_in_threadpool(_product, db, who, product_id)
    pkb_rows = await run_in_threadpool(
        _read,
        db,
        who,
        "product_knowledge",
        {"product_id": f"eq.{product_id}", "version": f"eq.{body.pkb_version}"},
    )
    pkb_row = _one(pkb_rows, "PKB version")
    raw_pkb_data = pkb_row.get("data")
    pkb_data: dict[str, Any] = raw_pkb_data if isinstance(raw_pkb_data, dict) else {}

    asset_paths: list[Path] = []
    asset_root = Path(settings.page_store_dir).resolve()
    job_filters: dict[str, str] = (
        {"id": f"eq.{body.crawl_job_id}"}
        if body.crawl_job_id
        else {"product_id": f"eq.{product_id}", "job_type": "eq.crawl", "status": "eq.completed"}
    )
    crawl_jobs = await run_in_threadpool(_read, db, who, "generation_jobs", job_filters)
    if crawl_jobs:
        manifest = crawl_jobs[-1].get("result_manifest") or {}
        for asset in manifest.get("assets") or []:
            raw_path = asset.get("path") if isinstance(asset, dict) else None
            if not isinstance(raw_path, str) or not raw_path:
                continue
            resolved = resolve_page_asset_path(raw_path, asset_root)
            if resolved is not None:
                asset_paths.append(resolved)

    from worker.render.motion_variation import (
        extract_motion_history_from_jobs,
        load_local_motion_history,
    )

    recent_history: list[dict[str, Any]] = []
    try:
        video_jobs = await run_in_threadpool(
            _read,
            db,
            who,
            "generation_jobs",
            {
                "product_id": f"eq.{product_id}",
                "job_type": "eq.video",
                "order": "created_at.desc",
                "limit": "20",
            },
        )
        recent_history = extract_motion_history_from_jobs(video_jobs, template="kinetic-promo")
    except Exception:  # noqa: BLE001
        recent_history = []
    local_hist = load_local_motion_history(
        str(product_id).lower(), template="kinetic-promo", store_dir=settings.video_output_dir
    )
    if local_hist:
        recent_history = [*recent_history, *local_hist]

    brand_color = _detect_website_brand_color(asset_paths)
    return await generate_kinetic_script(
        product=product,
        pkb=pkb_data,
        story_angle=body.story_angle,
        format_length=body.format_length,
        variation_seed=body.variation_seed,
        previous_summary=body.previous_summary,
        detected_brand_color=brand_color,
        recent_history=recent_history,
        exclude_fingerprints=body.exclude_fingerprints,
    )


@router.post("/products/{product_id}/stomp-script")
async def create_stomp_script(
    product_id: UUID,
    body: StompScriptRequest,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
) -> Any:
    """AI sinh kịch bản Stomp Typo siêu ngắn (1–2 từ IN HOA mỗi beat) trực tiếp từ PKB."""
    from worker.render.stomp_script_gen import generate_stomp_script
    from worker.render.stomp_variation import (
        extract_stomp_history_from_jobs,
        load_local_stomp_history,
    )

    product = await run_in_threadpool(_product, db, who, product_id)
    pkb_rows = await run_in_threadpool(
        _read,
        db,
        who,
        "product_knowledge",
        {"product_id": f"eq.{product_id}", "version": f"eq.{body.pkb_version}"},
    )
    pkb_row = _one(pkb_rows, "PKB version")
    raw_pkb_data = pkb_row.get("data")
    pkb_data: dict[str, Any] = raw_pkb_data if isinstance(raw_pkb_data, dict) else {}

    asset_paths: list[Path] = []
    asset_root = Path(settings.page_store_dir).resolve()
    job_filters: dict[str, str] = (
        {"id": f"eq.{body.crawl_job_id}"}
        if body.crawl_job_id
        else {"product_id": f"eq.{product_id}", "job_type": "eq.crawl", "status": "eq.completed"}
    )
    crawl_jobs = await run_in_threadpool(_read, db, who, "generation_jobs", job_filters)
    if crawl_jobs:
        manifest = crawl_jobs[-1].get("result_manifest") or {}
        for asset in manifest.get("assets") or []:
            raw_path = asset.get("path") if isinstance(asset, dict) else None
            if not isinstance(raw_path, str) or not raw_path:
                continue
            resolved = resolve_page_asset_path(raw_path, asset_root)
            if resolved is not None:
                asset_paths.append(resolved)

    # Đọc lịch sử video Stomp Typo đã render của sản phẩm này để tránh lặp khuôn giữa các lần tạo.
    recent_history: list[dict[str, Any]] = []
    try:
        video_jobs = await run_in_threadpool(
            _read,
            db,
            who,
            "generation_jobs",
            {
                "product_id": f"eq.{product_id}",
                "job_type": "eq.video",
                "order": "created_at.desc",
                "limit": "20",
            },
        )
        recent_history = extract_stomp_history_from_jobs(video_jobs)
    except Exception:  # noqa: BLE001
        recent_history = []
    local_hist = load_local_stomp_history(
        str(product_id).lower(), store_dir=settings.video_output_dir
    )
    if local_hist:
        recent_history = [*recent_history, *local_hist]

    brand_color = _detect_website_brand_color(asset_paths)
    return await generate_stomp_script(
        product=product,
        pkb=pkb_data,
        story_angle=body.story_angle,
        format_length=body.format_length,
        language=body.language,
        variation_seed=body.variation_seed,
        previous_summary=body.previous_summary,
        detected_brand_color=brand_color,
        recent_history=recent_history,
        exclude_fingerprints=body.exclude_fingerprints,
    )


@router.post("/products/{product_id}/swiss-script")
async def create_swiss_script(
    product_id: UUID,
    body: SwissScriptRequest,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
) -> Any:
    """AI sinh kịch bản Swiss Motion Lab (9:16 Tech Showreel 120 BPM) trực tiếp từ PKB."""
    from worker.render.swiss_script_gen import generate_swiss_script

    product = await run_in_threadpool(_product, db, who, product_id)
    pkb_rows = await run_in_threadpool(
        _read,
        db,
        who,
        "product_knowledge",
        {"product_id": f"eq.{product_id}", "version": f"eq.{body.pkb_version}"},
    )
    pkb_row = _one(pkb_rows, "PKB version")
    raw_pkb_data = pkb_row.get("data")
    pkb_data: dict[str, Any] = raw_pkb_data if isinstance(raw_pkb_data, dict) else {}

    asset_paths: list[Path] = []
    asset_root = Path(settings.page_store_dir).resolve()
    job_filters: dict[str, str] = (
        {"id": f"eq.{body.crawl_job_id}"}
        if body.crawl_job_id
        else {"product_id": f"eq.{product_id}", "job_type": "eq.crawl", "status": "eq.completed"}
    )
    crawl_jobs = await run_in_threadpool(_read, db, who, "generation_jobs", job_filters)
    if crawl_jobs:
        manifest = crawl_jobs[-1].get("result_manifest") or {}
        for asset in manifest.get("assets") or []:
            raw_path = asset.get("path") if isinstance(asset, dict) else None
            if not isinstance(raw_path, str) or not raw_path:
                continue
            resolved = resolve_page_asset_path(raw_path, asset_root)
            if resolved is not None:
                asset_paths.append(resolved)

    from worker.render.motion_variation import (
        extract_motion_history_from_jobs,
        load_local_motion_history,
    )

    recent_history: list[dict[str, Any]] = []
    try:
        video_jobs = await run_in_threadpool(
            _read,
            db,
            who,
            "generation_jobs",
            {
                "product_id": f"eq.{product_id}",
                "job_type": "eq.video",
                "order": "created_at.desc",
                "limit": "20",
            },
        )
        recent_history = extract_motion_history_from_jobs(video_jobs, template="swiss-lab")
    except Exception:  # noqa: BLE001
        recent_history = []
    local_hist = load_local_motion_history(
        str(product_id).lower(), template="swiss-lab", store_dir=settings.video_output_dir
    )
    if local_hist:
        recent_history = [*recent_history, *local_hist]

    brand_color = _detect_website_brand_color(asset_paths)
    return await generate_swiss_script(
        product=product,
        pkb=pkb_data,
        story_angle=body.story_angle,
        format_length=body.format_length,
        language=body.language,
        variation_seed=body.variation_seed,
        previous_summary=body.previous_summary,
        detected_brand_color=brand_color,
        recent_history=recent_history,
        exclude_fingerprints=body.exclude_fingerprints,
    )


@router.post("/products/{product_id}/composer-script")
async def create_composer_script(
    product_id: UUID,
    body: ComposerScriptRequest,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
) -> Any:
    """AI sinh kịch bản Modular Composer (14 scene chống trùng lặp + Dynamic Theme)."""
    from worker.render.composer_script_gen import generate_composer_script
    from worker.render.scene_registry import (
        extract_composer_history_from_jobs,
        load_local_composer_history,
    )

    product = await run_in_threadpool(_product, db, who, product_id)
    pkb_rows = await run_in_threadpool(
        _read,
        db,
        who,
        "product_knowledge",
        {"product_id": f"eq.{product_id}", "version": f"eq.{body.pkb_version}"},
    )
    pkb_row = _one(pkb_rows, "PKB version")
    raw_pkb_data = pkb_row.get("data")
    pkb_data: dict[str, Any] = raw_pkb_data if isinstance(raw_pkb_data, dict) else {}

    asset_paths: list[Path] = []
    has_video_clip = False
    asset_root = Path(settings.page_store_dir).resolve()
    job_filters: dict[str, str] = (
        {"id": f"eq.{body.crawl_job_id}"}
        if body.crawl_job_id
        else {"product_id": f"eq.{product_id}", "job_type": "eq.crawl", "status": "eq.completed"}
    )
    crawl_jobs = await run_in_threadpool(_read, db, who, "generation_jobs", job_filters)
    if crawl_jobs:
        manifest = crawl_jobs[-1].get("result_manifest") or {}
        for asset in manifest.get("assets") or []:
            raw_path = asset.get("path") if isinstance(asset, dict) else None
            if not isinstance(raw_path, str) or not raw_path:
                continue
            resolved = resolve_page_asset_path(raw_path, asset_root)
            if resolved is not None:
                if resolved.suffix.lower() in {".webm", ".mp4", ".mov", ".mkv"}:
                    has_video_clip = True
                else:
                    asset_paths.append(resolved)

    recent_history: list[dict[str, Any]] = []
    try:
        video_jobs = await run_in_threadpool(
            _read,
            db,
            who,
            "generation_jobs",
            {
                "product_id": f"eq.{product_id}",
                "job_type": "eq.video",
                "order": "created_at.desc",
                "limit": "20",
            },
        )
        recent_history = extract_composer_history_from_jobs(video_jobs)
    except Exception:  # noqa: BLE001
        recent_history = []
    local_hist = load_local_composer_history(
        str(product_id).lower(), store_dir=Path(settings.video_output_dir)
    )
    if local_hist:
        recent_history = [*recent_history, *local_hist]

    brand_color = _detect_website_brand_color(asset_paths)
    return await generate_composer_script(
        pkb=pkb_data,
        product=product,
        format_length=body.format_length,
        aspect_ratio=body.aspect_ratio,
        variation_seed=body.variation_seed,
        detected_brand_color=brand_color,
        has_video_clip=has_video_clip,
        has_images=bool(asset_paths),
        previous_summary=body.previous_summary or "",
        recent_history=recent_history,
    )


@router.post("/products/{product_id}/editorial-script/{template}")
async def create_editorial_script(
    product_id: UUID,
    template: Literal["explainer-host", "brand-ribbon", "light-grunge"],
    body: EditorialScriptRequest,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
) -> Any:
    from worker.render import brand_ribbon_script_gen, explainer_script_gen, light_grunge_script_gen

    product = await run_in_threadpool(_product, db, who, product_id)
    pkb = _one(
        await run_in_threadpool(
            _read,
            db,
            who,
            "product_knowledge",
            {"product_id": f"eq.{product_id}", "version": f"eq.{body.pkb_version}"},
        ),
        "PKB version",
    )
    if pkb.get("status") != "approved" or not isinstance(pkb.get("data"), dict):
        raise ApiError(422, "Mẫu này cần dữ liệu sản phẩm đã duyệt.")
    filters = {
        "product_id": f"eq.{product_id}",
        "job_type": "eq.crawl",
        "status": "eq.completed",
        "order": "created_at.desc",
        "limit": "1",
    }
    if body.crawl_job_id:
        filters["id"] = f"eq.{body.crawl_job_id}"
    crawls = await run_in_threadpool(_read, db, who, "generation_jobs", filters)
    if body.crawl_job_id and not crawls:
        raise ApiError(404, "Không tìm thấy dữ liệu khám phá của dự án.")
    assets = (crawls[0].get("result_manifest") or {}).get("assets") or [] if crawls else []
    asset_root = Path(settings.page_store_dir).resolve()
    paths = [
        resolved
        for asset in assets
        if isinstance(asset, dict)
        and isinstance(asset.get("path"), str)
        and (resolved := resolve_page_asset_path(asset["path"], asset_root)) is not None
    ]
    jobs = await run_in_threadpool(
        _read,
        db,
        who,
        "generation_jobs",
        {
            "product_id": f"eq.{product_id}",
            "job_type": "eq.video",
            "status": "eq.completed",
            "order": "created_at.desc",
            "limit": "20",
        },
    )
    params = dict(
        pkb=pkb["data"],
        product=product,
        format_length=body.format_length,
        aspect_ratio=body.aspect_ratio,
        language=body.language,
        variation_seed=body.variation_seed,
        previous_summary=body.previous_summary,
        detected_brand_color=await run_in_threadpool(_detect_website_brand_color, paths),
    )
    history_dir = Path(settings.video_output_dir)
    history_key = str(product_id)
    if template == "explainer-host":
        return await explainer_script_gen.generate_explainer_host_script(
            **params,
            host_gender=body.host_gender,
            recent_history=[
                *explainer_script_gen.extract_explainer_history_from_jobs(jobs),
                *explainer_script_gen.load_local_explainer_history(
                    history_key, store_dir=history_dir
                ),
            ],
        )
    if template == "brand-ribbon":
        return await brand_ribbon_script_gen.generate_brand_ribbon_script(
            **params,
            palette_id=body.palette_preset,
            recent_history=[
                *brand_ribbon_script_gen.extract_ribbon_history_from_jobs(jobs),
                *brand_ribbon_script_gen.load_local_ribbon_history(
                    history_key, store_dir=history_dir
                ),
            ],
        )
    return await light_grunge_script_gen.generate_light_grunge_script(
        **params,
        palette_id=body.palette_preset,
        audio_mode=body.audio_mode,
        recent_history=[
            *light_grunge_script_gen.extract_grunge_history_from_jobs(jobs),
            *light_grunge_script_gen.load_local_grunge_history(history_key, store_dir=history_dir),
        ],
    )


@router.post("/products/{product_id}/music-mv-script")
async def create_music_mv_script(
    product_id: UUID,
    body: MusicMvScriptRequest,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
) -> Any:
    """AI sinh kịch bản bài hát Music MV (ElevenLabs Music `composition_plan` + 2D Karaoke)."""
    from worker.render.music_mv_script_gen import generate_music_mv_script

    product = await run_in_threadpool(_product, db, who, product_id)
    pkb_rows = await run_in_threadpool(
        _read,
        db,
        who,
        "product_knowledge",
        {"product_id": f"eq.{product_id}", "version": f"eq.{body.pkb_version}"},
    )
    pkb_row = _one(pkb_rows, "PKB version")
    raw_pkb_data = pkb_row.get("data")
    pkb_data: dict[str, Any] = raw_pkb_data if isinstance(raw_pkb_data, dict) else {}

    asset_paths: list[Path] = []
    asset_root = Path(settings.page_store_dir).resolve()
    job_filters: dict[str, str] = (
        {"id": f"eq.{body.crawl_job_id}"}
        if body.crawl_job_id
        else {"product_id": f"eq.{product_id}", "job_type": "eq.crawl", "status": "eq.completed"}
    )
    crawl_jobs = await run_in_threadpool(_read, db, who, "generation_jobs", job_filters)
    if crawl_jobs:
        manifest = crawl_jobs[-1].get("result_manifest") or {}
        for asset in manifest.get("assets") or []:
            raw_path = asset.get("path") if isinstance(asset, dict) else None
            if not isinstance(raw_path, str) or not raw_path:
                continue
            resolved = resolve_page_asset_path(raw_path, asset_root)
            if resolved is not None:
                asset_paths.append(resolved)

    brand_color = _detect_website_brand_color(asset_paths)
    return await generate_music_mv_script(
        product=product,
        pkb=pkb_data,
        music_genre=body.music_genre,
        custom_music_prompt=body.custom_music_prompt,
        format_length=body.format_length,
        language=body.language,
        variation_seed=body.variation_seed,
        previous_summary=body.previous_summary,
        detected_brand_color=brand_color,
    )


@router.post("/products/{product_id}/music-mv-audio")
async def upload_music_mv_audio(
    product_id: UUID,
    request: Request,
    who: AnyoneDep,
    db: Db,
    settings: SettingsDep,
    filename: str = Query(default="track.mp3", max_length=120),
) -> dict[str, Any]:
    """Tải lên file nhạc (.mp3/.wav/.m4a/.ogg) của người dùng để đồng bộ vào template `music-mv`."""
    import json as _json
    import subprocess
    import uuid as _uuid

    from worker.render.music_mv import MUSIC_UPLOAD_SUBDIR

    await run_in_threadpool(_product, db, who, product_id)
    allowed_exts = {".mp3", ".wav", ".m4a", ".ogg", ".webm"}
    safe_name = Path(filename).name
    ext = Path(safe_name).suffix.lower()
    if ext not in allowed_exts:
        raise ApiError(400, f"Chỉ hỗ trợ định dạng âm thanh: {', '.join(sorted(allowed_exts))}")

    raw_bytes = await request.body()
    if not raw_bytes:
        raise ApiError(400, "File âm thanh trống")
    max_bytes = 25 * 1024 * 1024
    if len(raw_bytes) > max_bytes:
        raise ApiError(413, "File âm thanh vượt quá giới hạn 25 MB")

    upload_dir = Path(settings.video_output_dir).resolve() / MUSIC_UPLOAD_SUBDIR / str(product_id)
    upload_dir.mkdir(parents=True, exist_ok=True)
    target = upload_dir / f"{_uuid.uuid4().hex[:12]}{ext}"
    target.write_bytes(raw_bytes)

    duration_s: float | None = None
    try:
        done = subprocess.run(
            [
                settings.ffprobe_bin,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "json",
                str(target),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        )
        parsed = _json.loads(done.stdout)
        raw_dur = (parsed.get("format") or {}).get("duration")
        if raw_dur is not None:
            duration_s = round(float(raw_dur), 2)
    except Exception:  # noqa: BLE001
        target.unlink(missing_ok=True)
        raise ApiError(400, "File không phải âm thanh hợp lệ hoặc không đọc được") from None

    audio_path = str(target)
    if not settings.local_p1_mode:
        from worker.api.storage import MUSIC_UPLOADS_BUCKET

        storage = make_storage(settings)
        if storage is None:
            target.unlink(missing_ok=True)
            raise ApiError(503, "Chưa cấu hình Storage để lưu nhạc.")
        object_path = f"{product_id}/{target.name}"
        try:
            await run_in_threadpool(storage.upload_file, MUSIC_UPLOADS_BUCKET, object_path, target)
        except Exception as exc:  # noqa: BLE001
            target.unlink(missing_ok=True)
            raise ApiError(503, "Không lưu được nhạc lên Storage; vui lòng thử lại.") from exc
        target.unlink(missing_ok=True)
        audio_path = f"storage://{MUSIC_UPLOADS_BUCKET}/{object_path}"

    return {
        "audio_path": audio_path,
        "filename": safe_name,
        "size_bytes": len(raw_bytes),
        "duration_s": duration_s,
    }
