import { api } from "../api.js";
import {
  $,
  $$,
  LANGUAGE_LABELS,
  MODE_LABELS,
  SPEAKER_LABELS,
  escapeHtml,
  formatDuration,
  notifyAudioChanged,
  setBusy,
  setStatus,
} from "../ui.js";

function removeEmptyFiles(formData) {
  for (const [key, value] of formData.entries()) {
    if (value instanceof File && value.size === 0) formData.delete(key);
  }
}

function formatPlayerTime(value) {
  const seconds = Number(value);
  if (!Number.isFinite(seconds) || seconds < 0) return "00:00";
  const minutes = Math.floor(seconds / 60);
  const remainder = Math.floor(seconds % 60);
  return `${String(minutes).padStart(2, "0")}:${String(remainder).padStart(2, "0")}`;
}

function updatePlayButton(result, playing) {
  result.classList.toggle("is-playing", playing);
  const button = $('[data-role="result-toggle"]', result);
  const use = button?.querySelector("use");
  use?.setAttribute("href", playing ? "#icon-pause" : "#icon-play");
  button?.setAttribute("aria-label", playing ? "暂停音频" : "播放音频");
}

function stopResultAudio(result) {
  const audio = $('[data-role="result-audio"]', result);
  if (!audio) return;
  audio.pause();
  updatePlayButton(result, false);
}

const GENERATION_TITLES = Object.freeze({
  custom: "正在生成语音",
  clone: "正在复刻声音",
  design: "正在设计声音",
});

function showGenerationLoading(form) {
  const mode = form.dataset.mode || "custom";
  const speaker = $('select[name="speaker"]', form)?.selectedOptions?.[0]?.textContent || "";
  const language = "自动识别语言";
  const selectedLibrary = $('[data-role="clone-ref-id"]', form);
  const reference = $('input[name="ref_audio"]', form)?.files?.[0]?.name
    || selectedLibrary?.dataset.name
    || "";
  const detail = [
    MODE_LABELS[mode] || mode,
    mode === "custom" ? speaker : "",
    language,
    mode === "clone" ? reference : "",
  ].filter(Boolean).join(" · ");

  const settings = $(".composer-settings", form);
  const submitButton = $('button[type="submit"]', form);
  const progress = document.createElement("div");
  progress.className = "generation-progress";
  progress.dataset.role = "generation-progress";
  progress.setAttribute("role", "status");
  progress.setAttribute("aria-live", "assertive");
  progress.setAttribute("aria-label", GENERATION_TITLES[mode] || "正在生成语音");
  progress.innerHTML = `
    <div class="generation-progress-head">
      <div class="generation-progress-loader" aria-hidden="true">
        <div class="generation-loader-wave">
          <i></i><i></i><i></i><i></i><i></i><i></i><i></i>
        </div>
      </div>
      <div class="generation-progress-copy">
        <span>正在处理</span>
        <strong>${GENERATION_TITLES[mode] || "正在生成语音"}</strong>
        <small>${escapeHtml(detail || "模型推理中")}</small>
      </div>
    </div>
    <div class="generation-progress-track" aria-hidden="true"><i></i></div>
    <p class="generation-progress-note">仅当前生成表单暂时锁定，仍可切换页面</p>
  `;

  if (settings && submitButton) submitButton.before(progress);
  else form.prepend(progress);

  const controls = $$("input, select, textarea, button", form).filter(control =>
    control !== submitButton && !progress.contains(control),
  );
  const controlStates = controls.map(control => ({
    control,
    disabled: control.disabled,
  }));
  controls.forEach(control => {
    control.disabled = true;
  });

  const previousAriaBusy = form.getAttribute("aria-busy");
  form.setAttribute("aria-busy", "true");
  form.classList.add("is-generating");
  window.requestAnimationFrame(() => progress.classList.add("visible"));

  return { form, progress, controlStates, previousAriaBusy };
}

function hideGenerationLoading(loading) {
  if (!loading) return;
  loading.progress.classList.remove("visible");
  loading.progress.classList.add("is-leaving");
  window.setTimeout(() => {
    loading.progress.remove();
    loading.controlStates.forEach(({ control, disabled }) => {
      control.disabled = disabled;
    });
    if (loading.previousAriaBusy === null) loading.form.removeAttribute("aria-busy");
    else loading.form.setAttribute("aria-busy", loading.previousAriaBusy);
    loading.form.classList.remove("is-generating");
  }, 180);
}

function buildResultCard(record, mode) {
  const duration = Number(record.duration);
  const durationText = Number.isFinite(duration) && duration >= 0
    ? formatDuration(duration)
    : "";
  const speaker = record.speaker ? SPEAKER_LABELS[record.speaker] || record.speaker : "";
  const language = record.language
    ? LANGUAGE_LABELS[record.language] || record.language
    : "";
  const metadata = [
    MODE_LABELS[mode] || mode,
    mode === "custom" ? speaker : "",
    language,
    durationText,
    record.created_at,
  ].filter(Boolean);
  const name = record.name || "未命名音频";
  const audioUrl = api.audioUrl(record.id);
  const downloadUrl = api.audioUrl(record.id, true);

  const card = document.createElement("article");
  card.className = "generation-result";
  card.dataset.role = "generation-result";
  card.setAttribute("aria-label", `生成结果：${name}`);
  card.innerHTML = `
    <header class="generation-result-head">
      <div class="generation-result-title">
        <span class="generation-result-kicker"><i></i> 生成完成</span>
        <h2>${escapeHtml(name)}</h2>
        <div class="generation-result-meta">
          ${metadata.map(item => `<span>${escapeHtml(item)}</span>`).join("")}
        </div>
      </div>
      <div class="generation-result-actions">
        <span class="generation-result-saved"><i></i> 已保存到音频库</span>
        <a class="btn btn-ghost generation-result-download" href="${escapeHtml(downloadUrl)}" download>下载 WAV</a>
      </div>
    </header>
    <div class="inline-audio-player">
      <button class="inline-audio-toggle" type="button" data-role="result-toggle" aria-label="播放音频">
        <svg><use href="#icon-play"></use></svg>
      </button>
      <div class="inline-audio-wave" aria-hidden="true">
        ${Array.from({ length: 22 }, () => "<span></span>").join("")}
      </div>
      <div class="inline-audio-progress">
        <input type="range" min="0" max="${Math.max(0, duration || 0)}" value="0" step="0.1" data-role="result-seek" aria-label="播放进度">
        <div class="inline-audio-times">
          <span data-role="result-current">00:00</span>
          <span data-role="result-duration">${formatPlayerTime(duration || 0)}</span>
        </div>
      </div>
      <audio data-role="result-audio" src="${escapeHtml(audioUrl)}" preload="metadata"></audio>
    </div>
  `;
  return card;
}

function bindResultPlayer(card, record, status) {
  const audio = $('[data-role="result-audio"]', card);
  const toggle = $('[data-role="result-toggle"]', card);
  const seek = $('[data-role="result-seek"]', card);
  const current = $('[data-role="result-current"]', card);
  const durationLabel = $('[data-role="result-duration"]', card);

  const syncProgress = () => {
    const fallbackDuration = Number(record.duration) || 0;
    const total = Number.isFinite(audio.duration) && audio.duration > 0
      ? audio.duration
      : fallbackDuration;
    const position = Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
    const percent = total > 0 ? Math.min(100, (position / total) * 100) : 0;
    seek.max = String(total);
    seek.value = String(Math.min(position, total));
    seek.style.setProperty("--seek-progress", `${percent}%`);
    current.textContent = formatPlayerTime(position);
    durationLabel.textContent = formatPlayerTime(total);
  };

  toggle.addEventListener("click", () => {
    if (audio.paused || audio.ended) {
      if (audio.ended) audio.currentTime = 0;
      audio.play().catch(error => {
        setStatus(status, error.message || "音频播放失败", "error");
      });
    } else {
      audio.pause();
    }
  });

  seek.addEventListener("input", () => {
    const total = Number.isFinite(audio.duration) && audio.duration > 0
      ? audio.duration
      : Number(record.duration) || 0;
    if (total <= 0) return;
    audio.currentTime = Math.min(Number(seek.value) || 0, total);
    syncProgress();
  });

  audio.addEventListener("loadedmetadata", syncProgress);
  audio.addEventListener("timeupdate", syncProgress);
  audio.addEventListener("play", () => updatePlayButton(card, true));
  audio.addEventListener("pause", () => updatePlayButton(card, false));
  audio.addEventListener("ended", () => {
    updatePlayButton(card, false);
    syncProgress();
  });
  audio.addEventListener("error", () => {
    if (audio.getAttribute("src")) {
      setStatus(status, "音频加载失败，请稍后重试", "error");
    }
  });

  syncProgress();
}

function showGeneratedResult(form, record, status) {
  const container = form.parentElement;
  const previous = $('[data-role="generation-result"]', container);
  if (previous) {
    stopResultAudio(previous);
    previous.remove();
  }

  const card = buildResultCard(record, form.dataset.mode);
  form.insertAdjacentElement("afterend", card);
  bindResultPlayer(card, record, status);
  window.setTimeout(() => {
    card.scrollIntoView({
      behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
      block: "nearest",
    });
  }, 80);
}

async function submitForm(form) {
  const mode = form.dataset.mode;
  const status = $('[data-role="status"]', form);
  const submitButton = $('button[type="submit"]', form);
  const textArea = $('textarea[name="text"]', form);
  const text = (textArea?.value || "").trim();

  if (!text) {
    setStatus(status, "请输入合成文本", "error");
    textArea?.focus();
    return;
  }

  const cloneAudio = $('input[name="ref_audio"]', form)?.files?.[0];
  const cloneLibraryId = $('[data-role="clone-ref-id"]', form)?.value;
  if (mode === "clone" && !cloneAudio && !cloneLibraryId) {
    setStatus(status, "请从音频库选择素材，或上传一段参考音频", "error");
    return;
  }

  const formData = new FormData(form);
  removeEmptyFiles(formData);
  formData.set("mode", mode);
  formData.set("text", text);

  const loading = showGenerationLoading(form);
  const loadingStartedAt = performance.now();
  setBusy(submitButton, true, "生成中…");
  setStatus(status, "模型推理中，请稍候…", "working");
  try {
    const record = await api.generate(formData);
    if (!record?.id) throw new Error("生成完成，但未返回音频信息");
    if (textArea) textArea.value = "";
    setStatus(status, `生成成功：${record.name || MODE_LABELS[mode]}，可在下方直接试听`, "success");
    showGeneratedResult(form, record, status);
    notifyAudioChanged();
  } catch (error) {
    setStatus(status, error.message || "生成失败", "error");
  } finally {
    setBusy(submitButton, false);
    const remaining = 720 - (performance.now() - loadingStartedAt);
    if (remaining > 0) {
      await new Promise(resolve => window.setTimeout(resolve, remaining));
    }
    hideGenerationLoading(loading);
  }
}

export function initGenerators() {
  $$("[data-generator]").forEach(form => {
    form.addEventListener("submit", event => {
      event.preventDefault();
      submitForm(form);
    });
  });

  window.addEventListener("view:changed", event => {
    $$('[data-role="generation-result"]').forEach(result => {
      if (result.closest(".view")?.id !== event.detail?.viewId) {
        stopResultAudio(result);
      }
    });
  });
}
