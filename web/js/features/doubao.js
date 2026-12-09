import { api } from "../api.js";
import { $ as qs, notifyAudioChanged, setStatus } from "../ui.js";

const SAMPLE_RATE_LABELS = Object.freeze({
  8000: "8 kHz",
  16000: "16 kHz",
  22050: "22.05 kHz",
  24000: "24 kHz（推荐）",
  32000: "32 kHz",
  44100: "44.1 kHz",
  48000: "48 kHz",
});

function extractTitle(text, maxLength = 26) {
  const normalized = String(text || "").replace(/\s+/g, " ").trim();
  if (!normalized) return "豆包语音";
  const first = normalized.split(/[。！？!?；;\n]+/)[0].trim() || normalized;
  return first.length > maxLength ? first.slice(0, maxLength - 1) + "…" : first;
}

function formatMs(value) {
  if (value == null || value === "") return "—";
  const number = Number(value);
  return Number.isFinite(number) && number >= 0 ? Math.round(number) + " ms" : "—";
}

function formatSeconds(value) {
  const number = Number(value);
  return Number.isFinite(number) ? number.toFixed(1) + " 秒" : "0.0 秒";
}

function createWavBlob(parts, byteLength, sampleRate) {
  const buffer = new ArrayBuffer(44 + byteLength);
  const view = new DataView(buffer);
  const writeText = (offset, text) => {
    for (let index = 0; index < text.length; index += 1) {
      view.setUint8(offset + index, text.charCodeAt(index));
    }
  };

  writeText(0, "RIFF");
  view.setUint32(4, 36 + byteLength, true);
  writeText(8, "WAVE");
  writeText(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeText(36, "data");
  view.setUint32(40, byteLength, true);

  const target = new Uint8Array(buffer, 44);
  let offset = 0;
  parts.forEach(part => {
    target.set(part, offset);
    offset += part.byteLength;
  });
  return new Blob([buffer], { type: "audio/wav" });
}

function safeFilename(title) {
  const value = String(title || "豆包语音")
    .replace(/[\/:*?"<>|]+/g, " ")
    .trim() || "豆包语音";
  return value + ".wav";
}

export function initDoubao() {
  const els = {
    panel: qs('[data-role="doubao-panel"]'),
    state: qs('[data-role="doubao-state"]'),
    text: qs('[data-role="doubao-text"]'),
    count: qs('[data-role="doubao-count"]'),
    loading: qs('[data-role="doubao-loading"]'),
    loadingTitle: qs('[data-role="doubao-loading-title"]'),
    loadingNote: qs('[data-role="doubao-loading-note"]'),
    start: qs('[data-role="doubao-start"]'),
    stop: qs('[data-role="doubao-stop"]'),
    status: qs('[data-role="doubao-status"]'),
    result: qs('[data-role="doubao-result"]'),
    resultTitle: qs('[data-role="doubao-result-title"]'),
    resultState: qs('[data-role="doubao-result-state"]'),
    resultMeta: qs('[data-role="doubao-result-meta"]'),
    replay: qs('[data-role="doubao-replay"]'),
    replayLabel: qs('[data-role="doubao-replay-label"]'),
    download: qs('[data-role="doubao-download"]'),
    libraryLink: qs('[data-role="doubao-library"]'),
    audio: qs('[data-role="doubao-audio"]'),
    connectMs: qs('[data-role="doubao-connect-ms"]'),
    firstMs: qs('[data-role="doubao-first-ms"]'),
    chunks: qs('[data-role="doubao-chunks"]'),
    duration: qs('[data-role="doubao-duration"]'),
    usage: qs('[data-role="doubao-usage"]'),
    logId: qs('[data-role="doubao-logid"]'),
    events: qs('[data-role="doubao-events"]'),
    eventCount: qs('[data-role="doubao-event-count"]'),
    serverState: qs('[data-role="doubao-server-state"]'),
    apiKey: qs('[data-role="doubao-api-key"]'),
    appId: qs('[data-role="doubao-app-id"]'),
    accessToken: qs('[data-role="doubao-access-token"]'),
    voice: qs('[data-role="doubao-voice"]'),
    resource: qs('[data-role="doubao-resource"]'),
    sampleRate: qs('[data-role="doubao-sample-rate"]'),
    speechRate: qs('[data-role="doubao-speech-rate"]'),
    context: qs('[data-role="doubao-context"]'),
  };

  if (!els.panel || !els.start) return;

  let config = null;
  let socket = null;
  let messageChain = Promise.resolve();
  let phase = "idle";
  let pendingAudioMeta = [];
  let pcmParts = [];
  let totalBytes = 0;
  let chunkCount = 0;
  let durationSeconds = 0;
  let sampleRate = 24000;
  let firstAudioMs = null;
  let connectMs = null;
  let connectionReused = false;
  let usage = {};
  let logId = "";
  let sessionText = "";
  let title = "";
  let currentRecordId = "";
  let sessionStartedAt = 0;
  let eventTotal = 0;
  let connectTimer = null;
  let resultUrl = "";
  let audioContext = null;
  let nextStartTime = 0;
  const activeSources = new Set();

  const setChip = (label, tone = "") => {
    els.state.textContent = label;
    if (tone) els.state.dataset.tone = tone;
    else delete els.state.dataset.tone;
  };

  const setLoading = (visible, label = "", note = "") => {
    els.loading.hidden = !visible;
    if (label) els.loadingTitle.textContent = label;
    if (note) els.loadingNote.textContent = note;
  };

  const setControlsDisabled = working => {
    els.panel.setAttribute("aria-busy", working ? "true" : "false");
    els.panel.querySelectorAll("[data-doubao-input]").forEach(control => {
      control.disabled = working;
    });
    els.start.disabled = working;
    els.stop.disabled = !working;
    els.replay.disabled = working || !resultUrl;
  };

  const updateCount = () => {
    const max = Number(config?.max_text_chars) || Number(els.text.maxLength) || 5000;
    if (els.text.maxLength !== max) els.text.maxLength = max;
    els.count.textContent = els.text.value.length + " / " + max;
  };

  const addEvent = message => {
    if (!els.events) return;
    eventTotal += 1;
    const item = document.createElement("li");
    const time = document.createElement("time");
    const copy = document.createElement("span");
    const elapsed = sessionStartedAt
      ? (performance.now() - sessionStartedAt) / 1000
      : 0;
    time.textContent = elapsed.toFixed(1) + "s";
    copy.textContent = message;
    item.append(time, copy);
    els.events.append(item);
    while (els.events.children.length > 12) {
      els.events.firstElementChild?.remove();
    }
    els.eventCount.textContent = String(eventTotal);
  };

  const updateMetrics = () => {
    els.connectMs.textContent = connectionReused ? "复用连接" : formatMs(connectMs);
    els.firstMs.textContent = formatMs(firstAudioMs);
    els.chunks.textContent = String(chunkCount);
    els.duration.textContent = formatSeconds(durationSeconds);
    const billed = usage?.text_words ?? usage?.textWords ?? (sessionText ? sessionText.length : null);
    els.usage.textContent = billed == null ? "—" : String(billed);
    els.logId.textContent = logId || "—";
    els.logId.title = logId || "";
  };

  const updatePlaybackFx = () => {
    const playing = activeSources.size > 0;
    els.result.classList.toggle("is-playing", playing);
    if (playing && phase === "done") {
      els.resultState.textContent = "正在播放";
    } else if (phase === "done") {
      els.resultState.textContent = "播放完成";
    }
  };

  const stopScheduledAudio = () => {
    activeSources.forEach(source => {
      try {
        source.stop();
      } catch {
        // 已经结束。
      }
    });
    activeSources.clear();
    nextStartTime = 0;
    els.result.classList.remove("is-playing");
  };

  const ensureAudioContext = async () => {
    if (!window.AudioContext && !window.webkitAudioContext) {
      throw new Error("当前浏览器不支持 Web Audio，无法流式播放");
    }
    if (!audioContext) {
      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      audioContext = new AudioContextClass();
    }
    if (audioContext.state === "suspended") await audioContext.resume();
    return audioContext;
  };

  const enqueuePcm = async (arrayBuffer, meta) => {
    const context = await ensureAudioContext();
    const rate = Number(meta.sample_rate) || sampleRate;
    const view = new DataView(arrayBuffer);
    const sampleCount = Math.floor(view.byteLength / 2);
    if (sampleCount <= 0) return;

    const buffer = context.createBuffer(1, sampleCount, rate);
    const channel = buffer.getChannelData(0);
    for (let index = 0; index < sampleCount; index += 1) {
      channel[index] = view.getInt16(index * 2, true) / 32768;
    }

    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(context.destination);
    const startAt = Math.max(context.currentTime + 0.035, nextStartTime);
    source.start(startAt);
    nextStartTime = startAt + buffer.duration;
    activeSources.add(source);
    source.onended = () => {
      activeSources.delete(source);
      updatePlaybackFx();
    };
    updatePlaybackFx();
  };

  const resetSession = () => {
    stopScheduledAudio();
    if (resultUrl) URL.revokeObjectURL(resultUrl);
    resultUrl = "";
    pendingAudioMeta = [];
    pcmParts = [];
    totalBytes = 0;
    chunkCount = 0;
    durationSeconds = 0;
    firstAudioMs = null;
    connectMs = null;
    connectionReused = false;
    currentRecordId = "";
    usage = {};
    logId = "";
    sessionText = "";
    title = "";
    eventTotal = 0;
    sessionStartedAt = performance.now();
    if (audioContext) {
      audioContext.close().catch(() => {});
    }
    audioContext = null;
    els.events.replaceChildren();
    els.eventCount.textContent = "0";
    els.result.hidden = true;
    els.result.classList.remove("is-playing", "is-live");
    els.audio.pause();
    els.audio.removeAttribute("src");
    els.audio.load();
    els.replay.disabled = true;
    els.download.removeAttribute("href");
    els.download.removeAttribute("download");
    if (els.libraryLink) els.libraryLink.hidden = true;
    updateMetrics();
  };

  const renderConfig = data => {
    config = data || {};
    const voices = config.voices && typeof config.voices === "object"
      ? Object.entries(config.voices)
      : [];
    const preferredVoice = config.voice_type || voices[0]?.[0] || "";
    els.voice.replaceChildren(...voices.map(([value, label]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label || value;
      return option;
    }));
    if (voices.some(([value]) => value === preferredVoice)) {
      els.voice.value = preferredVoice;
    }

    const resources = config.resources && typeof config.resources === "object"
      ? Object.entries(config.resources)
      : [[config.resource_id || "seed-tts-2.0", "豆包语音 2.0"]];
    els.resource.replaceChildren(...resources.map(([value, label]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = label || value;
      return option;
    }));

    const rates = Array.isArray(config.sample_rates) && config.sample_rates.length
      ? config.sample_rates.map(Number)
      : [16000, 24000, 48000];
    els.sampleRate.replaceChildren(...rates.map(value => {
      const option = document.createElement("option");
      option.value = String(value);
      option.textContent = SAMPLE_RATE_LABELS[value] || value + " Hz";
      return option;
    }));
    const preferredRate = Number(config.sample_rate) || 24000;
    if (rates.includes(preferredRate)) els.sampleRate.value = String(preferredRate);

    const serverReady = Boolean(config.configured);
    els.serverState.classList.toggle("is-ready", serverReady);
    els.serverState.classList.toggle("is-local", !serverReady);
    const strong = els.serverState.querySelector("strong");
    const note = els.serverState.querySelector("span");
    if (serverReady) {
      const mode = config.auth_mode === "legacy" ? "旧版 App ID 凭证" : "API Key";
      strong.textContent = "服务端凭证已配置";
      note.textContent = "当前使用" + mode + "，下方凭证可留空覆盖";
      els.apiKey.placeholder = "留空使用服务端凭证";
    } else {
      strong.textContent = "需要填写语音凭证";
      note.textContent = "请输入 API Key，或展开填写旧版凭证";
      els.apiKey.placeholder = "输入火山引擎 API Key";
    }
    updateCount();
  };

  const loadConfig = async () => {
    try {
      renderConfig(await api.doubaoConfig());
      els.start.disabled = false;
      setChip("等待输入");
      setStatus(els.status, "填写台词后即可生成语音", "neutral");
    } catch (error) {
      els.start.disabled = false;
      els.serverState.classList.add("is-local");
      els.serverState.querySelector("strong").textContent = "无法读取服务端配置";
      els.serverState.querySelector("span").textContent = error.message || "请检查后端服务";
      setChip("配置失败", "error");
      setStatus(els.status, error.message || "无法读取豆包配置", "error");
    }
  };

  const failSession = message => {
    if (["error", "done", "cancelled"].includes(phase)) return;
    phase = "error";
    if (connectTimer) window.clearTimeout(connectTimer);
    connectTimer = null;
    setLoading(false);
    setControlsDisabled(false);
    setChip("连接失败", "error");
    setStatus(els.status, message || "豆包语音合成失败", "error");
    addEvent("错误：" + (message || "未知错误"));
    const failedSocket = socket;
    socket = null;
    if (failedSocket?.readyState === WebSocket.OPEN || failedSocket?.readyState === WebSocket.CONNECTING) {
      try {
        failedSocket.close(1000, "error");
      } catch {
        // 已经关闭。
      }
    }
  };

  const loadResult = data => {
    if (!totalBytes) return;
    if (resultUrl) URL.revokeObjectURL(resultUrl);
    const rate = Number(data.sample_rate) || sampleRate;
    const blob = createWavBlob(pcmParts, totalBytes, rate);
    resultUrl = URL.createObjectURL(blob);
    const record = data.record && typeof data.record === "object" ? data.record : null;
    currentRecordId = record?.id || "";
    title = record?.name || data.title || extractTitle(sessionText);
    els.result.hidden = false;
    els.resultTitle.textContent = title;
    els.resultTitle.title = title;
    els.resultMeta.textContent = "PCM · " + (rate / 1000).toFixed(rate % 1000 ? 2 : 0) + " kHz · 单声道 · " + formatSeconds(durationSeconds) + (record ? " · 已入库" : "");
    els.audio.src = resultUrl;
    els.audio.load();
    els.replay.disabled = false;
    if (record) {
      els.download.href = api.audioUrl(record.id, true);
      els.download.download = safeFilename(title);
    } else {
      els.download.href = resultUrl;
      els.download.download = safeFilename(title);
    }
    if (els.libraryLink) els.libraryLink.hidden = !record;
  };

  const finishSession = (data, kind = "done") => {
    if (connectTimer) window.clearTimeout(connectTimer);
    connectTimer = null;
    phase = kind;
    setLoading(false);
    setControlsDisabled(false);
    usage = data.usage || usage;
    logId = data.log_id || logId;
    if (Number.isFinite(Number(data.duration))) durationSeconds = Number(data.duration);
    if (Number.isFinite(Number(data.chunks))) chunkCount = Number(data.chunks);
    if (data.latency_ms?.first_audio != null) firstAudioMs = Number(data.latency_ms.first_audio);
    updateMetrics();
    loadResult(data);
    els.result.classList.remove("is-live");

    if (kind === "done") {
      const saved = Boolean(data.record?.id);
      setChip(saved ? "已入库" : "生成完成", "success");
      setStatus(
        els.status,
        saved
          ? "语音已保存到音频库，可在此页重播或下载"
          : "语音已生成，可在此页重播",
        "success",
      );
      addEvent("完成：" + formatSeconds(durationSeconds) + "，" + chunkCount + " 个片段");
      if (saved) {
        notifyAudioChanged();
        addEvent("音频已写入音频库");
      }
    } else {
      const saved = Boolean(data.record?.id);
      setChip(saved ? "已停止 · 已入库" : "已停止");
      setStatus(
        els.status,
        totalBytes
          ? saved
            ? "生成已停止，已完成片段已保存到音频库"
            : "生成已停止，已完成部分可以重播"
          : "生成已停止",
        "neutral",
      );
      addEvent("会话已由用户停止");
      if (saved) notifyAudioChanged();
    }
    updatePlaybackFx();
  };

  const handleMessage = async (ws, event) => {
    if (ws !== socket) return;
    if (event.data instanceof ArrayBuffer || event.data instanceof Blob) {
      const meta = pendingAudioMeta.shift();
      if (!meta) throw new Error("收到音频帧但缺少片段信息");
      const data = event.data instanceof Blob ? await event.data.arrayBuffer() : event.data;
      if (firstAudioMs == null) {
        firstAudioMs = Math.round(performance.now() - sessionStartedAt);
        addEvent("收到首段音频");
      }
      pcmParts.push(new Uint8Array(data.slice(0)));
      totalBytes += data.byteLength;
      chunkCount += 1;
      durationSeconds += Number(meta.duration) || 0;
      sampleRate = Number(meta.sample_rate) || sampleRate;
      els.result.hidden = false;
      els.result.classList.add("is-live");
      els.resultState.textContent = "正在接收并播放";
      els.resultTitle.textContent = title || extractTitle(sessionText);
      els.resultMeta.textContent = "PCM · " + (sampleRate / 1000).toFixed(sampleRate % 1000 ? 2 : 0) + " kHz · 单声道 · " + formatSeconds(durationSeconds);
      updateMetrics();
      await enqueuePcm(data, meta);
      return;
    }

    let data;
    try {
      data = JSON.parse(event.data);
    } catch {
      throw new Error("服务端返回了无法解析的消息");
    }

    if (data.type === "connecting") {
      setStatus(els.status, data.message || "正在连接豆包语音…", "working");
      return;
    }

    if (data.type === "ready") {
      if (connectTimer) window.clearTimeout(connectTimer);
      connectTimer = null;
      connectionReused = Boolean(data.connection_reused);
      connectMs = Number(data.connect_ms) || 0;
      logId = data.log_id || "";
      sampleRate = Number(data.sample_rate) || sampleRate;
      updateMetrics();
      addEvent(
        (connectionReused ? "复用已有连接：" : "连接建立：")
        + data.resource_id + "，" + data.voice_type,
      );
      setStatus(
        els.status,
        connectionReused
          ? "已复用豆包连接，正在创建新的合成会话…"
          : "连接已建立，正在发送文本…",
        "working",
      );
      setChip("正在合成", "working");
      setLoading(true, "豆包正在合成", "文本已发送，等待首段音频…");
      ws.send(JSON.stringify({ type: "text", text: sessionText }));
      return;
    }

    if (data.type === "processing") {
      setLoading(true, "豆包正在合成", data.message || "正在等待首段音频…");
      setStatus(els.status, "已发送 " + (data.chars || sessionText.length) + " 字，等待首段音频…", "working");
      addEvent("文本发送完成");
      return;
    }

    if (data.type === "audio_chunk") {
      pendingAudioMeta.push(data);
      return;
    }

    if (data.type === "sentence_start") {
      addEvent("句首" + (data.text ? "：" + data.text : ""));
      return;
    }

    if (data.type === "sentence_end") {
      addEvent("句末" + (data.text ? "：" + data.text : ""));
      return;
    }

    if (data.type === "tts_ended") {
      addEvent("服务端合成结束");
      return;
    }

    if (data.type === "cancelling") {
      setStatus(els.status, "正在取消豆包会话…", "working");
      setLoading(true, "正在停止", "等待服务端确认取消…");
      return;
    }

    if (data.type === "cancelled") {
      finishSession(data, "cancelled");
      return;
    }

    if (data.type === "done") {
      finishSession(data, "done");
      return;
    }

    if (data.type === "error") {
      throw new Error(data.message || "豆包语音合成失败");
    }
  };

  const validateCredentials = () => {
    const apiKey = els.apiKey.value.trim();
    const appId = els.appId.value.trim();
    const accessToken = els.accessToken.value.trim();
    if (!apiKey && (appId || accessToken) && !(appId && accessToken)) {
      throw new Error("旧版凭证需要同时填写 App ID 和 Access Token");
    }
    if (!config?.configured && !apiKey && !(appId && accessToken)) {
      throw new Error("请填写 API Key，或填写完整的旧版凭证");
    }
    return { apiKey, appId, accessToken };
  };

  const ensureSocket = async () => {
    if (socket?.readyState === WebSocket.OPEN) return socket;
    if (socket) {
      try {
        socket.close(1000, "replace");
      } catch {
        // 已经关闭。
      }
      socket = null;
    }

    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(protocol + "://" + window.location.host + "/ws/doubao/stream");
    ws.binaryType = "arraybuffer";
    socket = ws;
    messageChain = Promise.resolve();

    ws.addEventListener("message", event => {
      messageChain = messageChain
        .then(() => handleMessage(ws, event))
        .catch(error => failSession(error.message || String(error)));
    });
    ws.addEventListener("close", () => {
      if (socket !== ws) return;
      socket = null;
      if (phase === "error") return;
      if (["connecting", "streaming"].includes(phase)) {
        failSession("豆包连接意外断开");
        return;
      }
      if (phase === "done" || phase === "cancelled") {
        setStatus(els.status, "连接已断开，下次生成会自动重连", "neutral");
      }
    });
    ws.addEventListener("error", () => {
      if (socket === ws && ["connecting", "streaming"].includes(phase)) {
        setStatus(els.status, "豆包连接异常", "error");
      }
    });

    await new Promise((resolve, reject) => {
      const onOpen = () => {
        ws.removeEventListener("error", onError);
        resolve();
      };
      const onError = () => {
        ws.removeEventListener("open", onOpen);
        reject(new Error("无法建立豆包连接"));
      };
      ws.addEventListener("open", onOpen, { once: true });
      ws.addEventListener("error", onError, { once: true });
    });
    return ws;
  };

  const startGeneration = async () => {
    if (phase === "connecting" || phase === "streaming") return;
    const text = els.text.value.trim();
    if (!text) {
      setStatus(els.status, "请输入要生成的台词", "error");
      els.text.focus();
      return;
    }

    try {
      const credentials = validateCredentials();
      if (!els.voice.value) throw new Error("请选择豆包音色");
      resetSession();
      await ensureAudioContext();
      sessionText = text;
      title = extractTitle(text);
      sampleRate = Number(els.sampleRate.value) || 24000;
      phase = "connecting";
      setControlsDisabled(true);
      setChip("正在准备", "working");
      setStatus(els.status, "正在准备豆包语音…", "working");
      setLoading(true, "正在准备豆包语音", "正在完成鉴权与会话初始化…");
      addEvent("开始准备豆包语音");

      const ws = await ensureSocket();
      messageChain = Promise.resolve();
      connectTimer = window.setTimeout(
        () => failSession("等待豆包会话就绪超时，请检查凭证和网络"),
        25_000,
      );
      phase = "streaming";
      updateMetrics();
      ws.send(JSON.stringify({
        type: "start",
        api_key: credentials.apiKey,
        app_id: credentials.appId,
        access_token: credentials.accessToken,
        voice_type: els.voice.value,
        resource_id: els.resource.value,
        sample_rate: Number(els.sampleRate.value) || 24000,
        speech_rate: Number(els.speechRate.value) || 0,
        context: els.context.value.trim(),
      }));
    } catch (error) {
      failSession(error.message || "无法开始豆包语音合成");
    }
  };

  const stopGeneration = () => {
    if (!["connecting", "streaming"].includes(phase)) return;
    if (socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ type: "stop" }));
      setStatus(els.status, "正在停止豆包语音…", "working");
      setLoading(true, "正在停止", "等待服务端取消并返回已生成片段…");
      window.setTimeout(() => {
        if (socket && ["connecting", "streaming"].includes(phase)) {
          failSession("停止请求超时，连接已关闭");
        }
      }, 5_000);
    } else {
      failSession("连接尚未就绪，已停止");
    }
  };

  const toggleReplay = async () => {
    if (!els.audio.src) return;
    if (!els.audio.paused) {
      els.audio.pause();
      return;
    }
    stopScheduledAudio();
    try {
      await els.audio.play();
    } catch (error) {
      setStatus(els.status, error.message || "音频播放失败", "error");
    }
  };

  els.text.addEventListener("input", updateCount);
  els.text.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      startGeneration();
    }
  });
  els.start.addEventListener("click", startGeneration);
  els.stop.addEventListener("click", stopGeneration);
  els.replay.addEventListener("click", toggleReplay);
  els.audio.addEventListener("play", () => {
    els.result.classList.add("is-playing");
    els.replayLabel.textContent = "暂停";
    els.resultState.textContent = "正在播放";
    els.replay.querySelector("use")?.setAttribute("href", "#icon-pause");
  });
  els.audio.addEventListener("pause", () => {
    if (phase === "done") els.resultState.textContent = "已暂停";
    els.result.classList.remove("is-playing");
    els.replayLabel.textContent = "重播";
    els.replay.querySelector("use")?.setAttribute("href", "#icon-play");
  });
  els.audio.addEventListener("ended", () => {
    els.result.classList.remove("is-playing");
    els.resultState.textContent = "播放完成";
    els.replayLabel.textContent = "重播";
    els.replay.querySelector("use")?.setAttribute("href", "#icon-play");
  });
  window.addEventListener("view:changed", event => {
    if (event.detail?.viewId !== "view-doubao" && ["connecting", "streaming"].includes(phase)) {
      stopGeneration();
    }
    if (event.detail?.viewId !== "view-doubao") {
      stopScheduledAudio();
      if (!els.audio.paused) els.audio.pause();
    }
  });
  window.addEventListener("beforeunload", () => {
    try {
      socket?.close(1000, "page closed");
    } catch {
      // 已经关闭。
    }
  });

  updateCount();
  updateMetrics();
  els.start.disabled = true;
  loadConfig();
}
