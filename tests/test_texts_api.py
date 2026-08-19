"""Text library (Mode A reference passages) and prompt library (Mode B questions)."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from loquor.app import create_app


@pytest.fixture
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    app = create_app(data_dir=tmp_path)
    with TestClient(app) as c:
        yield c


class TestTextLibrary:
    def test_create_and_get(self, client: TestClient) -> None:
        resp = client.post(
            "/api/texts",
            json={"title": "Rain", "body": "The rain falls softly.", "difficulty": "easy"},
        )
        assert resp.status_code == 201
        text_id = resp.json()["id"]

        got = client.get(f"/api/texts/{text_id}").json()
        assert got["title"] == "Rain"
        assert got["body"] == "The rain falls softly."
        assert got["difficulty"] == "easy"

    def test_difficulty_optional(self, client: TestClient) -> None:
        resp = client.post("/api/texts", json={"title": "T", "body": "Words here."})
        assert resp.status_code == 201
        assert client.get(f"/api/texts/{resp.json()['id']}").json()["difficulty"] is None

    def test_list_ordered(self, client: TestClient) -> None:
        client.post("/api/texts", json={"title": "A", "body": "one"})
        client.post("/api/texts", json={"title": "B", "body": "two"})
        titles = [t["title"] for t in client.get("/api/texts").json()]
        assert titles == ["A", "B"]

    def test_blank_body_rejected(self, client: TestClient) -> None:
        assert client.post("/api/texts", json={"title": "T", "body": "  "}).status_code == 422

    def test_missing_text_404(self, client: TestClient) -> None:
        assert client.get("/api/texts/999").status_code == 404

    def test_delete(self, client: TestClient) -> None:
        text_id = client.post("/api/texts", json={"title": "T", "body": "x"}).json()["id"]
        assert client.delete(f"/api/texts/{text_id}").status_code == 204
        assert client.get(f"/api/texts/{text_id}").status_code == 404
