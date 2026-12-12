const root = document.documentElement;
const theme = document.querySelector("#theme");
try {
  root.classList.toggle("dark", localStorage.theme === "dark");
} catch {}
function label() {
  theme.textContent = root.classList.contains("dark") ? "Светлая тема" : "Тёмная тема";
}
label();
theme.onclick = () => {
  const dark = root.classList.toggle("dark");
  label();
  try {
    localStorage.theme = dark ? "dark" : "light";
  } catch {}
};
const drop = document.querySelector("#drop");
if (drop) {
  const input = drop.querySelector("input");
  input.onchange = () => {
    const files = Array.from(input.files);
    const invalid =
      files.some((f) => f.size > 8388608) ||
      files.reduce((total, f) => total + f.size, 0) > 33554432 ||
      files.length > 50;
    input.setCustomValidity(invalid ? "Уменьшите пакет" : "");
    document.querySelector("#status").textContent = invalid
      ? "Лимит 50 файлов, 8 МБ каждый, 32 МБ суммарно"
      : files.map((f) => f.name).join(" · ");
  };
  drop.ondragover = (e) => {
    e.preventDefault();
    drop.classList.add("chosen");
  };
  drop.ondragleave = () => drop.classList.remove("chosen");
  drop.ondrop = (e) => {
    e.preventDefault();
    drop.ondragleave();
    input.files = e.dataTransfer.files;
    input.onchange();
  };
}
const feed = document.querySelector("#chat-feed");
if (feed && !new URLSearchParams(location.search).has("p")) {
  setInterval(async () => {
    if (document.hidden || feed.contains(document.activeElement)) return;
    try {
      const response = await fetch(location.href);
      if (!response.ok) return;
      const doc = new DOMParser().parseFromString(
        await response.text(),
        "text/html",
      );
      const fresh = doc.querySelector("#chat-feed");
      if (fresh && fresh.textContent !== feed.textContent)
        feed.replaceChildren(...fresh.childNodes);
    } catch {
      /* The manual refresh link remains available offline. */
    }
  }, 15000);
}
