const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

const elements = {
  hero: $("#hero"),
  form: $("#repo-form"),
  input: $("#repo-url"),
  submit: $("#submit-button"),
  formError: $("#form-error"),
  modeChip: $("#mode-chip"),
  loading: $("#loading-panel"),
  loadingTitle: $("#loading-title"),
  loadingDetail: $("#loading-detail"),
  loadingProgress: $("#loading-progress"),
  loadingSteps: $$("#loading-steps li"),
  errorPanel: $("#error-panel"),
  errorMessage: $("#error-message"),
  report: $("#report"),
  recentWrap: $("#recent-wrap"),
  recentList: $("#recent-list"),
  aiButton: $("#ai-button"),
  aiContent: $("#ai-content"),
  aiStatus: $("#ai-status"),
};

const state = {
  report: null,
  repoUrl: "",
  riskFilter: "all",
  aiEnabled: false,
  recent: [],
  loadingTimer: null,
};

const severityLabels = {
  critical: "严重",
  high: "高",
  medium: "中",
  low: "低",
};

const loadingStates = [
  ["读取仓库信息", "定位默认分支和最新 commit。"],
  ["检查接入要素", "查看文档、依赖、启动方式与 Windows 脚本。"],
  ["整理风险报告", "扫描路径与敏感信息，结果绑定当前 commit。"],
];

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function normalizeRepoUrl(raw) {
  let value = raw.trim();
  if (value.startsWith("github.com/")) value = `https://${value}`;
  if (value.startsWith("git@github.com:")) {
    value = `https://github.com/${value.slice("git@github.com:".length)}`;
  }
  if (!value.includes("://")) value = `https://${value}`;
  const url = new URL(value);
  if (!["github.com", "www.github.com"].includes(url.hostname.toLowerCase())) {
    throw new Error("目前只支持 GitHub 公开仓库");
  }
  const parts = url.pathname.split("/").filter(Boolean);
  if (parts.length < 2) throw new Error("地址中需要包含仓库所有者和仓库名");
  return `https://github.com/${parts[0]}/${parts[1].replace(/\.git$/, "")}`;
}

function repoLabel(url) {
  try {
    const parts = new URL(url).pathname.split("/").filter(Boolean);
    return `${parts[0]}/${parts[1].replace(/\.git$/, "")}`;
  } catch {
    return url;
  }
}

function setBusy(busy) {
  elements.submit.disabled = busy;
  elements.submit.querySelector("span").textContent = busy ? "正在扫描" : "开始体检";
}

function startLoading() {
  let step = 0;
  elements.loading.hidden = false;
  elements.errorPanel.hidden = true;
  elements.report.hidden = true;
  elements.loadingProgress.style.width = "8%";
  elements.loadingSteps.forEach((item, index) => {
    item.classList.toggle("active", index === 0);
    item.classList.remove("done");
  });
  elements.loadingTitle.textContent = loadingStates[0][0];
  elements.loadingDetail.textContent = loadingStates[0][1];

  clearInterval(state.loadingTimer);
  state.loadingTimer = setInterval(() => {
    step = Math.min(step + 1, loadingStates.length - 1);
    elements.loadingTitle.textContent = loadingStates[step][0];
    elements.loadingDetail.textContent = loadingStates[step][1];
    elements.loadingProgress.style.width = `${Math.min(91, 18 + step * 23)}%`;
    elements.loadingSteps.forEach((item, index) => {
      item.classList.toggle("active", index === step);
      item.classList.toggle("done", index < step);
    });
  }, 1150);
}

function stopLoading() {
  clearInterval(state.loadingTimer);
  state.loadingTimer = null;
  elements.loadingProgress.style.width = "100%";
  elements.loadingSteps.forEach((item) => {
    item.classList.remove("active");
    item.classList.add("done");
  });
}

async function requestJson(url, options = {}, timeoutMs = 90_000) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(url, { ...options, signal: controller.signal });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.error || data.detail || `请求失败（${response.status}）`);
    }
    return data;
  } catch (error) {
    if (error.name === "AbortError") {
      throw new Error("扫描超过 90 秒。通常是仓库体积较大或 GitHub 响应慢；请稍后重试，不必更换仓库。");
    }
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}

async function runScan(repoUrl) {
  elements.formError.textContent = "";
  state.repoUrl = repoUrl;
  setBusy(true);
  startLoading();
  elements.loading.scrollIntoView({ behavior: "smooth", block: "center" });

  try {
    const report = await requestJson("/api/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repo_url: repoUrl }),
    });
    state.report = report;
    state.riskFilter = "all";
    stopLoading();
    elements.loading.hidden = true;
    renderReport(report);
    rememberRepository(repoUrl);
    elements.report.hidden = false;
    elements.report.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    clearInterval(state.loadingTimer);
    elements.loading.hidden = true;
    elements.errorMessage.textContent = error.message || "发生未知错误，请稍后再试。";
    elements.errorPanel.hidden = false;
    elements.errorPanel.scrollIntoView({ behavior: "smooth", block: "center" });
  } finally {
    setBusy(false);
  }
}

function renderReport(report) {
  renderRepository(report);
  renderScore(report);
  renderCategories(report.score.categories);
  renderRisks(report);
  renderElements(report);
  renderRecommendations(report);
  renderCoverage(report);
  elements.aiContent.textContent = state.aiEnabled
    ? "可结合本次扫描证据生成一段接入判断和执行顺序。"
    : "配置服务端 OPENAI_API_KEY 后，可结合本次扫描结果生成更连贯的接入判断与执行顺序。";
  elements.aiStatus.textContent = state.aiEnabled ? "AI 可用" : "规则模式";
  elements.aiButton.disabled = !state.aiEnabled || !report;
  elements.aiButton.textContent = state.aiEnabled ? "生成 AI 建议" : "AI 尚未配置";
}

function renderRepository(report) {
  const repo = report.repository;
  $("#repo-name").textContent = repo.fullName;
  $("#repo-description").textContent = repo.description;
  $("#commit-chip").textContent = repo.commitSha.slice(0, 7);
  $("#snapshot-commit").textContent = repo.commitSha.slice(0, 12);
  const metadataComplete = repo.metadataComplete !== false;
  $("#repo-language").textContent = metadataComplete ? repo.language : "语言未获取";
  $("#repo-stars").textContent = metadataComplete ? `${formatNumber(repo.stars)} stars` : "Star 数未获取";
  $("#repo-license").textContent = metadataComplete ? repo.license : "许可证未获取";
  const link = $("#repo-link");
  link.href = repo.htmlUrl;

  const avatar = $("#repo-avatar");
  avatar.hidden = !repo.avatarUrl;
  if (repo.avatarUrl) {
    avatar.src = repo.avatarUrl;
    avatar.alt = `${repo.fullName} 所有者头像`;
  } else {
    avatar.removeAttribute("src");
    avatar.alt = "";
  }
  avatar.onerror = () => {
    avatar.removeAttribute("src");
    avatar.alt = "";
  };

  const date = new Date(report.generatedAt);
  $("#report-date").textContent = new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
  $("#cache-note").textContent = report.scan.cacheHit ? "命中未变更缓存" : `扫描 ${report.scan.fetchedFileCount} 个文件`;
}

function formatNumber(value) {
  return new Intl.NumberFormat("zh-CN", { notation: "compact", maximumFractionDigits: 1 }).format(value);
}

function renderScore(report) {
  const total = report.score.total;
  $("#score-value").textContent = total;
  $("#score-verdict").textContent = report.score.verdict;
  $("#score-detail").textContent = report.score.detail;
  $("#risk-total-label").textContent = `${report.risks.length} 项`;
  const circumference = 351.86;
  $("#ring-value").setAttribute("stroke-dashoffset", String(circumference * (1 - total / 100)));

  const riskTally = [
    ["critical", "严重"],
    ["high", "高风险"],
    ["medium", "中风险"],
    ["low", "低风险"],
  ];
  $("#risk-tally").innerHTML = riskTally
    .map(
      ([severity, label]) => `
    <div class="tally-item ${severity} ${report.riskCounts[severity] === 0 ? "zero" : ""}">
          <strong>${report.riskCounts[severity]}</strong>
          <span>${label}</span>
        </div>
      `,
    )
    .join("");
}

function renderCategories(categories) {
  $("#category-grid").innerHTML = categories
    .map((category) => {
      const ratio = category.score / category.max;
      const level = ratio >= 0.7 ? "high" : ratio >= 0.4 ? "mid" : "low";
      return `
        <div class="category-item" data-level="${level}">
          <div class="category-top">
            <b>${escapeHtml(category.label)}</b>
            <span>${category.score} / ${category.max}</span>
          </div>
          <progress value="${category.score}" max="${category.max}" aria-label="${escapeHtml(category.label)}评分">${category.score}</progress>
          <p>${escapeHtml(category.summary)}</p>
        </div>
      `;
    })
    .join("");
}

function renderRisks(report) {
  const filters = $("#risk-filters");
  filters.innerHTML = `
    <button type="button" data-filter="all" class="${state.riskFilter === "all" ? "active" : ""}">全部 ${report.risks.length}</button>
    ${["critical", "high", "medium", "low"]
      .map(
        (severity) =>
          `<button type="button" data-filter="${severity}" class="${state.riskFilter === severity ? "active" : ""}">${severityLabels[severity]} ${report.riskCounts[severity]}</button>`,
      )
      .join("")}
  `;
  filters.onclick = (event) => {
    const button = event.target.closest("button[data-filter]");
    if (!button) return;
    state.riskFilter = button.dataset.filter;
    renderRisks(state.report);
  };

  const filtered =
    state.riskFilter === "all"
      ? report.risks
      : report.risks.filter((risk) => risk.severity === state.riskFilter);

  if (!filtered.length) {
    $("#risk-list").innerHTML = `<div class="empty-state">${
      report.risks.length ? "这个等级下没有风险。" : "没有识别到明显风险，仍建议在干净环境中实测安装与启动。"
    }</div>`;
    return;
  }

  $("#risk-list").innerHTML = filtered
    .map(
      (risk) => `
        <article class="risk-item">
          <span class="severity-badge ${risk.severity}">${severityLabels[risk.severity]}</span>
          <div class="risk-main">
            <h4>${escapeHtml(risk.title)}</h4>
            <p>${escapeHtml(risk.detail)}</p>
            <div class="risk-location">
              ${
                risk.path
                  ? `<code>${escapeHtml(risk.path)}${risk.line ? `:${risk.line}` : ""}${
                      risk.occurrences > 1 ? ` · 共 ${risk.occurrences} 处` : ""
                    }</code>`
                  : ""
              }
              ${risk.evidence ? `<span class="risk-evidence">${escapeHtml(risk.evidence)}</span>` : ""}
            </div>
          </div>
          <p class="risk-action">${escapeHtml(risk.recommendation)}</p>
        </article>
      `,
    )
    .join("");
}

function renderElements(report) {
  const item = report.elements;
  const itemDefinitions = [
    {
      title: "README 文档",
      status: item.readme.status,
      summary: item.readme.files.length
        ? `${item.readme.quality.hasInstall ? "包含安装说明" : "缺少安装说明"}，${item.readme.quality.hasRun ? "包含启动命令" : "缺少启动命令"}`
        : "未发现项目说明文档",
      files: item.readme.files.map((file) => file.path),
    },
    {
      title: "依赖清单",
      status: item.dependencies.status,
      summary: item.dependencies.files.length
        ? `识别到 ${item.dependencies.files.length} 份标准依赖文件`
        : "没有 package.json、requirements.txt 等依赖声明",
      files: item.dependencies.files.map((file) => file.path),
    },
    {
      title: "启动入口",
      status: item.startup.status,
      summary: item.startup.evidence.length
        ? "已找到可直接定位的启动线索"
        : "没有识别到脚本、Makefile 或 Docker 入口",
      files: item.startup.evidence,
    },
    {
      title: "Windows 脚本",
      status: item.windows.status,
      summary: item.windows.files.length
        ? `发现 ${item.windows.files.length} 个 .bat / .cmd / .ps1 / .vbs 文件`
        : item.windows.documented
          ? "没有专用脚本，但文档提到 Windows"
          : "没有发现 Windows 专用脚本或说明",
      files: item.windows.files.map((file) => file.path),
    },
    {
      title: "路径可移植性",
      status: item.paths.status,
      summary: item.paths.affectedFiles.length
        ? `${item.paths.affectedFiles.length} 个文件包含本机绝对路径`
        : "未发现 C:\\、/Users/ 等固定本机路径",
      files: item.paths.affectedFiles,
    },
    {
      title: "密钥与敏感信息",
      status: item.secrets.status,
      summary: item.secrets.affectedFiles.length
        ? `${item.secrets.affectedFiles.length} 个文件存在疑似凭据或 .env`
        : "未命中常见令牌、私钥或 .env 入库规则",
      files: item.secrets.affectedFiles,
    },
  ];

  $("#element-grid").innerHTML = itemDefinitions
    .map(
      (definition, index) => `
        <div class="element-card">
          <div class="element-card-head">
            <span class="element-index">${String(index + 1).padStart(2, "0")}</span>
            <span class="status-dot ${definition.status}" title="${statusTitle(definition.status)}"></span>
          </div>
          <h4>${escapeHtml(definition.title)}</h4>
          <p>${escapeHtml(definition.summary)}</p>
          ${
            definition.files.length
              ? `<div class="element-files">${definition.files
                  .slice(0, 4)
                  .map((file) => `<span class="file-chip" title="${escapeHtml(file)}">${escapeHtml(file)}</span>`)
                  .join("")}</div>`
              : ""
          }
        </div>
      `,
    )
    .join("");
}

function statusTitle(status) {
  return { pass: "通过", warn: "需要关注", fail: "未通过", info: "信息", neutral: "未发现" }[status] || "";
}

function renderRecommendations(report) {
  $("#recommendation-list").innerHTML = report.recommendations
    .map((advice) => `<li>${escapeHtml(advice)}</li>`)
    .join("");
}

function renderCoverage(report) {
  const scan = report.scan;
  const metrics = [
    [scan.treeFileCount, "仓库文件总数"],
    [scan.selectedFileCount, "进入检查范围"],
    [scan.fetchedFileCount, "完成文本扫描"],
    [`${(scan.durationMs / 1000).toFixed(1)}s`, "本次耗时"],
    [report.scannerVersion, "扫描器版本"],
    [scan.cacheHit ? "缓存" : scan.fetchMode === "archive" ? "归档" : "逐文件", "报告来源"],
  ];
  $("#coverage-metrics").innerHTML = metrics
    .map(
      ([value, label]) =>
        `<div class="coverage-metric"><strong>${escapeHtml(value)}</strong><span>${escapeHtml(label)}</span></div>`,
    )
    .join("");

  const warnings = [...scan.warnings];
  if (scan.treeTruncated) warnings.push("GitHub 返回的文件树已被截断，超大仓库可能只覆盖部分文件。");
  if (scan.limitHit) warnings.push("文件数或体积达到扫描上限，本报告未覆盖全部文本文件。");
  $("#coverage-warnings").innerHTML = warnings
    .map((warning) => `<div class="warning-line">${escapeHtml(warning)}</div>`)
    .join("");
}

function getRecent() {
  try {
    const parsed = JSON.parse(localStorage.getItem("repofit-recent") || "[]");
    return Array.isArray(parsed) ? parsed.slice(0, 5) : [];
  } catch {
    return [];
  }
}

function rememberRepository(url) {
  const next = [url, ...state.recent.filter((item) => item !== url)].slice(0, 5);
  state.recent = next;
  localStorage.setItem("repofit-recent", JSON.stringify(next));
  renderRecent();
}

function renderRecent() {
  elements.recentWrap.hidden = !state.recent.length;
  elements.recentList.innerHTML = state.recent
    .map(
      (url) =>
        `<button type="button" data-recent="${escapeHtml(url)}" title="${escapeHtml(url)}">${escapeHtml(repoLabel(url))}</button>`,
    )
    .join("");
}

async function generateAIReview() {
  if (!state.aiEnabled || !state.report) return;
  elements.aiButton.disabled = true;
  elements.aiButton.textContent = "正在生成…";
  elements.aiContent.textContent = "正在结合风险清单整理接入顺序。";
  try {
    const result = await requestJson("/api/ai-review", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ repo_url: state.repoUrl }),
    });
    elements.aiContent.textContent = result.enabled
      ? result.content
      : result.message || "AI 尚未配置，请使用左侧规则建议。";
  } catch (error) {
    elements.aiContent.textContent = error.message || "AI 建议暂时生成失败，请继续使用规则建议。";
  } finally {
    elements.aiButton.disabled = false;
    elements.aiButton.textContent = "重新生成 AI 建议";
  }
}

function downloadReport() {
  if (!state.report) return;
  const blob = new Blob([JSON.stringify(state.report, null, 2)], { type: "application/json;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${state.report.repository.name}-${state.report.repository.commitSha.slice(0, 7)}-repofit.json`;
  link.click();
  URL.revokeObjectURL(url);
}

async function loadHealth() {
  try {
    const health = await requestJson("/api/health");
    state.aiEnabled = Boolean(health.aiEnabled);
    elements.modeChip.classList.add("online");
    elements.modeChip.querySelector("span").textContent = health.aiEnabled
      ? "扫描服务在线 · AI 可选"
      : "扫描服务在线";
    $("#footer-version").textContent = `v${health.scannerVersion}`;
  } catch {
    elements.modeChip.querySelector("span").textContent = "服务连接失败";
    elements.modeChip.classList.remove("online");
  }
}

elements.form.addEventListener("submit", (event) => {
  event.preventDefault();
  elements.formError.textContent = "";
  try {
    const url = normalizeRepoUrl(elements.input.value);
    runScan(url);
  } catch (error) {
    elements.formError.textContent = error.message;
    elements.input.focus();
  }
});

document.addEventListener("click", (event) => {
  const example = event.target.closest("[data-example]");
  if (example) {
    elements.input.value = example.dataset.example;
    elements.form.requestSubmit();
    return;
  }
  const recent = event.target.closest("[data-recent]");
  if (recent) {
    elements.input.value = recent.dataset.recent;
    elements.form.requestSubmit();
  }
});

$("#retry-button").addEventListener("click", () => {
  if (state.repoUrl) runScan(state.repoUrl);
});
elements.aiButton.addEventListener("click", generateAIReview);
$("#download-button").addEventListener("click", downloadReport);
$("#print-button").addEventListener("click", () => window.print());

state.recent = getRecent();
renderRecent();
loadHealth();
