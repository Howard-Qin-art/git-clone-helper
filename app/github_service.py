from __future__ import annotations

import asyncio
import copy
import io
import time
import zipfile
from collections import OrderedDict
from typing import Any
from urllib.parse import quote

import httpx

from .analyzer import analyze_repository, parse_github_url, select_scan_files


class AnalysisFailure(Exception):
    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        code: str = "analysis_failed",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class GitHubService:
    MAX_ARCHIVE_BYTES = 36_000_000

    def __init__(
        self,
        client: httpx.AsyncClient,
        *,
        token: str = "",
        report_ttl_seconds: int = 900,
        max_file_cache_entries: int = 1800,
    ) -> None:
        self.client = client
        self.token = token
        self.report_ttl_seconds = report_ttl_seconds
        self.max_file_cache_entries = max_file_cache_entries
        self._reports: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._files: OrderedDict[tuple[str, str], str] = OrderedDict()

    def _api_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "GitCloneHelper-Scanner/1.0",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def _raw_headers(self) -> dict[str, str]:
        headers = {"User-Agent": "GitCloneHelper-Scanner/1.0"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    @staticmethod
    def _parse_ls_remote(output: str) -> tuple[str, str]:
        branch = ""
        commit_sha = ""
        for line in output.splitlines():
            if line.startswith("ref: refs/heads/") and line.endswith("\tHEAD"):
                branch = line.removeprefix("ref: refs/heads/").removesuffix("\tHEAD")
            elif line.endswith("\tHEAD"):
                commit_sha = line.split("\t", 1)[0]
        if not commit_sha:
            raise AnalysisFailure(
                "无法读取仓库默认分支，请稍后重试。",
                status_code=502,
                code="git_ref_unavailable",
            )
        return branch or "main", commit_sha

    async def _resolve_with_git(self, owner: str, repository: str) -> tuple[str, str]:
        """Use Git protocol when the unauthenticated GitHub API quota is exhausted."""
        remote_url = f"https://github.com/{owner}/{repository}.git"
        try:
            process = await asyncio.create_subprocess_exec(
                "git",
                "ls-remote",
                "--symref",
                remote_url,
                "HEAD",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=16)
        except (FileNotFoundError, asyncio.TimeoutError) as exc:
            if "process" in locals() and process.returncode is None:
                process.kill()
                await process.communicate()
            raise AnalysisFailure(
                "GitHub 接口额度已用尽，且 Git 兜底不可用。请稍后重试或配置 GITHUB_TOKEN。",
                status_code=429,
                code="github_rate_limit",
            ) from exc

        if process.returncode != 0:
            message = stderr.decode("utf-8", errors="replace").strip()
            raise AnalysisFailure(
                "GitHub 接口额度已用尽，且无法通过 Git 读取该仓库。请确认仓库公开且默认分支已有提交。"
                + (f" Git: {message[:120]}" if message else ""),
                status_code=429,
                code="github_rate_limit",
            )
        return self._parse_ls_remote(stdout.decode("utf-8", errors="replace"))

    def _check_response(self, response: httpx.Response, *, repo_name: str) -> None:
        if response.status_code == 404:
            raise AnalysisFailure(
                f"无法读取 {repo_name}。请确认仓库是公开仓库，且默认分支已经提交内容。",
                status_code=404,
                code="repo_not_found",
            )
        if response.status_code in {403, 429}:
            remaining = response.headers.get("x-ratelimit-remaining", "")
            reset = response.headers.get("x-ratelimit-reset", "")
            hint = "GitHub 接口额度已用尽"
            if remaining:
                hint += f"（剩余 {remaining}）"
            if reset:
                hint += "，稍后再试或为服务配置 GITHUB_TOKEN"
            raise AnalysisFailure(hint, status_code=429, code="github_rate_limit")
        if response.status_code >= 400:
            raise AnalysisFailure(
                "GitHub 暂时没有返回可用的仓库数据，请稍后重试。",
                status_code=502,
                code="github_upstream_error",
            )

    async def _get_json(self, url: str, *, repo_name: str) -> dict[str, Any]:
        try:
            response = await self.client.get(url, headers=self._api_headers())
        except httpx.TimeoutException as exc:
            raise AnalysisFailure(
                "连接 GitHub 超时，请稍后重试。",
                status_code=504,
                code="github_timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise AnalysisFailure(
                "暂时无法连接 GitHub。",
                status_code=502,
                code="github_unreachable",
            ) from exc

        self._check_response(response, repo_name=repo_name)
        try:
            return response.json()
        except ValueError as exc:
            raise AnalysisFailure(
                "GitHub 返回的数据格式异常。",
                status_code=502,
                code="invalid_github_response",
            ) from exc

    async def _get_file_content(
        self,
        *,
        owner: str,
        repository: str,
        commit_sha: str,
        path: str,
        blob_sha: str,
    ) -> str | None:
        cache_key = (f"{owner}/{repository}".lower(), blob_sha)
        cached = self._files.get(cache_key)
        if cached is not None:
            self._files.move_to_end(cache_key)
            return cached

        encoded_path = quote(path, safe="/")
        raw_url = (
            f"https://raw.githubusercontent.com/{quote(owner, safe='')}/"
            f"{quote(repository, safe='')}/{commit_sha}/{encoded_path}"
        )
        try:
            response = await self.client.get(raw_url, headers=self._raw_headers())
        except httpx.HTTPError:
            return None
        if response.status_code != 200:
            return None
        payload = response.content
        if len(payload) > 260_000 or b"\x00" in payload[:4096]:
            return None
        text = payload.decode("utf-8", errors="replace")
        control_chars = sum(1 for char in text[:2000] if ord(char) < 9)
        if len(text) >= 2000 and control_chars > 80:
            return None

        self._files[cache_key] = text
        self._files.move_to_end(cache_key)
        while len(self._files) > self.max_file_cache_entries:
            self._files.popitem(last=False)
        return text

    async def _get_archive_contents(
        self,
        *,
        owner: str,
        repository: str,
        commit_sha: str,
        selected: list[dict[str, Any]],
    ) -> dict[str, str]:
        """Read needed files from one repository archive instead of one request per file."""
        archive = await self._download_archive(owner, repository, commit_sha)
        if archive is None:
            return {}
        return self._read_archive_contents(
            archive,
            owner=owner,
            repository=repository,
            selected=selected,
        )

    async def _download_archive(
        self,
        owner: str,
        repository: str,
        ref: str,
    ) -> bytes | None:
        archive_url = (
            f"https://codeload.github.com/{quote(owner, safe='')}/"
            f"{quote(repository, safe='')}/zip/{quote(ref, safe='')}"
        )
        payload = bytearray()
        try:
            async with self.client.stream(
                "GET",
                archive_url,
                headers=self._raw_headers(),
            ) as response:
                if response.status_code != 200:
                    return None
                async for chunk in response.aiter_bytes():
                    payload.extend(chunk)
                    if len(payload) > self.MAX_ARCHIVE_BYTES:
                        return None
        except httpx.HTTPError:
            return None
        return bytes(payload)

    @staticmethod
    def _tree_from_archive(payload: bytes) -> dict[str, Any]:
        tree: list[dict[str, Any]] = []
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                for info in archive.infolist():
                    if info.is_dir() or "/" not in info.filename:
                        continue
                    relative_path = info.filename.split("/", 1)[1]
                    tree.append(
                        {
                            "path": relative_path,
                            "type": "blob",
                            "size": info.file_size,
                            "sha": f"archive-{info.CRC:08x}-{info.file_size}",
                        }
                    )
        except (zipfile.BadZipFile, RuntimeError, OSError):
            return {"tree": [], "truncated": False}
        return {"tree": tree, "truncated": False}

    def _read_archive_contents(
        self,
        payload: bytes,
        *,
        owner: str,
        repository: str,
        selected: list[dict[str, Any]],
    ) -> dict[str, str]:
        wanted = {
            str(item.get("path", "")): item for item in selected if item.get("path")
        }
        contents: dict[str, str] = {}
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                entries: dict[str, zipfile.ZipInfo] = {}
                for info in archive.infolist():
                    if not info.is_dir() and "/" in info.filename:
                        relative_path = info.filename.split("/", 1)[1]
                        if relative_path in wanted:
                            entries[relative_path] = info

                for path, item in wanted.items():
                    info = entries.get(path)
                    if info is None or info.file_size > 260_000:
                        continue
                    raw = archive.read(info)
                    if b"\x00" in raw[:4096]:
                        continue
                    text = raw.decode("utf-8", errors="replace")
                    control_chars = sum(1 for char in text[:2000] if ord(char) < 9)
                    if len(text) >= 2000 and control_chars > 80:
                        continue
                    contents[path] = text
                    blob_sha = str(item.get("sha", ""))
                    if blob_sha:
                        cache_key = (f"{owner}/{repository}".lower(), blob_sha)
                        self._files[cache_key] = text
                        self._files.move_to_end(cache_key)
        except (zipfile.BadZipFile, RuntimeError, OSError):
            return {}

        while len(self._files) > self.max_file_cache_entries:
            self._files.popitem(last=False)
        return contents

    async def analyze(self, repo_url: str) -> dict[str, Any]:
        started = time.perf_counter()
        owner, repository = parse_github_url(repo_url)
        full_name = f"{owner}/{repository}"

        fallback_warning = ""
        metadata_complete = True
        prefetched_archive: bytes | None = None
        try:
            repo = await self._get_json(
                f"https://api.github.com/repos/{quote(owner, safe='')}/{quote(repository, safe='')}",
                repo_name=full_name,
            )
            default_branch = str(repo.get("default_branch") or "main")
            encoded_branch = quote(default_branch, safe="")
            commit = await self._get_json(
                f"https://api.github.com/repos/{quote(owner, safe='')}/"
                f"{quote(repository, safe='')}/commits/{encoded_branch}",
                repo_name=full_name,
            )
            commit_sha = str(commit.get("sha") or "")
            if not commit_sha:
                raise AnalysisFailure(
                    "默认分支上还没有可分析的提交。",
                    status_code=422,
                    code="empty_repository",
                )
            tree_data = await self._get_json(
                f"https://api.github.com/repos/{quote(owner, safe='')}/"
                f"{quote(repository, safe='')}/git/trees/{commit_sha}?recursive=1",
                repo_name=full_name,
            )
        except AnalysisFailure as exc:
            if exc.code != "github_rate_limit":
                raise
            default_branch, commit_sha = await self._resolve_with_git(owner, repository)
            prefetched_archive = await self._download_archive(
                owner, repository, commit_sha
            )
            if prefetched_archive is None:
                raise
            tree_data = await asyncio.to_thread(
                self._tree_from_archive,
                prefetched_archive,
            )
            metadata_complete = False
            repo = {
                "name": repository,
                "full_name": full_name,
                "html_url": f"https://github.com/{full_name}",
                "description": "GitHub API 额度暂时不足，已通过 Git 与仓库归档完成检查。",
                "default_branch": default_branch,
                "owner": {"login": owner, "avatar_url": ""},
            }
            fallback_warning = "GitHub API 额度不足，本次已自动切换到 Git 归档模式。"

        report_key = f"{full_name.lower()}@{commit_sha}@{repo.get('updated_at', '')}"
        cached_report = self._reports.get(report_key)
        now = time.monotonic()
        if cached_report and now - cached_report[0] <= self.report_ttl_seconds:
            self._reports.move_to_end(report_key)
            result = copy.deepcopy(cached_report[1])
            result["scan"]["cacheHit"] = True
            result["scan"]["durationMs"] = int((time.perf_counter() - started) * 1000)
            return result

        selected, limit_hit = select_scan_files(list(tree_data.get("tree", [])))
        archive = prefetched_archive or await self._download_archive(
            owner, repository, commit_sha
        )
        contents = (
            await asyncio.to_thread(
                self._read_archive_contents,
                archive,
                owner=owner,
                repository=repository,
                selected=selected,
            )
            if archive
            else {}
        )
        fetch_mode = "archive" if contents else "raw"
        warnings: list[str] = [fallback_warning] if fallback_warning else []
        semaphore = asyncio.Semaphore(8)

        async def fetch(item: dict[str, Any]) -> None:
            path = str(item.get("path", ""))
            blob_sha = str(item.get("sha", ""))
            if not path or not blob_sha:
                return
            async with semaphore:
                text = await self._get_file_content(
                    owner=owner,
                    repository=repository,
                    commit_sha=commit_sha,
                    path=path,
                    blob_sha=blob_sha,
                )
            if text is not None:
                contents[path] = text

        missing = [
            item for item in selected if str(item.get("path", "")) not in contents
        ]
        if missing:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*(fetch(item) for item in missing)),
                    timeout=24,
                )
            except asyncio.TimeoutError:
                warnings.append(
                    "部分文件在 24 秒内未下载完成，报告基于已读取内容生成。"
                )
        if len(contents) < len(selected):
            warnings.append(
                f"{len(selected) - len(contents)} 个文件因过大、二进制或网络原因未文本扫描。"
            )

        result = analyze_repository(
            repo,
            tree_data,
            contents,
            commit_sha=commit_sha,
            duration_ms=int((time.perf_counter() - started) * 1000),
            fetch_warnings=warnings,
            limit_hit=limit_hit,
            metadata_complete=metadata_complete,
        )
        result["scan"]["fetchMode"] = fetch_mode
        self._reports[report_key] = (time.monotonic(), copy.deepcopy(result))
        while len(self._reports) > 30:
            self._reports.popitem(last=False)
        return result
