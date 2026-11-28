from __future__ import annotations

from fastapi.testclient import TestClient

from app.github_service import AnalysisFailure
from app.main import app


class FakeService:
    def __init__(self) -> None:
        self.calls: list[str] = []

    async def analyze(self, repo_url: str) -> dict:
        self.calls.append(repo_url)
        if repo_url.endswith("missing"):
            raise AnalysisFailure("仓库不存在", status_code=404, code="repo_not_found")
        return {
            "repository": {"fullName": "acme/sample"},
            "score": {"total": 88},
            "risks": [],
            "scan": {"cacheHit": False},
        }


def test_health_endpoint_reports_optional_capabilities() -> None:
    with TestClient(app) as client:
        response = client.get("/api/health")
        assert response.status_code == 200
        assert response.json()["status"] == "ok"
        assert "aiEnabled" in response.json()
        assert response.headers["cache-control"] == "no-store"


def test_index_page_is_served() -> None:
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 200
        assert "Git 克隆小助手" in response.text
        assert "开始体检" in response.text


def test_analysis_endpoint_delegates_to_service() -> None:
    service = FakeService()
    with TestClient(app) as client:
        app.state.service = service
        response = client.post(
            "/api/analyze", json={"repo_url": "https://github.com/acme/sample"}
        )
        assert response.status_code == 200
        assert response.json()["score"]["total"] == 88
        assert service.calls == ["https://github.com/acme/sample"]


def test_analysis_failure_has_stable_error_shape() -> None:
    with TestClient(app) as client:
        app.state.service = FakeService()
        response = client.post(
            "/api/analyze", json={"repo_url": "https://github.com/acme/missing"}
        )
        assert response.status_code == 404
        assert response.json() == {"error": "仓库不存在", "code": "repo_not_found"}


def test_missing_repo_url_is_rejected() -> None:
    with TestClient(app) as client:
        response = client.post("/api/analyze", json={})
        assert response.status_code == 422
