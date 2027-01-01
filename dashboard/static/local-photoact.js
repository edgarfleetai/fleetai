(()=>{
"use strict";
const $=id=>document.getElementById(id);
const required=[["front","Передняя сторона"],["rear","Задняя сторона"],["left","Левая сторона"],["right","Правая сторона"],["dash","Приборная панель: пробег и топливо"],["interior","Салон"],["trunk","Багажник"]];
const pdfExport=FleetPdf.exportControl($("download-pdf"),$("pdf-status"),()=>{if(operationalMode&&photoDone){$("demo-cabinet").hidden=false;$("download-pdf").classList.add("secondary");}});
const photos=new Map();let inviteToken="",inviteCar="",contractNonce="",contractNumber="",extras=[],busy=0,epoch=0,rev=0,proof=null,locked=null,challenge=null,ready=false,previewMode=false,operationalMode=false,rules="",submitting=false,photoDone=false;
const ids=["kind","contract","car","vin","mileage","fuel","keys","docs","notes"];
const hex=bytes=>Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
const hash=async t=>hex(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(t))));
const val=id=>$(id).value.trim();
const status=t=>$("status").textContent=t;
async function api(path,body){const r=await fetch("/contract-local/"+path,{method:body?"POST":"GET",headers:body?{"Content-Type":"application/json"}:{},credentials:"omit",cache:"no-store",body:body?JSON.stringify(body):undefined});if(!r.ok){const j=await r.json().catch(()=>({}));throw Error(j.message||"Код просрочен, недействителен или подписание недоступно.");}return r.json();}
api("signing-status").then(j=>{ready=j.ready;previewMode=j.preview;operationalMode=Boolean(j.operational);rules=j.rules;$("preview-banner").hidden=!j.preview;if(j.ready&&inviteToken){$("one-code-note").hidden=false;$("generate").textContent="Завершить фотоконтроль";}}).catch(()=>{});
if(location.hash){const p=new URLSearchParams(location.hash.slice(1));const incoming=p.get("invite")||"";const printedNumber=p.get("number")||"";if(/^КП-\d{8}-[A-F0-9]{10}$/.test(printedNumber))contractNumber=printedNumber;if(/^[A-Za-z0-9_-]{32}$/.test(incoming))inviteToken=incoming;history.replaceState(null,"","/contract-local/photoact");for(const [id,max] of Object.entries({contract:64,car:32,vin:17})){const x=p.get(id);if(x&&x.length<=max)$(id).value=x;}if(p.get("kind")==="return")$("kind").value="return";if(inviteToken)api("invite-context",{invite:inviteToken}).then(j=>{inviteCar=j.car_code;contractNonce=j.contract_nonce||"";$("car").value=inviteCar;$("car").readOnly=true;$("contract").value=contractNonce;$("contract").readOnly=true;}).catch(()=>status("Приглашение недействительно или истекло."));}
if(!inviteToken)$("act-meta").open=true;
function refresh(){
 $("count").textContent=photos.size+"/7";
 $("generate").disabled=photoDone||submitting||busy>0||photos.size!==required.length;
 $("photo-todo").textContent=busy?"Обрабатываем фотографии…":photos.size===required.length?"Все 7 фотографий готовы.": "Осталось фото: "+(required.length-photos.size)+".";
}
function fieldError(id,message){
 const el=$(id),details=el.closest("details");if(details)details.open=true;
 document.querySelectorAll("[aria-invalid=true]").forEach(f=>f.removeAttribute("aria-invalid"));
 el.setAttribute("aria-invalid","true");el.setAttribute("aria-describedby","field-error");
 const error=$("field-error");error.textContent=message;error.hidden=false;
 (el.closest("label")||el).after(error);
 status(message);
 el.scrollIntoView({behavior:"smooth",block:"center"});
 try{el.focus({preventScroll:true});}catch(_){}
}
function clearFieldError(id){
 const el=$(id);if(el.getAttribute("aria-invalid")==="true"){
  el.removeAttribute("aria-invalid");el.removeAttribute("aria-describedby");
  $("field-error").hidden=true;status("");
 }
}
function invalidate(){if(photoDone)return;rev++;proof=null;locked=null;challenge=null;$("output").textContent="";pdfExport.clear();$("signing").hidden=true;$("export").hidden=true;$("challenge").value="";$("code").value="";$("accept").checked=false;$("confirm").disabled=false;$("demo-cabinet").hidden=true;$("completed-status").hidden=true;}
function make(tag,text){const e=document.createElement(tag);if(text)e.textContent=text;return e;}
async function toJpeg(file){
 if(!file||!file.type.startsWith("image/")||file.size>20*1024*1024)throw Error("Нужна фотография до 20 МБ.");
 const url=URL.createObjectURL(file);
 try{
 const img=new Image();img.src=url;await img.decode();
 const canvas=document.createElement("canvas"),scale=Math.min(1,1600/Math.max(img.naturalWidth,img.naturalHeight));
 canvas.width=Math.max(1,Math.round(img.naturalWidth*scale)); canvas.height=Math.max(1,Math.round(img.naturalHeight*scale));
 const ctx=canvas.getContext("2d");ctx.fillStyle="#fff";ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(img,0,0,canvas.width,canvas.height);
 let image=canvas.toDataURL("image/jpeg",.82);
 if(image.length>1400000)image=canvas.toDataURL("image/jpeg",.60);
 if(image.length>1800000||!image.startsWith("data:image/jpeg;base64,"))throw Error("Сделайте более компактный снимок.");
 return {image,sha256:await hash(image),captured_at:new Date().toISOString()};
 }finally{URL.revokeObjectURL(url);}
}
for(const [id,title] of required){
 const row=make("div");row.className="slot";
 const label=make("label",title),input=make("input");input.id="photo-"+id;input.type="file";input.accept="image/*";input.setAttribute("capture","environment");label.append(input);
 const preview=make("img");preview.hidden=true;preview.alt=title;const flag=make("small","Фото отсутствует");
 row.append(label,preview,flag);$("slots").append(row);
 input.onchange=async()=>{const file=input.files[0];if(!file)return;const gen=epoch;busy++;invalidate();photos.delete(id);preview.removeAttribute("src");preview.hidden=true;flag.textContent="Обработка…";input.disabled=true;refresh();
 try{const photo=await toJpeg(file);if(gen!==epoch)return;photos.set(id,{...photo,slot:id});preview.src=photo.image;preview.hidden=false;flag.textContent="Готово";}
 catch(e){if(gen===epoch){flag.textContent=e.message;status(e.message);}}
 finally{if(gen===epoch){input.value="";input.disabled=false;busy--;refresh();}}};
}
function drawExtras(){$("extras").replaceChildren();extras.forEach((p,i)=>{const row=make("div");row.className="slot";const img=make("img");img.src=p.image;img.alt="Дефект "+(i+1);const b=make("button","Удалить фото "+(i+1));b.className="secondary";b.type="button";b.onclick=()=>{extras.splice(i,1);invalidate();drawExtras();};row.append(img,b);$("extras").append(row);});}
$("extra").onchange=async()=>{const gen=epoch,files=Array.from($("extra").files).slice(0,5-extras.length);if(!files.length)return;invalidate();busy++;refresh();$("extra").disabled=true;
 try{for(const f of files){const p=await toJpeg(f);if(gen!==epoch)return;extras.push({...p,slot:"extra-"+hex(crypto.getRandomValues(new Uint8Array(8)))});}drawExtras();}
 catch(e){status(e.message);drawExtras();}finally{if(gen===epoch){busy--;$("extra").value="";$("extra").disabled=false;refresh();}}};
for(const id of ids)$(id).addEventListener("input",()=>{clearFieldError(id);invalidate();});
function linkCabinet(target){
 const a=$("demo-cabinet");a.href=target.href;a.textContent=previewMode?"Перейти в учебный кабинет":"Войти в свой кабинет";
 a.hidden=operationalMode;if(operationalMode)$("download-pdf").classList.remove("secondary");
 if(previewMode){a.onclick=null;return;}
 const token=new URLSearchParams(target.hash.slice(1)).get("token");
 if(!token)throw Error("Не получен ключ кабинета");
 let entering=false;
 a.onclick=async event=>{
  event.preventDefault();if(entering)return;entering=true;
  a.setAttribute("aria-disabled","true");a.textContent="Открываем кабинет…";
  try{
   const response=await fetch("/d/login",{method:"POST",credentials:"same-origin",cache:"no-store",headers:{"Content-Type":"application/json"},body:JSON.stringify({ticket:token})});
   const result=await response.json().catch(()=>({}));
   if(response.ok&&result.ok){location.assign("/d");return;}
   // A previous successful request may have been interrupted after the
   // session cookie was issued. Only accept the exact car's valid session.
   const me=await fetch("/api/d/me",{credentials:"same-origin",cache:"no-store"});const data=await me.json().catch(()=>({}));
   if(me.ok&&data.ok&&!data.preview&&String(data.car?.code)===inviteCar){location.assign("/d");return;}
   throw Error("Не удалось открыть кабинет.");
  }catch(_){$("completed-status").textContent="Фотоконтроль подтверждён, но вход не открылся. Нажмите ещё раз; PDF и фотографии остались на странице.";}
  finally{entering=false;a.removeAttribute("aria-disabled");a.textContent="Войти в свой кабинет";}
 };
}
async function completePhotoact(gen,digest){
 submitting=true;refresh();
 const fields=[...document.querySelectorAll("input,select,textarea"),$("clear"),...$("extras").querySelectorAll("button")];
 const wasDisabled=fields.map(f=>f.disabled);fields.forEach(f=>f.disabled=true);
 status("Сохраняем подтверждение фотоконтроля…");
 try{
  const result=await api(previewMode?"preview-photoact":"real-photoact",{digest,invite:inviteToken,contract_nonce:contractNonce,accepted_document:true});
  if(gen!==rev)return;
  const target=new URL(result.cabinet_url,location.origin);
 if(target.origin!==location.origin||target.pathname!==(previewMode?"/d/demo":"/d"))throw Error("Неверная ссылка кабинета");
 proof=result.receipt;photoDone=true;preparePdf();
  $("completed-status").textContent=operationalMode?"Фотоконтроль завершён. Сохрани фотоотчёт и передай владельцу перед выходом в кабинет: фото останутся только на устройстве.":"Фотоконтроль завершён. Фотоакт сформирован, дополнительный код не нужен.";
  $("completed-status").hidden=false;$("export-title").textContent="Готово!";
  linkCabinet(target);
  $("signing").hidden=true;$("export").hidden=false;
  for(const field of document.querySelectorAll("input,select,textarea"))field.disabled=true;
  $("clear").hidden=true;for(const b of $("extras").querySelectorAll("button"))b.disabled=true;
  status("Фотоконтроль подтверждён водителем.");$("export").scrollIntoView({behavior:"smooth",block:"start"});
 }catch(error){if(gen===rev)status((error.message?.startsWith("Выдача приостановлена")?error.message+" ":"Не удалось подтвердить фотоконтроль. Нажмите ещё раз. ")+"Фотографии сохранены в этой вкладке.");}
 finally{if(gen===rev&&!photoDone)fields.forEach((f,i)=>f.disabled=wasDisabled[i]);submitting=false;refresh();}
}
$("generate").onclick=async()=>{
 if(photoDone||submitting||busy||photos.size!==required.length)return;
 if(ready&&inviteToken&&val("kind")==="handover"&&locked&&!proof){const gen=rev;return completePhotoact(gen,await hash(locked.document));}
 if(inviteToken&&(!inviteCar||!contractNonce||val("car")!==inviteCar||val("contract")!==contractNonce)){status("Сначала подтвердите договор по приглашению.");return;}
 if(val("mileage")===""||!Number.isInteger(Number(val("mileage")))||Number(val("mileage"))<0||Number(val("mileage"))>2000000){fieldError("mileage","Укажите пробег автомобиля в километрах.");return;}
 if(!val("fuel")){fieldError("fuel","Выберите уровень топлива.");return;}
 if(val("keys")===""||!Number.isInteger(Number(val("keys")))||Number(val("keys"))<0||Number(val("keys"))>5){fieldError("keys","Укажите количество ключей от 0 до 5.");return;}
 for(const [id,message] of [["contract","Укажите номер договора."],["car","Укажите код машины."],["vin","Укажите VIN автомобиля."]])if(!val(id)){fieldError(id,message);return;}
 $("field-error").hidden=true;
 invalidate();const gen=rev;const all=[...required.map(([id])=>photos.get(id)),...extras];const at=new Date().toISOString();
 const kind=val("kind")==="return"?"АКТ ВОЗВРАТА":"АКТ ПРИЁМА-ПЕРЕДАЧИ";
 const doc=[kind+" АВТОМОБИЛЯ","Договор: "+(contractNumber||val("contract")),"Идентификатор подтверждения договора: "+val("contract"),"Код парка: "+val("car"),"VIN: "+val("vin"),"Время фиксации на устройстве (UTC): "+at,
 "Фактические дата и время подтверждаются сторонами при оформлении.","Пробег: "+val("mileage")+" км","Уровень топлива: "+(val("fuel")==="full"?"полный бак":val("fuel")),"Ключи: "+val("keys"),"Документы: "+(val("docs")==="present"?"переданы":"не полностью / замечания"),"Замечания: "+(val("notes")||"нет"),"Фотографии (контрольные суммы, время устройства):",...all.map(p=>p.slot+" | "+p.sha256+" | "+p.captured_at),"Настоящий файл не изменяет назначение водителя или расчёт аренды автоматически."].join("\n");
 const digest=await hash(doc);if(gen!==rev)return;
 locked={kind:"photoact",document:doc,photos:all.map(p=>({...p}))};$("output").textContent=doc;$("export").hidden=false;
 status("Акт и фотографии сформированы. Сохраните экземпляр.");
 if(ready&&inviteToken&&val("kind")==="handover"){await completePhotoact(gen,digest);return;}
 preparePdf();
 if(ready){challenge={nonce:hex(crypto.getRandomValues(new Uint8Array(16))),digest};if(inviteToken&&val("kind")==="handover"){challenge.invite=inviteToken;challenge.purpose="handover";}$("challenge").value=challenge.nonce+"."+challenge.digest+(challenge.invite?"."+inviteToken+".handover":"");$("signing").hidden=false;$("signing").scrollIntoView({behavior:"smooth",block:"start"});$("sign-status").textContent="Покажите владельцу текст и семь кадров. Получите одноразовый код именно для этого акта.";}
};
$("copy").onclick=()=>navigator.clipboard.writeText(val("challenge")).catch(()=>$("challenge").select());
$("confirm").onclick=async()=>{
 if(!challenge||!locked||!$("accept").checked||!/^\d{8}$/.test(val("code"))){$("sign-status").textContent="Проверьте акт и введите восемь цифр кода.";return;}
 const gen=rev,c=challenge,code=val("code");$("code").value="";$("confirm").disabled=true;
 try{const r=await api("sign",{...c,code,accepted_document:true,rules});if(gen!==rev)return;proof=r.receipt;preparePdf();$("sign-status").textContent=previewMode?"Учебный код подтверждён. Акт не подписан юридически и аренда не изменена.":"Подтверждение получено. Сохраните экземпляр с квитанцией.";if(r.cabinet_url){const target=new URL(r.cabinet_url,location.origin);if(target.origin===location.origin&&(target.pathname==="/d"||target.pathname==="/d/demo")){$("demo-cabinet").href=target.href;$("demo-cabinet").textContent=previewMode?"Открыть учебный кабинет":"Войти в свой кабинет";$("demo-cabinet").hidden=false;$("export").scrollIntoView({behavior:"smooth",block:"start"});}}else if(previewMode)$("demo-cabinet").hidden=false;}
 catch(e){if(gen===rev){$("sign-status").textContent=e.message;$("confirm").disabled=false;}}
};
function preparePdf(){
 if(!locked)return;
 return pdfExport.prepare(locked.document,proof,locked.photos,"Фотоакт-Клевер-Парк-"+(contractNumber||(proof?proof.nonce.slice(0,8):"черновик"))+".pdf");
}
$("download-pdf").onclick=()=>pdfExport.click(preparePdf);
$("download").onclick=()=>{if(!locked)return;const blob=new Blob([JSON.stringify({...locked,receipt:proof},null,2)],{type:"application/json"});FleetPdf.download(blob,(proof?(previewMode?"Klever-act-test-":"Klever-act-confirmed-"):"Klever-act-draft-")+String(val("car")).replace(/[^a-zA-Z0-9_-]/g,"")+".json");};
$("clear").onclick=()=>{for(const id of ids)clearFieldError(id);photoDone=false;submitting=false;epoch++;busy=0;invalidate();photos.clear();extras=[];drawExtras();for(const id of ids)if(!["kind","docs","keys"].includes(id))$(id).value="";for(const img of $("slots").querySelectorAll("img")){img.removeAttribute("src");img.hidden=true;}for(const x of $("slots").querySelectorAll("input")){x.value="";x.disabled=false;}for(const x of $("slots").querySelectorAll("small"))x.textContent="Фото отсутствует";$("extra").value="";$("extra").disabled=false;refresh();status("Данные очищены.");};
window.addEventListener("pagehide",()=>$("clear").click());window.addEventListener("pageshow",e=>{if(e.persisted)$("clear").click();});refresh();
})();
