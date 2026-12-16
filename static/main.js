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
    const profile = document.querySelector("#profile")?.value;
    const symbian=input.form.elements.kind.value==="3";
    const special = files.some(
      (f) =>
        (/\.zip$/i.test(f.name) && !input.form.elements.package?.checked) ||
        (profile && /\.(mp4|mov|avi|mkv|webm|3gp)$/i.test(f.name)),
    );
    const invalid =
      (special && files.length !== 1) ||
      (!special && files.some((f) => f.size > (symbian?64:8)*1048576)) ||
      files.reduce((total, f) => total + f.size, 0) >
        (special || symbian ? 96 : 32) * 1048576 ||
      files.length > 50;
    input.setCustomValidity(invalid ? "Проверьте размер и состав пакета" : "");
    document.querySelector("#status").textContent = invalid
      ? "Проверьте лимиты. ZIP или ролик для 3GP загружаются отдельно."
      : files.length ? "Выбрано файлов · "+files.length+" / "+(files.reduce((n,f)=>n+f.size,0)/1048576).toFixed(2)+" МиБ" : "";
  };
  document.querySelector("#profile")?.addEventListener("change",input.onchange);
  input.form.elements.package?.addEventListener("change",input.onchange);
  input.form.onsubmit = () => {
    const button = input.form.querySelector("button[type=submit]");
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
const mailCount = document.querySelector(".mail-count");
const chatCount = document.querySelector(".chat-count");
function latestMessages() {
  const log = feed?.querySelector(".conversation");
  if (log && feed.dataset.live === "1") log.scrollTop = log.scrollHeight;
}
latestMessages();
if (feed || chatCount) {
  let pending = false;
  setInterval(async () => {
    if (pending || document.hidden || feed?.contains(document.activeElement)) return;
    pending = true;
    try {
      if (feed?.dataset.live === "1") {
        const log = feed.querySelector(".conversation");
        // Do not jump to the bottom while the reader is browsing older messages.
        if (log && log.scrollHeight - log.clientHeight - log.scrollTop > 12) return;
        const response = await fetch(location.pathname);
        if (!response.ok || document.hidden) return;
        const doc = new DOMParser().parseFromString(await response.text(), "text/html");
        const fresh = doc.querySelector("#chat-feed");
        if (!fresh) return;
        feed.dataset.live = fresh.dataset.live;
        if (fresh.innerHTML !== feed.innerHTML) {
          feed.replaceChildren(...fresh.childNodes);
          latestMessages();
        }
        for (const selector of [".mail-count", ".chat-count"]) {
          const badge = document.querySelector(selector);
          const updated = doc.querySelector(selector);
          if (badge && updated) badge.textContent = updated.textContent;
        }
      } else if (chatCount) {
        const response = await fetch("/chat/counts");
        if (!response.ok) return;
        const counts = await response.json();
        mailCount.textContent = "Письма +" + counts.mail;
        chatCount.textContent = counts.name ? "Чат +" + counts.new + " · " + counts.name : "Чат";
      }
    } catch {
      // Manual refresh remains available on intermittent connections.
    } finally {
      pending = false;
    }
  }, feed ? 15000 : 30000);
}
const batch = document.querySelector("#batch");
if (batch) {
  const selected = () => document.querySelectorAll('input[form="batch"]');
  document.querySelector("#checkpage").onchange = (event) => {
    for (const box of selected()) box.checked = event.target.checked;
  };
  for (const form of document.querySelectorAll(".manage form")) {
    form.addEventListener("submit", (event) => {
      const op = event.submitter?.name === "op" ? event.submitter.value : form.elements.op?.value;
      let question = "";
      if (op === "unbook") {
        question = `Удалить книгу «${form.dataset.bookTitle}» вместе с её файлами?`;
      } else if (op === "delete_books") {
        const count = [...selected()].filter((box) => box.checked).length;
        if (!count) {
          event.preventDefault();
          alert("Отметьте книги на странице.");
          return;
        }
        question = `Удалить выбранные книги и их файлы? Выбрано: ${count}.`;
      } else if (["unlogo", "unpublish"].includes(op) || (op === "batch" && batch.elements.command.value === "unpublish")) {
        question = "Удалить выбранные материалы с сервера?";
      }
      if (question && !confirm(question)) event.preventDefault();
    });
  }
  const openPanel = () => {
    const panel = document.getElementById(location.hash.slice(1));
    if (panel?.tagName === "DETAILS") panel.open = true;
  };
  window.addEventListener("hashchange", openPanel);
  openPanel();
}
