const themePreference = window.matchMedia("(prefers-color-scheme: dark)");
const themeStorageKey = "learn2earn-theme";
let savedTheme;

try {
  const value = localStorage.getItem(themeStorageKey);
  if (value === "light" || value === "dark") savedTheme = value;
} catch {}

function applyTheme() {
  const theme = savedTheme || (themePreference.matches ? "dark" : "light");
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]').content = theme === "dark" ? "#101c2b" : "#ffffff";
  document.querySelector("#theme-toggle")?.setAttribute("aria-pressed", String(theme === "dark"));
}

applyTheme();
themePreference.addEventListener("change", applyTheme);
document.addEventListener("DOMContentLoaded", () => {
  const toggle = document.querySelector("#theme-toggle");
  applyTheme();
  toggle.addEventListener("click", () => {
    savedTheme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
    try {
      localStorage.setItem(themeStorageKey, savedTheme);
    } catch {}
    applyTheme();
  });
});
