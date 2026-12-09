import { api } from "../api.js";
import { escapeHtml } from "../ui.js";

const VIEW_ID = "view-api-docs";
const TICK = String.fromCharCode(96);
const FENCE = TICK.repeat(3);

function renderInline(source) {
  const tokens = [];
  const hold = html => {
    const index = tokens.push(html) - 1;
    return "__MD_TOKEN_" + index + "__";
  };

  let html = escapeHtml(source);
  const inlineCode = new RegExp(TICK + "([^" + TICK + "]+)" + TICK, "g");
  html = html.replace(inlineCode, (_, code) => hold("<code>" + code + "</code>"));
  html = html.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_, label, url) => {
    const external = /^https?:\/\//i.test(url);
    const href = external || /^\//.test(url) ? escapeHtml(url) : "#";
    const attrs = external ? ' target="_blank" rel="noopener noreferrer"' : "";
    return hold('<a href="' + href + '"' + attrs + ">" + label + "</a>");
  });
  html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  html = html.replace(/~~([^~]+)~~/g, "<del>$1</del>");
  return html.replace(/__MD_TOKEN_(\d+)__/g, (_, index) => tokens[Number(index)] || "");
}

function splitTableRow(line) {
  let value = line.trim();
  if (value.startsWith("|")) value = value.slice(1);
  if (value.endsWith("|")) value = value.slice(0, -1);
  return value.split("|").map(cell => cell.trim());
}

function isTableDivider(line) {
  const cells = splitTableRow(line);
  return cells.length > 0 && cells.every(cell => /^:?-{3,}:?$/.test(cell));
}

function renderMarkdown(markdown) {
  const input = markdown.replace(/\r\n?/g, "\n");
  const lines = input.split("\n");
  const output = [];
  const headings = [];
  const fencePattern = new RegExp("^\\s*(" + FENCE + "|~~~)\\s*([^\\s]*)?.*$");
  let paragraph = [];
  let list = null;
  let firstHeadingSkipped = false;

  const flushParagraph = () => {
    if (!paragraph.length) return;
    output.push("<p>" + renderInline(paragraph.join(" ")) + "</p>");
    paragraph = [];
  };

  const flushList = () => {
    if (!list?.items.length) {
      list = null;
      return;
    }
    const tag = list.type === "ol" ? "ol" : "ul";
    const items = list.items.map(item => "<li>" + renderInline(item) + "</li>").join("");
    output.push("<" + tag + ">" + items + "</" + tag + ">");
    list = null;
  };

  const flushBlocks = () => {
    flushParagraph();
    flushList();
  };

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    const fence = line.match(fencePattern);

    if (fence) {
      flushBlocks();
      const marker = fence[1];
      const language = (fence[2] || "text").replace(/[^a-z0-9_+-]/gi, "") || "text";
      const code = [];
      index += 1;
      while (index < lines.length && !lines[index].trim().startsWith(marker)) {
        code.push(lines[index]);
        index += 1;
      }
      output.push([
        '<div class="api-code">',
        '<div class="api-code-head">',
        "<span>" + escapeHtml(language) + "</span>",
        '<button type="button" data-copy-code>复制</button>',
        "</div>",
        "<pre><code>" + escapeHtml(code.join("\n")) + "</code></pre>",
        "</div>",
      ].join(""));
      continue;
    }

    if (!line.trim()) {
      flushBlocks();
      continue;
    }

    const heading = line.match(/^(#{1,6})\s+(.+?)\s*#*\s*$/);
    if (heading) {
      flushBlocks();
      const level = heading[1].length;
      if (level === 1 && !firstHeadingSkipped) {
        firstHeadingSkipped = true;
        continue;
      }
      const text = heading[2].split(TICK).join("").trim();
      const id = "api-doc-section-" + (headings.length + 1);
      headings.push({ id, text, level });
      const tag = "h" + level;
      output.push("<" + tag + ' id="' + id + '">' + renderInline(text) + "</" + tag + ">");
      continue;
    }

    if (line.includes("|") && index + 1 < lines.length && isTableDivider(lines[index + 1])) {
      flushBlocks();
      const headers = splitTableRow(line);
      const rows = [];
      index += 2;
      while (index < lines.length && lines[index].includes("|") && lines[index].trim()) {
        rows.push(splitTableRow(lines[index]));
        index += 1;
      }
      index -= 1;
      const headerHtml = headers.map(cell => "<th>" + renderInline(cell) + "</th>").join("");
      const bodyHtml = rows.map(row => {
        const cells = headers.map((_, cellIndex) => "<td>" + renderInline(row[cellIndex] || "") + "</td>").join("");
        return "<tr>" + cells + "</tr>";
      }).join("");
      output.push([
        '<div class="api-table-wrap">',
        '<table class="api-table">',
        "<thead><tr>" + headerHtml + "</tr></thead>",
        "<tbody>" + bodyHtml + "</tbody>",
        "</table>",
        "</div>",
      ].join(""));
      continue;
    }

    const unordered = line.match(/^\s*[-*]\s+(.+)$/);
    const ordered = line.match(/^\s*\d+\.\s+(.+)$/);
    if (unordered || ordered) {
      flushParagraph();
      const type = ordered ? "ol" : "ul";
      if (list && list.type !== type) flushList();
      if (!list) list = { type, items: [] };
      list.items.push((unordered || ordered)[1]);
      continue;
    }

    if (line.startsWith("> ")) {
      flushBlocks();
      const quote = [];
      while (index < lines.length && lines[index].startsWith("> ")) {
        quote.push(lines[index].slice(2));
        index += 1;
      }
      index -= 1;
      output.push("<blockquote>" + renderInline(quote.join(" ")) + "</blockquote>");
      continue;
    }

    if (/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(line)) {
      flushBlocks();
      output.push("<hr>");
      continue;
    }

    paragraph.push(line.trim());
  }

  flushBlocks();
  return { html: output.join("\n"), headings };
}

function formatUpdatedAt(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "更新时间未知";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

function fallbackCopy(text) {
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.position = "fixed";
  area.style.opacity = "0";
  document.body.append(area);
  area.select();
  const copied = document.execCommand("copy");
  area.remove();
  return copied;
}

export function initApiDocs() {
  const content = document.querySelector('[data-role="api-docs-content"]');
  const toc = document.querySelector('[data-role="api-docs-toc"]');
  const search = document.querySelector('[data-role="api-docs-search"]');
  const count = document.querySelector('[data-role="api-docs-count"]');
  const updated = document.querySelector('[data-role="api-docs-updated"]');
  const status = document.querySelector('[data-role="api-docs-status"]');
  let loading = null;
  let loaded = false;

  if (!content || !toc) return;

  const showError = message => {
    content.innerHTML = [
      '<div class="api-docs-message" data-tone="error">',
      "<strong>文档加载失败</strong>",
      "<p>" + escapeHtml(message) + "</p>",
      '<button class="btn btn-ghost" type="button" data-role="api-docs-retry">重新加载</button>',
      "</div>",
    ].join("");
    toc.innerHTML = '<p class="api-docs-toc-empty">目录暂不可用</p>';
    if (status) status.textContent = message;
    if (count) count.textContent = "—";
  };

  const bindToc = () => {
    toc.querySelectorAll("[data-doc-target]").forEach(button => {
      button.addEventListener("click", () => {
        const target = document.getElementById(button.dataset.docTarget);
        if (!target) return;
        toc.querySelectorAll("[data-doc-target]").forEach(item => item.classList.remove("active"));
        button.classList.add("active");
        target.scrollIntoView({
          behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
          block: "start",
        });
      });
    });
  };

  const filterToc = () => {
    const query = search?.value.trim().toLowerCase() || "";
    let visible = 0;
    toc.querySelectorAll("[data-doc-target]").forEach(button => {
      const matched = !query || button.textContent.toLowerCase().includes(query);
      button.hidden = !matched;
      if (matched) visible += 1;
    });
    const empty = toc.querySelector("[data-role='api-docs-no-results']");
    if (empty) empty.hidden = visible > 0;
  };

  const load = () => {
    if (loaded) return Promise.resolve();
    if (loading) return loading;
    content.innerHTML = [
      '<div class="api-docs-message api-docs-loading">',
      '<span class="api-docs-loading-mark" aria-hidden="true"><i></i><i></i><i></i></span>',
      "<strong>正在读取接口文档</strong>",
      "<p>内容来自 docs/API.md</p>",
      "</div>",
    ].join("");
    toc.innerHTML = '<p class="api-docs-toc-empty">正在生成目录…</p>';
    if (status) status.textContent = "正在加载…";

    loading = api.docs()
      .then(data => {
        const rendered = renderMarkdown(String(data?.markdown || ""));
        content.innerHTML = rendered.html || '<p class="api-docs-toc-empty">文档内容为空。</p>';
        const links = rendered.headings.map(heading => [
          '<button class="api-doc-toc-link level-' + heading.level + '" type="button" data-doc-target="' + escapeHtml(heading.id) + '">',
          escapeHtml(heading.text),
          "</button>",
        ].join("")).join("");
        toc.innerHTML = links + '<p class="api-docs-toc-empty" data-role="api-docs-no-results" hidden>没有匹配的章节</p>';
        if (count) count.textContent = rendered.headings.length + " 节";
        if (updated) updated.textContent = formatUpdatedAt(data?.updated_at);
        if (status) status.textContent = "文档已就绪";
        if (search) search.disabled = false;
        loaded = true;
        bindToc();
        filterToc();
      })
      .catch(error => {
        showError(error?.message || "无法读取接口文档");
      })
      .finally(() => {
        loading = null;
      });
    return loading;
  };

  search?.addEventListener("input", filterToc);
  document.addEventListener("click", async event => {
    const retry = event.target.closest("[data-role='api-docs-retry']");
    if (retry) {
      loaded = false;
      load();
      return;
    }

    const button = event.target.closest("[data-copy-code]");
    if (!button) return;
    const code = button.closest(".api-code")?.querySelector("code")?.textContent || "";
    try {
      if (navigator.clipboard?.writeText) await navigator.clipboard.writeText(code);
      else if (!fallbackCopy(code)) throw new Error("copy failed");
      button.textContent = "已复制";
    } catch {
      button.textContent = "复制失败";
    }
    window.setTimeout(() => {
      button.textContent = "复制";
    }, 1400);
  });

  window.addEventListener("view:changed", event => {
    if (event.detail?.viewId === VIEW_ID) load();
  });

  if (window.location.hash === "#" + VIEW_ID) load();
}
