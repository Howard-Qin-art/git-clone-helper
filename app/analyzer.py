from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import urlparse

SCANNER_VERSION = "1.0.0"
MAX_SCAN_FILES = 140
MAX_FILE_BYTES = 240_000
MAX_TOTAL_BYTES = 14_000_000

SENSITIVE_PARTS = {
    ".git",
    ".idea",
    ".next",
    ".nuxt",
    ".venv",
    ".vscode",
    "__pycache__",
    "bower_components",
    "build",
    "coverage",
    "dist",
    "node_modules",
    "target",
    "vendor",
}

TEXT_EXTENSIONS = {
    ".bat",
    ".c",
    ".cmd",
    ".conf",
    ".cpp",
    ".cs",
    ".css",
    ".env",
    ".go",
    ".gradle",
    ".h",
    ".hpp",
    ".html",
    ".ini",
    ".java",
    ".js",
    ".json",
    ".jsx",
    ".kt",
    ".md",
    ".mjs",
    ".php",
    ".properties",
    ".ps1",
    ".py",
    ".rb",
    ".rs",
    ".scss",
    ".sh",
    ".sql",
    ".toml",
    ".ts",
    ".tsx",
    ".txt",
    ".vbs",
    ".xml",
    ".yaml",
    ".yml",
    ".zsh",
}

MANIFEST_NAMES = {
    "cargo.toml",
    "composer.json",
    "gemfile",
    "go.mod",
    "package.json",
    "pipfile",
    "pom.xml",
    "pyproject.toml",
    "requirements.txt",
    "setup.cfg",
    "setup.py",
}

STARTUP_NAMES = {
    "docker-compose.yml",
    "docker-compose.yaml",
    "dockerfile",
    "justfile",
    "makefile",
    "procfile",
    "taskfile.yml",
}

SECRET_PATTERNS = [
    (
        "openai_key",
        re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b"),
        "critical",
        "疑似 OpenAI API Key",
        "立即到平台吊销并轮换该密钥，再清理 Git 历史。",
    ),
    (
        "aws_key",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        "critical",
        "疑似 AWS Access Key",
        "立即停用 Access Key，使用环境变量或云平台密钥服务。",
    ),
    (
        "github_token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b"),
        "critical",
        "疑似 GitHub Token",
        "立即撤销 Token，并检查该仓库的最近操作记录。",
    ),
    (
        "slack_token",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{20,}\b"),
        "critical",
        "疑似 Slack Token",
        "立即在 Slack 管理后台撤销该 Token。",
    ),
    (
        "private_key",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        "critical",
        "提交了私钥",
        "删除私钥、重新生成证书，并评估 Git 历史泄露范围。",
    ),
    (
        "bearer_token",
        re.compile(r"\bBearer\s+([A-Za-z0-9._~+/=-]{20,})", re.IGNORECASE),
        "high",
        "代码中出现 Bearer Token",
        "改用服务端环境变量读取 Token，并确认它没有被提交到公开历史。",
    ),
    (
        "generic_secret",
        re.compile(
            r"(?i)\b(?:api[_-]?key|client[_-]?secret|access[_-]?token|password)"
            r"\b\s*[:=]\s*['\"]([^'\"\s]{12,})['\"]"
        ),
        "high",
        "疑似硬编码凭据",
        "将凭据移入环境变量或密钥管理服务，确认后轮换。",
    ),
]

PLACEHOLDER_WORDS = {
    "changeme",
    "dummy",
    "example",
    "fake",
    "placeholder",
    "sample",
    "test",
    "your_",
    "xxxx",
}


def parse_github_url(value: str) -> tuple[str, str]:
    raw = value.strip()
    if not raw:
        raise ValueError("请输入 GitHub 仓库地址")

    if raw.startswith("git@github.com:"):
        raw = "https://github.com/" + raw.removeprefix("git@github.com:")
    elif raw.startswith(("github.com/", "www.github.com/")) or "://" not in raw:
        raw = "https://" + raw

    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("仓库地址必须使用 https://")
    if parsed.hostname and parsed.hostname.lower() not in {
        "github.com",
        "www.github.com",
    }:
        raise ValueError("当前版本只支持 GitHub 公开仓库")

    segments = [part for part in parsed.path.split("/") if part]
    if len(segments) < 2:
        raise ValueError("地址中需要包含仓库所有者与仓库名")

    owner, repository = segments[0], segments[1]
    repository = repository.removesuffix(".git")
    valid_name = re.compile(r"^[A-Za-z0-9_.-]+$")
    if not valid_name.fullmatch(owner) or not valid_name.fullmatch(repository):
        raise ValueError("仓库地址格式不正确")
    if owner in {".", ".."} or repository in {".", ".."}:
        raise ValueError("仓库地址格式不正确")
    return owner, repository


def _base_name(path: str) -> str:
    return PurePosixPath(path).name.lower()


def _is_env_file(path: str) -> bool:
    name = _base_name(path)
    if name == ".env":
        return True
    return name.startswith(".env.") and name not in {
        ".env.example",
        ".env.sample",
        ".env.template",
        ".env.dist",
    }


def _is_skipped_path(path: str) -> bool:
    parts = [part.lower() for part in PurePosixPath(path).parts]
    if any(part in SENSITIVE_PARTS for part in parts[:-1]):
        return True
    name = parts[-1] if parts else ""
    return name.endswith(
        (".min.js", ".map", ".lock", ".png", ".jpg", ".jpeg", ".gif", ".svg")
    ) or name in {"package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock"}


def select_scan_files(
    tree_files: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], bool]:
    candidates: list[tuple[int, dict[str, Any]]] = []
    seen: set[str] = set()

    for item in tree_files:
        path = str(item.get("path", ""))
        if (
            not path
            or item.get("type") != "blob"
            or path in seen
            or _is_skipped_path(path)
        ):
            continue

        size = int(item.get("size") or 0)
        if size > MAX_FILE_BYTES:
            continue

        name = _base_name(path)
        suffix = PurePosixPath(name).suffix.lower()
        depth = len(PurePosixPath(path).parts)
        priority = 4
        if name.startswith("readme") or _is_env_file(path):
            priority = 0
        elif name in MANIFEST_NAMES or name in STARTUP_NAMES:
            priority = 1
        elif suffix in {".bat", ".cmd", ".ps1", ".vbs"}:
            priority = 2
        elif suffix in TEXT_EXTENSIONS or name in {"dockerfile", ".gitignore"}:
            priority = 3
        else:
            continue

        if depth == 1:
            priority -= 0.5
        candidates.append((int(priority), item))
        seen.add(path)

    candidates.sort(
        key=lambda entry: (
            entry[0],
            str(entry[1].get("path", "")).count("/"),
            -int(entry[1].get("size", 0)),
        )
    )
    selected: list[dict[str, Any]] = []
    total_bytes = 0
    limit_hit = False
    for _, item in candidates:
        size = int(item.get("size") or 0)
        if len(selected) >= MAX_SCAN_FILES or total_bytes + size > MAX_TOTAL_BYTES:
            limit_hit = True
            continue
        selected.append(item)
        total_bytes += size
    return selected, limit_hit


def _mask_secret(value: str) -> str:
    compact = value.strip()
    if len(compact) <= 8:
        return compact[:2] + "••••"
    return compact[:5] + "•" * min(12, len(compact) - 9) + compact[-4:]


def _has_placeholder(value: str) -> bool:
    lowered = value.lower()
    return any(word in lowered for word in PLACEHOLDER_WORDS) or any(
        marker in lowered for marker in ("${", "<", "process.env", "os.environ")
    )


def _looks_like_test_path(path: str) -> bool:
    lowered = f"/{path.lower()}/"
    return any(
        marker in lowered
        for marker in (
            "/test/",
            "/tests/",
            "/fixture/",
            "/fixtures/",
            "/example/",
            "/examples/",
        )
    )


def _find_secret_risks(path: str, text: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        for key, pattern, severity, title, recommendation in SECRET_PATTERNS:
            matches = list(pattern.finditer(line))
            if not matches:
                continue
            visible = (
                matches[0].group(1) if matches[0].lastindex else matches[0].group(0)
            )
            if _has_placeholder(visible):
                continue
            adjusted_severity = severity
            if _looks_like_test_path(path) and severity == "high":
                adjusted_severity = "medium"
            findings.append(
                {
                    "category": "secrets",
                    "severity": adjusted_severity,
                    "title": title,
                    "detail": (
                        "疑似敏感信息出现在仓库文本中，报告内仅展示脱敏片段。"
                        + (
                            " 该文件位于测试或示例目录，请确认是否为合成数据。"
                            if _looks_like_test_path(path)
                            else ""
                        )
                    ),
                    "path": path,
                    "line": line_number,
                    "evidence": _mask_secret(visible),
                    "recommendation": recommendation,
                    "rule": key,
                }
            )
            if len(findings) >= 24:
                return findings
    return findings


def _find_path_risks(path: str, text: str) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    windows_path = re.compile(r"(?<![\w])[A-Za-z]:\\[^\s\"'<>|]+")
    user_path = re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+(?:/[^\s\"'<>|]*)?")
    absolute_path = re.compile(r"(?<![\w.])/(?:opt|srv|var|mnt|data)/[A-Za-z0-9._/-]+")

    for line_number, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith(("http://", "https://")):
            continue
        for rule, pattern in (
            ("windows_absolute", windows_path),
            ("user_home", user_path),
            ("server_absolute", absolute_path),
        ):
            match = pattern.search(line)
            if not match:
                continue
            findings.append(
                {
                    "category": "paths",
                    "severity": "medium" if rule != "server_absolute" else "low",
                    "title": "发现硬编码绝对路径",
                    "detail": "路径依赖当前机器目录结构，换环境后可能直接失败。",
                    "path": path,
                    "line": line_number,
                    "evidence": match.group(0)[:160],
                    "recommendation": "改为基于项目根目录计算路径，或从环境变量/配置读取。",
                    "rule": rule,
                }
            )
            break
        if len(findings) >= 18:
            break
    return findings


def _file_detail(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "path": str(item.get("path", "")),
        "size": int(item.get("size") or 0),
        "sha": str(item.get("sha", "")),
    }


def _manifest_evidence(
    files: list[dict[str, Any]], contents: dict[str, str]
) -> dict[str, Any]:
    roots = [item for item in files if len(PurePosixPath(str(item["path"])).parts) == 1]
    manifests = [
        item for item in roots if _base_name(str(item["path"])) in MANIFEST_NAMES
    ]
    details = [_file_detail(item) for item in manifests[:8]]
    for item in manifests:
        name = _base_name(str(item["path"]))
        text = contents.get(str(item["path"]), "")
        if name == "package.json":
            details_by_path = {detail["path"]: detail for detail in details}
            entry = details_by_path.get(str(item["path"]))
            if entry is not None:
                entry["hasDependencies"] = bool(
                    re.search(r'"(?:dependencies|devDependencies)"\s*:', text)
                )
        elif name in {"requirements.txt", "pyproject.toml", "go.mod", "cargo.toml"}:
            entries = len(
                [
                    line
                    for line in text.splitlines()
                    if line.strip() and not line.lstrip().startswith("#")
                ]
            )
            details_by_path = {detail["path"]: detail for detail in details}
            item_detail = details_by_path.get(str(item["path"]))
            if item_detail is not None:
                item_detail["entryHint"] = entries
    return {"manifests": manifests, "details": details}


def _startup_evidence(
    files: list[dict[str, Any]], contents: dict[str, str]
) -> list[str]:
    evidence: list[str] = []
    for item in files:
        path = str(item.get("path", ""))
        name = _base_name(path)
        if name in MANIFEST_NAMES or name in STARTUP_NAMES:
            text = contents.get(path, "")
            if name == "package.json":
                script_names = re.findall(
                    r'"(start|dev|serve|develop|preview)"\s*:', text, re.IGNORECASE
                )
                evidence.extend(f"{path} · scripts.{script}" for script in script_names)
            elif name == "makefile":
                targets = re.findall(
                    r"^(start|dev|run|serve|up)\s*:", text, re.MULTILINE | re.IGNORECASE
                )
                evidence.extend(f"{path} · make {target}" for target in targets)
            elif name in {
                "dockerfile",
                "docker-compose.yml",
                "docker-compose.yaml",
                "procfile",
            }:
                evidence.append(path)
        elif path.startswith(("scripts/", "script/", "bin/")) and re.search(
            r"(start|run|serve|dev)", name, re.IGNORECASE
        ):
            evidence.append(path)
    return list(dict.fromkeys(evidence))[:12]


def _readme_quality(text: str) -> dict[str, bool]:
    return {
        "hasBody": len(text.strip()) >= 120,
        "hasInstall": bool(
            re.search(
                r"(npm|pnpm|yarn)\s+install|pip\s+install|poetry\s+install|安装|依赖|requirements",
                text,
                re.IGNORECASE,
            )
        ),
        "hasRun": bool(
            re.search(
                r"(npm|pnpm|yarn)\s+(run\s+)?(start|dev)|python\s+\S+\.py|uvicorn\s+|"
                r"docker\s+compose\s+up|go\s+run|cargo\s+run|make\s+(start|run|dev)|启动|运行",
                text,
                re.IGNORECASE,
            )
        ),
    }


def _severity_rank(item: dict[str, Any]) -> int:
    return {"critical": 0, "high": 1, "medium": 2, "low": 3}.get(
        str(item["severity"]), 4
    )


def _group_risks(risks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse repeated findings from the same rule and file into one readable item."""
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for risk in risks:
        key = (
            str(risk.get("category", "")),
            str(risk.get("rule", "")),
            str(risk.get("path", "")),
        )
        current = grouped.get(key)
        if current is None:
            grouped[key] = {**risk, "occurrences": 1, "lines": [risk.get("line", 0)]}
            continue

        current["occurrences"] += 1
        line = risk.get("line", 0)
        if line and line not in current["lines"]:
            current["lines"].append(line)
        if _severity_rank(risk) < _severity_rank(current):
            current["severity"] = risk["severity"]

    for risk in grouped.values():
        if risk["occurrences"] > 1:
            risk["detail"] += f" 同类问题共 {risk['occurrences']} 处。"
        risk["lines"] = risk["lines"][:8]
    return list(grouped.values())


def analyze_repository(
    repo: dict[str, Any],
    tree_data: dict[str, Any],
    contents: dict[str, str],
    *,
    commit_sha: str,
    duration_ms: int,
    cache_hit: bool = False,
    fetch_warnings: list[str] | None = None,
    limit_hit: bool = False,
    metadata_complete: bool = True,
) -> dict[str, Any]:
    tree_files = [
        item for item in tree_data.get("tree", []) if item.get("type") == "blob"
    ]
    selected, selection_limited = select_scan_files(tree_files)
    limit_hit = limit_hit or selection_limited
    readmes = [
        item
        for item in selected
        if (_base_name(str(item["path"])).startswith("readme"))
        and len(PurePosixPath(str(item["path"])).parts) <= 2
    ]
    readmes.sort(key=lambda item: (str(item["path"]).count("/"), str(item["path"])))
    readme_path = str(readmes[0]["path"]) if readmes else ""
    readme_text = contents.get(readme_path, "")
    readme_quality = _readme_quality(readme_text)

    manifests = _manifest_evidence(selected, contents)
    startup = _startup_evidence(selected, contents)
    windows_scripts = [
        item
        for item in selected
        if PurePosixPath(str(item["path"])).suffix.lower()
        in {".bat", ".cmd", ".ps1", ".vbs"}
    ]
    windows_doc = bool(
        re.search(
            r"windows|powershell|win32|\.bat\b|\.cmd\b", readme_text, re.IGNORECASE
        )
    )

    risks: list[dict[str, Any]] = []
    for item in selected:
        path = str(item.get("path", ""))
        text = contents.get(path, "")
        if _is_env_file(path):
            env_severity = "medium" if _looks_like_test_path(path) else "high"
            risks.append(
                {
                    "category": "secrets",
                    "severity": env_severity,
                    "title": "环境文件已进入仓库",
                    "detail": (
                        "真实 .env 文件通常包含账号密码或令牌，不适合公开提交。"
                        + (
                            " 该文件位于测试或示例目录。"
                            if env_severity == "medium"
                            else ""
                        )
                    ),
                    "path": path,
                    "line": 1,
                    "evidence": path,
                    "recommendation": "删除真实 .env，仅保留 .env.example，并检查 Git 历史。",
                    "rule": "committed_env",
                }
            )
        if text:
            risks.extend(_find_secret_risks(path, text))
            risks.extend(_find_path_risks(path, text))

    if not readme_path:
        risks.append(
            {
                "category": "docs",
                "severity": "medium",
                "title": "缺少 README",
                "detail": "新成员无法快速判断项目用途、安装方式和运行入口。",
                "path": "",
                "line": 0,
                "evidence": "",
                "recommendation": "补充项目简介、环境要求、安装步骤与启动命令。",
                "rule": "missing_readme",
            }
        )
    elif not readme_quality["hasRun"]:
        risks.append(
            {
                "category": "startup",
                "severity": "medium",
                "title": "README 未写清启动方式",
                "detail": "有说明文档，但没有识别到明确可执行的启动命令。",
                "path": readme_path,
                "line": 1,
                "evidence": "未匹配到启动命令",
                "recommendation": "增加一条可直接复制的启动命令，并注明运行前需要的配置。",
                "rule": "documented_start_missing",
            }
        )
    if not manifests["manifests"]:
        risks.append(
            {
                "category": "dependencies",
                "severity": "medium",
                "title": "未识别到依赖清单",
                "detail": "缺少统一依赖声明会增加版本漂移和安装失败的概率。",
                "path": "",
                "line": 0,
                "evidence": "",
                "recommendation": "提交 package.json、requirements.txt、pyproject.toml 等标准依赖文件。",
                "rule": "missing_manifest",
            }
        )

    risks = _group_risks(risks)
    for index, risk in enumerate(risks, start=1):
        risk["id"] = f"risk-{index}"

    path_risks = [risk for risk in risks if risk["category"] == "paths"]
    secret_risks = [risk for risk in risks if risk["category"] == "secrets"]

    docs_score = 0
    if readme_path:
        docs_score = 12
        docs_score += 5 if readme_quality["hasBody"] else 2
        docs_score += 4 if readme_quality["hasInstall"] else 0
        docs_score += 4 if readme_quality["hasRun"] else 0
        docs_score = min(25, docs_score)

    dependency_score = min(20, len(manifests["manifests"]) * 12)
    if manifests["manifests"] and any(
        bool(detail.get("hasDependencies")) or int(detail.get("entryHint") or 0) > 0
        for detail in manifests["details"]
    ):
        dependency_score = min(20, dependency_score + 8)

    startup_score = 0
    if startup:
        startup_score += 12
    if readme_quality["hasRun"]:
        startup_score += 8
    startup_score = min(20, startup_score)

    windows_score = 0
    if windows_scripts:
        windows_score += 6
    if windows_doc:
        windows_score += 4
    windows_score = min(10, windows_score)

    distinct_path_files = len({risk["path"] for risk in path_risks})
    path_score = max(0, 15 - min(15, distinct_path_files * 5))
    secret_deduction = {"critical": 15, "high": 10, "medium": 5, "low": 2}
    secret_score = max(
        0,
        20
        - sum(secret_deduction.get(str(risk["severity"]), 2) for risk in secret_risks),
    )

    categories = [
        {
            "key": "docs",
            "label": "项目资料",
            "score": docs_score,
            "max": 25,
            "summary": f"README {'完整度较好' if docs_score >= 20 else '仍需补充'}"
            if readme_path
            else "缺少 README",
        },
        {
            "key": "dependencies",
            "label": "依赖声明",
            "score": dependency_score,
            "max": 20,
            "summary": f"识别到 {len(manifests['manifests'])} 份依赖清单"
            if manifests["manifests"]
            else "未发现标准依赖清单",
        },
        {
            "key": "startup",
            "label": "启动方式",
            "score": startup_score,
            "max": 20,
            "summary": f"找到 {len(startup)} 条启动线索"
            if startup
            else "未找到明确启动入口",
        },
        {
            "key": "windows",
            "label": "Windows 适配",
            "score": windows_score,
            "max": 10,
            "summary": f"{len(windows_scripts)} 个专用脚本"
            if windows_scripts
            else ("文档提及 Windows" if windows_doc else "未发现 Windows 说明"),
        },
        {
            "key": "paths",
            "label": "路径可移植性",
            "score": path_score,
            "max": 15,
            "summary": "未发现硬编码路径"
            if not path_risks
            else f"{distinct_path_files} 个文件包含绝对路径",
        },
        {
            "key": "secrets",
            "label": "密钥卫生",
            "score": secret_score,
            "max": 20,
            "summary": "未发现明显泄露"
            if not secret_risks
            else f"发现 {len(secret_risks)} 处疑似泄露",
        },
    ]
    total_score = sum(category["score"] for category in categories)
    if total_score >= 85:
        verdict, verdict_detail = "接入顺畅", "关键材料较完整，新成员可以较快进入开发。"
    elif total_score >= 70:
        verdict, verdict_detail = "基本可用", "项目可以接入，但建议先处理主要风险。"
    elif total_score >= 50:
        verdict, verdict_detail = (
            "需要准备",
            "存在明显的接入缺口，建议补齐资料后再交接。",
        )
    else:
        verdict, verdict_detail = (
            "暂不建议直接接入",
            "关键资料或安全项缺失，直接拉取会给接手人带来较高成本。",
        )

    risk_counts = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for risk in risks:
        if risk["severity"] in risk_counts:
            risk_counts[risk["severity"]] += 1
    risks.sort(key=_severity_rank)

    recommendations: list[str] = []
    if secret_risks:
        recommendations.append(
            "先处理密钥泄露：吊销已暴露凭据，再清理历史，单纯删文件不等于完成补救。"
        )
    if path_risks:
        recommendations.append(
            "把本机路径改为项目相对路径或环境变量，并在 CI 中做一次干净环境启动。"
        )
    if not readme_quality["hasRun"]:
        recommendations.append(
            "在 README 中补一组最小可运行命令，包括所需环境变量和预期访问地址。"
        )
    if not manifests["manifests"]:
        recommendations.append(
            "补充标准依赖清单并锁定版本，降低在新机器上安装失败的概率。"
        )
    if not startup:
        recommendations.append(
            "提供统一启动入口，例如 scripts.start、Makefile target 或 Docker Compose。"
        )
    if not recommendations:
        recommendations.append(
            "基础接入信息齐全，下一步可在 close-to-production 环境中验证安装与启动。"
        )

    repository = {
        "owner": str(repo.get("owner", {}).get("login") or ""),
        "name": str(repo.get("name") or ""),
        "fullName": str(repo.get("full_name") or ""),
        "htmlUrl": str(repo.get("html_url") or ""),
        "description": str(repo.get("description") or "该项目没有填写仓库简介。"),
        "stars": int(repo.get("stargazers_count") or 0),
        "forks": int(repo.get("forks_count") or 0),
        "language": str(repo.get("language") or "未标注"),
        "license": str((repo.get("license") or {}).get("spdx_id") or "未标注"),
        "defaultBranch": str(repo.get("default_branch") or "main"),
        "avatarUrl": str(repo.get("owner", {}).get("avatar_url") or ""),
        "updatedAt": str(repo.get("updated_at") or ""),
        "commitSha": commit_sha,
        "metadataComplete": metadata_complete,
    }

    return {
        "scannerVersion": SCANNER_VERSION,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "repository": repository,
        "score": {
            "total": total_score,
            "verdict": verdict,
            "detail": verdict_detail,
            "categories": categories,
        },
        "risks": risks,
        "riskCounts": risk_counts,
        "elements": {
            "readme": {
                "status": "pass"
                if docs_score >= 20
                else ("warn" if readme_path else "fail"),
                "files": [_file_detail(item) for item in readmes[:4]],
                "quality": readme_quality,
            },
            "dependencies": {
                "status": "pass"
                if dependency_score >= 15
                else ("warn" if manifests["manifests"] else "fail"),
                "files": manifests["details"],
            },
            "startup": {
                "status": "pass"
                if startup_score >= 15
                else ("warn" if startup_score else "fail"),
                "evidence": startup,
            },
            "windows": {
                "status": "info" if windows_scripts else "neutral",
                "files": [_file_detail(item) for item in windows_scripts[:12]],
                "documented": windows_doc,
            },
            "paths": {
                "status": "pass" if not path_risks else "warn",
                "affectedFiles": sorted({risk["path"] for risk in path_risks}),
            },
            "secrets": {
                "status": (
                    "pass"
                    if not secret_risks
                    else (
                        "fail"
                        if any(
                            risk["severity"] in {"critical", "high"}
                            for risk in secret_risks
                        )
                        else "warn"
                    )
                ),
                "affectedFiles": sorted({risk["path"] for risk in secret_risks}),
            },
        },
        "scan": {
            "treeFileCount": len(tree_files),
            "fetchedFileCount": len(contents),
            "selectedFileCount": len(selected),
            "limitHit": limit_hit,
            "treeTruncated": bool(tree_data.get("truncated")),
            "cacheHit": cache_hit,
            "durationMs": duration_ms,
            "warnings": list(dict.fromkeys(fetch_warnings or [])),
        },
        "recommendations": recommendations,
    }
