const root = document.documentElement;
function appearance(key, value) {
  if (key === "skin") {
    root.classList.remove("dark", "blue", "red", "green");
    root.classList.add(value);
  } else root.dataset.font = value;
  for (const button of document.querySelectorAll("[data-" + key + "]")) {
    if (button.tagName === "BUTTON")
      button.setAttribute(
        "aria-pressed",
        String(button.dataset[key] === value),
      );
  }
}
for (const [key, fallback] of [
  ["skin", "red"],
  ["font", "16"],
]) {
  const choices = document.querySelectorAll("button[data-" + key + "]");
  let value = fallback;
  try {
    value =
      localStorage["gprs-club-" + key] ||
      (key === "skin" && localStorage.theme === "dark" ? "dark" : fallback);
  } catch {}
  for (const button of choices) {
    if (button.dataset[key] === value) appearance(key, value);
    button.onclick = () => {
      appearance(key, button.dataset[key]);
      try {
        localStorage["gprs-club-" + key] = button.dataset[key];
      } catch {}
    };
  }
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
