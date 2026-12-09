import { api } from "../api.js";
import {
  $,
  escapeHtml,
  formatDuration,
  MODE_LABELS,
  setStatus,
} from "../ui.js";

function formatPlayerTime(value) {
  const seconds = Number(value);
  if (!Number.isFinite(seconds) || seconds < 0) return "00:00";
  const minutes = Math.floor(seconds / 60);
  const remainder = Math.floor(seconds % 60);
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}

export function initLibrary() {
  const els = {
    query: $('[data-role="library-query"]'),
    mode: $('[data-role="library-mode"]'),
    search: $('[data-role="library-search"]'),
    batchDelete: $('[data-role="library-batch-delete"]'),
    checkAll: $('[data-role="library-check-all"]'),
    body: $('[data-role="library-body"]'),
    empty: $('[data-role="library-empty"]'),
    status: $('[data-role="library-status"]'),
    total: $('[data-role="library-total"]'),
    headerTotal: $('[data-role="library-header-total"]'),
    prev: $('[data-role="library-prev"]'),
    next: $('[data-role="library-next"]'),
    player: $('[data-role="audio-player"]'),
    audio: $('[data-role="audio-element"]'),
    playerName: $('[data-role="player-name"]'),
    playerMeta: $('[data-role="player-meta"]'),
    playerToggle: $('[data-role="player-toggle"]'),
    playerToggleIcon: $('[data-role="player-toggle-icon"]'),
    playerSeek: $('[data-role="player-seek"]'),
    playerCurrent: $('[data-role="player-current"]'),
    playerDuration: $('[data-role="player-duration"]'),
    playerDownload: $('[data-role="player-download"]'),
    playerClose: $('[data-role="player-close"]'),
  };

  const pageSize = 10;
  let page = 1;
  let total = 0;
  let requestVersion = 0;
  let recordsById = new Map();
  let currentId = null;
  let currentRecord = null;

  const selectedIds = () =>
    [...els.body.querySelectorAll(".pick:checked")].map(input => input.value);

  const setSeekVisual = (value, maximum) => {
    const current = Number(value) || 0;
    const duration = Number(maximum) || 0;
    const percent = duration > 0 ? Math.min(100, (current / duration) * 100) : 0;
    els.playerSeek.max = String(duration || 0);
    els.playerSeek.value = String(current);
    els.playerSeek.style.setProperty("--seek-progress", `${percent}%`);
    els.playerCurrent.textContent = formatPlayerTime(current);
    els.playerDuration.textContent = formatPlayerTime(duration);
  };

  const updateToggleIcon = playing => {
    const use = els.playerToggleIcon?.querySelector("use");
    use?.setAttribute("href", playing ? "#icon-pause" : "#icon-play");
    els.playerToggle?.setAttribute("aria-label", playing ? "暂停" : "继续播放");
  };

  const refreshRowState = () => {
    els.body.querySelectorAll('button[data-action="play"]').forEach(button => {
      const active = button.dataset.id === currentId;
      const playing = active && !els.audio.paused && !els.audio.ended;
      button.textContent = active ? (playing ? "暂停" : "继续") : "播放";
      const row = button.closest("tr");
      row?.classList.toggle("is-current", active);
      row?.classList.toggle("is-playing", playing);
    });
    updateToggleIcon(Boolean(currentId && !els.audio.paused && !els.audio.ended));
  };

  const updatePlayerInfo = () => {
    if (!currentRecord) return;
    els.playerName.textContent = currentRecord.name || "未命名音频";
    els.playerMeta.textContent = [
      MODE_LABELS[currentRecord.mode] || currentRecord.mode,
      formatDuration(currentRecord.duration),
      currentRecord.created_at,
    ].filter(Boolean).join(" · ");
    els.playerDownload.href = api.audioUrl(currentRecord.id, true);
  };

  const showPlayer = record => {
    els.player.hidden = false;
    document.body.classList.add("has-player");
    updatePlayerInfo();
    window.requestAnimationFrame(() => els.player.classList.add("visible"));
  };

  const stopAndResetPlayer = () => {
    els.audio.pause();
    els.audio.removeAttribute("src");
    els.audio.load();
    currentId = null;
    currentRecord = null;
    els.player.classList.remove("visible", "is-playing");
    els.player.hidden = true;
    document.body.classList.remove("has-player");
    setSeekVisual(0, 0);
    refreshRowState();
  };

  const toggleRecord = async record => {
    if (currentId === record.id) {
      if (els.audio.paused || els.audio.ended) {
        if (els.audio.ended) els.audio.currentTime = 0;
        try {
          await els.audio.play();
        } catch (error) {
          setStatus(els.status, error.message || "音频播放失败", "error");
        }
      } else {
        els.audio.pause();
      }
      return;
    }

    currentId = record.id;
    currentRecord = record;
    showPlayer(record);
    setSeekVisual(0, record.duration || 0);
    els.audio.src = api.audioUrl(record.id);
    els.audio.load();
    refreshRowState();
    try {
      await els.audio.play();
    } catch (error) {
      setStatus(els.status, error.message || "音频播放失败", "error");
      stopAndResetPlayer();
    }
  };

  const render = data => {
    total = Number(data.total) || 0;
    const items = Array.isArray(data.items) ? data.items : [];
    recordsById = new Map(items.map(record => [record.id, record]));
    els.empty.hidden = items.length > 0;
    els.body.innerHTML = items.map(record => {
      const active = record.id === currentId;
      const playing = active && !els.audio.paused && !els.audio.ended;
      return `
        <tr class="${active ? `is-current${playing ? " is-playing" : ""}` : ""}">
          <td><input class="pick" type="checkbox" value="${escapeHtml(record.id)}" aria-label="选择 ${escapeHtml(record.name)}"></td>
          <td>${escapeHtml(record.name)}</td>
          <td><span class="mode-tag">${escapeHtml(MODE_LABELS[record.mode] || record.mode)}</span></td>
          <td class="tt" title="${escapeHtml(record.text)}">${escapeHtml(record.text)}</td>
          <td>${formatDuration(record.duration)}</td>
          <td>${escapeHtml(record.created_at)}</td>
          <td class="ops">
            <button class="mini" type="button" data-action="play" data-id="${escapeHtml(record.id)}">${active ? (playing ? "暂停" : "继续") : "播放"}</button>
            <a class="mini" href="${api.audioUrl(record.id, true)}" download>下载</a>
            <button class="mini" type="button" data-action="rename" data-id="${escapeHtml(record.id)}">重命名</button>
            <button class="mini del" type="button" data-action="delete" data-id="${escapeHtml(record.id)}">删除</button>
          </td>
        </tr>
      `;
    }).join("");
    els.checkAll.checked = false;
    els.total.textContent = `共 ${total} 条 · 第 ${data.page || page} 页`;
    if (els.headerTotal) els.headerTotal.textContent = `${total} 项`;
    els.prev.disabled = page <= 1;
    els.next.disabled = page * pageSize >= total;
  };

  const load = async () => {
    const version = ++requestVersion;
    setStatus(els.status, "加载中…", "working");
    try {
      const data = await api.listAudio({
        query: els.query.value.trim(),
        mode: els.mode.value,
        page,
        pageSize,
      });
      if (version !== requestVersion) return;
      render(data);
      setStatus(els.status, "", "neutral");
    } catch (error) {
      if (version !== requestVersion) return;
      setStatus(els.status, error.message || "音频库加载失败", "error");
    }
  };

  const handleAction = async button => {
    const { action, id } = button.dataset;
    if (!id) return;

    if (action === "play") {
      const record = recordsById.get(id);
      if (record) await toggleRecord(record);
      return;
    }

    if (action === "rename") {
      const currentName = button.closest("tr")?.children[1]?.textContent || "";
      const name = window.prompt("新名称", currentName);
      if (!name?.trim()) return;
      try {
        const updated = await api.renameAudio(id, name.trim());
        if (currentId === id && currentRecord) {
          currentRecord = { ...currentRecord, ...updated };
          updatePlayerInfo();
        }
        setStatus(els.status, "重命名成功", "success");
        await load();
      } catch (error) {
        setStatus(els.status, error.message || "重命名失败", "error");
      }
      return;
    }

    if (action === "delete") {
      if (!window.confirm("确认删除这条音频？")) return;
      try {
        await api.deleteAudio(id);
        if (currentId === id) stopAndResetPlayer();
        if (page > 1 && total <= 1) page -= 1;
        setStatus(els.status, "已删除", "success");
        await load();
      } catch (error) {
        setStatus(els.status, error.message || "删除失败", "error");
      }
    }
  };

  els.audio.addEventListener("loadedmetadata", () => {
    setSeekVisual(els.audio.currentTime, els.audio.duration);
  });
  els.audio.addEventListener("timeupdate", () => {
    setSeekVisual(els.audio.currentTime, els.audio.duration);
  });
  els.audio.addEventListener("play", () => {
    els.player.classList.add("is-playing");
    els.player.classList.add("visible");
    refreshRowState();
  });
  els.audio.addEventListener("pause", () => {
    els.player.classList.remove("is-playing");
    refreshRowState();
  });
  els.audio.addEventListener("ended", () => {
    els.player.classList.remove("is-playing");
    setSeekVisual(els.audio.duration, els.audio.duration);
    refreshRowState();
  });
  els.audio.addEventListener("error", () => {
    if (!currentId) return;
    setStatus(els.status, "音频加载失败，请稍后重试", "error");
    stopAndResetPlayer();
  });

  els.playerToggle.addEventListener("click", () => {
    if (!currentId) return;
    if (els.audio.paused || els.audio.ended) {
      if (els.audio.ended) els.audio.currentTime = 0;
      els.audio.play().catch(error => setStatus(els.status, error.message, "error"));
    } else {
      els.audio.pause();
    }
  });
  els.playerSeek.addEventListener("input", () => {
    if (!Number.isFinite(els.audio.duration)) return;
    const target = Number(els.playerSeek.value) || 0;
    els.audio.currentTime = Math.min(target, els.audio.duration);
    setSeekVisual(target, els.audio.duration);
  });
  els.playerClose.addEventListener("click", stopAndResetPlayer);

  els.search.addEventListener("click", () => {
    page = 1;
    load();
  });
  els.query.addEventListener("keydown", event => {
    if (event.key === "Enter") {
      page = 1;
      load();
    }
  });
  els.mode.addEventListener("change", () => {
    page = 1;
    load();
  });
  els.body.addEventListener("click", event => {
    const button = event.target.closest('button[data-action]');
    if (button) handleAction(button);
  });
  els.checkAll.addEventListener("change", () => {
    els.body.querySelectorAll(".pick").forEach(input => {
      input.checked = els.checkAll.checked;
    });
  });
  els.batchDelete.addEventListener("click", async () => {
    const ids = selectedIds();
    if (!ids.length) {
      setStatus(els.status, "请先选择音频", "error");
      return;
    }
    if (!window.confirm(`确认删除 ${ids.length} 条音频？`)) return;
    try {
      await api.deleteAudioBatch(ids);
      if (currentId && ids.includes(currentId)) stopAndResetPlayer();
      if (page > 1 && total <= ids.length) page -= 1;
      setStatus(els.status, `已删除 ${ids.length} 条`, "success");
      await load();
    } catch (error) {
      setStatus(els.status, error.message || "批量删除失败", "error");
    }
  });
  els.prev.addEventListener("click", () => {
    if (page > 1) {
      page -= 1;
      load();
    }
  });
  els.next.addEventListener("click", () => {
    if (page * pageSize < total) {
      page += 1;
      load();
    }
  });
  window.addEventListener("audio:changed", () => {
    page = 1;
    load();
  });
  window.addEventListener("view:changed", event => {
    if (event.detail?.viewId !== "view-library" && currentId) {
      stopAndResetPlayer();
    }
  });

  load();
}
