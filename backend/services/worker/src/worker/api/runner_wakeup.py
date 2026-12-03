"""Best-effort runner wakeup after persistence; never roll back a saved job.

The webhook only acknowledges dispatch, not successful Azure startup or rendering.
No retries: a timed-out request may already have started the workflow.
"""

from __future__ import annotations

import logging
from urllib.parse import urlsplit

import httpx
from fastapi import BackgroundTasks

from worker.api.db import Database
from worker.settings import Settings

log = logging.getLogger(__name__)


def schedule_runner_wakeup(
    tasks: BackgroundTasks, settings: Settings, db: Database, job_id: str, job_type: str
) -> None:
    if settings.local_p1_mode or not settings.runner_wakeup_url:
        return
    try:
        url = urlsplit(settings.runner_wakeup_url)
    except ValueError:
        log.warning("Runner wakeup disabled: invalid P1_RUNNER_WAKEUP_URL")
        return
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or not settings.runner_wakeup_token.get_secret_value()
    ):
        log.warning("Runner wakeup disabled: check P1_RUNNER_WAKEUP_URL/TOKEN")
        return
    try:
        rows = db.select("generation_jobs", {"id": f"eq.{job_id}", "select": "status"})
    except Exception:  # noqa: BLE001 - job is already saved; don't report creation failure
        log.warning("Could not check saved job for runner wakeup")
        return
    # Idempotent RPCs can return an old running or completed job; don't wake for it.
    if not rows or rows[0].get("status") != "queued":
        return
    tasks.add_task(notify_runner, settings, job_id, job_type)


async def notify_runner(settings: Settings, job_id: str, job_type: str) -> None:
    try:
        async with httpx.AsyncClient(timeout=3.0, follow_redirects=False) as client:
            response = await client.post(
                settings.runner_wakeup_url,
                headers={"X-P1-Wakeup-Token": settings.runner_wakeup_token.get_secret_value()},
                json={"job_id": job_id, "job_type": job_type},
            )
        if 200 <= response.status_code < 300:
            log.info("Runner wakeup accepted for job %s", job_id)
        else:
            # Never log response bodies/headers or exceptions containing secrets or URLs.
            log.warning("Runner wakeup rejected (HTTP %s); job stays queued", response.status_code)
    except (httpx.HTTPError, httpx.InvalidURL):
        log.warning("Runner wakeup unavailable; job stays queued (delivery may have occurred)")
