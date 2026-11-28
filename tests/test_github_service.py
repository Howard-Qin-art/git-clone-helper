from __future__ import annotations

import asyncio
import io
import zipfile

import httpx

from app.github_service import AnalysisFailure, GitHubService


def make_archive(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, content in files.items():
            archive.writestr(f"sample-abc123/{path}", content)
    return buffer.getvalue()


def test_archive_scan_uses_one_file_download_and_reuses_commit_report() -> None:
    archive = make_archive(
        {
            "README.md": "# Demo\n\n## Install\npip install -r requirements.txt\n\n"
            "## Run\npython app.py\n",
            "requirements.txt": "httpx==0.28.1\n",
            "start.ps1": "python app.py\n",
            "app.py": "print('hello')\n",
        }
    )
    request_counts = {"api": 0, "archive": 0, "raw": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "codeload.github.com" in url:
            request_counts["archive"] += 1
            return httpx.Response(200, content=archive)
        if "raw.githubusercontent.com" in url:
            request_counts["raw"] += 1
            return httpx.Response(404)

        request_counts["api"] += 1
        if url.endswith("/repos/acme/sample"):
            return httpx.Response(
                200,
                json={
                    "name": "sample",
                    "full_name": "acme/sample",
                    "html_url": "https://github.com/acme/sample",
                    "default_branch": "main",
                    "updated_at": "2026-11-28T00:00:00Z",
                    "owner": {"login": "acme", "avatar_url": ""},
                },
            )
        if "/commits/main" in url:
            return httpx.Response(200, json={"sha": "abc123"})
        if "/git/trees/abc123" in url:
            files = [
                ("README.md", "1"),
                ("requirements.txt", "2"),
                ("start.ps1", "3"),
                ("app.py", "4"),
            ]
            return httpx.Response(
                200,
                json={
                    "truncated": False,
                    "tree": [
                        {"path": path, "type": "blob", "size": 200, "sha": sha}
                        for path, sha in files
                    ],
                },
            )
        return httpx.Response(500, json={"unexpected": url})

    async def run() -> tuple[dict, dict, dict]:
        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(
            transport=transport, follow_redirects=True
        ) as client:
            service = GitHubService(client)
            first = await service.analyze("https://github.com/acme/sample")
            second = await service.analyze("https://github.com/acme/sample")
            return first, second, request_counts

    first, second, counts = asyncio.run(run())
    assert first["score"]["total"] >= 80
    assert first["scan"]["fetchMode"] == "archive"
    assert first["repository"]["metadataComplete"] is True
    assert counts["archive"] == 1
    assert counts["raw"] == 0
    assert second["scan"]["cacheHit"] is True


def test_rate_limit_falls_back_to_git_and_archive() -> None:
    archive = make_archive(
        {
            "README.md": "# Fallback\n\n## Install\npip install -r requirements.txt\n\n"
            "## Run\npython app.py\n",
            "requirements.txt": "httpx==0.28.1\n",
            "app.py": "print('fallback')\n",
        }
    )

    async def run() -> dict:
        async with httpx.AsyncClient() as client:
            service = GitHubService(client)

            async def rate_limited(*_args, **_kwargs):
                raise AnalysisFailure(
                    "limited", status_code=429, code="github_rate_limit"
                )

            async def resolve_git(_owner: str, _repository: str):
                return "main", "fallback123"

            async def download_archive(_owner: str, _repository: str, _ref: str):
                return archive

            service._get_json = rate_limited
            service._resolve_with_git = resolve_git
            service._download_archive = download_archive
            return await service.analyze("https://github.com/acme/sample")

    report = asyncio.run(run())
    assert report["scan"]["fetchMode"] == "archive"
    assert report["repository"]["metadataComplete"] is False
    assert "自动切换到 Git 归档模式" in report["scan"]["warnings"][0]
    assert report["repository"]["commitSha"] == "fallback123"
