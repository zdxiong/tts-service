// DOM、状态提示与格式化工具。
export const $ = (selector, root = document) => root.querySelector(selector);
export const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

export function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[char]);
}

export function setStatus(element, message, tone = "neutral") {
  if (!element) return;
  element.textContent = message || "";
  if (tone === "neutral") {
    delete element.dataset.tone;
  } else {
    element.dataset.tone = tone;
  }
}

export function setBusy(button, busy, busyLabel = "处理中…") {
  if (!button) return;
  if (busy) {
    if (!button.dataset.idleHtml) button.dataset.idleHtml = button.innerHTML;
    button.disabled = true;
    button.textContent = busyLabel;
  } else {
    button.disabled = false;
    if (button.dataset.idleHtml) {
      button.innerHTML = button.dataset.idleHtml;
      delete button.dataset.idleHtml;
    }
  }
}

export function fillSelect(select, values, preferred, labels = {}) {
  if (!select) return;
  const selected = preferred ?? select.value;
  select.replaceChildren(...values.map(value => {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = labels[value] ?? value;
    return option;
  }));
  if (values.includes(selected)) select.value = selected;
}

export const MODE_LABELS = Object.freeze({
  custom: "预设音色",
  clone: "声音克隆",
  design: "音色设计",
  doubao: "豆包语音",
});

export const SPEAKER_LABELS = Object.freeze({
  natural_female: "自然女声",
  warm_female: "温暖女声",
  bright_female: "明亮女声",
  calm_male: "沉稳男声",
  young_male: "清爽男声",
  gentle_male: "温柔男声",
  storyteller: "叙事男声",
  news_female: "播报女声",
});

// VoxCPM2 根据文本自动识别语言，这里保留中文标签用于历史音频展示。
export const LANGUAGE_LABELS = Object.freeze({
  Auto: "自动识别",
  Chinese: "中文",
  English: "英语",
  Japanese: "日语",
  Korean: "韩语",
  German: "德语",
  French: "法语",
  Russian: "俄语",
  Portuguese: "葡萄牙语",
  Spanish: "西班牙语",
  Italian: "意大利语",
  Arabic: "阿拉伯语",
  Burmese: "缅甸语",
  Danish: "丹麦语",
  Dutch: "荷兰语",
  Finnish: "芬兰语",
  Greek: "希腊语",
  Hebrew: "希伯来语",
  Hindi: "印地语",
  Indonesian: "印尼语",
  Khmer: "高棉语",
  Lao: "老挝语",
  Malay: "马来语",
  Norwegian: "挪威语",
  Polish: "波兰语",
  Swahili: "斯瓦希里语",
  Swedish: "瑞典语",
  Tagalog: "菲律宾语",
  Thai: "泰语",
  Turkish: "土耳其语",
  Vietnamese: "越南语",
});

export function formatDuration(seconds) {
  const value = Number(seconds);
  return Number.isFinite(value) ? `${value.toFixed(1)}s` : "-";
}

export function notifyAudioChanged() {
  window.dispatchEvent(new CustomEvent("audio:changed"));
}
