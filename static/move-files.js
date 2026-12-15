"use strict";
(() => {
  const dialog = document.querySelector("#file-destination");
  if (!dialog) return;
  const path = dialog.querySelector(".move-path");
  const places = dialog.querySelector(".move-places");
  const status = dialog.querySelector("[role=alert]");
  const confirm = dialog.querySelector("[data-confirm]");
  const csrf = dialog.querySelector("[name=csrf]").value;
  let catalog, selection, section, folder, parents, busy = false;

  function button(label, select, item) {
    const control = document.createElement("button");
    control.type = "button";
    control.className = "sub";
    control.textContent = label;
    if (item?.has_icon) {
      const img = document.createElement("img");
      img.src = "/catalog-icon/" + ("section" in item ? "folders" : "sections") + "/" + item.id + ".png";
      img.alt = "";
      control.prepend(img, " ");
    }
    control.onclick = select;
    return control;
  }
  function choose(category, node = 0) {
    section = category;
    folder = node;
    path.replaceChildren(button("Разделы", () => choose(null)));
    places.replaceChildren();
    if (section === null) {
      for (const row of catalog.sections) {
        places.append(button(row.name, () => choose(row.id), row));
      }
    } else {
      const category = catalog.sections.find(row => row.id === section);
      if (!category) return choose(null);
      path.append(button(category.name, () => choose(section)));
      const trail = [];
      for (let key = folder; key && parents.has(key); key = parents.get(key).parent)
        trail.unshift(parents.get(key));
      for (const item of trail) path.append(button(item.name, () => choose(section,item.id)));
      const children = catalog.folders.filter(row => row.section === section && row.parent === folder);
      for (const row of children) places.append(button(row.name, () => choose(section,row.id), row));
      if (!children.length) places.textContent = "Вложенных папок нет";
    }
    confirm.disabled = section === null ||
      (section === selection.section && folder === selection.folder);
  }

  async function start(options) {
    if (dialog.open) return;
    selection = options;
    status.textContent = "";
    path.replaceChildren();
    places.textContent = "Загрузка папок…";
    dialog.querySelector("#move-file-name").textContent = options.label;
    confirm.disabled = true;
    dialog.showModal();
    try {
      if (options.catalog) catalog = options.catalog;
      else {
        const response = await fetch("/admin?v=h&locations=1");
        if (!response.ok) throw Error("Проверьте соединение");
        catalog = await response.json();
      }
      parents = new Map(catalog.folders.map(row => [row.id,row]));
      // Start at the section root so sibling folders are immediately visible.
      choose(options.section ?? null);
    } catch {
      places.textContent = "Не удалось открыть папки.";
    }
  }

  confirm.onclick = async () => {
    if (busy || confirm.disabled) return;
    busy = true;
    for (const control of dialog.querySelectorAll("button")) control.disabled = true;
    status.textContent = "";
    const data = new URLSearchParams({
      csrf, files: JSON.stringify(selection.ids), target_section: section, target_folder: folder
    });
    if (selection.section !== undefined && selection.folder !== undefined) {
      data.set("section",selection.section);
      data.set("source",selection.folder);
    }
    try {
      if (selection.save) {
        await selection.save(section,folder);
        dialog.close();
        return;
      }
      const response = await fetch("/admin?v=h&move_files=1",{
        method: "POST", headers: {"Accept":"application/json"}, body: data
      });
      const result = await response.json();
      if (!response.ok) throw Error(result.error);
      dialog.close();
      selection.onMoved?.(result.moved);
    } catch(error) {
      status.textContent = error.message || "Не удалось выполнить перенос.";
    } finally {
      busy = false;
      for (const control of dialog.querySelectorAll("button")) control.disabled = false;
    }
  };
  dialog.addEventListener("cancel", event => { if (busy) event.preventDefault(); });
  dialog.querySelector("[data-cancel]").onclick = () => dialog.close();
  document.addEventListener("click", event => {
    const trigger = event.target.closest("[data-move-file]");
    if (!trigger) return;
    const {moveFile, title, section, folder} = trigger.dataset;
    start({
      ids:[Number(moveFile)], label:title, section:Number(section), folder:Number(folder),
      onMoved: () => location.assign("/admin?file_id="+moveFile+"&edit=1&moved=1#manager")
    });
  });
  window.chooseFileDestination = start;
})();
