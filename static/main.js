const root = document.documentElement;
const sizes = document.querySelectorAll("button[data-font]");
function resizeText(size) {
  root.dataset.font = size;
  for (const button of sizes)
    button.setAttribute("aria-pressed", String(button.dataset.font === size));
}
let fontSize = "16";
try {
  fontSize = localStorage["gprs-club-font"] || fontSize;
} catch {}
resizeText(fontSize);
for (const button of sizes) {
  button.onclick = () => {
    resizeText(button.dataset.font);
    try {
      localStorage["gprs-club-font"] = button.dataset.font;
    } catch {}
  };
}
const drop = document.querySelector("#drop");
if (drop) {
  const input = drop.querySelector("input");
  input.onchange = () => {
    const files = Array.from(input.files);
    const profile = document.querySelector("#profile").value;
    const special = files.some(
      (f) =>
        /\.zip$/i.test(f.name) ||
        (profile && /\.(mp4|mov|avi|mkv|webm|3gp)$/i.test(f.name)),
    );
    const singleVideo =
      special && files.length === 1 && !/\.zip$/i.test(files[0].name);
    const invalid =
      (special && files.length !== 1) ||
      (!special && files.some((f) => f.size > 8388608)) ||
      files.reduce((total, f) => total + f.size, 0) >
        (singleVideo ? 96 : 32) * 1048576 ||
      files.length > 50;
    input.setCustomValidity(invalid ? "Проверьте размер и состав пакета" : "");
    document.querySelector("#status").textContent = invalid
      ? "Проверьте лимиты. ZIP или ролик для 3GP загружаются отдельно."
      : files.map((f) => f.name).join(" · ");
  };
  document.querySelector("#profile").onchange = input.onchange;
  input.form.onsubmit = () => {
    const button = input.form.querySelector("button");
    button.disabled = true;
    button.textContent = "Обработка…";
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
