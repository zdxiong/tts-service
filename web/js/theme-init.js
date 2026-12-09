(() => {
  try {
    const saved = localStorage.getItem("voxcpm2-theme")
      || localStorage.getItem("qwen3-tts-theme");
    const systemDark = window.matchMedia?.("(prefers-color-scheme: dark)").matches;
    document.documentElement.dataset.theme = saved || (systemDark ? "dark" : "light");
  } catch {
    document.documentElement.dataset.theme = "light";
  }
})();
