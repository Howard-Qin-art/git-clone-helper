# Git 克隆小助手

输入一个公开 GitHub 仓库地址，在真正 clone 和接手之前，先检查它是否具备基本的运行与交接条件。

这个项目是创元数码 AI 实习生测试题的实现。它不做代码执行，也不会替代实际安装测试；它解决的是更靠前的一步：**快速发现 README、依赖、启动方式、Windows 适配、硬编码路径和敏感信息中的接入阻塞项。**

## 功能

- 读取默认分支、最新 commit、文件树和项目基本信息。
- 检查 README、依赖清单、启动脚本与 Windows 专用脚本。
- 扫描 `.bat`、`.cmd`、`.ps1`、`.vbs` 文件。
- 识别 `C:\`、`/Users/`、`/home/` 等固定本机路径。
- 识别常见 API Key、Token、私钥、Bearer 凭据和误提交的 `.env`。
- 展示接入就绪度评分、六项能力拆解、风险清单和接入建议。
- 支持严重程度筛选、打印报告、下载 JSON 报告。
- 可选的 AI 接入备注；没有 API Key 时仍会输出规则建议。

## 本地运行

建议使用题目环境中的 Conda `llm`：

```powershell
conda activate llm
cd "<项目目录>"
pip install -r requirements.txt
.\start.ps1
```

也可以直接执行：

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 3000
```

打开 `http://127.0.0.1:3000/`。

Windows 下也可以双击 `start.bat`。如果系统禁止运行 PowerShell 脚本，执行：

```powershell
Set-ExecutionPolicy -Scope Process Bypass
```

## 可选配置

复制环境变量模板：

```powershell
Copy-Item .env.example .env
```

`GITHUB_TOKEN` 不是启动必需项。配置后，GitHub API 配额会从每小时 60 次提高到每小时 5,000 次。

`OPENAI_API_KEY` 仅用于可选的 AI 接入备注。密钥只从服务端环境变量读取，不会下发到浏览器。

```dotenv
GITHUB_TOKEN=github_pat_xxx
OPENAI_API_KEY=sk-xxx
OPENAI_MODEL=gpt-4.1-mini
```

## 扫描流程

```text
GitHub URL
    │
    ├─ GitHub API：读取仓库信息、默认分支、commit、文件树
    │       └─ API 限流时：git ls-remote → commit/分支
    │
    ├─ 下载一次公开仓库归档
    │       └─ 归档不可用或过大时：按文件 SHA 并发下载
    │
    ├─ 只读取需要的文本文件
    │
    └─ 评分 + 风险证据 + 接入建议
```

仓库内容只读，不会执行目标项目中的任何脚本。

## 评分规则

总分 100 分：

| 项目 | 分值 | 主要依据 |
| --- | ---: | --- |
| 项目资料 | 25 | README 是否存在，以及安装、启动说明是否完整 |
| 依赖声明 | 20 | `package.json`、`requirements.txt`、`pyproject.toml` 等标准清单 |
| 启动方式 | 20 | 包脚本、Makefile、Docker 入口或 README 命令 |
| Windows 适配 | 10 | Windows 专用脚本及文档说明 |
| 路径可移植性 | 15 | 固定本机绝对路径的数量与影响范围 |
| 密钥卫生 | 20 | 凭据、私钥和真实 `.env` 的疑似泄露 |

分数不是“代码质量分”，只代表接手前材料是否够用。一个高分仓库仍可能安装失败，一个低分仓库也可能有完整的外部文档。

## 更新跟踪设计

报告始终绑定扫描时的 commit SHA，页面和 JSON 报告都会显示该 commit。

再次检查时：

1. 先读取默认分支的最新 commit。
2. 如果 commit 没变，直接复用 15 分钟内的报告缓存。
3. 如果 commit 变了，比较文件 blob SHA；未变化文件直接复用已读取内容。
4. 报告只重新计算当前仓库的状态，不需要重新保存整份仓库。

失败与限流兜底：

- GitHub API 返回 429/403 时，自动使用 `git ls-remote --symref` 获取默认分支和 commit。
- 随后通过公开仓库归档继续扫描，报告会明确标注“Git 归档模式”。
- 归档超过 36 MB 或不可用时，回退为按文件下载，并设置总等待上限。
- 无法读取仓库、超时或所有兜底都失败时，接口返回可读错误，不生成伪报告。

## 项目结构

```text
app/
  analyzer.py         静态扫描、评分和风险聚合
  github_service.py   GitHub API、Git 兜底、归档读取和缓存
  ai_review.py        可选的服务端 AI 建议
  main.py             FastAPI 路由、静态页面和安全响应头
  static/             无构建步骤的 HTML/CSS/JavaScript 前端
tests/
  test_analyzer.py    规则、评分、脱敏和分组回归测试
  test_github_service.py
  test_api.py
```

## 验证

```powershell
conda activate llm
python -m pytest
python -m ruff check app tests
node --check app/static/app.js
```

当前测试结果：`23 passed`。

真实验证使用 `pallets/flask`。在 GitHub API 配额耗尽时，自动切换 Git 归档模式并约 9 秒生成报告。

## 已知限制

- 只支持公开 GitHub 仓库，不支持私有仓库或 GitLab。
- 静态扫描不能证明应用一定能安装、启动或通过测试。
- 规则扫描可能产生误报。测试目录中的 `.env` 会降级提示，不会直接当作生产泄露。
- 超大仓库会触发文件数或体积上限，报告中的“报告边界”会明确提示覆盖不完整。
- 在线 AI 建议需要服务端配置 `OPENAI_API_KEY`，不是核心功能的运行前提。

AI 辅助过程与验证记录见 [AI_USAGE.md](AI_USAGE.md)。
