// Presentation preferences belong to this browser, never to the public WAP theme.
(() => {
  const byId = id => document.getElementById(id);
  const read = key => {
    try { return localStorage.getItem("cms."+key); } catch { return null; }
  };
  const save = (key,value) => {
    try { localStorage.setItem("cms."+key,value); } catch {}
  };

  const preferences = byId("preferences");
  byId("customize").onclick = () => preferences.showModal();
  function layout() {
    for(const input of preferences.querySelectorAll("input")) {
      const widget = document.querySelector('[data-widget="'+input.value+'"]');
      widget.hidden = !input.checked;
      widget.parentElement.classList.toggle("single-widget",widget.parentElement.querySelectorAll(":scope > [data-widget]:not([hidden])").length===1);
    }
  }
  for(const input of preferences.querySelectorAll("input")) {
    input.checked = read(input.value)!=="off";
    input.onchange = () => {
      save(input.value,input.checked?"on":"off");
      layout();
    };
  }
  layout();

  function switcher(key, initial, apply) {
    const buttons = [...document.querySelectorAll("[data-"+key+"]")];
    if(!buttons.length)return;
    const select = active => {
      for(const b of buttons)b.setAttribute("aria-pressed",String(b===active));
      apply(active.dataset[key]);
    };
    for(const b of buttons)b.onclick=()=>select(b);
    select(buttons.find(b=>b.dataset[key]===initial)||buttons[0]);
  }
  switcher("view",read("view"),view=>{
    document.querySelector(".explorer").dataset.mode=view;
    save("view",view);
  });
  switcher("form","publish",form=>{
    for(const id of ["publish","music-import"])byId(id).hidden=id!==form;
  });

  const count = byId("batch-size");
  if(count) {
    const master=byId("checkpage");
    const checks=[...document.querySelectorAll('[form="batch"]')];
    const update=()=>{
      const n=checks.filter(c=>c.checked).length;
      master.checked=!!n && n===checks.length;
      master.indeterminate=!!n && n!==checks.length;
      count.textContent=n && !master.disabled?" · "+n:"";
    };
    for(const box of [master,...checks,...document.querySelectorAll("#batch input,#batch select")])
      box.addEventListener("change",update);
    update();
  }

  // Local navigation is immediate. Catalogue hits arrive separately and are capped server-side.
  const dialog=byId("commands"), field=dialog.querySelector("input"), hits=byId("hits");
  const links=[...document.querySelectorAll("#sidebar > a span")];
  let timer, pending, selected;
  function choose(i) {
    const rows=hits.querySelectorAll("a");
    if(!rows.length)return;
    selected=(i+rows.length)%rows.length;
    rows.forEach((a,n)=>a.classList.toggle("selected",n===selected));
    rows[selected].scrollIntoView({block:"nearest"});
  }
  function result(label,href,kind) {
    const a=document.createElement("a"),hint=document.createElement("small");
    a.href=href;
    a.textContent=label;
    hint.textContent=kind;
    a.append(hint);
    a.onclick=()=>dialog.close();
    hits.append(a);
  }
  function search(){
    clearTimeout(timer);
    pending?.abort();
    const q=field.value.trim().toLowerCase();
    hits.replaceChildren();
    selected=0;
    for(const label of links){
      if(label.textContent.toLowerCase().includes(q))
        result(label.textContent,label.closest("a").hash,"Раздел");
    }
    if(q){
      result("Искать в файлах","/admin?fq="+encodeURIComponent(q)+"#manager","Все файлы");
      result("Искать в библиотеке","/admin?bq="+encodeURIComponent(q)+"#manager","Книги");
    }
    choose(0);
    if(q.length<2)return;
    timer=setTimeout(async()=>{
      pending=new AbortController();
      const {signal}=pending;
      try{
        const response=await fetch("/admin?v=h&find="+encodeURIComponent(q),{signal});
        const data=await response.json();
        if(signal.aborted)return;
        for(const item of data.items){
          if(item.kind==="book")result(item.title,"/admin?bq="+encodeURIComponent(item.title.slice(0,50))+"#manager","Книга · "+item.hint);
          else result(item.title,"/admin?fc="+item.cat+"&file_id="+item.id+"&edit=1#manager",item.hint.toUpperCase()+" · №"+item.id);
        }
      }catch{
        if(!signal.aborted)hits.append("Подсказки недоступны. Откройте полный поиск.");
      }
    },240);
  }
  field.oninput=search;
  dialog.querySelector("button").onclick=()=>dialog.close();
  dialog.querySelector("form").onsubmit=e=>{
    e.preventDefault();
    hits.querySelectorAll("a")[selected]?.click();
  };
  dialog.onclose=()=>{clearTimeout(timer);pending?.abort();};
  field.onkeydown=e=>{
    if(["ArrowDown","ArrowUp"].includes(e.key)){
      e.preventDefault();
      choose(selected+(e.key==="ArrowDown"?1:-1));
    }
  };
  byId("finder").onclick=()=>{
    dialog.showModal();
    field.value="";
    field.focus();
    search();
  };
  document.addEventListener("keydown",event=>{
    if((event.ctrlKey||event.metaKey)&&event.code==="KeyK"){
      event.preventDefault();
      if(!document.querySelector("dialog[open]"))byId("finder").click();
    }
  });

  // Mark the counts and file lists as stale, without interrupting an active batch.
  let stale=false;
  document.addEventListener("cms:import",()=>{stale=true;});
  window.addEventListener("hashchange",()=>{
    if(!stale || !["#manager","#java","#dashboard","#categories"].includes(location.hash))return;
    if(document.querySelector('form[aria-busy="true"], [data-pause]:not([hidden])'))return;
    // Use a GET rather than repeating an earlier form submission.
    location.replace("/admin?v=h"+location.hash);
  });

  // Preserve folder and publication options between batches. Never replay a POST.
  for(const form of document.querySelectorAll("form[data-quick-upload]")){
    const submit=form.querySelector('button[type="submit"],button:not([type])');
    const input=form.querySelector('input[type="file"]');
    const summary=document.createElement("div");
    summary.className="import-result";
    summary.setAttribute("role","status");
    form.append(summary);
    form.onsubmit=event=>{
      event.preventDefault();
      if(form.getAttribute("aria-busy")==="true")return;
      const payload=new FormData(form);
      const request=new XMLHttpRequest();
      request.open("POST","/admin?v=h");
      request.setRequestHeader("Accept","application/json");
      request.responseType="json";
      const progress=document.createElement("progress");
      progress.max=1;
      const state=document.createElement("b");
      state.textContent="Передача файлов…";
      summary.replaceChildren(state,progress);
      form.setAttribute("aria-busy","true");
      submit.disabled=input.disabled=true;
      request.upload.onprogress=e=>{
        if(e.lengthComputable)progress.value=e.loaded/e.total;
        if(progress.value===1)state.textContent="Проверяем содержимое…";
      };
      request.onloadend=()=>{
        submit.disabled=input.disabled=false;
        form.removeAttribute("aria-busy");
        progress.remove();
        const results=request.response?.results;
        if(!Array.isArray(results)){
          state.textContent=request.response?.error||(request.status===413?"Файлы превышают лимит сервера.":"Не удалось получить отчёт. Проверьте вход и содержимое папки перед повтором.");
          return;
        }
        document.dispatchEvent(new Event("cms:import"));
        input.value="";
        input.dispatchEvent(new Event("change"));
        state.textContent="Отчёт · "+results.length;
        const list=document.createElement("ul");
        for(const line of results){
          const li=document.createElement("li");
          li.textContent=line;
          list.append(li);
        }
        const link=document.createElement("a");
        link.href=payload.has("books")?"/admin?bq=#manager":"/admin?fc="+payload.get("id")+"#manager";
        link.textContent="Открыть в менеджере →";
        summary.append(list,link);
        summary.scrollIntoView({block:"nearest"});
      };
      request.send(payload);
    };
  }
})();
