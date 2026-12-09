import { $ } from "../ui.js";

const STORAGE_KEY = "voxcpm2-theme";
const LEGACY_STORAGE_KEY = "qwen3-tts-theme";

function storedTheme() {
  try {
    return localStorage.getItem(STORAGE_KEY)
      ?? localStorage.getItem(LEGACY_STORAGE_KEY);
  } catch {
    return null;
  }
}

function persistTheme(theme) {
  try {
    localStorage.setItem(STORAGE_KEY, theme);
  } catch {
    // 隐私模式下无法持久化时仍允许当前页面切换。
  }
}

export function initTheme() {
  const root = document.documentElement;
  const button = $('[data-role="theme-toggle"]');
  const label = $('[data-role="theme-label"]');

  const sync = () => {
    const theme = root.dataset.theme === "dark" ? "dark" : "light";
    if (label) label.textContent = theme === "dark" ? "深色" : "浅色";
    button?.setAttribute(
      "aria-label",
      theme === "dark" ? "切换到浅色主题" : "切换到深色主题",
    );
    button?.setAttribute("title", theme === "dark" ? "切换到浅色主题" : "切换到深色主题");
  };

  const apply = (theme, persist = true) => {
    const update = () => {
      root.dataset.theme = theme;
      sync();
    };
    const reduceMotion = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (document.startViewTransition && !reduceMotion) {
      document.startViewTransition(update);
    } else {
      update();
    }
    if (persist) persistTheme(theme);
  };

  button?.addEventListener("click", () => {
    const next = root.dataset.theme === "dark" ? "light" : "dark";
    apply(next);
  });

  const media = window.matchMedia?.("(prefers-color-scheme: dark)");
  media?.addEventListener?.("change", event => {
    if (!storedTheme()) apply(event.matches ? "dark" : "light", false);
  });

  sync();
}
