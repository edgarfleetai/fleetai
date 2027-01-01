/* Local-only PDF export: A4 raster pages, no servers, fonts or third-party requests. */
(()=>{
"use strict";
const W=1240,H=1754,M=100,TOP=130,BOTTOM=H-105,WIDTH=W-2*M;
const enc=new TextEncoder(), bytes=s=>enc.encode(s);
const slots={front:"Передняя сторона",rear:"Задняя сторона",left:"Левая сторона",right:"Правая сторона",dash:"Приборная панель",interior:"Салон",trunk:"Багажник"};
function page(number){
 const canvas=document.createElement("canvas");canvas.width=W;canvas.height=H;
 const ctx=canvas.getContext("2d");ctx.fillStyle="#fff";ctx.fillRect(0,0,W,H);ctx.fillStyle="#183a2c";ctx.font="bold 23px Arial, sans-serif";ctx.fillText("КЛЕВЕР ПАРК  /  FLEETAI",M,70);
 ctx.strokeStyle="#d6e0d9";ctx.beginPath();ctx.moveTo(M,90);ctx.lineTo(W-M,90);ctx.stroke();ctx.fillStyle="#555";ctx.font="19px Arial, sans-serif";ctx.textAlign="right";ctx.fillText("Страница "+number,W-M,H-47);ctx.textAlign="left";ctx.fillStyle="#161c19";
 return {canvas,ctx};
}
function jpeg(canvas){const raw=atob(canvas.toDataURL("image/jpeg",.88).split(",")[1]);const out=Uint8Array.from(raw,c=>c.charCodeAt(0));canvas.width=1;canvas.height=1;return out;}
function wrap(ctx,text,width){
 const lines=[];let line="";
 for(const word of text.split(/\s+/)){
  if(!word)continue;
  const trial=line?line+" "+word:word;
  if(ctx.measureText(trial).width<=width){line=trial;continue;}
  if(line){lines.push(line);line="";}
  for(const char of word){if(line&&ctx.measureText(line+char).width>width){lines.push(line);line="";}line+=char;}
 }
 if(line||!lines.length)lines.push(line);
 return lines;
}
function buildPdf(pages){
 const chunks=[],offsets=[0];let length=0;
 const push=x=>{const b=typeof x==="string"?bytes(x):x;chunks.push(b);length+=b.length;};
 const object=(id,head,stream)=>{offsets[id]=length;push(id+" 0 obj\n"+head);if(stream){push("\nstream\n");push(stream);push("\nendstream");}push("\nendobj\n");};
 push("%PDF-1.4\n%\u00e2\u00e3\u00cf\u00d3\n");
 object(1,"<< /Type /Catalog /Pages 2 0 R >>");
 object(2,"<< /Type /Pages /Count "+pages.length+" /Kids ["+pages.map((_,i)=>(3+i*3)+" 0 R").join(" ")+"] >>");
 pages.forEach((image,i)=>{
  const p=3+i*3,img=p+1,content=p+2;
  object(p,"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.28 841.89] /Resources << /XObject << /Im "+img+" 0 R >> >> /Contents "+content+" 0 R >>");
  object(img,"<< /Type /XObject /Subtype /Image /Width "+W+" /Height "+H+" /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length "+image.length+" >>",image);
  const commands=bytes("q\n595.28 0 0 841.89 0 0 cm\n/Im Do\nQ\n");
  object(content,"<< /Length "+commands.length+" >>",commands);
 });
 const xref=length;push("xref\n0 "+offsets.length+"\n0000000000 65535 f \n"+offsets.slice(1).map(o=>String(o).padStart(10,"0")+" 00000 n \n").join(""));
 push("trailer\n<< /Size "+offsets.length+" /Root 1 0 R >>\nstartxref\n"+xref+"\n%%EOF\n");
 return new Blob(chunks,{type:"application/pdf"});
}
const formatTime=value=>{const date=new Date(typeof value==="number"?value*1000:value);return Number.isFinite(date.getTime())?date.toLocaleString("ru-RU",{timeZone:"Europe/Moscow"})+" МСК":String(value||"—");};
async function create(documentText,receipt,photos=[]){
 const pages=[];let p=page(1),y=TOP;
 const next=()=>{pages.push(jpeg(p.canvas));p=page(pages.length+1);y=TOP;};
 function paragraph(text,heading=false){
  const size=heading?29:23,step=heading?40:32;
  const clean=text.replace(/^#{1,6}\s*/,"").replace(/\*\*/g,"");
  const font=(heading?"bold ":"")+size+"px Arial, sans-serif";
  p.ctx.font=font;const lines=wrap(p.ctx,clean,WIDTH);
  if(heading&&y+step*(lines.length+1)>BOTTOM)next();
  for(const line of lines){if(y+step>BOTTOM)next();p.ctx.font=font;p.ctx.fillStyle="#161c19";p.ctx.fillText(line,M,y);y+=step;}
  y+=heading?9:5;
 }
 if(receipt?.kind==="test-only-not-signature"||receipt?.kind==="test-only-photo-check")paragraph("УЧЕБНЫЙ ЭКЗЕМПЛЯР — НЕ ЮРИДИЧЕСКАЯ ПОДПИСЬ",true);
 else if(receipt?.kind==="operational-local-code-confirmation")paragraph("РАБОЧЕЕ ПОДТВЕРЖДЕНИЕ КОДОМ",true);
 else if(!receipt)paragraph("ЧЕРНОВИК — НЕ ПОДТВЕРЖДЁН",true);
 for(const line of documentText.split("\n")){if(!line.trim()){y+=12;continue;}paragraph(line,/^(#{1,6}\s|\*\*|АКТ [А-Я])/.test(line));}
 if(receipt){
  paragraph("Квитанция подтверждения",true);
  paragraph(["test-only-photo-check","driver-photo-check-evidence","operational-driver-photo-check"].includes(receipt.kind)?"Водитель подтвердил фотоконтроль. Владелец отдельно фотоакт не подписывал.":receipt.kind==="test-only-not-signature"?"Учебный код подтверждён. Документ юридически не подписан.":receipt.kind==="operational-local-code-confirmation"?"Подтверждение одноразовым кодом получено. Юридическая сила электронной подписи отдельно не заверена.":"Подтверждение одноразовым кодом получено.");
  paragraph((["test-only-photo-check","driver-photo-check-evidence","operational-driver-photo-check"].includes(receipt.kind)?"Ранее подтверждённый договор: ":"Подтверждение владельца: ")+formatTime(receipt.owner_confirmed_at));
  paragraph("Подтверждение водителя: "+formatTime(receipt.driver_confirmed_at));
  paragraph("Номер: "+receipt.nonce);
  paragraph("Контрольная сумма SHA-256: "+receipt.digest);
  paragraph("Правила: "+receipt.rules);
  paragraph("Квитанция: "+receipt.proof);
  paragraph("Для машинной проверки целостности сохраните также отдельную квитанцию JSON.");
 }
 if(photos.length){
  next();paragraph("Приложение: фотоконтроль",true);
  for(const [i,photo] of photos.entries()){
   const img=new Image();img.src=photo.image;await img.decode();
   const h=Math.min(570,WIDTH*img.naturalHeight/img.naturalWidth),w=h*img.naturalWidth/img.naturalHeight;
   if(y+h+100>BOTTOM)next();
   paragraph((i+1)+". "+(slots[photo.slot]||"Дополнительное фото дефекта"),true);
   p.ctx.drawImage(img,M+(WIDTH-w)/2,y,w,h);y+=h+28;
   paragraph("Время фиксации: "+formatTime(photo.captured_at));
   y+=14;
  }
 }
 pages.push(jpeg(p.canvas));return buildPdf(pages);
}
function download(blob,name){const url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download=name;a.target="_blank";a.rel="noopener noreferrer";document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),60000);}
async function save(blob,name){
 // This must be called directly from a click, with a prebuilt PDF.
 const file=new File([blob],name,{type:blob.type});
 if(typeof navigator.share==="function"&&typeof navigator.canShare==="function"&&navigator.canShare({files:[file]})){
  try{await navigator.share({files:[file]});return "share";}catch(e){if(e.name==="AbortError")return "cancel";throw e;}
 }
 download(blob,name);return "download";
}
function exportControl(button,status,onExported=()=>{}){
 let version=0,cached=null,pending=null;
 const clear=()=>{version++;cached=null;pending=null;button.disabled=true;status.textContent="";};
 async function prepare(doc,receipt,photos,name){
  clear();const v=version;status.textContent="Готовим PDF…";
  try{pending=create(doc,receipt,photos);const blob=await pending;
   if(v!==version)return;cached={blob,name};status.textContent="PDF готов к сохранению.";button.disabled=false;
  }catch(_){if(v===version){status.textContent="Не удалось сформировать PDF. Попробуйте ещё раз.";button.disabled=false;}}
  finally{if(v===version)pending=null;}
 }
 async function click(retry){
  if(!cached){await retry();return;}
  const v=version,{blob,name}=cached;button.disabled=true;
  try{
   const result=await save(blob,name);
   if(v!==version)return;
   status.textContent=result==="cancel"?"Сохранение отменено. Можно повторить.":result==="share"?"Можно продолжить регистрацию.":"PDF в загрузках или отдельной вкладке. Регистрация остаётся открытой.";if(result!=="cancel")onExported();
  }catch(_){
   if(v===version){
    status.textContent="Не удалось открыть меню сохранения. Нажмите ещё раз или откройте PDF отдельно.";
    const a=document.createElement("button");a.type="button";a.className="secondary";a.textContent="Открыть PDF в отдельной вкладке";
    a.onclick=()=>{if(v===version&&cached){download(blob,name);onExported();}};
    status.append(a);
   }
  }finally{if(v===version)button.disabled=false;}
 }
 return {clear,prepare,click};
}
window.FleetPdf={create,download,save,exportControl};
})();
