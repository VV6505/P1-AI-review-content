from __future__ import annotations

import logging

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from tests.api.conftest import OWNER, SERVICE
from tests.api.fakes import JOB_ID, PRODUCT_ID, FakeDb
from worker.api import runner_wakeup
from worker.api.deps import get_settings
from worker.main import app
from worker.settings import Settings

TOKEN = "test-wakeup-secret-do-not-log"


@pytest.mark.parametrize("kind", ["crawl", "video"])
@pytest.mark.parametrize("upstream", [200, 401, 503, "timeout"])
def test_saved_job_survives_webhook_outcomes(
    client: TestClient,
    db: FakeDb,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    kind: str,
    upstream: int | str,
) -> None:
    db.tables["products"] = [
        {"id": PRODUCT_ID, "website_url": "https://example.com", "status": "draft"}
    ]
    db.tables["generation_jobs"] = [{"id": JOB_ID, "status": "queued"}]
    db.rpc_results["create_generation_job"] = JOB_ID
    app.dependency_overrides[get_settings] = lambda: Settings(
        runner_wakeup_url="https://n8n.example/webhook/wakeup",
        runner_wakeup_token=SecretStr(TOKEN),
    )
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert db.last("rpc:create_generation_job")["p_job_type"] == kind
        requests.append(request)
        if upstream == "timeout":
            raise httpx.ReadTimeout(TOKEN, request=request)
        return httpx.Response(int(upstream), text=TOKEN)

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        runner_wakeup.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    caplog.set_level(logging.INFO, logger=runner_wakeup.__name__)
    body: dict[str, object] = {"idempotency_key": "wakeup-test"}
    if kind == "video":
        body.update(pkb_version=1, script_revision=1)
    path = "crawl" if kind == "crawl" else "videos"
    response = client.post(f"/products/{PRODUCT_ID}/{path}", json=body, headers=OWNER)
    assert response.status_code == 202
    assert response.json() == {"job_id": JOB_ID}
    assert len(requests) == 1  # ambiguous timeout must not trigger a duplicate POST
    assert requests[0].headers["X-P1-Wakeup-Token"] == TOKEN
    assert requests[0].read() == f'{{"job_id":"{JOB_ID}","job_type":"{kind}"}}'.encode()
    assert requests[0].headers.get("Authorization") is None
    assert db.tables["generation_jobs"][0]["status"] == "queued"
    assert TOKEN not in caplog.text


@pytest.mark.parametrize(
    ("overrides", "status"),
    [
        ({}, "queued"),
        ({"local_p1_mode": True}, "queued"),
        ({"runner_wakeup_token": SecretStr("")}, "queued"),
        ({"runner_wakeup_url": "http://n8n.example/wakeup"}, "queued"),
        ({"runner_wakeup_url": "https://[invalid"}, "queued"),
        ({"runner_wakeup_url": ""}, "queued"),
        ({"runner_wakeup_url": "https://user:pass@n8n.example/wakeup"}, "queued"),
        ({}, "running"),
        ({}, "completed"),
        ({}, "failed"),
    ],
)
def test_no_notification_for_disabled_or_nonqueued_jobs(
    client: TestClient, db: FakeDb, monkeypatch: pytest.MonkeyPatch, overrides: dict, status: str
) -> None:
    from fastapi import BackgroundTasks

    settings = Settings(
        runner_wakeup_url="https://n8n.example/wakeup", runner_wakeup_token=SecretStr(TOKEN)
    ).model_copy(update=overrides)
    # Empty default config is covered by all existing route tests.
    db.tables["generation_jobs"] = [{"id": JOB_ID, "status": status}]
    tasks = BackgroundTasks()
    runner_wakeup.schedule_runner_wakeup(tasks, settings, db, JOB_ID, "crawl")
    assert len(tasks.tasks) == (1 if not overrides and status == "queued" else 0)


def test_rejected_request_never_wakes_runner(
    client: TestClient, db: FakeDb, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[object] = []
    monkeypatch.setattr(runner_wakeup, "notify_runner", lambda *args: calls.append(args))
    response = client.post(
        f"/products/{PRODUCT_ID}/crawl", json={"idempotency_key": "x"}, headers=SERVICE
    )
    assert response.status_code == 404
    assert calls == []
