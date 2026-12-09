import { api } from "../api.js";
import { createPcmPlayer } from "../pcm-player.js?v=20261120-2";
import {
  $,
  $$,
  LANGUAGE_LABELS,
  MODE_LABELS,
  SPEAKER_LABELS,
  fillSelect,
  formatDuration,
  notifyAudioChanged,
  setStatus,
} from "../ui.js";

const DEFAULT_LOCAL_INSTRUCT = "自然、平稳的日常交流语气，语速适中，短句保持连贯，不要夸张起伏。";
const DEFAULT_DOUBAO_CONTEXT = "自然、克制的日常交流语气，语速平稳，短句也保持连贯。";

function formatPlayerTime(value) {
  const seconds = Number(value);
  if (!Number.isFinite(seconds) || seconds < 0) return "00:00";
  const minutes = Math.floor(seconds / 60);
  const remainder = Math.floor(seconds % 60);
  return String(minutes).padStart(2, "0") + ":" + String(remainder).padStart(2, "0");
}

function updatePlayButton(card, playing) {
  card.classList.toggle("is-playing", playing);
  const button = $('[data-role="create-result-toggle"]', card);
  const use = button?.querySelector("use");
  use?.setAttribute("href", playing ? "#icon-pause" : "#icon-play");
  button?.setAttribute("aria-label", playing ? "暂停音频" : "播放音频");
}

function stopResultAudio(card) {
  const audio = $('[data-role="create-result-audio"]', card);
  if (!audio) return;
  audio.pause();
  updatePlayButton(card, false);
}

function createElement(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function createIcon(iconId) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", iconId);
  svg.append(use);
  return svg;
}

function setReadiness(element, configured, readyText, pendingText) {
  if (!element) return;
  const dot = document.createElement("i");
  element.replaceChildren(dot, document.createTextNode(configured ? readyText : pendingText));
  element.dataset.tone = configured ? "success" : "warning";
}

function safeScriptTitle(text) {
  const normalized = String(text || "").replace(/\s+/g, " ").trim();
  if (!normalized) return "生成语音";
  const first = normalized.split(/[。！？!?；;\n]+/)[0].trim() || normalized;
  return first.length > 26 ? first.slice(0, 25) + "…" : first;
}

export function initCreateVoice() {
  const root = $('[data-role="create-page"]');
  if (!root) return;

  const els = {
    form: $('[data-role="create-form"]', root),
    prompt: $('[data-role="create-prompt"]', root),
    promptCount: $('[data-role="create-prompt-count"]', root),
    scriptBlock: $('[data-role="create-script-block"]', root),
    script: $('[data-role="create-script"]', root),
    scriptCount: $('[data-role="create-script-count"]', root),
    scriptNote: $('[data-role="create-script-note"]', root),
    status: $('[data-role="create-status"]', root),
    submit: $('button[type="submit"]', root),
    submitLabel: $('[data-role="create-submit-label"]', root),
    scriptOnly: $('[data-role="create-script-only"]', root),
    regenerate: $('[data-role="create-regenerate"]', root),
    stop: $('[data-role="create-stop"]', root),
    progress: $('[data-role="create-progress"]', root),
    progressTitle: $('[data-role="create-progress-title"]', root),
    progressNote: $('[data-role="create-progress-note"]', root),
    progressBar: $('[data-role="create-progress-bar"]', root),
    resultHost: $('[data-role="create-result-host"]', root),
    difyState: $('[data-role="create-dify-state"]', root),
    doubaoState: $('[data-role="create-doubao-state"]', root),
    doubaoServerState: $('[data-role="create-doubao-server-state"]', root),
    localPanel: $('[data-role="create-local-panel"]', root),
    doubaoPanel: $('[data-role="create-doubao-panel"]', root),
    localSpeaker: $('[data-role="create-local-speaker"]', root),
    localInstruct: $('[data-role="create-local-instruct"]', root),
    doubaoVoice: $('[data-role="create-doubao-voice"]', root),
    doubaoResource: $('[data-role="create-doubao-resource"]', root),
    doubaoSampleRate: $('[data-role="create-doubao-sample-rate"]', root),
    doubaoSpeechRate: $('[data-role="create-doubao-speech-rate"]', root),
    doubaoContext: $('[data-role="create-doubao-context"]', root),
    doubaoApiKey: $('[data-role="create-doubao-api-key"]', root),
    doubaoAppId: $('[data-role="create-doubao-app-id"]', root),
    doubaoAccessToken: $('[data-role="create-doubao-access-token"]', root),
    length: $('[data-role="create-length"]', root),
    name: $('[data-role="create-name"]', root),
  };

  if (!els.form || !els.prompt || !els.script || !els.resultHost) return;

  const providerButtons = $$('[data-create-provider]', root);
  let provider = "local";
  let difyConfig = null;
  let doubaoConfig = null;
  let busy = false;
  let controlStates = [];
  let abortController = null;
  let socket = null;
  let socketOpening = null;
  let messageChain = Promise.resolve();
  let activeRun = null;
  let pendingStreamAudioMeta = [];
  const pcmPlayer = createPcmPlayer();
  let liveCard = null;
  let liveCardTitle = "";
  let userStopped = false;

  const updatePromptCount = () => {
    if (els.promptCount) els.promptCount.textContent = String(els.prompt.value.length);
  };

  const updateScriptCount = () => {
    if (els.scriptCount) els.scriptCount.textContent = String(els.script.value.trim().length) + " 字";
  };

  const setProvider = nextProvider => {
    provider = nextProvider === "doubao" ? "doubao" : "local";
    providerButtons.forEach(button => {
      const active = button.dataset.createProvider === provider;
      button.classList.toggle("is-active", active);
      button.setAttribute("aria-pressed", active ? "true" : "false");
    });
    if (els.localPanel) els.localPanel.hidden = provider !== "local";
    if (els.doubaoPanel) els.doubaoPanel.hidden = provider !== "doubao";
  };

  const setProgress = (title, note, percent = 15) => {
    if (!els.progress) return;
    els.progress.hidden = false;
    if (els.progressTitle) els.progressTitle.textContent = title;
    if (els.progressNote) els.progressNote.textContent = note;
    if (els.progressBar) els.progressBar.style.width = String(Math.min(100, Math.max(0, percent))) + "%";
  };

  const removeLiveResult = () => {
    liveCard?.remove();
    liveCard = null;
    liveCardTitle = "";
  };

  const ensureLiveResult = text => {
    const title = safeScriptTitle(text);
    if (liveCard && liveCardTitle === title) return liveCard;
    removeLiveResult();
    liveCardTitle = title;

    const card = createElement("article", "create-live-card is-streaming");
    card.dataset.role = "create-live-result";
    card.setAttribute("aria-label", "正在实时生成：" + title);
    const head = createElement("header", "create-live-head");
    const copy = createElement("div");
    const kicker = createElement("span", "create-live-kicker");
    kicker.append(createElement("i"), document.createTextNode("流式生成中"));
    copy.append(kicker, createElement("h2", "", title));
    const state = createElement("strong", "create-live-state", "正在准备语音连接…");
    state.dataset.role = "create-live-state";
    head.append(copy, state);

    const wave = createElement("div", "create-live-wave");
    wave.setAttribute("aria-hidden", "true");
    for (let index = 0; index < 30; index += 1) wave.append(createElement("i"));
    const meta = createElement("p", "create-live-meta", "音频到达后会立即进入当前页播放队列。");
    meta.dataset.role = "create-live-meta";
    card.append(head, wave, meta);
    els.resultHost.append(card);
    liveCard = card;
    window.setTimeout(() => {
      card.scrollIntoView({
        behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
        block: "nearest",
      });
    }, 60);
    return card;
  };

  const setLiveState = (text, detail = "") => {
    if (!liveCard) return;
    const state = $('[data-role="create-live-state"]', liveCard);
    const meta = $('[data-role="create-live-meta"]', liveCard);
    if (state) state.textContent = text;
    if (meta && detail) meta.textContent = detail;
  };

  const handleStreamChunk = async (arrayBuffer, metaValue, run) => {
    if (run.discardAudio) return;
    const meta = metaValue && typeof metaValue === "object" ? metaValue : {};
    const buffer = arrayBuffer instanceof ArrayBuffer
      ? arrayBuffer
      : arrayBuffer?.buffer?.slice(
        arrayBuffer.byteOffset || 0,
        (arrayBuffer.byteOffset || 0) + (arrayBuffer.byteLength || 0),
      );
    if (!(buffer instanceof ArrayBuffer)) throw new Error("收到无法识别的流式音频片段");

    const played = await pcmPlayer.enqueue(buffer, meta);
    if (!played) return;
    run.chunks += 1;
    run.audioSeconds += Number(meta.duration) || 0;
    const rate = Number(meta.sample_rate) || run.sampleRate || 24000;
    run.sampleRate = rate;
    ensureLiveResult(run.text);
    liveCard?.classList.add("is-playing");
    setLiveState(
      "正在边生成边播放",
      "已接收 " + run.chunks + " 段 · " + run.audioSeconds.toFixed(1) + " 秒音频 · " + Math.round(rate / 1000) + " kHz",
    );
    setProgress(
      "正在流式播放",
      "已接收 " + run.chunks + " 段音频，声音会边生成边播出…",
      Math.min(94, 70 + Math.sqrt(run.audioSeconds + 0.1) * 8),
    );
  };

  const setDoubaoServerState = (configured, title, note) => {
    if (!els.doubaoServerState) return;
    els.doubaoServerState.dataset.tone = configured ? "success" : "warning";
    const dot = document.createElement("i");
    const copy = createElement("div");
    copy.append(createElement("strong", "", title), createElement("span", "", note));
    els.doubaoServerState.replaceChildren(dot, copy);
  };

  const beginBusy = () => {
    if (busy) return false;
    busy = true;
    controlStates = $$("input, select, textarea, button", els.form).map(control => ({
      control,
      disabled: control.disabled,
    }));
    controlStates.forEach(({ control }) => {
      control.disabled = true;
    });
    els.form.setAttribute("aria-busy", "true");
    els.form.classList.add("is-generating");
    if (els.stop) {
      els.stop.hidden = false;
      els.stop.disabled = false;
    }
    if (els.submitLabel) els.submitLabel.textContent = "处理中…";
    setProgress("正在创作文案", "Dify 正在根据你的要求组织正文…", 14);
    return true;
  };

  const finishBusy = () => {
    if (!busy) return;
    busy = false;
    controlStates.forEach(({ control, disabled }) => {
      control.disabled = disabled;
    });
    controlStates = [];
    els.form.removeAttribute("aria-busy");
    els.form.classList.remove("is-generating");
    if (els.stop) {
      els.stop.hidden = true;
      els.stop.disabled = false;
    }
    if (els.submitLabel) els.submitLabel.textContent = "生成文案并流式播放";
    if (els.progress) {
      window.setTimeout(() => {
        if (!busy && els.progress) {
          els.progress.hidden = true;
          if (els.progressBar) els.progressBar.style.width = "0%";
        }
      }, 260);
    }
  };

  const currentMaxChars = () => {
    const value = Number(els.length?.value || difyConfig?.default_script_chars || 600);
    return Number.isFinite(value) && value >= 100 ? Math.round(value) : 600;
  };

  const renderScript = result => {
    const text = String(result?.text || "").trim();
    if (!text) throw new Error("AI 没有返回可朗读的正文");
    els.script.value = text;
    if (els.scriptBlock) els.scriptBlock.hidden = false;
    if (els.regenerate) els.regenerate.hidden = false;
    els.script.maxLength = Number(difyConfig?.max_script_chars) || 5000;
    updateScriptCount();
    if (els.scriptNote) {
      els.scriptNote.textContent = result?.truncated
        ? "正文已按目标长度截取，合成前仍可手动调整。"
        : "可以在合成前手动调整正文和标点。";
    }
  };

  const createScript = async controller => {
    const prompt = els.prompt.value.trim();
    if (!prompt) {
      setStatus(els.status, "请先描述你希望生成的内容", "error");
      els.prompt.focus();
      throw new Error("请先描述你希望生成的内容");
    }
    setProgress("正在创作文案", "Dify 正在理解要求并整理可朗读正文…", 24);
    const result = await api.createScript(
      { prompt, max_chars: currentMaxChars() },
      { signal: controller.signal },
    );
    renderScript(result);
    setProgress("文案已生成", "正在准备语音合成…", 52);
    return String(result.text || "").trim();
  };

  const doubaoCredentials = () => {
    const apiKey = els.doubaoApiKey?.value.trim() || "";
    const appId = els.doubaoAppId?.value.trim() || "";
    const accessToken = els.doubaoAccessToken?.value.trim() || "";
    if (!apiKey && (appId || accessToken) && !(appId && accessToken)) {
      throw new Error("旧版凭证需要同时填写 App ID 和 Access Token");
    }
    if (!doubaoConfig?.configured && !apiKey && !(appId && accessToken)) {
      throw new Error("豆包服务端尚未配置凭证，请展开“豆包凭证设置”填写语音 API Key");
    }
    return { apiKey, appId, accessToken };
  };

  const generateLocal = async (text, controller) => {
    if (!els.localSpeaker?.value) throw new Error("请选择本地预设音色");
    ensureLiveResult(text);
    setLiveState("正在连接 VoxCPM2…", "首次加载模型可能需要稍等，音频到达后会立即播放。");
    setProgress("正在连接本地语音", "VoxCPM2 正在准备流式会话…", 58);

    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(protocol + "://" + window.location.host + "/ws/tts/stream");
    ws.binaryType = "arraybuffer";
    pendingStreamAudioMeta = [];

    return await new Promise((resolve, reject) => {
      let settled = false;
      let chain = Promise.resolve();
      const run = {
        kind: "local",
        text,
        socket: ws,
        chunks: 0,
        audioSeconds: 0,
        sampleRate: 48000,
        ready: false,
        stopRequested: false,
        timeout: 0,
        resolve: null,
        reject: null,
      };

      const cleanup = () => {
        window.clearTimeout(run.timeout);
        controller.signal.removeEventListener("abort", onAbort);
        if (activeRun === run) activeRun = null;
      };
      const finish = record => {
        if (settled) return;
        settled = true;
        cleanup();
        try {
          ws.close(1000, "done");
        } catch {
          // 服务端可能已经关闭连接。
        }
        if (!record?.id) {
          reject(new Error("本地语音已生成，但没有返回音频记录"));
          return;
        }
        resolve(record);
      };
      const fail = error => {
        if (settled) return;
        settled = true;
        cleanup();
        try {
          ws.close();
        } catch {
          // 已关闭。
        }
        reject(error);
      };
      const onAbort = () => {
        const abortError = new Error("已停止生成");
        abortError.name = "AbortError";
        fail(abortError);
      };

      run.resolve = finish;
      run.reject = fail;
      run.timeout = window.setTimeout(
        () => fail(new Error("等待本地流式语音完成超时")),
        300_000,
      );
      activeRun = run;
      controller.signal.addEventListener("abort", onAbort, { once: true });

      ws.addEventListener("open", () => {
        ws.send(JSON.stringify({
          type: "start",
          mode: "custom",
          language: "Auto",
          speaker: els.localSpeaker.value,
          instruct: els.localInstruct?.value.trim() || DEFAULT_LOCAL_INSTRUCT,
          context: "",
          style: "",
        }));
      });

      ws.addEventListener("message", event => {
        chain = chain
          .then(async () => {
            if (settled) return;
            if (event.data instanceof ArrayBuffer || event.data instanceof Blob) {
              const meta = pendingStreamAudioMeta.shift();
              if (!meta) throw new Error("收到本地音频片段但缺少元数据");
              const buffer = event.data instanceof Blob
                ? await event.data.arrayBuffer()
                : event.data;
              await handleStreamChunk(buffer, meta, run);
              return;
            }

            let data;
            try {
              data = JSON.parse(event.data);
            } catch {
              throw new Error("本地流式服务返回了无法解析的消息");
            }

            if (data.type === "ready") {
              run.ready = true;
              run.sampleRate = Number(data.sample_rate) || run.sampleRate;
              setLiveState("本地模型已就绪", "正在发送朗读文稿，等待首段音频…");
              setProgress("本地模型已就绪", "正在生成首段音频…", 64);
              ws.send(JSON.stringify({ type: "text", text }));
              return;
            }
            if (data.type === "processing") {
              setLiveState("正在生成首段音频", "VoxCPM2 正在推理，首段到达后会立即播放。");
              setProgress("VoxCPM2 正在合成", "正在生成首段音频，请稍候…", 68);
              return;
            }
            if (data.type === "audio_chunk") {
              pendingStreamAudioMeta.push(data);
              return;
            }
            if (data.type === "progress") {
              return;
            }
            if (data.type === "batch_done") {
              setLiveState("语音已生成，正在写入音频库", "已播放的片段会继续播完，同时保存完整 WAV。");
              setProgress("正在保存音频", "正在把完整语音写入音频库…", 96);
              ws.send(JSON.stringify({
                type: "stop",
                save: true,
                full_text: text,
                name: els.name?.value.trim() || "",
              }));
              return;
            }
            if (data.type === "cancelling") {
              setLiveState("正在停止生成", "已完成片段仍会保存到音频库。");
              return;
            }
            if (data.type === "cancelled") {
              setLiveState("生成已停止", "正在保存已完成片段…");
              return;
            }
            if (data.type === "done") {
              finish(data.record);
              return;
            }
            if (data.type === "error") {
              throw new Error(data.message || "本地流式语音合成失败");
            }
          })
          .catch(fail);
      });
      ws.addEventListener("close", () => {
        if (!settled) fail(new Error("本地流式连接意外断开"));
      });
      ws.addEventListener("error", () => {
        if (!settled) fail(new Error("无法建立本地流式连接"));
      });
    });
  };

  const ensureDoubaoSocket = async () => {
    if (socket?.readyState === WebSocket.OPEN) return socket;
    if (socketOpening) return socketOpening;

    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(protocol + "://" + window.location.host + "/ws/doubao/stream");
    ws.binaryType = "arraybuffer";
    socket = ws;
    messageChain = Promise.resolve();

    ws.addEventListener("message", event => {
      messageChain = messageChain
        .then(() => handleDoubaoMessage(event.data))
        .catch(error => rejectActiveRun(error));
    });

    ws.addEventListener("close", () => {
      if (socket === ws) socket = null;
      if (socketOpening) socketOpening = null;
      if (activeRun) {
        rejectActiveRun(new Error("豆包连接意外断开，请重试"));
      }
    });

    ws.addEventListener("error", () => {
      if (activeRun) rejectActiveRun(new Error("豆包连接异常，请检查网络和凭证"));
    });

    socketOpening = new Promise((resolve, reject) => {
      const timer = window.setTimeout(() => {
        cleanup();
        reject(new Error("连接豆包语音超时"));
      }, 20_000);
      const cleanup = () => {
        window.clearTimeout(timer);
        ws.removeEventListener("open", onOpen);
        ws.removeEventListener("error", onError);
      };
      const onOpen = () => {
        cleanup();
        socketOpening = null;
        resolve(ws);
      };
      const onError = () => {
        cleanup();
        socketOpening = null;
        reject(new Error("无法建立豆包连接"));
      };
      ws.addEventListener("open", onOpen, { once: true });
      ws.addEventListener("error", onError, { once: true });
    });
    return socketOpening;
  };

  const rejectActiveRun = error => {
    if (!activeRun) return;
    const run = activeRun;
    activeRun = null;
    window.clearTimeout(run.timeout);
    if (run.reject) run.reject(error);
  };

  const handleDoubaoMessage = async eventData => {
    if (!activeRun || activeRun.kind !== "doubao") return;
    const run = activeRun;

    if (eventData instanceof ArrayBuffer || eventData instanceof Blob) {
      const meta = pendingStreamAudioMeta.shift();
      if (!meta) throw new Error("收到豆包音频片段但缺少元数据");
      const buffer = eventData instanceof Blob ? await eventData.arrayBuffer() : eventData;
      await handleStreamChunk(buffer, meta, run);
      return;
    }

    let data;
    try {
      data = JSON.parse(eventData);
    } catch {
      throw new Error("豆包流式服务返回了无法解析的消息");
    }

    if (data.type === "connecting") {
      setLiveState("正在连接豆包语音", data.message || "正在完成鉴权与会话初始化…");
      setProgress("正在连接豆包", data.message || "正在完成鉴权与会话初始化…", 58);
      return;
    }
    if (data.type === "ready") {
      run.ready = true;
      run.sampleRate = Number(data.sample_rate) || run.sampleRate;
      setLiveState("豆包会话已就绪", "正在发送朗读文稿，首段音频到达后立即播放。");
      setProgress("豆包会话已就绪", "正在发送朗读文稿…", 62);
      socket?.send(JSON.stringify({ type: "text", text: run.text }));
      return;
    }
    if (data.type === "processing") {
      setLiveState("豆包正在合成", "已发送 " + (data.chars || run.text.length) + " 字，等待首段音频…");
      setProgress("豆包正在合成", "已发送 " + (data.chars || run.text.length) + " 字，等待首段音频…", 69);
      return;
    }
    if (data.type === "audio_chunk") {
      pendingStreamAudioMeta.push(data);
      return;
    }
    if (data.type === "sentence_start") {
      setLiveState("正在播放", data.text ? "当前句：" + data.text : "正在接收豆包音频…");
      return;
    }
    if (data.type === "tts_ended") {
      setLiveState("合成结束", "正在整理并保存完整音频…");
      return;
    }
    if (data.type === "cancelling") {
      setLiveState("正在停止生成", "已完成片段仍会保存到音频库。");
      setProgress("正在停止豆包语音", "已完成片段仍会保存到音频库…", 82);
      return;
    }
    if (data.type === "cancelled") {
      window.clearTimeout(run.timeout);
      activeRun = null;
      if (data.record?.id) {
        run.resolve(data.record);
      } else {
        run.reject(new Error("已停止生成"));
      }
      return;
    }
    if (data.type === "done") {
      window.clearTimeout(run.timeout);
      activeRun = null;
      if (!data.record?.id) {
        run.reject(new Error("豆包语音已生成，但没有返回音频记录"));
        return;
      }
      setLiveState("语音已生成", "正在整理当前页播放器和音频库记录…");
      setProgress("语音已生成", "正在整理当前页播放器…", 98);
      run.resolve(data.record);
      return;
    }
    if (data.type === "error") {
      rejectActiveRun(new Error(data.message || "豆包语音合成失败"));
    }
  };

  const generateDoubao = async text => {
    const credentials = doubaoCredentials();
    if (!els.doubaoVoice?.value) throw new Error("请选择豆包音色");
    ensureLiveResult(text);
    setLiveState("正在复用或建立豆包连接", "连接就绪后会立即发送文稿并流式播放。");
    const ws = await ensureDoubaoSocket();
    setProgress("正在准备豆包语音", "正在复用或建立语音连接…", 57);
    pendingStreamAudioMeta = [];

    return await new Promise((resolve, reject) => {
      const run = {
        kind: "doubao",
        text,
        socket: ws,
        resolve,
        reject,
        chunks: 0,
        audioSeconds: 0,
        sampleRate: Number(els.doubaoSampleRate?.value || doubaoConfig?.sample_rate || 24000),
        ready: false,
        timeout: window.setTimeout(() => {
          rejectActiveRun(new Error("等待豆包语音完成超时"));
        }, 180_000),
      };
      activeRun = run;
      try {
        ws.send(JSON.stringify({
          type: "start",
          api_key: credentials.apiKey,
          app_id: credentials.appId,
          access_token: credentials.accessToken,
          voice_type: els.doubaoVoice.value,
          resource_id: els.doubaoResource?.value || doubaoConfig?.resource_id || "seed-tts-2.0",
          sample_rate: run.sampleRate,
          speech_rate: Number(els.doubaoSpeechRate?.value || 0),
          context: els.doubaoContext?.value.trim() || DEFAULT_DOUBAO_CONTEXT,
        }));
      } catch (error) {
        rejectActiveRun(error);
      }
    });
  };

  const buildResultCard = record => {
    const mode = record.mode || (provider === "doubao" ? "doubao" : "custom");
    const duration = Number(record.duration) || 0;
    const speaker = mode === "doubao"
      ? doubaoConfig?.voices?.[record.speaker] || record.speaker || ""
      : SPEAKER_LABELS[record.speaker] || record.speaker || "";
    const language = record.language ? LANGUAGE_LABELS[record.language] || record.language : "";
    const metadata = [
      MODE_LABELS[mode] || (mode === "doubao" ? "豆包语音" : "本地语音"),
      speaker,
      language,
      duration ? formatDuration(duration) : "",
      record.created_at,
    ].filter(Boolean);
    const name = record.name || safeScriptTitle(record.text);
    const audioUrl = api.audioUrl(record.id);
    const downloadUrl = api.audioUrl(record.id, true);

    const card = createElement("article", "generation-result create-result-card");
    card.dataset.role = "create-result";
    card.setAttribute("aria-label", "生成结果：" + name);

    const head = createElement("header", "generation-result-head");
    const titleWrap = createElement("div", "generation-result-title");
    const kicker = createElement("span", "generation-result-kicker");
    kicker.append(createElement("i"), document.createTextNode(provider === "doubao" ? "豆包语音 · 生成完成" : "本地语音 · 生成完成"));
    const title = createElement("h2", "", name);
    const meta = createElement("div", "generation-result-meta");
    metadata.forEach(item => meta.append(createElement("span", "", item)));
    titleWrap.append(kicker, title, meta);

    const actions = createElement("div", "generation-result-actions");
    const saved = createElement("span", "generation-result-saved");
    saved.append(createElement("i"), document.createTextNode("已保存到音频库"));
    const libraryLink = createElement("a", "btn btn-ghost generation-result-download", "打开音频库");
    libraryLink.href = "#view-library";
    const download = createElement("a", "btn btn-ghost generation-result-download", "下载 WAV");
    download.href = downloadUrl;
    download.download = "";
    actions.append(saved, libraryLink, download);
    head.append(titleWrap, actions);

    const player = createElement("div", "inline-audio-player");
    const toggle = createElement("button", "inline-audio-toggle");
    toggle.type = "button";
    toggle.dataset.role = "create-result-toggle";
    toggle.setAttribute("aria-label", "播放音频");
    toggle.append(createIcon("#icon-play"));
    const wave = createElement("div", "inline-audio-wave");
    wave.setAttribute("aria-hidden", "true");
    for (let index = 0; index < 22; index += 1) wave.append(createElement("span"));
    const progressWrap = createElement("div", "inline-audio-progress");
    const seek = document.createElement("input");
    seek.type = "range";
    seek.min = "0";
    seek.max = String(Math.max(0, duration));
    seek.value = "0";
    seek.step = "0.1";
    seek.dataset.role = "create-result-seek";
    seek.setAttribute("aria-label", "播放进度");
    const times = createElement("div", "inline-audio-times");
    const current = createElement("span", "", "00:00");
    current.dataset.role = "create-result-current";
    const total = createElement("span", "", formatPlayerTime(duration));
    total.dataset.role = "create-result-duration";
    times.append(current, total);
    progressWrap.append(seek, times);
    const audio = document.createElement("audio");
    audio.dataset.role = "create-result-audio";
    audio.src = audioUrl;
    audio.preload = "metadata";
    player.append(toggle, wave, progressWrap, audio);

    const state = createElement("p", "create-result-state", "准备自动播放…");
    state.dataset.role = "create-result-state";
    card.append(head, player, state);
    return card;
  };

  const bindResultPlayer = (card, record) => {
    const audio = $('[data-role="create-result-audio"]', card);
    const toggle = $('[data-role="create-result-toggle"]', card);
    const seek = $('[data-role="create-result-seek"]', card);
    const current = $('[data-role="create-result-current"]', card);
    const durationLabel = $('[data-role="create-result-duration"]', card);
    const resultState = $('[data-role="create-result-state"]', card);

    const syncProgress = () => {
      const fallbackDuration = Number(record.duration) || 0;
      const totalValue = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : fallbackDuration;
      const position = Number.isFinite(audio.currentTime) ? audio.currentTime : 0;
      const percent = totalValue > 0 ? Math.min(100, (position / totalValue) * 100) : 0;
      seek.max = String(totalValue);
      seek.value = String(Math.min(position, totalValue));
      seek.style.setProperty("--seek-progress", String(percent) + "%");
      current.textContent = formatPlayerTime(position);
      durationLabel.textContent = formatPlayerTime(totalValue);
    };

    toggle.addEventListener("click", () => {
      if (pcmPlayer.isActive()) {
        pcmPlayer.stop();
        updatePlayButton(card, false);
        resultState.textContent = "实时播放已停止，可点击从头重播";
        return;
      }
      if (audio.paused || audio.ended) {
        if (audio.ended) audio.currentTime = 0;
        audio.play().catch(error => setStatus(els.status, error.message || "音频播放失败", "error"));
      } else {
        audio.pause();
      }
    });
    seek.addEventListener("input", () => {
      if (pcmPlayer.isActive()) pcmPlayer.stop();
      const totalValue = Number.isFinite(audio.duration) && audio.duration > 0 ? audio.duration : Number(record.duration) || 0;
      if (totalValue <= 0) return;
      audio.currentTime = Math.min(Number(seek.value) || 0, totalValue);
      syncProgress();
    });
    audio.addEventListener("loadedmetadata", syncProgress);
    audio.addEventListener("timeupdate", syncProgress);
    audio.addEventListener("play", () => {
      updatePlayButton(card, true);
      resultState.textContent = "正在播放";
    });
    audio.addEventListener("pause", () => {
      updatePlayButton(card, false);
      if (!audio.ended) resultState.textContent = "已暂停";
    });
    audio.addEventListener("ended", () => {
      updatePlayButton(card, false);
      resultState.textContent = "播放完成";
      syncProgress();
    });
    audio.addEventListener("error", () => setStatus(els.status, "音频加载失败，请稍后重试", "error"));
    syncProgress();
    return { audio, resultState };
  };

  const showResult = async (record, { autoPlay = true } = {}) => {
    removeLiveResult();
    const cards = $$('[data-role="create-result"]', els.resultHost);
    cards.forEach(card => {
      stopResultAudio(card);
      card.remove();
    });
    const card = buildResultCard(record);
    els.resultHost.append(card);
    const player = bindResultPlayer(card, record);
    window.setTimeout(() => {
      card.scrollIntoView({
        behavior: window.matchMedia?.("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
        block: "nearest",
      });
    }, 80);

    if (!autoPlay) {
      updatePlayButton(card, false);
      player.resultState.textContent = "生成已停止，已完成片段可点击重播";
      setStatus(els.status, "已停止生成，已完成片段已保存到音频库", "neutral");
      return;
    }

    if (pcmPlayer.isActive()) {
      updatePlayButton(card, true);
      player.resultState.textContent = "正在播放最后一段流式音频";
      setStatus(els.status, "生成完成，音频已保存；流式播放结束后可从头重播", "success");
      pcmPlayer.waitForIdle().then(() => {
        if (!card.isConnected) return;
        updatePlayButton(card, false);
        player.resultState.textContent = "流式播放完成，可点击重播";
      });
      return;
    }

    await new Promise(resolve => window.requestAnimationFrame(resolve));
    try {
      await player.audio.play();
      player.resultState.textContent = "正在自动播放";
      setStatus(els.status, "生成完成，音频已自动播放并保存到音频库", "success");
    } catch {
      player.resultState.textContent = "已生成，点击播放按钮试听";
      setStatus(els.status, "生成完成，音频已保存；点击下方播放按钮试听", "success");
    }
  };

  const runGeneration = async ({ regenerate = false } = {}) => {
    if (busy) return;
    if (!regenerate && !els.prompt.value.trim()) {
      setStatus(els.status, "请先描述你希望生成的内容", "error");
      els.prompt.focus();
      return;
    }
    if (regenerate && !els.script.value.trim()) {
      setStatus(els.status, "当前没有可合成的文稿", "error");
      els.script.focus();
      return;
    }
    if (!beginBusy()) return;
    pcmPlayer.stop();
    removeLiveResult();
    $$('[data-role="create-result"]', els.resultHost).forEach(card => {
      stopResultAudio(card);
      card.remove();
    });
    userStopped = false;
    try {
      await pcmPlayer.ensure();
    } catch (error) {
      finishBusy();
      setStatus(els.status, error.message || "当前浏览器无法进行流式播放", "error");
      return;
    }
    const controller = new AbortController();
    abortController = controller;
    try {
      let script = els.script.value.trim();
      if (!regenerate) {
        script = await createScript(controller);
      } else {
        setProgress("正在合成语音", provider === "doubao" ? "准备发送到豆包语音…" : "VoxCPM2 正在生成音频…", 60);
      }
      if (!script) throw new Error("朗读文稿不能为空");
      const record = provider === "doubao"
        ? await generateDoubao(script)
        : await generateLocal(script, controller);
      setProgress(
        userStopped ? "生成已停止" : "生成完成",
        userStopped ? "已完成片段已写入音频库…" : "音频已写入音频库，正在准备播放…",
        100,
      );
      notifyAudioChanged();
      await showResult(record, { autoPlay: !userStopped });
    } catch (error) {
      pcmPlayer.stop();
      removeLiveResult();
      if (error?.name === "AbortError" || error?.message === "已停止生成") {
        setStatus(els.status, "已停止生成", "neutral");
      } else {
        setStatus(els.status, error.message || "生成失败，请稍后重试", "error");
      }
    } finally {
      abortController = null;
      finishBusy();
    }
  };

  const runScriptOnly = async () => {
    if (busy) return;
    if (!els.prompt.value.trim()) {
      setStatus(els.status, "请先描述你希望生成的内容", "error");
      els.prompt.focus();
      return;
    }
    if (!beginBusy()) return;
    const controller = new AbortController();
    abortController = controller;
    try {
      const text = await createScript(controller);
      setProgress("文案已生成", "可以继续编辑，或点击“按当前文稿重新合成”", 100);
      setStatus(els.status, "文案生成完成，共 " + text.length + " 字", "success");
    } catch (error) {
      if (error?.name === "AbortError") setStatus(els.status, "已停止生成", "neutral");
      else setStatus(els.status, error.message || "文案生成失败", "error");
    } finally {
      abortController = null;
      finishBusy();
    }
  };

  const stopGeneration = () => {
    if (!busy) return;
    const run = activeRun;
    if (run?.socket) {
      userStopped = true;
      run.stopRequested = true;
      run.discardAudio = true;
      pcmPlayer.stop();
      if (run.socket.readyState === WebSocket.OPEN) {
        if (run.kind === "local") {
          setProgress("正在停止本地语音", "正在保存已经生成的部分音频…", 82);
          run.socket.send(JSON.stringify({
            type: "stop",
            save: true,
            full_text: run.text,
            name: els.name?.value.trim() || "",
          }));
        } else {
          setProgress("正在停止豆包语音", "正在保存已经生成的部分音频…", 82);
          run.socket.send(JSON.stringify({ type: "stop" }));
        }
        window.setTimeout(() => {
          if (activeRun === run) {
            rejectActiveRun(new Error("已停止生成"));
            removeLiveResult();
          }
        }, 12_000);
        return;
      }
      run.reject(new Error("已停止生成"));
      removeLiveResult();
      return;
    }
    if (abortController) {
      abortController.abort();
      setStatus(els.status, "已停止生成", "neutral");
    }
  };

  const loadConfig = async () => {
    const [creationResult, doubaoResult] = await Promise.allSettled([
      api.creationConfig(),
      api.doubaoConfig(),
    ]);

    if (creationResult.status === "fulfilled") {
      difyConfig = creationResult.value;
      setReadiness(els.difyState, Boolean(difyConfig.configured), "Dify 已连接", "等待 Dify 配置");
      const maxChars = Number(difyConfig.max_script_chars) || 5000;
      if (els.length) {
        const wanted = [300, 600, 1200, 2000].filter(value => value <= maxChars);
        if (!wanted.length) wanted.push(maxChars);
        fillSelect(els.length, wanted, Math.min(Number(difyConfig.default_script_chars) || 600, maxChars), {
          300: "短篇 · 约 300 字",
          600: "适中 · 约 600 字",
          1200: "较长 · 约 1200 字",
          2000: "长篇 · 约 2000 字",
          [maxChars]: "上限 · 约 " + maxChars + " 字",
        });
      }
      if (els.submit) els.submit.disabled = !difyConfig.configured;
      if (!difyConfig.configured) {
        setStatus(els.status, "Dify 尚未配置，请联系管理员设置 DIFY_API_KEY", "error");
      }
    } else {
      setReadiness(els.difyState, false, "Dify 已连接", "Dify 状态未知");
    }

    if (doubaoResult.status === "fulfilled") {
      doubaoConfig = doubaoResult.value;
      const voices = doubaoConfig.voices || {};
      const voiceValues = Object.keys(voices);
      if (els.doubaoVoice && voiceValues.length) {
        fillSelect(els.doubaoVoice, voiceValues, doubaoConfig.voice_type, voices);
      }
      const resources = doubaoConfig.resources || {};
      const resourceValues = Object.keys(resources);
      if (els.doubaoResource && resourceValues.length) {
        fillSelect(els.doubaoResource, resourceValues, doubaoConfig.resource_id, resources);
      }
      if (els.doubaoSampleRate) els.doubaoSampleRate.value = String(doubaoConfig.sample_rate || 24000);
      if (els.doubaoSpeechRate) els.doubaoSpeechRate.value = String(doubaoConfig.speech_rate || 0);
      const configured = Boolean(doubaoConfig.configured);
      setReadiness(els.doubaoState, configured, "豆包已配置", "豆包待配置");
      setDoubaoServerState(
        configured,
        configured ? "服务端凭证已就绪" : "服务端凭证未配置",
        configured ? "留空即可使用服务端连接" : "可展开凭证设置临时填写语音 API Key",
      );
    } else {
      setReadiness(els.doubaoState, false, "豆包已配置", "豆包状态未知");
      setDoubaoServerState(false, "无法读取豆包配置", "请检查后端服务是否在线");
    }
  };

  providerButtons.forEach(button => {
    button.addEventListener("click", () => setProvider(button.dataset.createProvider));
  });
  els.prompt.addEventListener("input", updatePromptCount);
  els.script.addEventListener("input", updateScriptCount);
  els.prompt.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      runGeneration();
    }
  });
  els.script.addEventListener("keydown", event => {
    if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
      event.preventDefault();
      runGeneration({ regenerate: true });
    }
  });
  $$('[data-create-example]', root).forEach(button => {
    button.addEventListener("click", () => {
      els.prompt.value = button.dataset.createExample || "";
      updatePromptCount();
      els.prompt.focus();
    });
  });
  els.form.addEventListener("submit", event => {
    event.preventDefault();
    runGeneration();
  });
  els.scriptOnly.addEventListener("click", runScriptOnly);
  els.regenerate.addEventListener("click", () => runGeneration({ regenerate: true }));
  els.stop.addEventListener("click", stopGeneration);

  window.addEventListener("view:changed", event => {
    if (event.detail?.viewId !== "view-create") {
      if (busy) stopGeneration();
      pcmPlayer.stop();
      removeLiveResult();
      $$('[data-role="create-result"]', els.resultHost).forEach(stopResultAudio);
    }
  });
  window.addEventListener("beforeunload", () => {
    pcmPlayer.stop();
    try {
      activeRun?.socket?.close(1000, "page closed");
      socket?.close(1000, "page closed");
    } catch {
      // 已经关闭。
    }
  });

  setProvider("local");
  updatePromptCount();
  updateScriptCount();
  if (els.doubaoContext) els.doubaoContext.placeholder = DEFAULT_DOUBAO_CONTEXT;
  if (els.stop) els.stop.hidden = true;
  loadConfig();
}
