# AI 使用记录

## 使用的工具

- OpenAI Codex：用于需求拆解、FastAPI 后端、静态扫描规则、前端页面、测试和本轮问题修复。
- GitHub API 与公开仓库归档：用于真实仓库验证。
- Pytest、Ruff、Node 语法检查和浏览器验收：用于检查 AI 产物，而不是直接相信生成结果。

## 实际使用的提示词摘录

1. “在 48 小时内完成 Git 仓库接入体检工具，提供 Web 页面，输入公开 Git 仓库链接。”
2. “后端要 Python 系列。”
3. “我试着扫描了我的仓库，但是提示我图片内容，分析一下错误来源，再精简一下内容。”
4. “画面以蓝色为主。”

## 如何验证 AI 输出

- 先运行 `python -m compileall`，确认所有 Python 文件可加载。
- 运行 `python -m pytest`，覆盖 URL 解析、评分、脱敏、`.env.example` 误报、风险聚合、API 限流兜底和接口错误格式。
- 运行 `ruff check app tests` 和 `node --check app/static/app.js`，处理未使用导入、格式和 JavaScript 语法问题。
- 使用真实公开仓库 `pallets/flask` 发起扫描，并在浏览器中检查报告、风险筛选和控制台错误。
- 敏感值只在报告中保留脱敏片段；测试会检查完整 Token 不会出现在 API 返回中。

## AI 答错但被发现

### 1. 路径风险统计二次取长度

第一版生成代码时，路径风险数量已经是整数 `distinct_path_files`，但分类摘要仍写成了 `len(distinct_path_files)`。第一次真实扫描 Flask 时直接触发：

```text
TypeError: object of type 'int' has no len()
```

发现方式：真实仓库端到端扫描，而不是只看静态代码。

修正方式：改为直接输出数量，并增加 `test_path_risk_count_is_rendered_as_a_number` 回归测试。

### 2. 归档测试使用了错误的 commit SHA

验证归档速度时，我把网页上显示的短 commit 扩展成了一个猜测的完整 SHA，导致下载结果为空。这个问题没有在首次单元测试中暴露，因为模拟归档不会校验真实 commit。

发现方式：直接请求 GitHub 归档后得到 0 个文件，再用 `git ls-remote` 核对真实分支 SHA。

修正方式：使用 `git ls-remote` 返回的真实 commit 重新验证；真实扫描改用 API 返回值或 Git 兜底值，不允许手写 SHA。

### 3. 测试 `.env` 被当成生产泄露

设计敏感信息规则时，AI 最初采用“只要文件名匹配 `.env` 就是高风险”的简单判断。Flask 的 `tests/test_apps/.env` 因此被当成生产泄露。

发现方式：真实仓库报告审查。

修正方式：测试、示例和 fixture 目录中的 `.env` 降级为“中风险待确认”，生产路径仍保持高风险；`.env.example` 不报泄露。

## 需要人工判断的部分

- 静态扫描无法确认代码是否真正可运行，不能代替安装和测试。
- 密钥命中有可能出现误报，必须打开仓库确认后再吊销或修改。
- 开源许可证、商业使用和依赖安全不包含在本次评分中。
- GitHub 归档模式无法获取 stars、语言和许可证时，页面会显示“未获取”，不会把缺失值伪装成 0。
