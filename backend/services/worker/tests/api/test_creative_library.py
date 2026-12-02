from __future__ import annotations

from fastapi.testclient import TestClient

from tests.api.conftest import OWNER
from tests.api.fakes import PRODUCT_ID, FakeDb


def test_catalog_public_and_recommendations_require_owner(client: TestClient, db: FakeDb) -> None:
    catalog = client.get("/templates")
    assert catalog.status_code == 200
    ids = {item["id"] for item in catalog.json()["templates"]}
    assert {"product-spotlight", "bento-saas-showcase", "prompt-to-result"} <= ids
    assert "page_store_dir" not in catalog.text
    result = client.post(
        f"/products/{PRODUCT_ID}/template-recommendations", json={"pkb_version": 1}
    )
    assert result.status_code == 401
    assert not db.calls


def test_recommendations_404_for_invisible_product(client: TestClient, db: FakeDb) -> None:
    response = client.post(
        f"/products/{PRODUCT_ID}/template-recommendations", json={"pkb_version": 1}, headers=OWNER
    )
    assert response.status_code == 404
    assert not any(kind == "select:product_knowledge" for kind, _ in db.calls)


def test_recommendation_input_contract(client: TestClient) -> None:
    for payload in [{"pkb_version": 0}, {"pkb_version": 1, "extra": True}]:
        response = client.post(
            f"/products/{PRODUCT_ID}/template-recommendations", json=payload, headers=OWNER
        )
        assert response.status_code == 422
