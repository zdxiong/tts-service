// 浏览器端 PCM s16le 流式播放器：低延迟排队播放，不等待整段 WAV 生成完成。
export function createPcmPlayer() {
  let context = null;
  let nextStartTime = 0;
  const activeSources = new Set();
  const idleWaiters = new Set();

  const resolveIdle = () => {
    if (activeSources.size || !context || nextStartTime > context.currentTime + 0.03) return;
    const waiters = [...idleWaiters];
    idleWaiters.clear();
    waiters.forEach(resolve => resolve());
  };

  const ensure = async () => {
    if (!window.AudioContext && !window.webkitAudioContext) {
      throw new Error("当前浏览器不支持 Web Audio，无法流式播放");
    }
    if (!context) {
      const AudioContextClass = window.AudioContext || window.webkitAudioContext;
      context = new AudioContextClass();
    }
    if (context.state === "suspended") await context.resume();
    return context;
  };

  const isActive = () => Boolean(
    activeSources.size
    || (context && nextStartTime > context.currentTime + 0.03),
  );

  const enqueue = async (arrayBuffer, meta = {}) => {
    const audioContext = await ensure();
    const view = new DataView(arrayBuffer);
    const sampleCount = Math.floor(view.byteLength / 2);
    if (sampleCount <= 0) return false;

    const sampleRate = Number(meta.sample_rate) || 24000;
    const buffer = audioContext.createBuffer(1, sampleCount, sampleRate);
    const channel = buffer.getChannelData(0);
    for (let index = 0; index < sampleCount; index += 1) {
      channel[index] = view.getInt16(index * 2, true) / 32768;
    }

    const source = audioContext.createBufferSource();
    source.buffer = buffer;
    source.connect(audioContext.destination);
    const startAt = Math.max(audioContext.currentTime + 0.025, nextStartTime);
    source.start(startAt);
    nextStartTime = startAt + buffer.duration;
    activeSources.add(source);
    source.onended = () => {
      activeSources.delete(source);
      resolveIdle();
    };
    return true;
  };

  const stop = () => {
    activeSources.forEach(source => {
      try {
        source.stop();
      } catch {
        // 已结束的音源无需重复停止。
      }
    });
    activeSources.clear();
    nextStartTime = 0;
    resolveIdle();
  };

  const waitForIdle = () => {
    if (!isActive()) return Promise.resolve();
    return new Promise(resolve => idleWaiters.add(resolve));
  };

  return { ensure, enqueue, stop, waitForIdle, isActive };
}
