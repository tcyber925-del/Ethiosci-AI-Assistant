from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from src.main import app

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.asyncio
async def test_health_endpoint():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/health")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "version": "1.0.0"}


@pytest.mark.asyncio
async def test_version_endpoint_prefers_render_commit(monkeypatch):
    monkeypatch.setenv("RENDER_GIT_COMMIT", "render-sha")
    monkeypatch.setenv("GITHUB_SHA", "github-sha")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/version")
        assert response.status_code == 200
        assert response.json() == {"commit": "render-sha"}


@pytest.mark.asyncio
async def test_version_endpoint_falls_back_to_github_sha(monkeypatch):
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    monkeypatch.setenv("GITHUB_SHA", "github-sha")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/version")
        assert response.status_code == 200
        assert response.json() == {"commit": "github-sha"}


@pytest.mark.asyncio
async def test_version_endpoint_returns_unknown_without_commit_env(monkeypatch):
    monkeypatch.delenv("RENDER_GIT_COMMIT", raising=False)
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/version")
        assert response.status_code == 200
        assert response.json() == {"commit": "unknown"}

        health = await client.get("/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok", "version": "1.0.0"}


def test_render_image_embeds_github_sha():
    dockerfile = (ROOT / "Dockerfile").read_text()
    workflow = (ROOT / ".github/workflows/render-image.yml").read_text()
    assert "ARG GITHUB_SHA=unknown" in dockerfile
    assert "ENV GITHUB_SHA=${GITHUB_SHA}" in dockerfile
    assert "GITHUB_SHA=${{ github.sha }}" in workflow
