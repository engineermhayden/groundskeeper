// Groundskeeper™, minimal theme toggle (dark/light) with persistence.
(function () {
  const KEY = "gk-theme";
  const root = document.documentElement;
  const stored = localStorage.getItem(KEY);
  const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
  if (stored === "dark" || (!stored && prefersDark)) {
    root.classList.add("dark");
  }
  window.toggleTheme = function () {
    root.classList.toggle("dark");
    localStorage.setItem(KEY, root.classList.contains("dark") ? "dark" : "light");
    document.dispatchEvent(new CustomEvent("themechange"));
  };
})();
