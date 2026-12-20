"""Claim và render job ``video`` từ đúng script revision đã duyệt."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from worker.api.db import Database, Row
from worker.api.storage import MUSIC_UPLOADS_BUCKET, RENDERED_VIDEOS_BUCKET, Storage
from worker.language_utils import (
    edge_tts_voice_for_language,
    elevenlabs_language_code,
    resolve_video_language,
)
from worker.render.ffmpeg import RenderError, render_video
from worker.render.tts import TtsError, make_tts
from worker.settings import Settings

log = logging.getLogger("worker.video")


class VideoJobRunner:
    def __init__(self, db: Database, settings: Settings, *, storage: Storage | None = None) -> None:
        self.db = db
        self.settings = settings
        self.storage = storage

    def _owner_id_for_product(self, product_id: str) -> str:
        try:
            products = self.db.select(
                "products", {"id": f"eq.{product_id}", "select": "merchant_id"}
            )
            merchant_id = str(products[0].get("merchant_id") or "") if products else ""
            if merchant_id:
                merchants = self.db.select(
                    "merchants", {"id": f"eq.{merchant_id}", "select": "user_id"}
                )
                user_id = str(merchants[0].get("user_id") or "") if merchants else ""
                if user_id:
                    return user_id
        except Exception:  # noqa: BLE001
            pass
        return "shared"

    def _claim(self) -> Row | None:
        rows = self.db.select(
            "generation_jobs",
            {
                "status": "eq.queued",
                "job_type": "eq.video",
                "order": "created_at.asc",
                "limit": "10",
            },
        )
        for row in rows:
            opts = (row.get("input_snapshot") or {}).get("options") or {}
            if isinstance(opts, dict) and opts.get("assets_path") and not opts.get("template"):
                # Job HyperFrames (/pipeline) để ProduceVideoStep xử lý.
                continue
            claimed = self.db.update(
                "generation_jobs",
                {"id": f"eq.{row['id']}", "status": "eq.queued"},
                {"status": "running", "attempts": int(row.get("attempts") or 0) + 1, "error": None},
            )
            if claimed:
                return {**row, **claimed[0]}
        return None

    def run_once(self) -> bool:
        job = self._claim()
        if job is None:
            return False
        job_id = str(job["id"])
        try:
            script_rows = self.db.select(
                "script_revisions",
                {
                    "product_id": f"eq.{job['product_id']}",
                    "revision": f"eq.{job['script_revision']}",
                },
            )
            if not script_rows or script_rows[0].get("status") != "approved":
                raise RenderError("video job không trỏ tới script đã duyệt")
            options = dict((job.get("input_snapshot") or {}).get("options") or {})
            uploaded_audio = options.get("custom_audio_path")
            if uploaded_audio and self.storage is not None:
                from worker.render.music_mv import MUSIC_UPLOAD_SUBDIR

                prefix = f"storage://{MUSIC_UPLOADS_BUCKET}/{job['product_id']}/"
                raw = str(uploaded_audio)
                filename = raw.removeprefix(prefix)
                if (
                    not raw.startswith(prefix)
                    or not filename
                    or Path(filename).name != filename
                    or "\\" in filename
                    or Path(filename).suffix.lower()
                    not in {".mp3", ".wav", ".m4a", ".ogg", ".webm"}
                ):
                    raise RenderError("Tệp nhạc tải lên không thuộc dự án này.")
                target = (
                    Path(self.settings.video_output_dir).resolve()
                    / MUSIC_UPLOAD_SUBDIR
                    / str(job["product_id"])
                    / filename
                )
                try:
                    self.storage.download_file(
                        MUSIC_UPLOADS_BUCKET, f"{job['product_id']}/{filename}", target
                    )
                except Exception as exc:  # noqa: BLE001
                    raise RenderError("Không tải được nhạc từ Storage; vui lòng thử lại.") from exc
                options["custom_audio_path"] = str(target)
            profile = job.get("render_profile")
            if profile and "template" not in options:
                options["template"] = profile
            options.setdefault("product_id", str(job["product_id"]))
            tpl_name = str(options.get("template") or "")
            from worker.render.creative_registry import creative_ids

            is_creative = tpl_name in creative_ids()
            if is_creative:
                options.pop("pkb", None)
            if tpl_name == "stomp-typo" and "recent_stomp_history" not in options:
                try:
                    from worker.render.stomp_variation import extract_stomp_history_from_jobs

                    past_video_jobs = self.db.select(
                        "generation_jobs",
                        {
                            "product_id": f"eq.{job['product_id']}",
                            "job_type": "eq.video",
                            "status": "eq.completed",
                            "order": "created_at.desc",
                            "limit": "20",
                        },
                    )
                    options["recent_stomp_history"] = extract_stomp_history_from_jobs(
                        [row for row in past_video_jobs if str(row.get("id") or "") != job_id]
                    )
                except Exception:  # noqa: BLE001
                    options["recent_stomp_history"] = []
            elif (
                tpl_name in {"offset-shadow", "offset-shadow-lite", "social-media", "review-pro"}
                and "recent_template_history" not in options
            ):
                try:
                    from worker.render.p1_variation import extract_p1_history_from_jobs

                    past_video_jobs = self.db.select(
                        "generation_jobs",
                        {
                            "product_id": f"eq.{job['product_id']}",
                            "job_type": "eq.video",
                            "status": "eq.completed",
                            "order": "created_at.desc",
                            "limit": "20",
                        },
                    )
                    options["recent_template_history"] = extract_p1_history_from_jobs(
                        [row for row in past_video_jobs if str(row.get("id") or "") != job_id],
                        template=tpl_name,
                    )
                except Exception:  # noqa: BLE001
                    options["recent_template_history"] = []
            elif tpl_name == "explainer-host" and "recent_explainer_history" not in options:
                try:
                    from worker.render.explainer_script_gen import (
                        extract_explainer_history_from_jobs,
                    )

                    past_video_jobs = self.db.select(
                        "generation_jobs",
                        {
                            "product_id": f"eq.{job['product_id']}",
                            "job_type": "eq.video",
                            "status": "eq.completed",
                            "order": "created_at.desc",
                            "limit": "20",
                        },
                    )
                    options["recent_explainer_history"] = extract_explainer_history_from_jobs(
                        [row for row in past_video_jobs if str(row.get("id") or "") != job_id]
                    )
                except Exception:  # noqa: BLE001
                    options["recent_explainer_history"] = []
            elif tpl_name == "brand-ribbon" and "recent_ribbon_history" not in options:
                try:
                    from worker.render.brand_ribbon_script_gen import (
                        extract_ribbon_history_from_jobs,
                    )

                    past_video_jobs = self.db.select(
                        "generation_jobs",
                        {
                            "product_id": f"eq.{job['product_id']}",
                            "job_type": "eq.video",
                            "status": "eq.completed",
                            "order": "created_at.desc",
                            "limit": "20",
                        },
                    )
                    options["recent_ribbon_history"] = extract_ribbon_history_from_jobs(
                        [row for row in past_video_jobs if str(row.get("id") or "") != job_id]
                    )
                except Exception:  # noqa: BLE001
                    options["recent_ribbon_history"] = []
            elif tpl_name == "light-grunge" and "recent_grunge_history" not in options:
                try:
                    from worker.render.light_grunge_script_gen import (
                        extract_grunge_history_from_jobs,
                    )

                    past_video_jobs = self.db.select(
                        "generation_jobs",
                        {
                            "product_id": f"eq.{job['product_id']}",
                            "job_type": "eq.video",
                            "status": "eq.completed",
                            "order": "created_at.desc",
                            "limit": "20",
                        },
                    )
                    options["recent_grunge_history"] = extract_grunge_history_from_jobs(
                        [row for row in past_video_jobs if str(row.get("id") or "") != job_id]
                    )
                except Exception:  # noqa: BLE001
                    options["recent_grunge_history"] = []
            elif tpl_name == "modular-composer" and "recent_template_history" not in options:
                try:
                    from worker.render.scene_registry import extract_composer_history_from_jobs

                    past_video_jobs = self.db.select(
                        "generation_jobs",
                        {
                            "product_id": f"eq.{job['product_id']}",
                            "job_type": "eq.video",
                            "status": "eq.completed",
                            "order": "created_at.desc",
                            "limit": "20",
                        },
                    )
                    options["recent_template_history"] = extract_composer_history_from_jobs(
                        [row for row in past_video_jobs if str(row.get("id") or "") != job_id]
                    )
                except Exception:  # noqa: BLE001
                    options["recent_template_history"] = []
            elif (
                tpl_name in {"kinetic-promo", "modular-saas", "swiss-lab"}
                and "recent_template_history" not in options
            ):
                try:
                    from worker.render.motion_variation import extract_motion_history_from_jobs

                    past_video_jobs = self.db.select(
                        "generation_jobs",
                        {
                            "product_id": f"eq.{job['product_id']}",
                            "job_type": "eq.video",
                            "status": "eq.completed",
                            "order": "created_at.desc",
                            "limit": "20",
                        },
                    )
                    options["recent_template_history"] = extract_motion_history_from_jobs(
                        [row for row in past_video_jobs if str(row.get("id") or "") != job_id],
                        template=tpl_name,
                    )
                except Exception:  # noqa: BLE001
                    options["recent_template_history"] = []
            product_rows = self.db.select("products", {"id": f"eq.{job['product_id']}"})
            if tpl_name == "product-spotlight" or is_creative:
                if not product_rows:
                    raise RenderError("Không tìm thấy sản phẩm cho Product Spotlight.")
                options["website_url"] = str(product_rows[0].get("website_url") or "")
                options.pop("pkb", None)  # Always read the pinned approved version from DB.
            if product_rows:
                prod = product_rows[0]
                options.setdefault("website_url", str(prod.get("website_url") or ""))
                if prod.get("name"):
                    options.setdefault("product_name", str(prod["name"]))
            if job.get("pkb_version") and "pkb" not in options:
                pkb_rows = self.db.select(
                    "product_knowledge",
                    {
                        "product_id": f"eq.{job['product_id']}",
                        "version": f"eq.{job['pkb_version']}",
                    },
                )
                if pkb_rows and isinstance(pkb_rows[0].get("data"), dict):
                    if (tpl_name == "product-spotlight" or is_creative) and pkb_rows[0].get(
                        "status"
                    ) != "approved":
                        if tpl_name == "product-spotlight":
                            raise RenderError("Product Spotlight cần PKB đã duyệt.")
                        raise RenderError("Template cần PKB version đã duyệt.")
                    options["pkb"] = pkb_rows[0]["data"]
            if (tpl_name == "product-spotlight" or is_creative) and "pkb" not in options:
                raise RenderError("Không tìm thấy phiên bản PKB đã duyệt cho mẫu video.")
            crawl_rows = self.db.select(
                "generation_jobs",
                {
                    "product_id": f"eq.{job['product_id']}",
                    "job_type": "eq.crawl",
                    "status": "eq.completed",
                },
            )
            crawl_assets: list[dict[str, Any]] = []
            if crawl_rows:
                raw_assets = (crawl_rows[-1].get("result_manifest") or {}).get("assets") or []
                crawl_assets = [a for a in raw_assets if isinstance(a, dict)]
            if is_creative:
                options["asset_paths"] = {}
            if not options.get("asset_paths") and crawl_assets:
                options["asset_paths"] = {
                    str(a["asset_id"]): str(a["path"])
                    for a in crawl_assets
                    if a.get("asset_id") and a.get("path")
                }
            # Nếu file tư liệu không còn cục bộ nhưng có trên Storage, tự tải về tạm.
            if (
                self.storage is not None
                and crawl_assets
                and isinstance(options.get("asset_paths"), dict)
            ):
                by_id = {str(a.get("asset_id") or ""): a for a in crawl_assets}
                hydrated: dict[str, str] = {}
                for asset_id, raw_path in options["asset_paths"].items():
                    local_file = Path(str(raw_path))
                    if local_file.is_file():
                        hydrated[str(asset_id)] = str(local_file)
                        continue
                    meta = by_id.get(str(asset_id))
                    bucket = str((meta or {}).get("storage_bucket") or "")
                    obj_path = str((meta or {}).get("storage_path") or "")
                    if bucket and obj_path:
                        cache_dir = (
                            Path(self.settings.page_store_dir).resolve()
                            / "_storage_cache"
                            / str(job["product_id"])
                        )
                        dest = cache_dir / Path(obj_path).name
                        try:
                            if not dest.is_file():
                                self.storage.download_file(bucket, obj_path, dest)
                            hydrated[str(asset_id)] = str(dest)
                            continue
                        except Exception as exc:  # noqa: BLE001
                            log.warning(
                                "video job %s: không tải được asset %s từ Storage: %s",
                                job_id,
                                asset_id,
                                exc,
                            )
                    hydrated[str(asset_id)] = str(raw_path)
                options["asset_paths"] = hydrated
            options["crawl_assets"] = [
                {
                    **asset,
                    "path": (options.get("asset_paths") or {}).get(
                        str(asset.get("asset_id")), asset.get("path")
                    ),
                }
                for asset in crawl_assets
            ]
            output = Path(self.settings.video_output_dir) / job_id
            script_content = script_rows[0]["content"]
            script_report = script_rows[0].get("report")
            target_lang = resolve_video_language(
                options,
                script_content if isinstance(script_content, dict) else None,
                script_report if isinstance(script_report, dict) else None,
            )
            options.setdefault("language", target_lang)
            tts_updates: dict[str, Any] = {
                "elevenlabs_language_code": elevenlabs_language_code(target_lang),
            }
            requested_voice = str(options.get("tts_voice") or "").strip()
            effective_provider = self.settings.tts_provider
            if requested_voice and requested_voice != "auto":
                if requested_voice.startswith("el:"):
                    voice_id = requested_voice[3:].strip()
                    if voice_id and self.settings.elevenlabs_api_key.get_secret_value():
                        effective_provider = "elevenlabs"
                        tts_updates["tts_provider"] = "elevenlabs"
                        tts_updates["elevenlabs_voice_id"] = voice_id
                elif requested_voice.startswith("vi-VN-"):
                    effective_provider = "edge"
                    tts_updates["tts_provider"] = "edge"
                    tts_updates["tts_voice"] = (
                        requested_voice
                        if target_lang == "vi"
                        else edge_tts_voice_for_language(target_lang)
                    )
            if effective_provider == "edge" and "tts_voice" not in tts_updates:
                if target_lang != "vi" and self.settings.tts_voice.startswith("vi-VN-"):
                    tts_updates["tts_voice"] = edge_tts_voice_for_language(target_lang)
            tts_settings = self.settings.model_copy(update=tts_updates)
            if is_creative and options.get("audio_mode") == "music-sfx":
                tts_settings = tts_settings.model_copy(update={"tts_provider": "edge"})
            result = render_video(
                script_content, options, output, self.settings, make_tts(tts_settings)
            )
            manifest: dict[str, Any] = {
                **result.manifest,
                "video_path": str(result.manifest.get("video_path") or result.video.resolve()),
                "product_id": job["product_id"],
                "pkb_version": job["pkb_version"],
                "script_revision": job["script_revision"],
                "download_url": f"/jobs/{job_id}/video",
            }
            if (
                self.storage is not None
                and (manifest.get("qa") or {}).get("passed")
                and result.video.is_file()
            ):
                owner_id = self._owner_id_for_product(str(job["product_id"]))
                object_path = f"{owner_id}/{job['product_id']}/{job_id}/video.mp4"
                try:
                    stored_path = self.storage.upload_file(
                        RENDERED_VIDEOS_BUCKET, object_path, result.video, content_type="video/mp4"
                    )
                    manifest["storage_bucket"] = RENDERED_VIDEOS_BUCKET
                    manifest["storage_path"] = stored_path
                except Exception as exc:  # noqa: BLE001 - Storage phải thành công trên cloud
                    log.exception("video job %s: không upload được video lên Storage", job_id)
                    raise RenderError(
                        "Không lưu được video lên Storage; vui lòng thử lại."
                    ) from exc
            # Dọn file tạm trung gian nặng (.wav, .png, scene .mp4 phụ), chỉ giữ lại video.mp4 cuối.
            if result.video.is_file():
                final_resolved = result.video.resolve()
                for child in output.iterdir():
                    if (
                        child.is_file()
                        and child.resolve() != final_resolved
                        and child.suffix.lower() in {".wav", ".png", ".ass", ".mp4"}
                    ):
                        try:
                            child.unlink()
                        except OSError:
                            pass
            completed = self.db.update(
                "generation_jobs",
                {"id": f"eq.{job_id}", "status": "eq.running"},
                {"status": "completed", "error": None, "result_manifest": manifest},
            )
            if completed:
                qa_passed = bool((manifest.get("qa") or {}).get("passed"))
                log.info("video job %s completed (qa=%s)", job_id, qa_passed)
            else:
                log.info("video job %s đã đổi trạng thái trước khi render xong", job_id)
        except (RenderError, TtsError) as exc:
            self.db.update(
                "generation_jobs",
                {"id": f"eq.{job_id}", "status": "eq.running"},
                {"status": "failed", "error": str(exc)[:2000]},
            )
            log.error("video job %s failed: %s", job_id, exc)
        except Exception as exc:  # noqa: BLE001
            self.db.update(
                "generation_jobs",
                {"id": f"eq.{job_id}"},
                {"status": "failed", "error": f"Lỗi dựng video: {exc}"[:2000]},
            )
            log.exception("video job %s crashed unexpectedly: %s", job_id, exc)
        return True
