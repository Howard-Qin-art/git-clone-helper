from __future__ import annotations

from copy import deepcopy

import pytest

from app.analyzer import analyze_repository, parse_github_url, select_scan_files


def repository_fixture() -> dict:
    return {
        "name": "sample",
        "full_name": "acme/sample",
        "html_url": "https://github.com/acme/sample",
        "description": "Small onboarding sample",
        "stargazers_count": 12,
        "forks_count": 3,
        "language": "Python",
        "default_branch": "main",
        "updated_at": "2026-11-28T00:00:00Z",
        "owner": {
            "login": "acme",
            "avatar_url": "https://avatars.githubusercontent.com/u/1",
        },
        "license": {"spdx_id": "MIT"},
    }


def tree_fixture(extra_paths: list[str] | None = None) -> dict:
    paths = [
        "README.md",
        "requirements.txt",
        "scripts/start.ps1",
        "src/app.py",
        "node_modules/ignored/index.js",
    ]
    paths.extend(extra_paths or [])
    return {
        "truncated": False,
        "tree": [
            {
                "path": path,
                "type": "blob",
                "size": 300,
                "sha": f"sha-{index}",
            }
            for index, path in enumerate(paths)
        ],
    }


def analyze_fixture(
    contents: dict[str, str], extra_paths: list[str] | None = None
) -> dict:
    return analyze_repository(
        repository_fixture(),
        tree_fixture(extra_paths),
        contents,
        commit_sha="abcdef1234567890",
        duration_ms=1234,
    )


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://github.com/pallets/flask", ("pallets", "flask")),
        ("github.com/expressjs/express.git", ("expressjs", "express")),
        ("git@github.com:psf/requests.git", ("psf", "requests")),
        ("https://github.com/owner/repo/tree/main", ("owner", "repo")),
    ],
)
def test_parse_github_url(raw: str, expected: tuple[str, str]) -> None:
    assert parse_github_url(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "https://gitlab.com/owner/repo",
        "https://github.com/only-owner",
        "https://github.com/../repo",
    ],
)
def test_rejects_invalid_repository_urls(raw: str) -> None:
    with pytest.raises(ValueError):
        parse_github_url(raw)


def test_selector_skips_dependencies_and_prefers_onboarding_files() -> None:
    selected, limited = select_scan_files(tree_fixture()["tree"])
    paths = [item["path"] for item in selected]
    assert "README.md" in paths
    assert "requirements.txt" in paths
    assert "scripts/start.ps1" in paths
    assert "node_modules/ignored/index.js" not in paths
    assert limited is False


def test_good_small_repository_receives_high_readiness_score() -> None:
    contents = {
        "README.md": (
            "# Sample\n\nA small service for testing repository onboarding.\n\n"
            "## Install\n\npip install -r requirements.txt\n\n"
            "## Run\n\npython src/app.py on Windows or Linux.\n"
        ),
        "requirements.txt": "fastapi==0.115.0\nhttpx==0.28.1\n",
        "scripts/start.ps1": "python src/app.py\n",
        "src/app.py": "print('hello')\n",
    }
    report = analyze_fixture(contents, ["src/config.py"])

    assert report["score"]["total"] >= 80
    assert report["elements"]["readme"]["status"] == "pass"
    assert report["elements"]["dependencies"]["status"] == "pass"
    assert report["elements"]["windows"]["status"] == "info"
    assert report["riskCounts"]["critical"] == 0


def test_env_example_is_not_treated_as_committed_secret() -> None:
    contents = {
        "README.md": "# Sample\n\npip install -r requirements.txt\npython app.py\n",
        "requirements.txt": "httpx\n",
        ".env.example": "API_KEY=your_api_key_here\n",
    }
    report = analyze_fixture(contents, [".env.example"])

    secret_paths = report["elements"]["secrets"]["affectedFiles"]
    assert ".env.example" not in secret_paths


def test_test_fixture_env_is_downgraded_but_still_reported() -> None:
    contents = {
        "README.md": "# Sample\n\npip install -r requirements.txt\npython app.py\n",
        "requirements.txt": "httpx\n",
        "tests/.env": "PASSWORD=not-a-real-password\n",
    }
    report = analyze_fixture(contents, ["tests/.env"])

    env_risk = next(risk for risk in report["risks"] if risk["rule"] == "committed_env")
    assert env_risk["severity"] == "medium"
    assert "测试或示例目录" in env_risk["detail"]


def test_secret_is_redacted_and_never_returned_in_plain_text() -> None:
    token = "sk-proj-ABCDEFGHIJKLMNOPQRSTUVWXYZ123456"
    contents = {
        "README.md": "# Sample\n\npip install -r requirements.txt\npython app.py\n",
        "requirements.txt": "httpx\n",
        "src/config.py": f'OPENAI_KEY = "{token}"\n',
    }
    report = analyze_fixture(contents, ["src/config.py"])

    risk = next(risk for risk in report["risks"] if risk["rule"] == "openai_key")
    assert token not in risk["evidence"]
    assert "•" in risk["evidence"]
    assert risk["severity"] == "critical"


def test_path_risk_count_is_rendered_as_a_number() -> None:
    contents = {
        "README.md": "# Sample\n\npip install -r requirements.txt\npython app.py\n",
        "requirements.txt": "httpx\n",
        "src/config.py": 'DATA_DIR = "C:\\\\Users\\\\demo\\\\data"\n',
    }
    report = analyze_fixture(contents, ["src/config.py"])

    path_category = next(
        item for item in report["score"]["categories"] if item["key"] == "paths"
    )
    assert path_category["score"] == 10
    assert "1 个文件" in path_category["summary"]


def test_repeated_findings_are_grouped_by_file_and_rule() -> None:
    contents = {
        "README.md": "# Sample\n\npip install -r requirements.txt\npython app.py\n",
        "requirements.txt": "httpx\n",
        "src/config.py": (
            'IMAGE_A = "C:\\\\Users\\\\demo\\\\a.png"\n'
            'IMAGE_B = "C:\\\\Users\\\\demo\\\\b.png"\n'
        ),
    }
    report = analyze_fixture(contents, ["src/config.py"])

    path_risks = [risk for risk in report["risks"] if risk["category"] == "paths"]
    assert len(path_risks) == 1
    assert path_risks[0]["occurrences"] == 2
    assert "同类问题共 2 处" in path_risks[0]["detail"]


def test_compact_report_is_not_mutated_when_building() -> None:
    original = repository_fixture()
    snapshot = deepcopy(original)
    analyze_fixture(
        {
            "README.md": "# Sample\n\npip install -r requirements.txt\npython app.py\n",
            "requirements.txt": "httpx\n",
        }
    )
    assert original == snapshot
