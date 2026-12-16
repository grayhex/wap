(() => {
  const root = document.documentElement;
  const key = "gprs.cms.theme";
  let theme;
  try { theme = localStorage.getItem(key); } catch {}
  if (theme !== "dark" && theme !== "light") {
    theme = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  root.dataset.cmsTheme = theme;
  document.addEventListener("DOMContentLoaded", () => {
    const control = document.querySelector("#admin-theme");
    function update() {
      const dark = root.dataset.cmsTheme === "dark";
      control.setAttribute("aria-pressed", String(dark));
      control.textContent = dark ? "Светлая тема" : "Тёмная тема";
    }
    control.addEventListener("click", () => {
      root.dataset.cmsTheme = root.dataset.cmsTheme === "dark" ? "light" : "dark";
      try { localStorage.setItem(key, root.dataset.cmsTheme); } catch {}
      update();
    });
    update();
  });
})();
