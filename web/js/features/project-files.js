import { api } from "../api.js";
import { $, setStatus } from "../ui.js";

const VIEW_ID = "view-project-files";
const SVG_NS = "http://www.w3.org/2000/svg";
const state = {
  loaded: false,
  loading: false,
  nodes: new Map(),
  requestId: 0,
};

let elements = {};

function icon(id) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("aria-hidden", "true");
  const use = document.createElementNS(SVG_NS, "use");
  use.setAttribute("href", `#${id}`);
  svg.append(use);
  return svg;
}

function formatBytes(value) {
  const bytes = Number(value) || 0;
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

function formatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString("zh-CN", { hour12: false });
}

function setEmptyMessage(title, detail) {
  if (!elements.previewEmpty) return;
  const heading = elements.previewEmpty.querySelector("strong");
  const paragraph = elements.previewEmpty.querySelector("p");
  if (heading) heading.textContent = title;
  if (paragraph) paragraph.textContent = detail;
  elements.previewEmpty.hidden = false;
}

function setSelected(path) {
  elements.tree?.querySelectorAll(".project-tree-file[data-path]").forEach(button => {
    const active = button.dataset.path === path;
    button.classList.toggle("selected", active);
    if (active) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  });
}

function makeFileButton(node, depth) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "project-tree-file";
  button.dataset.path = node.path;
  button.style.setProperty("--tree-depth", String(depth));
  button.title = node.previewable ? node.path : `${node.path}（不可预览）`;
  button.append(icon("icon-file"));

  const label = document.createElement("span");
  label.className = "project-tree-name";
  label.textContent = node.name;
  button.append(label);

  if (!node.previewable) {
    const badge = document.createElement("span");
    badge.className = "project-tree-badge";
    badge.textContent = "不可预览";
    button.append(badge);
    button.disabled = true;
  } else {
    state.nodes.set(node.path, node);
    button.addEventListener("click", () => loadFile(node.path, { scroll: true }));
  }
  return button;
}

function makeDirectory(node, depth) {
  if (node.excluded) {
    const terminal = document.createElement("div");
    terminal.className = "project-tree-terminal";
    terminal.style.setProperty("--tree-depth", String(depth));
    terminal.title = node.reason || "运行时目录不展开";
    terminal.append(icon("icon-folder"));
    const label = document.createElement("span");
    label.className = "project-tree-name";
    label.textContent = node.name;
    terminal.append(label);
    const badge = document.createElement("span");
    badge.className = "project-tree-badge";
    badge.textContent = "运行时";
    terminal.append(badge);
    return terminal;
  }

  const details = document.createElement("details");
  details.className = "project-tree-directory";
  details.open = depth === 0;

  const summary = document.createElement("summary");
  summary.style.setProperty("--tree-depth", String(depth));
  const marker = document.createElement("span");
  marker.className = "project-tree-chevron";
  marker.setAttribute("aria-hidden", "true");
  summary.append(marker, icon("icon-folder"));
  const label = document.createElement("span");
  label.className = "project-tree-name";
  label.textContent = node.name;
  summary.append(label);

  const count = document.createElement("span");
  count.className = "project-tree-count-inline";
  count.textContent = String(node.children?.length || 0);
  summary.append(count);

  const body = document.createElement("div");
  body.className = "project-tree-children";
  (node.children || []).forEach(child => {
    body.append(child.type === "directory" ? makeDirectory(child, depth + 1) : makeFileButton(child, depth + 1));
  });
  details.append(summary, body);
  return details;
}

function renderTree(payload) {
  const root = payload.tree;
  state.nodes.clear();
  elements.tree.replaceChildren();
  (root.children || []).forEach(node => {
    elements.tree.append(node.type === "directory" ? makeDirectory(node, 0) : makeFileButton(node, 0));
  });

  const projectName = payload.project?.root || root.name;
  const total = (payload.file_count || 0) + (payload.directory_count || 0);
  if (elements.root) elements.root.textContent = projectName;
  if (elements.fileCount) elements.fileCount.textContent = `${payload.file_count || 0} 个文件`;
  if (elements.count) elements.count.textContent = `${total} 项`;
  if (elements.treeNote) {
    elements.treeNote.textContent = payload.truncated
      ? "项目文件较多，当前目录树已按上限截断。"
      : "模型、音频库、声音锚点和输出目录只显示位置，不展开内容。";
  }

  const preferred = state.nodes.get("README.md") || state.nodes.values().next().value;
  if (preferred) loadFile(preferred.path);
}

async function loadFile(path, { scroll = false } = {}) {
  const requestId = ++state.requestId;
  setSelected(path);
  setStatus(elements.status, "正在读取文件…");
  if (elements.copy) elements.copy.disabled = true;
  if (elements.fileName) elements.fileName.textContent = "正在读取…";
  if (elements.filePath) elements.filePath.textContent = path;
  if (elements.fileMeta) elements.fileMeta.textContent = "";
  if (elements.code) elements.code.hidden = true;
  setEmptyMessage("正在读取文件", path);

  try {
    const file = await api.projectFile(path);
    if (requestId !== state.requestId) return;

    if (elements.code) {
      const code = elements.code.querySelector("code");
      if (code) code.textContent = file.content;
      elements.code.hidden = false;
    }
    if (elements.previewEmpty) elements.previewEmpty.hidden = true;
    if (elements.fileName) elements.fileName.textContent = file.name;
    if (elements.filePath) elements.filePath.textContent = file.path;
    if (elements.fileMeta) {
      elements.fileMeta.textContent = `${file.language} · ${file.line_count} 行 · ${formatBytes(file.size)}`;
      elements.fileMeta.title = `更新于 ${formatDate(file.updated_at)}`;
    }
    if (elements.copy) elements.copy.disabled = false;
    setStatus(
      elements.status,
      file.truncated ? "文件较大，当前只展示前 512 KB。" : "",
      file.truncated ? "error" : "neutral",
    );

    if (scroll && window.matchMedia("(max-width: 860px)").matches) {
      const behavior = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";
      elements.preview?.scrollIntoView({ behavior, block: "start" });
    }
  } catch (error) {
    if (requestId !== state.requestId) return;
    if (elements.code) elements.code.hidden = true;
    if (elements.fileName) elements.fileName.textContent = "无法预览";
    if (elements.fileMeta) elements.fileMeta.textContent = "";
    setEmptyMessage("无法读取文件", path);
    setStatus(elements.status, error.message, "error");
  }
}

async function loadTree() {
  if (state.loading) return;
  state.loading = true;
  setStatus(elements.status, "");
  try {
    const payload = await api.projectTree();
    renderTree(payload);
    state.loaded = true;
  } catch (error) {
    state.loaded = false;
    elements.tree.replaceChildren();
    const message = document.createElement("div");
    message.className = "project-browser-message";
    const title = document.createElement("strong");
    title.textContent = "目录读取失败";
    const detail = document.createElement("p");
    detail.textContent = error.message;
    message.append(title, detail);
    elements.tree.append(message);
    setStatus(elements.status, error.message, "error");
  } finally {
    state.loading = false;
  }
}

async function copyContent() {
  const content = elements.code?.querySelector("code")?.textContent || "";
  if (!content) return;
  try {
    await navigator.clipboard.writeText(content);
  } catch {
    const textarea = document.createElement("textarea");
    textarea.value = content;
    textarea.setAttribute("readonly", "");
    textarea.style.position = "fixed";
    textarea.style.opacity = "0";
    document.body.append(textarea);
    textarea.select();
    document.execCommand("copy");
    textarea.remove();
  }
  setStatus(elements.status, "文件内容已复制。", "success");
  window.setTimeout(() => setStatus(elements.status, ""), 1800);
}

export function initProjectFiles() {
  const view = document.getElementById(VIEW_ID);
  if (!view) return;
  elements = {
    view,
    tree: $('[data-role="project-tree"]', view),
    treeNote: $(".project-tree-note", view),
    count: $('[data-role="project-count"]', view),
    root: $('[data-role="project-root"]', view),
    fileCount: $('[data-role="project-file-count"]', view),
    preview: $(".project-preview", view),
    previewEmpty: $('[data-role="project-preview-empty"]', view),
    fileName: $('[data-role="project-file-name"]', view),
    filePath: $('[data-role="project-file-path"]', view),
    fileMeta: $('[data-role="project-file-meta"]', view),
    code: $('[data-role="project-code"]', view),
    copy: $('[data-role="project-copy"]', view),
    status: $('[data-role="project-status"]', view),
  };

  elements.copy?.addEventListener("click", copyContent);
  window.addEventListener("view:changed", event => {
    if (event.detail?.viewId === VIEW_ID && !state.loaded) loadTree();
  });
  if (!view.hidden && !state.loaded) loadTree();
}