from tests.api.conftest import SERVICE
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
