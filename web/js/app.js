import { api } from "./api.js";
import { $, $$, fillSelect, LANGUAGE_LABELS, setStatus, SPEAKER_LABELS } from "./ui.js";
import { initApiDocs } from "./features/api-docs.js";
import { initGenerators } from "./features/generators.js";
import { initCloneLibraryPicker } from "./features/clone-library.js";
import { initCreateVoice } from "./features/create-voice.js?v=20261120-2";
import { initDoubao } from "./features/doubao.js";
import { initLibrary } from "./features/library.js";
import { initProjectFiles } from "./features/project-files.js";
import { initServiceControl } from "./features/service-control.js";
import { initStream } from "./features/stream.js";
import { initTheme } from "./features/theme.js";


const DEFAULT_VIEW = "view-create";
const PRODUCT_NAME = "声笺";

function initNavigation() {
  const menuItems = $$(".menu-item");
  const views = $$(".view");
  const workspaceTitle = $('[data-role="workspace-title"]');

  const activate = (viewId, updateHash = true) => {
    const target = document.getElementById(viewId);
    if (!target) return false;
    views.forEach(view => {
      const active = view === target;
      view.classList.toggle("active", active);
      view.hidden = !active;
    });
    let activeTitle = "";
    menuItems.forEach(item => {
      const active = item.dataset.view === viewId;
      if (active) activeTitle = item.dataset.title || item.textContent.trim();
      item.classList.toggle("active", active);
      if (active) item.setAttribute("aria-current", "page");
      else item.removeAttribute("aria-current");
    });
    if (workspaceTitle) workspaceTitle.textContent = activeTitle;
    if (activeTitle) document.title = `${activeTitle} · ${PRODUCT_NAME}`;
    window.dispatchEvent(new CustomEvent("view:changed", { detail: { viewId } }));
    if (updateHash && window.location.hash !== `#${viewId}`) {
      history.replaceState(null, "", `#${viewId}`);
    }
    return true;
  };

  menuItems.forEach(item => {
    item.addEventListener("click", () => activate(item.dataset.view));
  });
  window.addEventListener("hashchange", () => {
    const viewId = window.location.hash.slice(1);
    if (!activate(viewId, false)) activate(DEFAULT_VIEW);
  });

  const initial = window.location.hash.slice(1);
  if (!activate(initial, false)) activate(DEFAULT_VIEW, false);
  window.requestAnimationFrame(() => window.scrollTo(0, 0));
}

async function loadMetadata() {
  try {
    const [speakerData, languageData] = await Promise.all([
      api.speakers(),
      api.languages(),
    ]);
    const speakers = Array.isArray(speakerData?.speakers) ? speakerData.speakers : [];
    const languages = Array.isArray(languageData?.languages) ? languageData.languages : [];
    $$('[data-meta="speakers"]').forEach(select =>
      fillSelect(select, speakers, "natural_female", SPEAKER_LABELS),
    );
    $$('[data-meta="languages"]').forEach(select =>
      fillSelect(select, languages, "Auto", LANGUAGE_LABELS),
    );
  } catch (error) {
    $$('[data-role$="status"], [data-role="stream-status"], [data-role="library-status"]')
      .forEach(element => setStatus(element, error.message, "error"));
  }
}

function initHealth() {
  const status = $('[data-role="service-status"]');
  const dot = $('[data-role="service-dot"]');
  const label = $('[data-role="service-label"]');

  const refresh = async () => {
    try {
      await api.health();
      dot?.classList.remove("pending", "offline");
      label.textContent = "服务在线";
      status?.setAttribute("title", "FastAPI 服务连接正常");
    } catch {
      dot?.classList.remove("pending");
      dot?.classList.add("offline");
      label.textContent = "服务离线";
      status?.setAttribute("title", "无法连接 FastAPI 服务");
    }
  };

  refresh();
  window.setInterval(refresh, 30_000);
}

function bootstrap() {
  initTheme();
  initNavigation();
  initCreateVoice();
  initGenerators();
  initCloneLibraryPicker();
  initStream();
  initDoubao();
  initLibrary();
  initProjectFiles();
  initServiceControl();
  initApiDocs();
  initHealth();
  loadMetadata();
}

bootstrap();

