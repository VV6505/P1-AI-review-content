"""Kiểm tra endpoints lịch sử (GET /products, /history), xoá dự án và fallback Supabase Storage."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from tests.api.conftest import OWNER
from tests.api.fakes import JOB_ID, OWNER_ID, PRODUCT_ID, FakeDb
from worker.api.deps import get_db, get_settings
from worker.api.storage import CRAWL_ASSETS_BUCKET, RENDERED_VIDEOS_BUCKET, StreamResult
from worker.main import app
from worker.settings import Settings


class FakeStorage:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}
        self.deleted: list[tuple[str, list[str]]] = []

    def upload_file(
        self, bucket: str, object_path: str, local_path: Path, content_type: str | None = None
    ) -> str:
        del content_type
        self.objects[(bucket, object_path)] = local_path.read_bytes()
        return object_path

    def download_file(self, bucket: str, object_path: str, dest_path: Path) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(self.objects[(bucket, object_path)])
        return dest_path

    def fetch_object(
        self, bucket: str, object_path: str, *, range_header: str | None = None
    ) -> StreamResult:
        raw = self.objects[(bucket, object_path)]
        if range_header and range_header.startswith("bytes=0-"):
            end = min(len(raw) - 1, int(range_header.split("-")[1]))
            chunk = raw[: end + 1]
            return StreamResult(
                status=206,
                body=chunk,
                content_type="video/mp4",
                content_length=str(len(chunk)),
                content_range=f"bytes 0-{end}/{len(raw)}",
                accept_ranges="bytes",
            )
        return StreamResult(
            status=200,
            body=raw,
            content_type="image/png",
            content_length=str(len(raw)),
            accept_ranges="bytes",
        )

    def delete_objects(self, bucket: str, object_paths: list[str]) -> None:
        self.deleted.append((bucket, list(object_paths)))


def _make_client(db: FakeDb, tmp_path: Path) -> TestClient:
    settings = Settings(
        local_p1_mode=False,
        supabase_url="http://127.0.0.1:54321",
        supabase_anon_key=SecretStr("anon"),
        supabase_service_role_key=SecretStr("srv"),
        video_output_dir=str(tmp_path / "videos"),
        page_store_dir=str(tmp_path / "pages"),
        local_auth_dir=str(tmp_path / "auth"),
    )
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_settings] = lambda: settings
    return TestClient(app)


def test_list_products_and_history(tmp_path: Path) -> None:
    db = FakeDb()
    db.tables["products"] = [
        {
            "id": PRODUCT_ID,
            "website_url": "https://example.com",
            "name": "Example",
            "status": "active",
            "current_knowledge_version": 1,
            "created_at": "2026-11-25T10:00:00Z",
        }
    ]
    db.tables["product_knowledge"] = [
        {
            "product_id": PRODUCT_ID,
            "version": 1,
            "status": "approved",
            "data": {"identity": {"name": {"value": "Example AI"}}},
            "sources": [],
            "created_at": "2026-11-25T10:01:00Z",
        }
    ]
    db.tables["script_revisions"] = [
        {
            "product_id": PRODUCT_ID,
            "revision": 1,
            "knowledge_version": 1,
            "status": "approved",
            "content": {"scenes": []},
            "created_at": "2026-11-25T10:02:00Z",
        }
    ]
    db.tables["generation_jobs"] = [
        {
            "id": JOB_ID,
            "product_id": PRODUCT_ID,
            "job_type": "video",
            "status": "completed",
            "render_profile": "swiss-lab",
            "result_manifest": {"template": "swiss-lab", "qa": {"passed": True}},
            "created_at": "2026-11-25T10:03:00Z",
            "finished_at": "2026-11-25T10:04:00Z",
        }
    ]
    client = _make_client(db, tmp_path)

    res = client.get("/products", headers=OWNER)
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 1
    assert items[0]["product_id"] == PRODUCT_ID
    assert items[0]["video_count"] == 1
    assert items[0]["video_job_id"] == JOB_ID

    hist = client.get(f"/products/{PRODUCT_ID}/history", headers=OWNER)
    assert hist.status_code == 200
    body = hist.json()
    assert body["product"]["id"] == PRODUCT_ID
    assert len(body["pkb_versions"]) == 1
    assert len(body["script_revisions"]) == 1
    assert len(body["jobs"]) == 1


def test_video_and_asset_fallback_to_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = FakeStorage()
    storage.objects[(RENDERED_VIDEOS_BUCKET, f"{OWNER_ID}/{PRODUCT_ID}/{JOB_ID}/video.mp4")] = (
        b"\x00\x00\x00\x18ftypisom" + b"0" * 128
    )
    storage.objects[(CRAWL_ASSETS_BUCKET, f"{OWNER_ID}/{PRODUCT_ID}/{JOB_ID}/home.png")] = (
        b"\x89PNG\r\n\x1a\n" + b"1" * 32
    )
    monkeypatch.setattr("worker.api.routes.make_storage", lambda _settings: storage)

    db = FakeDb()
    db.tables["generation_jobs"] = [
        {
            "id": JOB_ID,
            "product_id": PRODUCT_ID,
            "job_type": "video",
            "status": "completed",
            "result_manifest": {
                "storage_bucket": RENDERED_VIDEOS_BUCKET,
                "storage_path": f"{OWNER_ID}/{PRODUCT_ID}/{JOB_ID}/video.mp4",
                "qa": {"passed": True},
                "assets": [
                    {
                        "asset_id": "a1",
                        "path": str(tmp_path / "missing.png"),
                        "storage_bucket": CRAWL_ASSETS_BUCKET,
                        "storage_path": f"{OWNER_ID}/{PRODUCT_ID}/{JOB_ID}/home.png",
                    }
                ],
            },
        }
    ]
    client = _make_client(db, tmp_path)

    vid = client.get(f"/jobs/{JOB_ID}/video", headers={**OWNER, "Range": "bytes=0-15"})
    assert vid.status_code == 206
    assert vid.headers["content-type"].startswith("video/mp4")
    assert vid.content.startswith(b"\x00\x00\x00\x18ftypisom")

    asset = client.get(f"/jobs/{JOB_ID}/assets/0", headers=OWNER)
    assert asset.status_code == 200
    assert asset.headers["content-type"].startswith("image/png")
    assert asset.content.startswith(b"\x89PNG")


def test_music_upload_is_saved_to_private_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    storage = FakeStorage()
    monkeypatch.setattr("worker.api.routes.make_storage", lambda _settings: storage)
    monkeypatch.setattr(
        "subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(stdout='{"format":{"duration":"3.0"}}'),
    )
    db = FakeDb()
    db.tables["products"] = [{"id": PRODUCT_ID}]
    client = _make_client(db, tmp_path)
    response = client.post(
        f"/products/{PRODUCT_ID}/music-mv-audio?filename=song.mp3", headers=OWNER, content=b"audio"
    )
    assert response.status_code == 200
    path = response.json()["audio_path"]
    assert path.startswith(f"storage://music-uploads/{PRODUCT_ID}/")
    assert (
        storage.objects[("music-uploads", path.removeprefix("storage://music-uploads/"))]
        == b"audio"
    )


def test_delete_product_in_supabase_mode_cleans_storage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = FakeStorage()
    monkeypatch.setattr("worker.api.routes.make_storage", lambda _settings: storage)

    db = FakeDb()
    db.tables["products"] = [{"id": PRODUCT_ID, "website_url": "https://example.com"}]
    db.tables["generation_jobs"] = [
        {
            "id": JOB_ID,
            "product_id": PRODUCT_ID,
            "job_type": "video",
            "result_manifest": {
                "storage_bucket": RENDERED_VIDEOS_BUCKET,
                "storage_path": f"{OWNER_ID}/{PRODUCT_ID}/{JOB_ID}/video.mp4",
                "assets": [
                    {
                        "storage_bucket": CRAWL_ASSETS_BUCKET,
                        "storage_path": f"{OWNER_ID}/{PRODUCT_ID}/{JOB_ID}/shot.png",
                    }
                ],
            },
        }
    ]
    db.rpc_results["delete_product_cascade"] = [JOB_ID]
    client = _make_client(db, tmp_path)

    res = client.delete(f"/products/{PRODUCT_ID}", headers=OWNER)
    assert res.status_code == 204
    rpc_call: dict[str, Any] = db.last("rpc:delete_product_cascade")
    assert rpc_call == {"p_product_id": PRODUCT_ID, "p_actor": OWNER_ID}
    assert (CRAWL_ASSETS_BUCKET, [f"{OWNER_ID}/{PRODUCT_ID}/{JOB_ID}/shot.png"]) in storage.deleted
    assert (
        RENDERED_VIDEOS_BUCKET,
        [f"{OWNER_ID}/{PRODUCT_ID}/{JOB_ID}/video.mp4"],
    ) in storage.deleted
    app.dependency_overrides.clear()
