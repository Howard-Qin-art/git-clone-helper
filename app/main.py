from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .ai_review import generate_ai_review
from .analyzer import SCANNER_VERSION
from .config import settings
from .github_service import AnalysisFailure, GitHubService


class AnalyzeRequest(BaseModel):
    repo_url: str = Field(min_length=8, max_length=300)


class AIReviewRequest(BaseModel):
    repo_url: str = Field(min_length=8, max_length=300)


@asynccontextmanager
async def lifespan(app: FastAPI):
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(12.0, connect=6.0),
        follow_redirects=True,
    )
    app.state.service = GitHubService(client, token=settings.github_token)
    yield
    await client.aclose()


app = FastAPI(
    title="Git 克隆小助手",
    description="Analyze a public GitHub repository before onboarding it.",
    version=SCANNER_VERSION,
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: https://avatars.githubusercontent.com; "
        "style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; "
        "base-uri 'self'; frame-ancestors 'none'"
    )
    if request.url.path.startswith("/api/") or request.url.path == "/":
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(AnalysisFailure)
async def analysis_failure_handler(_: Request, exc: AnalysisFailure):
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": exc.message, "code": exc.code},
    )


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "scannerVersion": SCANNER_VERSION,
        "githubTokenConfigured": bool(settings.github_token),
        "aiEnabled": settings.ai_enabled,
    }


@app.post("/api/analyze")
async def analyze(payload: AnalyzeRequest, request: Request):
    service: GitHubService = request.app.state.service
    return await service.analyze(payload.repo_url)


@app.post("/api/ai-review")
async def ai_review(payload: AIReviewRequest, request: Request):
    if not settings.ai_enabled:
        return {
            "enabled": False,
            "message": "服务未配置 OPENAI_API_KEY，当前展示规则建议。",
        }
    service: GitHubService = request.app.state.service
    report = await service.analyze(payload.repo_url)
    try:
        return await generate_ai_review(report, settings)
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail="AI 建议暂时生成失败，请继续使用规则建议。",
        ) from exc


@app.get("/")
async def index():
    index_file = settings.static_dir / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=500, detail="Frontend bundle is missing.")
    return FileResponse(index_file)


app.mount("/", StaticFiles(directory=Path(settings.static_dir)), name="static")
