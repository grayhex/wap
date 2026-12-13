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
    if(active)document.querySelector("#current-panel").textContent=" / "+a.querySelector("span").textContent;
  }
  menu(false);
  requestAnimationFrame(()=>window.scrollTo(0,0));
};
window.addEventListener("hashchange",showPanel);
showPanel();
document.querySelector("#refresh-java").onclick = () => location.reload();
const searchBuilds = document.querySelector("#jar-query");
searchBuilds.oninput=()=>{
  for(const row of document.querySelectorAll(".builds label"))
    row.hidden=!row.textContent.toLowerCase().includes(searchBuilds.value.trim().toLowerCase());
};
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
