import { api } from "../api.js";
import {
  $,
  MODE_LABELS,
  escapeHtml,
  formatDuration,
  setStatus,
} from "../ui.js";

export function initCloneLibraryPicker() {
  const els = {
    panel: $('[data-role="clone-library-picker"]'),
    query: $('[data-role="clone-picker-query"]'),
    list: $('[data-role="clone-picker-list"]'),
    empty: $('[data-role="clone-picker-empty"]'),
    status: $('[data-role="clone-picker-status"]'),
    refresh: $('[data-role="clone-picker-refresh"]'),
    prev: $('[data-role="clone-picker-prev"]'),
    next: $('[data-role="clone-picker-next"]'),
    refId: $('[data-role="clone-ref-id"]'),
    file: $('#clone-ref'),
    uploadBox: $('[data-role="clone-upload-box"]'),
    uploadTitle: $('[data-role="clone-upload-title"]'),
    uploadNote: $('[data-role="clone-upload-note"]'),
    selected: $('[data-role="clone-selected-source"]'),
    selectedName: $('[data-role="clone-selected-name"]'),
    selectedClear: $('[data-role="clone-selected-clear"]'),
  };
  if (!els.panel || !els.list || !els.refId || !els.file) return;

  const pageSize = 5;
  const previewAudio = new Audio();
  previewAudio.preload = "none";

  let page = 1;
  let total = 0;
  let requestVersion = 0;
  let loaded = false;
  let selectedRecord = null;
  let previewId = null;
  let searchTimer = null;

  const resetUploadCopy = () => {
    els.uploadBox?.classList.remove("has-library-source", "has-file-source");
    if (els.uploadTitle) els.uploadTitle.textContent = "选择或拖入音频";
    if (els.uploadNote) els.uploadNote.textContent = "WAV / MP3 / M4A，建议 3 秒以上";
  };

  const showLibrarySelection = record => {
    selectedRecord = record;
    els.refId.value = record.id;
    els.refId.dataset.name = record.name || "";
    els.file.value = "";
    els.uploadBox?.classList.remove("has-file-source");
    els.uploadBox?.classList.add("has-library-source");
    if (els.uploadTitle) els.uploadTitle.textContent = "已选择音频库素材";
    if (els.uploadNote) els.uploadNote.textContent = "点击此处可改用本地上传";
    if (els.selectedName) els.selectedName.textContent = record.name || "未命名音频";
    if (els.selected) els.selected.hidden = false;
    syncSelection();
  };

  const clearLibrarySelection = ({ clearFile = true } = {}) => {
    selectedRecord = null;
    els.refId.value = "";
    delete els.refId.dataset.name;
    if (clearFile) els.file.value = "";
    if (els.selected) els.selected.hidden = true;
    const file = els.file.files?.[0];
    if (file) {
      els.uploadBox?.classList.add("has-file-source");
      if (els.uploadTitle) els.uploadTitle.textContent = file.name;
      if (els.uploadNote) els.uploadNote.textContent = "本地上传 · 点击可重新选择";
    } else {
      resetUploadCopy();
    }
    syncSelection();
  };

  const updatePreviewButtons = () => {
    els.list.querySelectorAll('[data-action="preview"]').forEach(button => {
      const playing = button.dataset.id === previewId && !previewAudio.paused;
      button.classList.toggle("is-playing", playing);
      button.setAttribute("aria-label", playing ? "暂停试听" : "试听音频");
      button.querySelector("use")?.setAttribute("href", playing ? "#icon-pause" : "#icon-play");
    });
  };

  const syncSelection = () => {
    const selectedId = els.refId.value;
    els.list.querySelectorAll(".clone-pick-row").forEach(row => {
      const active = row.dataset.id === selectedId;
      row.classList.toggle("is-selected", active);
      row.querySelector('[data-action="select"]')?.setAttribute("aria-pressed", String(active));
    });
  };

  const render = data => {
    total = Number(data.total) || 0;
    const items = Array.isArray(data.items) ? data.items : [];
    els.empty.hidden = items.length > 0;
    els.list.innerHTML = items.map(record => {
      const mode = MODE_LABELS[record.mode] || record.mode || "音频";
      const active = record.id === els.refId.value;
      return `
        <div class="clone-pick-row${active ? " is-selected" : ""}" data-id="${escapeHtml(record.id)}">
          <button class="clone-pick-select" type="button" data-action="select" data-id="${escapeHtml(record.id)}" aria-pressed="${active}" title="${escapeHtml(record.text || record.name)}">
            <strong>${escapeHtml(record.name || "未命名音频")}</strong>
            <small>${escapeHtml(mode)} · ${formatDuration(record.duration)}</small>
          </button>
          <button class="clone-pick-preview" type="button" data-action="preview" data-id="${escapeHtml(record.id)}" aria-label="试听音频">
            <svg aria-hidden="true"><use href="#icon-play"></use></svg>
          </button>
        </div>
      `;
    }).join("");
    els.status.textContent = `共 ${total} 条 · 第 ${data.page || page} 页`;
    els.prev.disabled = page <= 1;
    els.next.disabled = page * pageSize >= total;
    updatePreviewButtons();
  };

  const load = async () => {
    const version = ++requestVersion;
    loaded = true;
    setStatus(els.status, "加载中…", "working");
    els.list.setAttribute("aria-busy", "true");
    try {
      const data = await api.listAudio({
        query: els.query.value.trim(),
        page,
        pageSize,
      });
      if (version !== requestVersion) return;
      render(data);
      setStatus(els.status, "", "neutral");
    } catch (error) {
      if (version !== requestVersion) return;
      els.list.innerHTML = '<div class="clone-picker-placeholder">音频库读取失败</div>';
      els.empty.hidden = true;
      setStatus(els.status, error.message || "音频库加载失败", "error");
    } finally {
      if (version === requestVersion) els.list.removeAttribute("aria-busy");
    }
  };

  const selectRecord = id => {
    const record = els.list.querySelector(`.clone-pick-row[data-id="${CSS.escape(id)}"]`);
    if (!record) return;
    const name = record.querySelector("strong")?.textContent || "未命名音频";
    showLibrarySelection({ id, name });
  };

  const togglePreview = async id => {
    if (previewId === id && !previewAudio.paused) {
      previewAudio.pause();
      return;
    }
    previewId = id;
    previewAudio.src = api.audioUrl(id);
    previewAudio.load();
    updatePreviewButtons();
    try {
      await previewAudio.play();
    } catch (error) {
      setStatus(els.status, error.message || "音频试听失败", "error");
      previewId = null;
      updatePreviewButtons();
    }
  };

  previewAudio.addEventListener("play", updatePreviewButtons);
  previewAudio.addEventListener("pause", updatePreviewButtons);
  previewAudio.addEventListener("ended", updatePreviewButtons);
  previewAudio.addEventListener("error", () => {
    if (!previewId) return;
    setStatus(els.status, "音频加载失败", "error");
    previewId = null;
    updatePreviewButtons();
  });

  els.list.addEventListener("click", event => {
    const button = event.target.closest("button[data-action]");
    if (!button) return;
    const { action, id } = button.dataset;
    if (!id) return;
    if (action === "select") selectRecord(id);
    if (action === "preview") togglePreview(id);
  });

  els.selectedClear?.addEventListener("click", () => clearLibrarySelection());
  els.file.addEventListener("change", () => clearLibrarySelection({ clearFile: false }));
  els.refresh.addEventListener("click", () => {
    page = 1;
    load();
  });
  els.prev.addEventListener("click", () => {
    if (page <= 1) return;
    page -= 1;
    load();
  });
  els.next.addEventListener("click", () => {
    if (page * pageSize >= total) return;
    page += 1;
    load();
  });
  els.query.addEventListener("input", () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => {
      page = 1;
      load();
    }, 280);
  });
  els.query.addEventListener("keydown", event => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    window.clearTimeout(searchTimer);
    page = 1;
    load();
  });

  window.addEventListener("view:changed", event => {
    if (event.detail?.viewId !== "view-clone") {
      previewAudio.pause();
      return;
    }
    if (!loaded) load();
  });
  window.addEventListener("audio:changed", () => {
    if (!loaded) return;
    page = 1;
    load();
  });

  if (document.getElementById("view-clone")?.classList.contains("active")) load();
}
