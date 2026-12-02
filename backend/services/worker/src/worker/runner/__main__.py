"""Chạy bộ nhận job: `uv run python -m worker.runner` (tiến trình riêng, tách khỏi API).

Cần `.env`: SUPABASE_URL, SUPABASE_SERVICE_ROLE_KEY (và SUPABASE_ANON_KEY cho client DB dùng chung).
`--once`: xử lý mọi job đang chờ rồi thoát (dùng khi chạy tay/cron).
`--types crawl,video`: loại job nhận (mặc định `crawl`). `video` chỉ chạy trên máy render (VieNeu,
HyperFrames, FFmpeg cục bộ, biến `PRODUCE_*`).
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import sys
from pathlib import Path

from worker.api.db import Database, PostgrestDatabase
from worker.api.errors import DatabaseError
from worker.api.local_db import LocalDatabase
from worker.api.storage import make_storage
from worker.m1.extract.__main__ import load_env
from worker.runner.runner import JobRunner
from worker.runner.steps import (
    Crawl4AICrawlStep,
    GeminiExtractStep,
    HomepageCaptureStep,
    ProduceVideoStep,
)
from worker.runner.video import VideoJobRunner
from worker.settings import MissingConfigError, Settings

log = logging.getLogger("worker.runner")


async def _loop(
    runner: JobRunner,
    interval_s: float,
    once: bool,
    local_video: VideoJobRunner | None = None,
) -> None:
    while True:
        try:
            if await runner.run_once():
                continue  # còn việc thì nhận tiếp ngay
            if local_video is not None and await asyncio.to_thread(local_video.run_once):
                continue
        except DatabaseError as e:
            if once:
                raise
            log.warning(
                "Lỗi kết nối database khi poll hàng đợi (%s); thử lại sau %.1fs",
                e,
                interval_s,
            )
        if once:
            return
        await asyncio.sleep(interval_s)


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m worker.runner", description=__doc__)
    parser.add_argument("--once", action="store_true", help="Hết job thì thoát")
    parser.add_argument(
        "--types", default="crawl", help="Loại job nhận, cách nhau dấu phẩy: crawl, video"
    )
    args = parser.parse_args()
    types = {t.strip() for t in args.types.split(",") if t.strip()}
    if not types or not types <= {"crawl", "video"}:
        parser.error("--types chỉ nhận crawl và/hoặc video")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    load_env(Path(".env"))
    settings = Settings.from_env()
    try:
        settings.require("api", "runner")
        from worker.m1.llm.config import LLMSettings

        extract_cfg = LLMSettings.from_env(role="extract")
        if "crawl" in types or settings.local_p1_mode:
            if extract_cfg.provider == "freemodel":
                if not (extract_cfg.api_key or settings.freemodel_api_key.get_secret_value()):
                    raise MissingConfigError(
                        ("LLM_EXTRACT_API_KEY / DEEPSEEK_API_KEY / FREEMODEL_API_KEY",)
                    )
            elif extract_cfg.provider != "fixture":
                settings.require("extract")
    except MissingConfigError as e:
        print(e, file=sys.stderr)
        return 2
    if settings.local_p1_mode:
        db: Database = LocalDatabase(settings.local_data_dir, settings.local_owner_id)
        runner = JobRunner(
            db,
            settings,
            Crawl4AICrawlStep(),
            GeminiExtractStep(),
            media=HomepageCaptureStep(),
        )
        local_video: VideoJobRunner | None = VideoJobRunner(db, settings)
    else:
        db = PostgrestDatabase(settings)
        storage = make_storage(settings)
        runner = JobRunner(
            db,
            settings,
            Crawl4AICrawlStep() if "crawl" in types else None,
            GeminiExtractStep() if "crawl" in types else None,
            media=HomepageCaptureStep() if "crawl" in types else None,
            video=ProduceVideoStep() if "video" in types else None,
            storage=storage,
        )
        local_video = VideoJobRunner(db, settings, storage=storage) if "video" in types else None
    try:
        asyncio.run(_loop(runner, settings.runner_poll_interval_s, args.once, local_video))
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
