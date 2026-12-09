import { api } from "../api.js";
import {
  $,
  MODE_LABELS,
  formatDuration,
  notifyAudioChanged,
  setBusy,
  setStatus,
} from "../ui.js";

const AUTO_TEXT = "午后的阳光落在窗台上，屋子里很安静。手边的茶还温着，偶尔能听见楼下有人经过。忙完一阵以后，不妨把速度放慢一些，整理桌面，看看窗外，或者只是安静地坐一会儿。生活里并不总有需要立刻回答的问题，有些时刻适合留白，也有些事情可以等到明天再继续。等心绪重新变得平稳，再回到手上的工作，往往会比匆忙时做得更好。";

function fileToDataUrl(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error("参考音频读取失败"));
    reader.readAsDataURL(file);
  });
}

export function initStream() {
  const els = {
    modeSwitch: $('[data-role="stream-mode-switch"]'),
    speakerPanel: $('[data-role="stream-speaker-panel"]'),
    instructPanel: $('[data-role="stream-instruct-panel"]'),
    clonePanel: $('[data-role="stream-clone-panel"]'),
    designPanel: $('[data-role="stream-design-panel"]'),
    speaker: $('[data-role="stream-speaker"]'),
    instruct: $('[data-role="stream-instruct"]'),
    ref: $('[data-role="stream-ref"]'),
    refId: $('[data-role="stream-ref-id"]'),
    refPreview: $('[data-role="stream-ref-preview"]'),
    refText: $('[data-role="stream-reftext"]'),
    design: $('[data-role="stream-design"]'),
    context: $('[data-role="stream-context"]'),
    style: $('[data-role="stream-style"]'),
    input: $('[data-role="stream-input"]'),
    send: $('[data-role="stream-send"]'),
    stop: $('[data-role="stream-stop"]'),
    auto: $('[data-role="stream-auto"]'),
    status: $('[data-role="stream-status"]'),
    bar: $('[data-role="stream-bar"]'),
    playFx: $('[data-role="play-fx"]'),
    fxLabel: $('[data-role="fx-label"]'),
  };

  let socket = null;
  let openingPromise = null;
  let messageChain = Promise.resolve();
  let readyResolve = null;
  let readyReject = null;
  let readyTimer = null;
  let fullTextParts = [];
  let audioChunks = 0;
  let audioSeconds = 0;
  let audioContext = null;
  let nextStartTime = 0;
  let playbackTimer = null;
  let activeSources = new Set();
  let pendingAudioMeta = [];
  let autoActive = false;
  let autoStopRequested = false;
  let stopping = false;
  let referenceLibraryLoaded = false;
  let referenceLibraryLoading = null;
  let referencePreviewId = null;
  const referencePreview = new Audio();
  referencePreview.preload = "none";

  const currentMode = () =>
    els.modeSwitch.querySelector('input[name="stream-mode"]:checked')?.value || "custom";

  const setPlaying = (playing, label) => {
    els.playFx.classList.toggle("playing", playing);
    if (label) els.fxLabel.textContent = label;
    else if (!playing) els.fxLabel.textContent = "等待音频";
  };

  const updateModePanels = () => {
    const mode = currentMode();
    els.modeSwitch.querySelectorAll("label").forEach(label => {
      label.classList.toggle("on", label.querySelector("input").value === mode);
    });
    els.speakerPanel.hidden = mode !== "custom";
    els.instructPanel.hidden = mode !== "custom";
    els.clonePanel.hidden = mode !== "clone";
    els.designPanel.hidden = mode !== "design";
    if (mode !== "clone") stopReferencePreview();
  };

  const updateReferencePreview = () => {
    const id = els.refId?.value || "";
    const playing = Boolean(id)
      && referencePreviewId === id
      && !referencePreview.paused;
    if (els.refPreview) {
      els.refPreview.disabled = !id;
      els.refPreview.textContent = playing ? "停止" : "试听";
    }
  };

  const stopReferencePreview = () => {
    if (!referencePreview.paused) referencePreview.pause();
    referencePreviewId = null;
    updateReferencePreview();
  };

  const renderReferenceLibrary = data => {
    if (!els.refId) return;
    const selected = els.refId.value;
    const items = Array.isArray(data.items) ? data.items : [];
    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "选择音频库中的参考音频";
    const options = [placeholder];
    items.forEach(record => {
      const option = document.createElement("option");
      option.value = record.id;
      const mode = MODE_LABELS[record.mode] || record.mode || "音频";
      option.textContent = [
        record.name || "未命名音频",
        mode,
        formatDuration(record.duration),
      ].join(" · ");
      options.push(option);
    });
    els.refId.replaceChildren(...options);
    if (selected && items.some(record => record.id === selected)) {
      els.refId.value = selected;
    }
    updateReferencePreview();
  };

  const loadReferenceLibrary = async () => {
    if (!els.refId) return;
    if (referenceLibraryLoading) return referenceLibraryLoading;
    referenceLibraryLoading = (async () => {
      try {
        const data = await api.listAudio({ page: 1, pageSize: 100 });
        renderReferenceLibrary(data);
        referenceLibraryLoaded = true;
      } catch (error) {
        referenceLibraryLoaded = false;
        const placeholder = els.refId.options[0];
        if (placeholder) placeholder.textContent = "音频库读取失败，请稍后重试";
        els.refId.title = error.message || "音频库读取失败";
      } finally {
        referenceLibraryLoading = null;
      }
    })();
    return referenceLibraryLoading;
  };

  const ensureReferenceLibrary = () => {
    if (!referenceLibraryLoaded && !referenceLibraryLoading) loadReferenceLibrary();
  };

  const ensureAudioContext = async () => {
    if (!audioContext) {
      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      if (!AudioContextClass) throw new Error("当前浏览器不支持 Web Audio");
      audioContext = new AudioContextClass();
    }
    if (audioContext.state === "suspended") await audioContext.resume();
    return audioContext;
  };

  const stopAudio = () => {
    if (playbackTimer) {
      window.clearTimeout(playbackTimer);
      playbackTimer = null;
    }
    for (const source of activeSources) {
      try {
        source.stop();
      } catch {
        // 已经停止的音源无需处理。
      }
    }
    activeSources = new Set();
    nextStartTime = 0;
    setPlaying(false);
  };

  const schedulePlayingEnd = () => {
    if (playbackTimer) window.clearTimeout(playbackTimer);
    const remaining = audioContext
      ? Math.max(0, (nextStartTime - audioContext.currentTime) * 1000)
      : 0;
    playbackTimer = window.setTimeout(() => {
      playbackTimer = null;
      setPlaying(false);
    }, remaining + 180);
  };

  const updateProgress = () => {
    const percent = 8 + Math.min(84, Math.sqrt(audioSeconds + 0.1) * 16);
    els.bar.style.width = `${percent}%`;
    if (audioChunks > 0) {
      setStatus(
        els.status,
        `正在接收 ${audioChunks} 个音频片段 · ${audioSeconds.toFixed(1)} 秒`,
        "working",
      );
    }
  };

  const enqueuePcm = async (arrayBuffer, meta) => {
    const context = await ensureAudioContext();
    const view = new DataView(arrayBuffer);
    const sampleRate = Number(meta.sample_rate) || 48000;
    const sampleCount = Math.floor(view.byteLength / 2);
    if (sampleCount <= 0) return;

    const buffer = context.createBuffer(1, sampleCount, sampleRate);
    const channel = buffer.getChannelData(0);
    for (let index = 0; index < sampleCount; index += 1) {
      channel[index] = view.getInt16(index * 2, true) / 32768;
    }

    const source = context.createBufferSource();
    source.buffer = buffer;
    source.connect(context.destination);
    const startAt = Math.max(context.currentTime + 0.025, nextStartTime);
    source.start(startAt);
    nextStartTime = startAt + buffer.duration;
    activeSources.add(source);
    source.onended = () => activeSources.delete(source);
    setPlaying(true, "正在播放");
  };

  const resetPlaybackState = () => {
    stopAudio();
    fullTextParts = [];
    audioChunks = 0;
    audioSeconds = 0;
    pendingAudioMeta = [];
    stopping = false;
    els.bar.style.width = "0";
  };

  const failSession = (message, failedSocket = socket) => {
    if (failedSocket && failedSocket !== socket) return;
    if (readyTimer) window.clearTimeout(readyTimer);
    readyTimer = null;
    setStatus(els.status, message || "流式会话失败", "error");
    setBusy(els.stop, false);
    setBusy(els.auto, false);
    autoActive = false;
    autoStopRequested = false;
    stopping = false;
    socket = null;
    if (failedSocket) {
      readyReject?.(new Error(message));
      readyResolve = null;
      readyReject = null;
      try {
        failedSocket.close();
      } catch {
        // 已经关闭。
      }
    }
    resetPlaybackState();
  };

  const handleMessage = async (ws, event) => {
    if (ws !== socket) return;

    if (event.data instanceof ArrayBuffer || event.data instanceof Blob) {
      const meta = pendingAudioMeta.shift();
      if (!meta) throw new Error("收到了没有元数据的音频片段");
      const arrayBuffer = event.data instanceof Blob
        ? await event.data.arrayBuffer()
        : event.data;
      await enqueuePcm(arrayBuffer, meta);
      audioChunks += 1;
      audioSeconds += Number(meta.duration) || 0;
      updateProgress();
      return;
    }

    let data;
    try {
      data = JSON.parse(event.data);
    } catch {
      throw new Error("服务端返回了无法解析的消息");
    }

    if (data.type === "ready") {
      if (readyTimer) window.clearTimeout(readyTimer);
      readyTimer = null;
      readyResolve?.(true);
      readyResolve = null;
      readyReject = null;
      const continuityHint = data.short_sentence_stability
        ? "，短句语气自动续接"
        : "";
      const readyMessage = data.voice_lock === "anchor"
        ? "已连接 VoxCPM2，音色已固定" + continuityHint
        : data.reference_source === "library"
          ? "已连接 VoxCPM2，音色已锁定为音频库素材" + continuityHint
          : "已连接 VoxCPM2，音色已锁定为上传素材" + continuityHint;
      setStatus(els.status, readyMessage, "success");
      setPlaying(true, "等待音频");
      return;
    }

    if (data.type === "processing") {
      setStatus(
        els.status,
        data.continued
          ? "正在沿用上一段语气续写短句，首段音频即将到达…"
          : "VoxCPM2 正在生成，首段音频即将到达…",
        "working",
      );
      setPlaying(true, "正在生成");
      return;
    }

    if (data.type === "audio_chunk") {
      pendingAudioMeta.push(data);
      return;
    }

    if (data.type === "progress") {
      updateProgress();
      return;
    }

    if (data.type === "batch_done") {
      els.bar.style.width = "96%";
      setStatus(els.status, "这一段已生成，可继续追加文本", "success");
      if (autoActive && !autoStopRequested) {
        autoStopRequested = true;
        await stopSession({ save: true, name: "自动实时测试" });
      }
      return;
    }

    if (data.type === "cancelling") {
      setStatus(els.status, "正在停止当前生成…", "working");
      return;
    }

    if (data.type === "cancelled") {
      setStatus(els.status, "已停止当前生成", "neutral");
      return;
    }

    if (data.type === "done") {
      const record = data.record;
      els.bar.style.width = "100%";
      setStatus(
        els.status,
        record ? `已结束并保存：${record.name}` : "已结束，未保存",
        "success",
      );
      setBusy(els.stop, false);
      setBusy(els.auto, false);
      autoActive = false;
      autoStopRequested = false;
      stopping = false;
      if (record) notifyAudioChanged();
      socket = null;
      schedulePlayingEnd();
      try {
        ws.close(1000, "done");
      } catch {
        // 已经关闭。
      }
      return;
    }

    if (data.type === "error") {
      throw new Error(data.message || "流式合成失败");
    }
  };

  const openSession = async () => {
    resetPlaybackState();
    await ensureAudioContext();

    const mode = currentMode();
    let refAudioB64 = "";
    if (mode === "clone") {
      const refAudioId = els.refId?.value || "";
      const file = els.ref.files?.[0];
      if (!refAudioId && !file) {
        throw new Error("请从音频库选择素材，或上传一段参考音频");
      }
      if (!refAudioId) refAudioB64 = await fileToDataUrl(file);
    }

    const sessionMeta = {
      mode,
      language: "Auto",
      speaker: mode === "custom" ? els.speaker.value : "",
      instruct: mode === "custom"
        ? els.instruct.value
        : mode === "design"
          ? els.design.value
          : "",
      context: els.context?.value.trim() || "",
      style: els.style?.value.trim() || "",
      ref_text: mode === "clone" ? els.refText.value : "",
    };

    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${protocol}://${window.location.host}/ws/tts/stream`);
    ws.binaryType = "arraybuffer";
    socket = ws;
    messageChain = Promise.resolve();

    ws.addEventListener("message", event => {
      messageChain = messageChain
        .then(() => handleMessage(ws, event))
        .catch(error => failSession(error.message || String(error), ws));
    });
    ws.addEventListener("close", () => {
      if (socket !== ws) return;
      const message = stopping ? "连接已结束" : "流式连接意外断开";
      failSession(message, ws);
    });
    ws.addEventListener("error", () => {
      failSession("流式连接失败", ws);
    });

    await new Promise((resolve, reject) => {
      ws.addEventListener("open", resolve, { once: true });
      ws.addEventListener("error", () => reject(new Error("无法建立 WebSocket 连接")), {
        once: true,
      });
    });

    const ready = new Promise((resolve, reject) => {
      readyResolve = resolve;
      readyReject = reject;
      readyTimer = window.setTimeout(
        () => reject(new Error("等待服务端就绪超时")),
        180_000,
      );
    });

    const startPayload = { type: "start", ...sessionMeta };
    if (mode === "clone") {
      const refAudioId = els.refId?.value || "";
      if (refAudioId) startPayload.ref_audio_id = refAudioId;
      else startPayload.ref_audio_b64 = refAudioB64;
    }
    setStatus(els.status, "正在连接 VoxCPM2…", "working");
    ws.send(JSON.stringify(startPayload));

    try {
      await ready;
      return true;
    } catch (error) {
      failSession(error.message || "流式会话启动失败", ws);
      return false;
    }
  };

  const ensureSession = async () => {
    if (socket?.readyState === WebSocket.OPEN) return true;
    if (openingPromise) return openingPromise;
    openingPromise = openSession().finally(() => {
      openingPromise = null;
    });
    return openingPromise;
  };

  const sendText = async () => {
    if (autoActive) {
      setStatus(els.status, "自动测试进行中，请等待结束", "working");
      return;
    }
    const text = els.input.value.trim();
    if (!text) {
      setStatus(els.status, "请输入要合成的文本", "error");
      els.input.focus();
      return;
    }

    setBusy(els.send, true, "发送中…");
    try {
      if (!await ensureSession()) return;
      if (socket?.readyState !== WebSocket.OPEN) throw new Error("连接尚未就绪");
      fullTextParts.push(text);
      socket.send(JSON.stringify({
        type: "text",
        text,
        context: els.context?.value.trim() || "",
        style: els.style?.value.trim() || "",
      }));
      els.input.value = "";
      setStatus(els.status, "已发送，正在生成首段音频…", "working");
      setPlaying(true, "正在生成");
    } catch (error) {
      failSession(error.message || "发送失败");
    } finally {
      setBusy(els.send, false);
    }
  };

  const stopSession = async ({ save = true, name = "" } = {}) => {
    if (stopping) return;
    if (socket?.readyState !== WebSocket.OPEN) {
      setStatus(els.status, "没有进行中的会话", "error");
      return;
    }
    stopping = true;
    stopAudio();
    setBusy(els.stop, true, "正在结束…");
    setStatus(els.status, "正在停止生成并保存…", "working");
    socket.send(JSON.stringify({
      type: "stop",
      save,
      name,
      full_text: fullTextParts.join("\n"),
    }));
  };

  els.modeSwitch.addEventListener("change", () => {
    updateModePanels();
    if (currentMode() === "clone") ensureReferenceLibrary();
  });
  els.send.addEventListener("click", sendText);
  els.refId?.addEventListener("change", () => {
    if (els.refId.value) els.ref.value = "";
    stopReferencePreview();
    updateReferencePreview();
  });
  els.ref?.addEventListener("change", () => {
    if (els.ref.files?.[0]) els.refId.value = "";
    stopReferencePreview();
    updateReferencePreview();
  });
  els.refPreview?.addEventListener("click", async () => {
    const id = els.refId.value;
    if (!id) return;
    if (referencePreviewId === id && !referencePreview.paused) {
      referencePreview.pause();
      return;
    }
    if (referencePreviewId !== id) {
      referencePreviewId = id;
      referencePreview.src = api.audioUrl(id);
      referencePreview.load();
    }
    updateReferencePreview();
    try {
      await referencePreview.play();
    } catch (error) {
      referencePreviewId = null;
      updateReferencePreview();
      setStatus(els.status, error.message || "参考音频试听失败", "error");
    }
  });
  referencePreview.addEventListener("play", updateReferencePreview);
  referencePreview.addEventListener("pause", updateReferencePreview);
  referencePreview.addEventListener("ended", () => {
    referencePreviewId = null;
    updateReferencePreview();
  });
  referencePreview.addEventListener("error", () => {
    if (!referencePreviewId) return;
    referencePreviewId = null;
    updateReferencePreview();
    setStatus(els.status, "参考音频加载失败", "error");
  });
  window.addEventListener("view:changed", event => {
    if (event.detail?.viewId === "view-stream") ensureReferenceLibrary();
    else stopReferencePreview();
  });
  window.addEventListener("audio:changed", () => {
    referenceLibraryLoaded = false;
    if (document.getElementById("view-stream")?.classList.contains("active")) {
      ensureReferenceLibrary();
    }
  });
  els.stop.addEventListener("click", () => {
    if (autoActive) {
      autoActive = false;
      autoStopRequested = true;
    }
    stopSession({ save: true });
  });
  els.input.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      sendText();
    }
  });
  els.auto.addEventListener("click", async () => {
    if (autoActive || socket) {
      setStatus(els.status, "已有会话进行中", "error");
      return;
    }

    const customInput = els.modeSwitch.querySelector('input[value="custom"]');
    if (customInput) {
      customInput.checked = true;
      updateModePanels();
    }
    setBusy(els.auto, true, "测试中…");
    autoActive = true;
    autoStopRequested = false;
    try {
      if (!await ensureSession()) return;
      if (socket?.readyState !== WebSocket.OPEN) throw new Error("连接尚未就绪");
      fullTextParts = [AUTO_TEXT];
      socket.send(JSON.stringify({ type: "text", text: AUTO_TEXT }));
      setStatus(els.status, "自动测试进行中，VoxCPM2 正在增量生成…", "working");
      setPlaying(true, "自动测试播放中");
    } catch (error) {
      failSession(error.message || "自动测试启动失败");
    }
  });

  updateModePanels();
  if (document.getElementById("view-stream")?.classList.contains("active")) {
    ensureReferenceLibrary();
  }
}
