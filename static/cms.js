const drawer=document.querySelector("#toggle-nav");
const sidebar=document.querySelector("#sidebar");
function menu(open){
  sidebar.classList.toggle("expanded",open);
  drawer.setAttribute("aria-expanded",String(open));
}
drawer.onclick=()=>menu(!sidebar.classList.contains("expanded"));
sidebar.addEventListener("click", event=>{if(event.target.closest("a"))menu(false)});
document.addEventListener("keydown",event=>{if(event.key==="Escape")menu(false)});
const panels = [...document.querySelectorAll("main > section[id], .manage > details[id]")];
const showPanel = () => {
  const target = panels.find(el => "#"+el.id === location.hash) ||
    document.querySelector(".manage > details[open]") || document.querySelector(document.querySelector(".report") ? "#upload" : "#dashboard");
  for(const el of panels) {
    el.hidden = el !== target;
    if(el.tagName==="DETAILS") el.open = !el.hidden;
  }
  for(const a of sidebar.querySelectorAll(":scope > a:not(.clubname)")){
    const active=a.hash==="#"+target.id;
    a.classList.toggle("active",active);
    if(active)document.querySelector("#current-panel").textContent=a.querySelector("span").textContent;
    if(active)a.setAttribute("aria-current","page");else a.removeAttribute("aria-current");
  }
  menu(false);
  requestAnimationFrame(()=>window.scrollTo(0,0));
};
window.addEventListener("hashchange",showPanel);
showPanel();
document.querySelector("#refresh-java").onclick = () => location.reload();
document.querySelector("#jar-category").onchange=event=>{
  const form=event.target.form;
  form.elements.jg.value="";
  form.requestSubmit();
};
const javaForm=document.querySelector("#java-selection");
const whole=javaForm.elements.all_jars, currentPage=document.querySelector("#jar-page");
const entries=[...javaForm.querySelectorAll("[name=jars]")];
function updateSelection(){
  const n=entries.filter(item=>item.checked).length;
  currentPage.disabled=whole.checked;
  currentPage.checked=n>0&&n===entries.length;
  currentPage.indeterminate=n>0&&n<entries.length;
  for(const item of entries)item.disabled=whole.checked;
  javaForm.elements.moby_id.disabled=whole.checked||n!==1;
  javaForm.elements.query.disabled=whole.checked||n!==1||!!javaForm.elements.moby_id.value.trim();
  javaForm.querySelector("[value=lookup]").disabled=(!whole.checked&&!n)||!entries.length||!javaForm.querySelector("[name=fields]:checked");
  document.querySelector("#jar-count").textContent=whole.checked?"На всех страницах":"Отмечено · "+n;
}
currentPage.onchange=()=>{for(const item of entries)item.checked=currentPage.checked;};
javaForm.onchange=updateSelection;
javaForm.elements.moby_id.oninput=updateSelection;
javaForm.onsubmit=e=>{
  if(!javaForm.elements.moby_id.disabled && javaForm.elements.moby_id.value && !confirm("Искать по ID? Если для этой игры есть черновик, он будет заменён."))e.preventDefault();
  if(whole.checked&&!confirm("Запросить данные MobyGames для всех игр по фильтру на всех страницах?"))e.preventDefault();
};
updateSelection();
document.querySelector("#cancel-waiting")?.addEventListener("submit",e=>{
  if(!confirm("Отменить все оставшиеся запросы? Готовые результаты сохранятся."))e.preventDefault();
});
document.querySelector("#apply-ready")?.addEventListener("submit",e=>{
  if(!confirm("Применить все готовые карточки на всех страницах с выбранными при запросе настройками?"))e.preventDefault();
});
for(const form of document.querySelectorAll("[data-replace-draft]")){
  form.onsubmit=()=>confirm("Заменить этот черновик новым запросом по ID?");
}
const wall=document.querySelector("#wall form"), canvas=wall.querySelector("canvas"),ctx=canvas.getContext("2d");
const original=new Image();
let frame,sourceURL;
function drawCrop(){
  const W=canvas.width,H=canvas.height;
  ctx.fillStyle="#243748"; ctx.fillRect(0,0,W,H);
  const selected=wall.querySelector("[name=screens]:checked");
  if(!original.naturalWidth || !selected) return;
  const [w,h]=selected.value.split("x").map(Number);
  const s=Math.min(W/original.width,H/original.height),bw=s*original.width,bh=s*original.height;
  const left=(W-bw)/2,top=(H-bh)/2;
  const scale=Math.min(bw/w,bh/h)/wall.elements.zoom.value;
  const dw=w*scale,dh=h*scale;
  frame={left,top,dx:bw-dw,dy:bh-dh,dw,dh};
  const x=left+frame.dx*wall.elements.x.value/100,y=top+frame.dy*wall.elements.y.value/100;
  ctx.filter="contrast("+wall.elements.contrast.value+")";
  ctx.drawImage(original,left,top,bw,bh);
  ctx.filter="none";
  ctx.fillStyle="#132030aa";ctx.beginPath();ctx.rect(0,0,W,H);ctx.rect(x,y,dw,dh);ctx.fill("evenodd");
  ctx.strokeStyle="#54ffce";ctx.strokeRect(x,y,dw,dh);
}
original.onload=drawCrop;
wall.oninput=()=>{
  for(const el of wall.querySelectorAll("[type=range]")) el.parentNode.querySelector("b").textContent=el.value;
  drawCrop();
};
function moveCrop(ev){
  if(!frame)return;
  const r=canvas.getBoundingClientRect();
  const {left,top,dx,dy,dw,dh}=frame;
  if(dx>0.01)wall.elements.x.value=((ev.clientX-r.left)*canvas.width/r.width-left-dw/2)*100/dx;
  if(dy>0.01)wall.elements.y.value=((ev.clientY-r.top)*canvas.height/r.height-top-dh/2)*100/dy;
  wall.oninput();
}
canvas.onpointerdown=e=>{canvas.setPointerCapture(e.pointerId);moveCrop(e)};
canvas.onpointermove=e=>{if(canvas.hasPointerCapture(e.pointerId))moveCrop(e)};
for(const form of document.querySelectorAll(".studio")){
  const fields=form.elements, output=form.querySelector("output");
  let preview;
  function refresh(){
    if(fields.track) fields.track.replaceChildren(new Option("Все дорожки","-1"));
    if(form===wall){
      if(sourceURL)URL.revokeObjectURL(sourceURL);
      if(fields.source.files[0]){
        sourceURL=URL.createObjectURL(fields.source.files[0]);
        original.src=sourceURL;
      } else if(fields.source_id.value)original.src="/preview/"+fields.source_id.value;
    }
  }
  fields.source.onchange=()=>{
    fields.source_id.value="";
    fields.namedItem("name").value=fields.source.files[0]?.name.replace(/\.[^.]+$/,"").slice(0,55)||"";
    refresh();
  };
  fields.source_id.onchange=()=>{fields.source.value="";refresh()};
  for(const a of document.querySelectorAll('.adapt[href="#'+form.parentNode.id+'"]')){
    a.onclick=()=>{
      fields.source.value="";fields.source_id.value=a.dataset.id;
      fields.namedItem("name").value=a.dataset.name.slice(0,55);
      refresh();
    };
  }
  form.onsubmit=async e=>{
    e.preventDefault();
    const action=e.submitter.value;
    const data=new FormData(form);
    data.set("action",action);
    output.textContent="Обработка…";
    e.submitter.disabled=true;
    try{
      const res=await fetch("/admin?v=h",{method:"POST",body:data});
      if(!res.ok || res.headers.get("Content-Type")?.startsWith("text/html")){
        const doc=new DOMParser().parseFromString(await res.text(),"text/html");
        throw Error(doc.querySelector(".single p")?.textContent || "Проверьте файл и сеанс");
      }
      if(action==="tracks"){
        const tracks=await res.json();
        fields.track.replaceChildren(new Option("Все дорожки","-1"),...tracks.map((name,i)=>new Option(name,i)));
        output.textContent="Дорожек · "+tracks.length;
      } else if(action==="save"){
        output.textContent=(await res.json()).join("\n");
      } else {
        const blob=await res.blob(),link=URL.createObjectURL(blob);
        if(action==="download"){
          const a=document.createElement("a");
          a.href=link;a.download=res.headers.get("Content-Disposition").split('"')[1];a.click();
          setTimeout(()=>URL.revokeObjectURL(link),30000);
        }else{
          if(preview)URL.revokeObjectURL(preview);
          preview=link;
          const player=form.querySelector("aside img,audio");
          player.hidden=false;player.src=link;
        }
        output.textContent="Готово · "+blob.size+" Б";
      }
    } catch(err){output.textContent=err.message}
    finally {e.submitter.disabled=false}
  };
}

// WBMP type 0 with single-byte dimensions. Browsers cannot display it directly.
async function showMonochrome(canvas){
  const res=await fetch(canvas.dataset.src);
  if(!res.ok)return;
  const bytes=new Uint8Array(await res.arrayBuffer());
  const [type,header,width,height]=bytes;
  const stride=Math.ceil(width/8);
  if(type||header||bytes.length!==4+height*stride)return;
  canvas.width=width;canvas.height=height;
  const pen=canvas.getContext("2d");
  for(let y=0;y<height;y++)for(let x=0;x<width;x++){
    if(!(bytes[4+y*stride+(x>>3)] & (128>>(x%8))))pen.fillRect(x,y,1,1);
  }
}
showMonochrome(document.querySelector("#mono-logo")).catch(()=>{});

// Keep the original WBMP bit order. The grid is only a display overlay.
{
  const form=document.querySelector("#pixel-form"), field=form.elements.bits;
  const grid=document.querySelector("#grid"), actual=document.querySelector("#actual");
  const ctx=grid.getContext("2d"), small=actual.getContext("2d");
  const history=[];
  let bits, mode=null;
  function paint() {
    field.value=Array.from(bits,b=>b.toString(16).padStart(2,"0")).join("");
    ctx.fillStyle="#c1ccda";
    ctx.fillRect(0,0,864,168);
    for(let i=0;i<1008;i++) {
      const x=i%72,y=Math.floor(i/72);
      ctx.fillStyle=small.fillStyle=bits[i>>3]&(128>>(i%8))?"white":"black";
      ctx.fillRect(x*12,y*12,11,11);
      small.fillRect(x,y,1,1);
    }
  }
  function load(hex) {
    bits=Uint8Array.from(hex.match(/../g),v=>parseInt(v,16));
    paint();
  }
  function save() {
    history.push(field.value);
    if(history.length>50)history.shift();
  }
  load(field.value);
  function stroke(event) {
    const rect=grid.getBoundingClientRect();
    const x=Math.floor((event.clientX-rect.left)*72/rect.width);
    const y=Math.floor((event.clientY-rect.top)*14/rect.height);
    if(x<0||x>=72||y<0||y>=14)return;
    const i=y*9+(x>>3), mask=128>>(x%8);
    if(mode===null)mode=!(bits[i]&mask);
    if(mode)bits[i]|=mask;else bits[i]&=~mask;
    paint();
  }
  grid.onpointerdown=e=>{save();grid.setPointerCapture(e.pointerId);stroke(e)};
  grid.onpointermove=e=>{if(mode!==null)for(const p of e.getCoalescedEvents?.() || [e])stroke(p)};
  grid.onlostpointercapture=()=>{mode=null};
  document.querySelector("#undo").onclick=()=>{if(history.length)load(history.pop())};
  document.querySelector("#erase").onclick=()=>{save();bits.fill(255);paint()};
  document.querySelector("#lettering").onclick=async()=>{
    const text=document.querySelector("#stamp").value;
    const res=await fetch("/render/logo.wbmp?text="+encodeURIComponent(text));
    if(!res.ok)return alert("Проверьте длину надписи");
    save();
    bits=new Uint8Array(await res.arrayBuffer(),4);
    paint();
  };
}

{
  const source=document.querySelector("#drop input"), list=document.querySelector("#auditions");
  let current, link;
  function stop(){
    current?.remove();
    if(link)URL.revokeObjectURL(link);
  }
  function populate(){
    list.replaceChildren();
    for(const file of source.files){
      if(!/\.(mid|midi|mmf|amr|mp3|wav)$/i.test(file.name))continue;
      const button=document.createElement("button");
      button.type="button";
      button.textContent="▶ "+file.name;
      button.dataset.listen="";
      button.recording=file;
      list.append(button);
    }
  }
  if(list) source.addEventListener("change",populate);
  if(list) document.querySelector("#drop").addEventListener("drop",populate);
  document.addEventListener("click",async e=>{
    const button=e.target.closest("[data-listen]");
    if(!button)return;
    stop();
    const audio=current=new Audio();
    const data=new FormData();
    for(const [k,v] of Object.entries({op:"tone",action:"preview",format:"mp3",duration:"30",poly:"16",csrf:document.querySelector("[name=csrf]").value}))data.set(k,v);
    if(button.recording)data.set("source",button.recording);
    else data.set("source_id",button.dataset.listen);
    button.disabled=true;
    try{
      const response=await fetch("/admin?v=h",{method:"POST",body:data});
      if(!response.ok||!response.headers.get("content-type").startsWith("audio/"))throw Error();
      const blob=await response.blob();
      if(audio!==current)return;
      link=URL.createObjectURL(blob);
      audio.src=link;
      audio.controls=true;
      button.after(audio);
      audio.play().catch(()=>{});
    }catch{alert("Не удалось прослушать файл. Проверьте формат и размер.")}
    finally{button.disabled=false}
  });
  window.addEventListener("hashchange",stop);
}

for(const drop of document.querySelectorAll(".book-import .drop, .music-import .drop")){
  drop.ondragover=e=>e.preventDefault();
  drop.ondrop=e=>{
    e.preventDefault();
    const input=drop.querySelector("input");
    if(!input.matches(":disabled"))input.files=e.dataTransfer.files;
  };
}
const commands=document.querySelector("#batch [name=command]");
if(commands){
  const form=commands.form, all=form.elements.all_filtered;
  function updateBatch(){
    const rename=commands.value==="replace";
    document.querySelector("#replacements").hidden=!rename;
    form.elements.find.required=rename;
    form.elements.subgroup.hidden=commands.value!=="classify";
    form.elements.subgroup.required=commands.value==="classify";
    if(all){
      all.disabled=!["move","replace","classify"].includes(commands.value);
      if(all.disabled)all.checked=false;
      document.querySelector("#scope").hidden=all.disabled;
      for(const field of document.querySelectorAll('#checkpage,[form="batch"]'))field.disabled=all.checked;
    }
  }
  commands.onchange=updateBatch;
  if(all)all.onchange=updateBatch;
  updateBatch();
  form.addEventListener("submit",event=>{
    const checked=document.querySelectorAll('[form="batch"]:checked').length;
    const target=all?.checked?all.parentNode.textContent.trim():"Выбрано файлов — "+checked;
    if(!all?.checked&&!checked){event.preventDefault();return alert("Отметьте файлы");}
    if(commands.value==="move" && all?.checked){
      event.preventDefault();
      window.chooseFileDestination({
        label:target,save:(section,folder)=>{
          form.elements.cat.value=section;
          form.elements.destination_folder.value=folder;
          HTMLFormElement.prototype.submit.call(form);
        }
      });
      return;
    }
    if(commands.value==="move"){
      event.preventDefault();
      const ids = [...document.querySelectorAll('[form="batch"]:checked')].map(box=>Number(box.value));
      window.chooseFileDestination({
        ids,label:target,onMoved:()=>location.reload()
      });
      return;
    }
    if(commands.value==="replace"||all?.checked){
      const what=commands.value==="replace"?
        'Заменить «'+form.elements.find.value+'» на «'+form.elements.replacement.value+'»':
        'Назначить «'+form.elements.subgroup.value+'»';
      if(!confirm(target+"\n"+what+"?"))event.preventDefault();
    }
  });
}

for(const button of document.querySelectorAll("button.translate")){
  const form=button.form, body=form.elements.body;
  const panel=button.parentElement, status=panel.querySelector("[role=status]");
  button.onclick=async()=>{
    const source=body.value.trim();
    if(!source || source.length>3000){
      status.textContent="Введите описание до 3000 символов.";
      return;
    }
    button.disabled=true;
    panel.querySelector(".translation-preview")?.remove();
    status.textContent="Переводим…";
    try{
      const data=new URLSearchParams({op:"translate",csrf:form.elements.csrf.value,body:source});
      const start=await fetch("/admin?v=h",{method:"POST",body:data});
      if(!start.ok)throw new Error();
      const {id}=await start.json();
      for(let i=0;i<60;i++){
        await new Promise(resolve=>setTimeout(resolve,2000));
        const res=await fetch("/admin?v=h&translation="+encodeURIComponent(id));
        if(!res.ok)throw new Error();
        const {result,error}=await res.json();
        if(error){status.textContent=error;return;}
        if(!result)continue;
        status.textContent="Проверьте перевод перед сохранением.";
        const box=document.createElement("div"), preview=document.createElement("textarea");
        box.className="translation-preview";
        preview.value=result;
        preview.rows=6;
        preview.setAttribute("aria-label","Перевод");
        const use=document.createElement("button");
        use.type="button";
        use.textContent="Подставить перевод";
        use.onclick=()=>{
          if(!preview.value.trim()||preview.value.length>3000){
            status.textContent="Нужно от 1 до 3000 символов. Сократите перевод.";
            return;
          }
          if(body.value.trim()!==source&&!confirm("Текст изменился. Заменить его переводом?"))return;
          body.value=preview.value;
          status.textContent=form.classList.contains("draft")?"Сохраните черновик перед публикацией.":"Сохраните изменения файла.";
          box.remove();
        };
        box.append(preview,use);
        panel.append(box);
        return;
      }
      status.textContent="Ответ задерживается. Нажмите ещё раз для проверки.";
    }catch{status.textContent="Перевод недоступен. Исходный текст сохранён.";}
    finally{button.disabled=false;}
  };
}

const music=document.querySelector("#music-import");
if(music){
  const find=s=>music.querySelector(s);
  const form=music.elements, controls=find("fieldset"), status=find("[role=status]");
  const preview=find("details"), check=find("[type=submit]"), run=find("[data-import]");
  const pause=find("[data-pause]"), reset=find("[data-reset]"), progress=find("progress"), report=find(".music-errors");
  let upload,position,total,added,duplicates,errors,paused;
  async function send(op,body){
    const response=await fetch("/admin?v=h&music=1&op="+op,{method:"POST",body,
      headers:{"X-CSRF-Token":form.csrf.value,"X-Upload":upload}});
    if(!response.headers.get("content-type")?.includes("application/json"))
      throw new Error(response.status===413?"Архив превышает лимит сервера":"Проверьте соединение и вход в админку");
    const data=await response.json();
    if(!response.ok)throw new Error(data.error||"Повторите запрос");
    return data;
  }
  function settings(){
    const params=new URLSearchParams({kind:music.dataset.kind,section:form.section.value,encoding:form.encoding.value,position});
    if(form.restricted.checked)params.set("restricted","1");
    return params;
  }
  function showReport(){
    if(!report.hidden)URL.revokeObjectURL(report.href);
    report.hidden=!errors.length;
    if(errors.length)report.href=URL.createObjectURL(new Blob([errors.join("\n")],{type:"text/plain;charset=utf-8"}));
  }
  function counts(){
    return "Обработано "+position+" из "+total+" · Добавлено "+added+" · Дубликатов "+duplicates+" · Отклонено "+errors.length;
  }
  music.onsubmit=async event=>{
    event.preventDefault();
    const file=form.archive.files[0];
    if(form.archive.files.length>1){status.textContent="Загружайте по одному ZIP за раз.";return;}
    if(!file || file.size>640*1024**2 || !file.size){status.textContent="Выберите ZIP до 640 МиБ.";return;}
    upload=Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,"0")).join("");
    position=added=duplicates=0;errors=[];showReport();
    controls.disabled=check.hidden=reset.hidden=true;
    progress.hidden=false;progress.value=0;progress.max=file.size;
    try{
      let offset=0;
      while(offset<file.size){
        status.textContent="Загрузка ZIP · "+Math.floor(100*offset/file.size)+"%";
        const end=Math.min(offset+12*1024**2,file.size);
        const part=await send("append&offset="+offset,file.slice(offset,end));
        if(part.offset!==end)throw new Error("Часть ZIP не получена");
        offset=progress.value=end;
      }
      status.textContent="Проверяем структуру…";
      const data=await send("preview",settings());
      total=data.count;
      status.textContent="К проверке и публикации · "+total+" файлов · "+(data.bytes/1048576).toFixed(1)+" МиБ\nПропущено посторонних файлов · "+data.ignored+"\nПример · "+data.sample;
      find(".music-preview").textContent=data.folders.map(([path,n])=>path+" · "+n).join("\n")+(data.groups>40?"\nПоказаны первые 40 папок.":"");
      preview.hidden=run.hidden=false;preview.open=true;
      run.textContent="Опубликовать коллекцию";
    }catch(e){
      status.textContent=e.message+" · Выберите ZIP заново.";
      await send("discard").catch(()=>{});
      check.hidden=controls.disabled=false;
    }finally{progress.hidden=false;reset.hidden=false;}
  };
  pause.onclick=()=>{paused=true;pause.disabled=true;};
  run.onclick=async()=>{
    run.hidden=reset.hidden=true;paused=pause.hidden=pause.disabled=false;
    progress.max=total;progress.value=position;
    try{
      while(position<total&&!paused){
        status.textContent=counts();
        const batch=await send("publish",settings());
        if(batch.position<=position)throw new Error("Нет новых записей");
        added+=batch.added;duplicates+=batch.duplicates;errors.push(...batch.errors);
        progress.value=position=batch.position;
      }
      status.textContent=(position===total?"Готово. ":"Пауза. ")+counts();
      if(position===total){
        await send("discard").catch(()=>{});
        if(added)document.dispatchEvent(new Event("cms:import"));
      }
    }catch(e){
      status.textContent=counts()+"\n"+e.message+" · Продолжите или выберите тот же ZIP заново. Повторы будут пропущены.";
    }finally{
      showReport();pause.hidden=true;run.hidden=position===total;run.textContent="Продолжить";
      reset.hidden=false;reset.textContent=position===total?"Следующий ZIP":"Закрыть архив";
    }
  };
  reset.onclick=async()=>{
    reset.disabled=run.disabled=true;
    await send("discard").catch(()=>{});
    music.reset();reset.textContent="Закрыть архив";reset.disabled=run.disabled=controls.disabled=check.hidden=false;
    reset.hidden=preview.hidden=progress.hidden=run.hidden=true;
    status.textContent="Выберите следующий архив. Опубликованные файлы сохранены.";
  };
}

{
  const el=id=>document.getElementById(id);
  el("file-category")?.addEventListener("change",event=>{
    const folder=event.target.form.elements.mf;
    if(folder)folder.disabled=true;
  });
  const section=el("library-section"), api=()=>"/admin?v=h&library=1&section="+section.value, create=el("new-folder"), filter=el("track-filter");
  const dirs=el("select-dirs"), files=el("select-files"), all=el("select-all-files");
  let source=Number(new URLSearchParams(location.search).get("mf"))||0, start=0, query="", data, requestId=0;
  let folders=[], tracks=[], index, children;
  const expanded=new Set([0]);
  section.onchange=()=>{expanded.clear();expanded.add(0);visit(0);};
  function folderSrc(item){
    return item.has_icon ? "/catalog-icon/folders/"+item.id+".png" : "/static/categories/"+item.icon+".png";
  }
  function folderIcon(item){
    const img=document.createElement("img");
    img.src=folderSrc(item);img.alt="";
    return img;
  }
  function link(label,action){
    const a=document.createElement("a");
    a.href="#library";a.textContent=label;
    a.onclick=e=>{e.preventDefault();action();};
    return a;
  }
  function visit(id){
    filter.reset();load(id);
  }
  function tree(){
    const root=el("branches");
    function branch(item){
      const box=document.createElement("div"), sub=children.get(item.id);
      const a=link(item.name,()=>visit(item.id));
      if(item.id===source)a.setAttribute("aria-current","page");
      if(sub){
        const toggle=link(expanded.has(item.id)?"▾":"▸",()=>{
          if(expanded.has(item.id))expanded.delete(item.id);else expanded.add(item.id);
          tree();
        });
        toggle.setAttribute("aria-label","Развернуть или свернуть "+item.name);
        box.append(toggle);
      }else box.append("　");
      if(item.icon)a.prepend(folderIcon(item));
      box.append(a);
      if(sub && expanded.has(item.id))for(const child of sub)box.append(branch(child));
      return box;
    }
    root.replaceChildren(branch(index.get(0)));
  }
  function selected(){
    const n=folders.filter(c=>c.checked).length, m=all.checked?data.total:tracks.filter(c=>c.checked).length;
    el("selection").textContent="Выбрано папок · "+n+"   Файлов · "+m;
    el("move").disabled=!(n+m);
    for(const [master,group] of [[dirs,folders],[files,tracks]]){
      master.checked=!!group.length&&group.every(c=>c.checked);
      master.indeterminate=!master.checked&&group.some(c=>c.checked);
      master.disabled=!group.length||(master===files&&all.checked);
    }
  }
  function row(item,isDir){
    const line=document.createElement("div"), check=document.createElement("input"), size=document.createElement("small");
    const name=isDir?item.name:item.title+(item.ext?"."+item.ext:" · "+item.author);
    check.type="checkbox";check.value=item.id;check.setAttribute("aria-label",name);
    check.onchange=selected;
    (isDir?folders:tracks).push(check);
    const a=link(name,()=>visit(item.id));
    if(!isDir){a.href=(item.ext?"/f/":"/books/")+item.id+"?v=h";a.onclick=null;a.target="_blank";}
    const icon=document.createElement("img");
    icon.src=isDir?folderSrc(item):"/static/i"+(+section.value>8?12:+section.value||21)+".png";icon.alt="";
    size.textContent=isDir?(data.counts[item.id]||0)+" шт.":!item.ext?"Книга":(item.restricted?"🔒 ":"")+(item.bytes/1024).toFixed(1)+" КБ";
    if(!isDir && ["jar","sis","sisx","zip"].includes(item.ext)){
      const release=document.createElement("a");
      release.href="/admin?fc="+section.value+"&file_id="+item.id+"#manager";
      release.textContent="Обновить";
      size.append(document.createElement("br"),release);
    }
    if(item.preview){
      icon.src="/preview/"+item.id;
      icon.loading="lazy";
    }
    if(!isDir && item.ext){
      const move = document.createElement("button");
      move.type="button";
      move.className="sub move-row";
      move.textContent="Перенести…";
      move.onclick=()=>window.chooseFileDestination({
        ids:[item.id],label:item.title,section:Number(section.value),folder:source,
        onMoved:()=>load(source,0,query,"Файл перенесён.")
      });
      size.append(move);
      const edit=document.createElement("a");
      edit.href="/admin?fc="+section.value+"&file_id="+item.id+"&edit=1#manager";
      edit.textContent="Изменить";
      size.append(document.createElement("br"),edit);
    }
    line.append(check,icon,a,size);el("tracks").append(line);
  }
  function render(){
    folders=[];tracks=[];all.checked=false;all.disabled=!data.total;
    const title=section.selectedOptions[0].textContent;
    index=new Map([[0,{id:0,name:title,path:title}]]);
    children=new Map();
    for(const d of data.dirs){
      index.set(d.id,d);
      if(!children.has(d.parent))children.set(d.parent,[]);
      children.get(d.parent).push(d);
    }
    const crumbs=el("crumbs");crumbs.replaceChildren();
    for(let d=index.get(source);d;d=index.get(d.parent)){
      const id=d.id;expanded.add(id);
      crumbs.prepend(link(d.name,()=>visit(id)));
      if(id)crumbs.prepend(" / ");
    }
      el("rename-folder").hidden=!source;
    el("delete-folder").hidden=!source||query!==""||!!children.get(source)||!!data.total;
    tree();
    el("tracks").replaceChildren();
    if(!query)for(const d of children.get(source)||[])row(d,true);
    for(const f of data.files)row(f,false);
    if(!folders.length&&!tracks.length)el("tracks").textContent=query?"Файлы не найдены":"Папка пуста";
    el("file-total").textContent="("+data.total+")";
    const path=encodeURIComponent(data.current.path);
    el("library-manager").href="/admin?"+(+section.value?"fc="+section.value+"&mf="+source:"bq=&bc="+path)+"#manager";
    el("library-upload").href="/admin?"+(+section.value>8?"dest="+section.value:"upload="+(+section.value||9))+"&prefix="+path+"#upload";
    const pages=el("track-pages");pages.replaceChildren();
    if(start)pages.append(link("← Назад",()=>load(source,start-50,query)));
    if(data.total)pages.append((start+1)+"–"+(start+tracks.length)+" из "+data.total+(+section.value?" · "+(data.volume/1048576).toFixed(2)+" МиБ":""));
    if(start+50<data.total)pages.append(link("Дальше →",()=>load(source,start+50,query)));
    selected();
  }
  async function load(id,offset=0,q="",message=""){
    const token=++requestId;
    try{
      const response=await fetch(api()+"&"+new URLSearchParams({mf:id,p:offset,q}));
      const payload=await response.json();
      if(token!==requestId)return;
      if(!response.ok)throw Error(payload.error);
      source=id;start=offset;query=q;data=payload;
      render();el("library-status").textContent=message;
    }catch(e){el("library-status").textContent="Не удалось открыть папку. "+e.message;}
  }
  async function update(params){
    const response=await fetch(api(),{method:"POST",body:new URLSearchParams({...params,source,csrf:create.elements.csrf.value})});
    const answer=await response.json();
    if(!response.ok)throw Error(answer.error);
    create.reset();filter.reset();
    const messages={move:"Перенос завершён.",create:"Папка создана.",rename:"Название изменено.",delete:"Пустая папка удалена."};
    await load(answer.parent??source,0,"",messages[params.action]);
  }
  function change(params){
    update(params).catch(error=>el("library-status").textContent=error.message);
  }
  el("rename-folder").onclick=e=>{
    e.preventDefault();
    const name=prompt("Новое название папки",data.current.name);
    if(name&&name!==data.current.name)change({action:"rename",name});
  };
  el("delete-folder").onclick=e=>{
    e.preventDefault();
    if(confirm("Удалить пустую папку «"+data.current.name+"»?"))change({action:"delete"});
  };
  create.onsubmit=e=>{e.preventDefault();change({action:"create",name:create.elements.name.value});};
  filter.onsubmit=e=>{e.preventDefault();load(source,0,filter.elements.q.value.trim());};
  dirs.onchange=()=>{for(const c of folders)c.checked=dirs.checked;selected();};
  files.onchange=()=>{for(const c of tracks)c.checked=files.checked;selected();};
  all.onchange=()=>{for(const c of tracks)c.checked=c.disabled=all.checked;selected();};
  const ids=list=>list.filter(c=>c.checked).map(c=>Number(c.value));
  el("move").onclick=()=>{
    const picked = ids(folders), files = ids(tracks), category = Number(section.value);
    const options = {ids:files,section:category,folder:source,label:el("selection").textContent};
    if(category && !picked.length && !all.checked){
      options.onMoved=()=>load(source,0,query,"Файлы перенесены.");
    } else {
      const excluded = new Set(picked);
      const allowed = d=>{
        for(let node=d.id;node;node=index.get(node).parent)if(excluded.has(node))return false;
        return true;
      };
      options.catalog={sections:[{id:category,name:index.get(0).name}],folders:data.dirs.filter(allowed)};
      options.save=(_category, folder)=>update({
        action:"move",dirs:JSON.stringify(picked),files:JSON.stringify(files),
        target:folder,all:all.checked?"1":"0",q:query
      });
    }
    window.chooseFileDestination(options);
  };
  const activate=()=>{if(location.hash==="#library")load(source);};
  window.addEventListener("hashchange",activate);activate();
}

{
  let sample, pending=false;
  async function probe(){
    if(pending||document.hidden||!document.getElementById("cpu").getClientRects().length)return;
    pending=true;
    const set=(id,value)=>{document.getElementById(id).textContent=value;};
    try{
      const response=await fetch("/admin?v=h&resources=1",{cache:"no-store"});
      const h=await response.json();
      if(!h.total)throw Error();
      const mib=n=>Math.round(n/1048576), gib=n=>(n/1073741824).toFixed(1);
      set("mem",h.ram==null?"—":mib(h.ram)+(h.limit?" / "+mib(h.limit):"")+" МиБ");
      set("disk",gib(h.free)+" / "+gib(h.total)+" ГиБ");
      set("dbsize",(h.db/1048576).toFixed(1)+" МиБ");
      if(h.cpu==null)set("cpu","—");
      else if(sample&&h.at>sample.at&&h.cpu>=sample.cpu)set("cpu",((h.cpu-sample.cpu)/(h.at-sample.at)/10000).toFixed(1)+"%");
      sample=h;
      set("probe","Контейнер · 100% = одно ядро · "+new Date().toLocaleTimeString());
    }catch{set("probe","Не удалось обновить показатели");}
    finally{pending=false;}
  }
  window.addEventListener("hashchange",probe);
  probe();setTimeout(probe,1200);setInterval(probe,10000);
}
