const state = {
  papers: [],
  dayGroups: [],
  translationEnabled: false,
  loading: false,
  availableDays: [],
  mode: "recent",
};

const dataPaths = {
  manifest: "./data/manifest.json",
  recent: "./data/recent.json",
  byDate: (date) => `./data/by-date/${date}.json`,
};

const dom = {
  dateInput: document.querySelector("#date-input"),
  refreshButton: document.querySelector("#refresh-button"),
  translateAllButton: document.querySelector("#translate-all-button"),
  translationHint: document.querySelector("#translation-hint"),
  totalCount: document.querySelector("#total-count"),
  soundCount: document.querySelector("#sound-count"),
  asCount: document.querySelector("#as-count"),
  timezoneValue: document.querySelector("#timezone-value"),
  resultTitle: document.querySelector("#result-title"),
  resultSubtitle: document.querySelector("#result-subtitle"),
  statusText: document.querySelector("#status-text"),
  debugPanel: document.querySelector("#debug-panel"),
  papersContainer: document.querySelector("#papers-container"),
  paperTemplate: document.querySelector("#paper-template"),
  dayGroupTemplate: document.querySelector("#day-group-template"),
};

function setStatus(message, isError = false) {
  dom.statusText.textContent = message;
  dom.statusText.classList.toggle("error-text", isError);
}

function escapeHtml(text) {
  return text
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function formatDateTime(value) {
  const date = new Date(value);
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function createPaperCard(paper) {
  const node = dom.paperTemplate.content.cloneNode(true);
  const card = node.querySelector(".paper-card");
  const meta = node.querySelector(".paper-meta");
  const link = node.querySelector(".paper-link");
  const title = node.querySelector(".paper-title");
  const authors = node.querySelector(".paper-authors");
  const tags = node.querySelector(".tag-list");
  const summary = node.querySelector(".paper-summary");
  const translationBlock = node.querySelector(".translation-block");
  const translationText = node.querySelector(".paper-translation");
  const translateButton = node.querySelector(".inline-button");

  card.dataset.paperId = paper.id;
  const timeText = paper.listing_day
    ? `${paper.id} · 列表日期 ${paper.listing_day}`
    : paper.updated_at
      ? `${paper.id} · 更新于 ${formatDateTime(paper.updated_at)}`
      : paper.id;
  meta.textContent = timeText;
  link.href = paper.url;
  title.innerHTML = escapeHtml(paper.title);
  authors.textContent = paper.authors.join(", ");
  summary.textContent = paper.summary;

  paper.categories.forEach((category) => {
    const tag = document.createElement("span");
    tag.className = "paper-tag";
    tag.textContent = category;
    tags.appendChild(tag);
  });

  if (state.translationEnabled) {
    translationBlock.classList.remove("hidden");
    if (paper.translation) {
      translationText.textContent = paper.translation;
      translateButton.textContent = "重新翻译";
    }
    translateButton.addEventListener("click", () => translatePapers([paper.id]));
  }

  return node;
}

function renderPapers() {
  dom.papersContainer.innerHTML = "";
  const totalPaperCount =
    state.mode === "recent"
      ? state.dayGroups.reduce((sum, group) => sum + group.papers.length, 0)
      : state.papers.length;

  if (totalPaperCount === 0) {
    const availableDays = state.availableDays?.length
      ? `最近检测到有更新的日期：${state.availableDays.join("、")}`
      : "最近列表里没有可用日期信息。";
    dom.papersContainer.innerHTML = `
      <article class="empty-state">
        <h3>这一天没有匹配到新论文</h3>
        <p>${availableDays}</p>
      </article>
    `;
    return;
  }

  const fragment = document.createDocumentFragment();

  if (state.mode === "recent") {
    state.dayGroups.forEach((group) => {
      const groupNode = dom.dayGroupTemplate.content.cloneNode(true);
      groupNode.querySelector(".day-group-title").textContent = `${group.date} 的新论文`;
      groupNode.querySelector(".day-group-meta").textContent =
        `${group.papers.length} 篇 · Sound ${group.counts["cs.SD"] ?? 0} · Audio and Speech Processing ${group.counts["eess.AS"] ?? 0}`;
      const groupContainer = groupNode.querySelector(".day-group-papers");
      group.papers.forEach((paper) => {
        groupContainer.appendChild(createPaperCard(paper));
      });
      fragment.appendChild(groupNode);
    });
  } else {
    state.papers.forEach((paper) => {
      fragment.appendChild(createPaperCard(paper));
    });
  }

  dom.papersContainer.appendChild(fragment);
}

function renderDebug(data) {
  if (!data?.debug || state.mode === "recent" || state.papers.length > 0) {
    dom.debugPanel.classList.add("hidden");
    dom.debugPanel.innerHTML = "";
    return;
  }

  const categoryRows = Object.entries(data.debug.categories || {})
    .map(([category, value]) => {
      return `
        <li>
          <strong>${escapeHtml(category)}</strong>:
          matched=${escapeHtml(String(value.matched_count ?? 0))}
          sample=${escapeHtml((value.sample_ids || []).join(", ") || "-")}
          headings=${escapeHtml((value.heading_samples || []).join(" | ") || "-")}
        </li>
      `;
    })
    .join("");

  dom.debugPanel.innerHTML = `
    <h3>调试信息</h3>
    <p>当前返回 0 篇论文。下面是服务端抓取阶段的摘要信息。</p>
    <p>source=${escapeHtml(data.source || "-")} requested_day=${escapeHtml(data.debug.requested_day || "-")}</p>
    <ul>${categoryRows || "<li>没有分类调试信息</li>"}</ul>
  `;
  dom.debugPanel.classList.remove("hidden");
}

function updateSummary(data) {
  dom.timezoneValue.textContent = data.timezone;
  state.translationEnabled = Boolean(data.translation_enabled);

  if (state.mode === "recent") {
    const total = state.dayGroups.reduce((sum, group) => sum + group.papers.length, 0);
    const sound = state.dayGroups.reduce((sum, group) => sum + (group.counts["cs.SD"] ?? 0), 0);
    const as = state.dayGroups.reduce((sum, group) => sum + (group.counts["eess.AS"] ?? 0), 0);
    dom.totalCount.textContent = String(total);
    dom.soundCount.textContent = String(sound);
    dom.asCount.textContent = String(as);
    dom.resultTitle.textContent = `最近 ${state.dayGroups.length} 个更新日`;
    dom.resultSubtitle.textContent = "进入页面时自动加载最近有更新的 5 天，按日期分组显示。";
    state.availableDays = state.dayGroups.map((group) => group.date);
    renderDebug(null);
  } else {
    dom.totalCount.textContent = String(data.papers.length);
    dom.soundCount.textContent = String(data.counts["cs.SD"] ?? 0);
    dom.asCount.textContent = String(data.counts["eess.AS"] ?? 0);
    dom.resultTitle.textContent = `${data.date} 的新论文`;
    dom.resultSubtitle.textContent =
      data.source === "recent"
        ? `按 arXiv recent/pastweek 列表匹配该日期；跨列表论文已自动去重。`
        : `该日期超出 recent 范围，当前使用搜索接口回退匹配，结果可能不完整。`;
    state.availableDays = data.debug?.available_days || [];
    renderDebug(data);
  }

  dom.translationHint.textContent = state.translationEnabled
    ? "已检测到翻译配置，可以点击“翻译全部摘要”或在单篇论文上单独翻译。"
    : "未配置翻译服务时，页面仍会正常显示英文摘要。";
  const translateCount =
    state.mode === "recent"
      ? state.dayGroups.reduce((sum, group) => sum + group.papers.length, 0)
      : state.papers.length;
  dom.translateAllButton.disabled = !state.translationEnabled || translateCount === 0;
}

async function fetchPapers() {
  if (state.loading) return;
  state.loading = true;
  setStatus("正在拉取 arXiv 数据...");
  dom.refreshButton.disabled = true;
  dom.translateAllButton.disabled = true;

  try {
    const response = await fetch(dataPaths.byDate(dom.dateInput.value));
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "加载失败");
    }
    state.mode = "single";
    state.dayGroups = [];
    state.papers = data.papers.map((paper) => ({ ...paper, translation: "" }));
    updateSummary(data);
    renderPapers();
    setStatus(`已加载 ${data.papers.length} 篇论文。`);
  } catch (error) {
    setStatus("该日期暂无静态数据，请先选最近 14 天内的日期。", true);
    dom.papersContainer.innerHTML = `
      <article class="empty-state">
        <h3>数据加载失败</h3>
        <p>当前静态站点只保留最近 14 天的按日数据。你也可以直接看首页默认的最近更新列表。</p>
      </article>
    `;
  } finally {
    state.loading = false;
    dom.refreshButton.disabled = false;
    dom.translateAllButton.disabled = !state.translationEnabled || state.papers.length === 0;
  }
}

async function fetchRecentWindow() {
  if (state.loading) return;
  state.loading = true;
  setStatus("正在拉取最近更新...");
  dom.refreshButton.disabled = true;
  dom.translateAllButton.disabled = true;

  try {
    const response = await fetch(dataPaths.recent);
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "加载失败");
    }
    state.mode = "recent";
    state.papers = [];
    state.dayGroups = data.days.map((group) => ({
      ...group,
      papers: group.papers.map((paper) => ({ ...paper, translation: "" })),
    }));
    updateSummary(data);
    renderPapers();
    const total = state.dayGroups.reduce((sum, group) => sum + group.papers.length, 0);
    setStatus(`已加载最近 ${state.dayGroups.length} 个更新日，共 ${total} 篇论文。`);
  } catch (error) {
    setStatus(error.message || "加载失败", true);
    dom.papersContainer.innerHTML = `
      <article class="empty-state">
        <h3>数据加载失败</h3>
        <p>${escapeHtml(error.message || "未知错误")}</p>
      </article>
    `;
  } finally {
    state.loading = false;
    dom.refreshButton.disabled = false;
    const translateCount =
      state.mode === "recent"
        ? state.dayGroups.reduce((sum, group) => sum + group.papers.length, 0)
        : state.papers.length;
    dom.translateAllButton.disabled = !state.translationEnabled || translateCount === 0;
  }
}

async function translatePapers(ids) {
  setStatus("GitHub Pages 版本不提供在线翻译；如需翻译，需要接入你自己的翻译服务。", true);
  return;

  const allPapers =
    state.mode === "recent"
      ? state.dayGroups.flatMap((group) => group.papers)
      : state.papers;
  const items = allPapers
    .filter((paper) => ids.includes(paper.id))
    .map((paper) => ({ id: paper.id, text: paper.summary }));

  if (items.length === 0) return;

  setStatus(`正在翻译 ${items.length} 篇摘要...`);
  dom.translateAllButton.disabled = true;

  try {
    const response = await fetch("/api/translate", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ items }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.error || "翻译失败");
    }

    if (state.mode === "recent") {
      state.dayGroups = state.dayGroups.map((group) => ({
        ...group,
        papers: group.papers.map((paper) => ({
          ...paper,
          translation: data.translations[paper.id] || paper.translation,
        })),
      }));
    } else {
      state.papers = state.papers.map((paper) => ({
        ...paper,
        translation: data.translations[paper.id] || paper.translation,
      }));
    }
    renderPapers();
    setStatus(`已完成 ${Object.keys(data.translations).length} 篇摘要翻译。`);
  } catch (error) {
    setStatus(error.message || "翻译失败", true);
  } finally {
    dom.translateAllButton.disabled = !state.translationEnabled || state.papers.length === 0;
  }
}

function init() {
  const today = new Date();
  const local = new Date(today.getTime() - today.getTimezoneOffset() * 60000);
  dom.dateInput.value = local.toISOString().slice(0, 10);
  dom.refreshButton.addEventListener("click", fetchPapers);
  dom.translateAllButton.addEventListener("click", () => {
    const ids =
      state.mode === "recent"
        ? state.dayGroups.flatMap((group) => group.papers.map((paper) => paper.id))
        : state.papers.map((paper) => paper.id);
    translatePapers(ids);
  });
  fetchRecentWindow();
}

init();
