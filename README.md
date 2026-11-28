# Git 克隆小助手

在复制、克隆或接手一个 GitHub 仓库之前，先检查它是否具备基本的文档、依赖、启动、兼容性和安全条件。

Git 克隆小助手是一个可本地运行、也可部署到服务器的 Web 工具。输入公开 GitHub 仓库地址后，它会生成一份可解释的接入体检报告，帮助开发者更早发现项目缺失的安装说明、启动入口、硬编码路径和敏感信息风险。

> 本项目只进行只读静态分析，不会执行被检查仓库中的代码。

## 适用场景

- 接手一个新项目前，快速判断运行材料是否齐全。
- 使用开源项目或内部模板前，检查文档和依赖完整度。
- 将仓库交给其他成员、外包团队或部署人员前做接入检查。
- 在 CI 或代码评审前，先排查常见路径和凭据风险。

## 功能

- 读取公开 GitHub 仓库的默认分支、最新 commit 和文件树。
- 检查 README、依赖清单、启动脚本与 Windows 专用脚本。
- 扫描 `.bat`、`.cmd`、`.ps1`、`.vbs` 文件。
- 识别 `C:\`、`/Users/`、`/home/` 等硬编码本机路径。
- 识别常见 API Key、Token、私钥、Bearer 凭据和误提交的 `.env`。
- 生成 100 分制接入就绪度、六项能力评分和主要风险清单。
- 支持按严重程度筛选、打印报告和下载 JSON 报告。
- 可选的服务端 AI 接入备注；未启用 AI 时仍会提供规则建议。
- GitHub API 限流时，可通过 Git 和仓库归档继续完成核心检查。

## 运行环境

运行前需要准备以下环境。除特别说明外，组件需在系统的 `PATH` 中可访问。

| 组件 | 要求 | 用途 |
| --- | --- | --- |
| Python | 3.10 或更高版本 | 运行 FastAPI 后端 |
| pip | 与 Python 配套的可用版本 | 安装 Python 依赖 |
| Git | 2.30 或更高版本 | GitHub API 限流时读取分支和 commit |
| 操作系统 | Windows 10/11、macOS 12+、主流 Linux 发行版 | 运行服务；项目提供 Windows `.bat` 和 `.ps1` 启动脚本 |
| 浏览器 | 最新版 Chrome、Edge、Firefox 或 Safari | 访问 Web 页面 |
| 网络 | 可访问 GitHub 的 HTTPS 出站连接 | 读取公开仓库信息 |
| 端口 | 默认 `3000`，可通过 `PORT` 修改 | 提供 HTTP 服务 |
| 内存 | 建议至少 512 MB 可用内存 | 处理仓库归档和静态扫描 |
| 磁盘 | 建议至少预留 300 MB | 存放源码、虚拟环境和 Python 依赖 |

需要访问的外部域名：

- `github.com`：Git 兜底和仓库页面链接。
- `api.github.com`：仓库信息、分支和文件树。
- `codeload.github.com`：下载公开仓库归档。
- `raw.githubusercontent.com`：归档不可用时读取文件。
- `api.openai.com`：仅在启用在线 AI 建议时需要；使用兼容服务时可替换为对应地址。

前端为原生 HTML、CSS 和 JavaScript，没有打包步骤。Node.js 不是运行本项目的必要条件，仅用于可选的 JavaScript 语法检查。

## 快速启动

### 1. 获取项目

```powershell
git clone https://github.com/Howard-Qin-art/git-clone-helper.git
cd git-clone-helper
```

### 2. 创建 Python 虚拟环境

Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 3. 安装依赖并启动

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python run.py
```

打开 `http://127.0.0.1:3000/`。

Windows 也可以使用现成脚本：

```powershell
.\start.ps1
```

或在文件资源管理器中双击 `start.bat`。启动脚本使用当前已激活的 Python，不绑定特定虚拟环境名称。

## 服务端配置

项目支持从服务器进程环境或项目根目录的 `.env` 文件读取配置。配置示例：

```powershell
Copy-Item .env.example .env
```

| 变量 | 默认值 | 是否必需 | 说明 |
| --- | --- | --- | --- |
| `HOST` | `127.0.0.1` | 否 | 服务监听地址；容器部署通常设为 `0.0.0.0` |
| `PORT` | `3000` | 否 | 服务监听端口 |
| `GITHUB_TOKEN` | 空 | 否 | 提高 GitHub API 配额；未配置时仍有 Git 兜底 |
| `OPENAI_API_KEY` | 空 | 否 | 启用在线 AI 接入备注 |
| `OPENAI_MODEL` | `gpt-4.1-mini` | 否 | AI 建议使用的模型 |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | 否 | OpenAI 或兼容服务的基础地址 |

`GITHUB_TOKEN`、`OPENAI_API_KEY` 等服务端凭据由使用者在自己的服务端环境中配置。它们不会由网页收集，不会写入扫描报告，也不会发送到浏览器。

生产环境建议通过操作系统环境变量、容器 Secret 或云平台密钥管理服务注入，不要将真实 `.env` 提交到 Git。

## 部署

本地或单机部署：

```bash
HOST=127.0.0.1 PORT=3000 python run.py
```

容器或公网服务器部署：

```bash
HOST=0.0.0.0 PORT=3000 python run.py
```

面向公网时，建议在 Uvicorn 前配置 Nginx、Caddy 或云平台反向代理，并启用 HTTPS。项目中包含内存缓存，单个服务实例即可满足日常使用；如果需要水平扩容，应将报告缓存迁移到 Redis 等共享存储。

健康检查接口：

```http
GET /api/health
```

主要接口：

| 方法 | 路径 | 用途 |
| --- | --- | --- |
| `GET` | `/api/health` | 服务状态和可选能力 |
| `POST` | `/api/analyze` | 扫描公开 GitHub 仓库 |
| `POST` | `/api/ai-review` | 基于扫描结果生成 AI 接入备注 |
| `GET` | `/api/docs` | FastAPI 交互式接口文档 |

## 扫描流程

```text
GitHub URL
    │
    ├─ GitHub API：仓库信息、默认分支、commit、文件树
    │       └─ API 限流时：git ls-remote → commit/分支
    │
    ├─ 下载一次公开仓库归档
    │       └─ 归档不可用或过大时：按文件 SHA 并发下载
    │
    ├─ 只读取需要的文本文件
    │
    └─ 评分 + 风险证据 + 接入建议
```

为了缩短大型仓库的等待时间，扫描器优先下载一次归档，在本地读取所需文件。归档超过 36 MB 或无法下载时，才回退为按文件并发读取。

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

该分数衡量的是“接手前材料是否够用”，不等同于代码质量分。一个高分仓库仍可能安装失败，一个低分仓库也可能通过其他外部文档完成接入。

## 缓存与更新

报告始终绑定扫描时的 commit SHA，页面和 JSON 报告都会显示该 commit。

再次检查时：

1. 读取默认分支的最新 commit。
2. 如果 commit 未变化，复用 15 分钟内的报告缓存。
3. 如果 commit 发生变化，按文件 blob SHA 复用未变化内容。
4. 只重新分析发生变化的文件和新进入扫描范围的文件。

失败与限流处理：

- GitHub API 返回 429/403 时，使用 `git ls-remote --symref` 获取默认分支和 commit。
- 随后通过公开仓库归档继续扫描，并在报告中标注“Git 归档模式”。
- 归档超过上限时，回退为按文件下载并设置总等待上限。
- 无法读取仓库、超时或全部兜底失败时，接口返回可读错误，不生成伪报告。

## 安全与隐私

- 只访问公开 GitHub 仓库，不拉取或执行目标项目代码。
- 仓库内容仅在当前进程内处理，不写入数据库。
- 文本缓存保存在内存中，并设置条目数量上限。
- 发现的密钥只展示脱敏片段，完整值不会出现在 API 响应中。
- HTML 输出经过转义，并配置 CSP、`X-Content-Type-Options`、`X-Frame-Options` 等安全响应头。
- 启用 AI 时，只向配置的模型服务发送截断后的扫描结论和脱敏片段。
- 服务端凭据不会通过页面传输，也不会包含在报告下载中。

## 项目结构

```text
app/
  analyzer.py         静态扫描、评分和风险聚合
  github_service.py   GitHub API、Git 兜底、归档读取和缓存
  ai_review.py        可选的服务端 AI 建议
  main.py             FastAPI 路由、静态页面和安全响应头
  static/             无需构建的 HTML/CSS/JavaScript 前端
run.py                读取 HOST/PORT 并启动服务
tests/
  test_analyzer.py
  test_github_service.py
  test_api.py
```

## 测试

安装依赖后执行：

```powershell
python -m pytest
python -m ruff check app tests
node --check app/static/app.js
```

当前测试结果：`23 passed`，Ruff 检查和 JavaScript 语法检查均通过。

真实验证使用公开仓库 `pallets/flask`。在 GitHub API 配额耗尽时，自动切换 Git 归档模式并成功生成报告。

## 已知限制

- 当前只支持公开 GitHub 仓库，不支持私有仓库或 GitLab。
- 静态扫描不能证明应用一定能安装、启动或通过测试。
- 规则扫描可能产生误报。测试目录中的 `.env` 会降级提示，不会直接当作生产泄露。
- 超大仓库会触发文件数或体积上限，报告中的“报告边界”会提示覆盖不完整。
- 在线 AI 建议需要服务端配置模型凭据，但不是核心扫描功能的运行前提。

## 许可证

本项目使用 [MIT License](LICENSE)。

开发与验证过程记录见 [AI_USAGE.md](AI_USAGE.md)。
