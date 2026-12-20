from typing import Any

import pytest

from tests.api.conftest import OWNER, SERVICE
from tests.api.fakes import PRODUCT_ID
from worker.render.catalog import TEMPLATE_IDS


def test_catalog_is_public_and_matches_renderer(client):
    response = client.get("/templates")
    assert response.status_code == 200
    ids = [item["id"] for item in response.json()["templates"]]
    assert len(ids) == len(set(ids))
    assert set(ids) == TEMPLATE_IDS
    assert "product-spotlight" in ids


def test_unsupported_template_does_not_enqueue(client, db):
    response = client.post(
        f"/products/{PRODUCT_ID}/videos",
        headers=SERVICE,
        json={
            "pkb_version": 1,
            "script_revision": 1,
            "idempotency_key": "bad-template",
            "options": {"template": "not-installed"},
        },
    )
    assert response.status_code == 422
    assert not any(name.startswith("rpc:") for name, _ in db.calls)


def test_catalog_profile_mismatch_does_not_enqueue(client, db):
    response = client.post(
        f"/products/{PRODUCT_ID}/videos",
        headers=SERVICE,
        json={
            "pkb_version": 1,
            "script_revision": 1,
            "idempotency_key": "wrong-profile",
            "render_profile": "music-mv",
            "options": {"template": "product-spotlight"},
        },
    )
    assert response.status_code == 422
    assert not any(name.startswith("rpc:") for name, _ in db.calls)


@pytest.mark.parametrize(
    ("template", "module", "generator"),
    [
        ("explainer-host", "explainer_script_gen", "generate_explainer_host_script"),
        ("brand-ribbon", "brand_ribbon_script_gen", "generate_brand_ribbon_script"),
        ("light-grunge", "light_grunge_script_gen", "generate_light_grunge_script"),
    ],
)
def test_editorial_scripts_require_approved_product_data(
    client, db, monkeypatch, template, module, generator
):
    calls: list[dict[str, Any]] = []

    async def generate(**kwargs):
        calls.append(kwargs)
        return {"scenes": [{"scene_id": "opening"}]}

    monkeypatch.setattr(f"worker.render.{module}.{generator}", generate)
    pkb = {"identity": {"name": "Fixture"}}
    db.tables["products"] = [{"id": PRODUCT_ID, "name": "Fixture"}]
    db.tables["product_knowledge"] = [{"status": "draft", "data": pkb}]
    path = f"/products/{PRODUCT_ID}/editorial-script/{template}"
    options = {"pkb_version": 3, "aspect_ratio": "16:9", "language": "en", "format_length": "short"}
    assert client.post(path, headers=OWNER, json=options).status_code == 422
    assert not calls

    db.tables["product_knowledge"][0]["status"] = "approved"
    response = client.post(path, headers=OWNER, json=options)
    assert response.status_code == 200
    assert response.json() == {"scenes": [{"scene_id": "opening"}]}
    assert calls[0]["pkb"] == pkb
    assert calls[0]["language"] == "en"
    assert calls[0]["aspect_ratio"] == "16:9"
    assert db.last("select:product_knowledge")["filters"] == {
        "product_id": f"eq.{PRODUCT_ID}",
        "version": "eq.3",
    }
