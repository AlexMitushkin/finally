"""SPA fallback: deep links serve index.html, /api/* misses stay JSON 404s.

The subtlety under test: Next.js exports an `out/404.html`, and Starlette's
StaticFiles(html=True) *serves* that with a 404 status rather than raising. A fallback
that only catches HTTPException is dead code against a real export.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import _mount_static

INDEX_HTML = "<!doctype html><title>FinAlly</title><div id=app></div>"
NOT_FOUND_HTML = "<!doctype html><title>404 — Next.js</title>"


def _build_client(static_dir: Path) -> TestClient:
    app = FastAPI()

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    _mount_static(app, static_dir)
    return TestClient(app)


@pytest.fixture
def export_dir(tmp_path: Path) -> Iterator[Path]:
    """A directory shaped like a real Next.js static export."""
    (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    (tmp_path / "404.html").write_text(NOT_FOUND_HTML, encoding="utf-8")
    assets = tmp_path / "_next"
    assets.mkdir()
    (assets / "app.js").write_text("console.log(1)", encoding="utf-8")
    yield tmp_path


class TestSPAFallback:
    def test_root_serves_index(self, export_dir: Path) -> None:
        response = _build_client(export_dir).get("/")

        assert response.status_code == 200
        assert "FinAlly" in response.text

    def test_deep_link_serves_index_not_the_nextjs_404(self, export_dir: Path) -> None:
        """The regression: this used to return Next's 404.html with a 404 status."""
        response = _build_client(export_dir).get("/portfolio")

        assert response.status_code == 200
        assert "id=app" in response.text
        assert "Next.js" not in response.text

    def test_nested_deep_link_serves_index(self, export_dir: Path) -> None:
        response = _build_client(export_dir).get("/positions/AAPL/detail")

        assert response.status_code == 200
        assert "id=app" in response.text

    def test_real_asset_is_served_normally(self, export_dir: Path) -> None:
        response = _build_client(export_dir).get("/_next/app.js")

        assert response.status_code == 200
        assert response.text == "console.log(1)"

    def test_api_route_still_wins_over_the_mount(self, export_dir: Path) -> None:
        response = _build_client(export_dir).get("/api/health")

        assert response.status_code == 200
        assert response.json() == {"status": "ok"}

    def test_unknown_api_path_is_a_404_not_the_spa(self, export_dir: Path) -> None:
        """An /api/* miss must never hand the client an HTML page."""
        response = _build_client(export_dir).get("/api/does-not-exist")

        assert response.status_code == 404
        assert "id=app" not in response.text

    def test_export_without_a_404_html_still_falls_back(self, tmp_path: Path) -> None:
        """StaticFiles raises here instead of serving a 404 page — both paths must work."""
        (tmp_path / "index.html").write_text(INDEX_HTML, encoding="utf-8")

        response = _build_client(tmp_path).get("/portfolio")

        assert response.status_code == 200
        assert "id=app" in response.text

    def test_missing_static_dir_does_not_crash_startup(self, tmp_path: Path) -> None:
        """The frontend may not be built — the API must still serve."""
        client = _build_client(tmp_path / "nope")

        assert client.get("/api/health").status_code == 200
        root = client.get("/")
        assert root.status_code == 200
        assert "frontend build was not found" in root.json()["message"]
