(()=>{
"use strict";
const $=id=>document.getElementById(id);
const required=[["front","Передняя сторона"],["rear","Задняя сторона"],["left","Левая сторона"],["right","Правая сторона"],["dash","Приборная панель: пробег и топливо"],["interior","Салон"],["trunk","Багажник"]];
const photos=new Map();let inviteToken="",inviteCar="",contractNonce="",extras=[],busy=0,epoch=0,rev=0,proof=null,locked=null,challenge=null,ready=false,previewMode=false,rules="";
const ids=["kind","contract","car","vin","mileage","fuel","keys","docs","notes"];
const hex=bytes=>Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
const hash=async t=>hex(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(t))));
const val=id=>$(id).value.trim();
const status=t=>$("status").textContent=t;
async function api(path,body){const r=await fetch("/contract-local/"+path,{method:body?"POST":"GET",headers:body?{"Content-Type":"application/json"}:{},credentials:"omit",cache:"no-store",body:body?JSON.stringify(body):undefined});if(!r.ok)throw Error("Код просрочен, недействителен или подписание недоступно.");return r.json();}
api("signing-status").then(j=>{ready=j.ready;previewMode=j.preview;rules=j.rules;$("preview-banner").hidden=!j.preview;}).catch(()=>{});
if(location.hash){const p=new URLSearchParams(location.hash.slice(1));const incoming=p.get("invite")||"";if(/^[A-Za-z0-9_-]{32}$/.test(incoming))inviteToken=incoming;history.replaceState(null,"","/contract-local/photoact");for(const [id,max] of Object.entries({contract:64,car:32,vin:17})){const x=p.get(id);if(x&&x.length<=max)$(id).value=x;}if(p.get("kind")==="return")$("kind").value="return";if(inviteToken)api("invite-context",{invite:inviteToken}).then(j=>{inviteCar=j.car_code;contractNonce=j.contract_nonce||"";$("car").value=inviteCar;$("car").readOnly=true;$("contract").value=contractNonce;$("contract").readOnly=true;}).catch(()=>status("Приглашение недействительно или истекло."));}
if(!inviteToken)$("act-meta").open=true;
function refresh(){ $("count").textContent=photos.size+"/7";$("generate").disabled=busy>0||photos.size!==required.length;}
function invalidate(){rev++;proof=null;locked=null;challenge=null;$("output").textContent="";$("pdf-status").textContent="";$("download-pdf").disabled=false;$("signing").hidden=true;$("export").hidden=true;$("challenge").value="";$("code").value="";$("accept").checked=false;$("confirm").disabled=false;$("demo-cabinet").hidden=true;}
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
for(const id of ids)$(id).addEventListener("input",invalidate);
$("generate").onclick=async()=>{
 if(busy||photos.size!==required.length)return;
 if(inviteToken&&(!inviteCar||!contractNonce||val("car")!==inviteCar||val("contract")!==contractNonce)){status("Сначала подтвердите договор по приглашению.");return;}
 if(!val("contract")||!val("car")||!val("vin")||val("mileage")===""||!val("fuel")||val("keys")===""||!Number.isInteger(Number(val("mileage")))||Number(val("mileage"))<0||Number(val("mileage"))>2000000||!Number.isInteger(Number(val("keys")))||Number(val("keys"))<0||Number(val("keys"))>5){$("act-meta").open=true;status("Заполните договор, машину, пробег, топливо и ключи.");return;}
 invalidate();const gen=rev;const all=[...required.map(([id])=>photos.get(id)),...extras];const at=new Date().toISOString();
 const kind=val("kind")==="return"?"АКТ ВОЗВРАТА":"АКТ ПРИЁМА-ПЕРЕДАЧИ";
 const doc=[kind+" АВТОМОБИЛЯ","Договор: "+val("contract"),"Код парка: "+val("car"),"VIN: "+val("vin"),"Время фиксации на устройстве (UTC): "+at,
 "Фактические дата и время подтверждаются сторонами при оформлении.","Пробег: "+val("mileage")+" км","Уровень топлива: "+(val("fuel")==="full"?"полный бак":val("fuel")),"Ключи: "+val("keys"),"Документы: "+(val("docs")==="present"?"переданы":"не полностью / замечания"),"Замечания: "+(val("notes")||"нет"),"Фотографии (контрольные суммы, время устройства):",...all.map(p=>p.slot+" | "+p.sha256+" | "+p.captured_at),"Настоящий файл не изменяет назначение водителя или расчёт аренды автоматически."].join("\n");
 const digest=await hash(doc);if(gen!==rev)return;
 locked={kind:"photoact",document:doc,photos:all.map(p=>({...p}))};$("output").textContent=doc;$("export").hidden=false;
 status("Акт и фотографии сформированы. Сохраните экземпляр.");
 if(ready){challenge={nonce:hex(crypto.getRandomValues(new Uint8Array(16))),digest};if(inviteToken&&val("kind")==="handover"){challenge.invite=inviteToken;challenge.purpose="handover";}$("challenge").value=challenge.nonce+"."+challenge.digest+(challenge.invite?"."+inviteToken+".handover":"");$("signing").hidden=false;$("signing").scrollIntoView({behavior:"smooth",block:"start"});$("sign-status").textContent="Покажите владельцу текст и семь кадров. Получите одноразовый код именно для этого акта.";}
};
$("copy").onclick=()=>navigator.clipboard.writeText(val("challenge")).catch(()=>$("challenge").select());
$("confirm").onclick=async()=>{
 if(!challenge||!locked||!$("accept").checked||!/^\d{8}$/.test(val("code"))){$("sign-status").textContent="Проверьте акт и введите восемь цифр кода.";return;}
 const gen=rev,c=challenge,code=val("code");$("code").value="";$("confirm").disabled=true;
 try{const r=await api("sign",{...c,code,accepted_document:true,rules});if(gen!==rev)return;proof=r.receipt;$("sign-status").textContent=previewMode?"Учебный код подтверждён. Акт не подписан юридически и аренда не изменена.":"Подтверждение получено. Сохраните экземпляр с квитанцией.";if(r.cabinet_url){const target=new URL(r.cabinet_url,location.origin);if(target.origin===location.origin&&(target.pathname==="/d"||target.pathname==="/d/demo")){$("demo-cabinet").href=target.href;$("demo-cabinet").textContent=previewMode?"Открыть учебный кабинет":"Войти в свой кабинет";$("demo-cabinet").hidden=false;$("export").scrollIntoView({behavior:"smooth",block:"start"});}}else if(previewMode)$("demo-cabinet").hidden=false;}
 catch(e){if(gen===rev){$("sign-status").textContent=e.message;$("confirm").disabled=false;}}
};
$("download-pdf").onclick=async()=>{
 if(!locked)return;const gen=rev,act=locked,receipt=proof,button=$("download-pdf");
 button.disabled=true;$("pdf-status").textContent="Формируем PDF с фотографиями…";
 try{const blob=await FleetPdf.create(act.document,receipt,act.photos);if(gen!==rev||proof!==receipt)return;FleetPdf.download(blob,"Фотоакт-Клевер-Парк-"+(receipt?receipt.nonce.slice(0,8):"черновик")+".pdf");$("pdf-status").textContent="PDF готов. Проверьте папку загрузок.";}
 catch(_){if(gen===rev)$("pdf-status").textContent="Не удалось сформировать PDF. Попробуйте ещё раз.";}
 finally{if(gen===rev)button.disabled=false;}
};
$("download").onclick=()=>{if(!locked)return;const blob=new Blob([JSON.stringify({...locked,receipt:proof},null,2)],{type:"application/json"}),url=URL.createObjectURL(blob),a=make("a");a.href=url;a.download=(proof?(previewMode?"Klever-act-test-":"Klever-act-confirmed-"):"Klever-act-draft-")+String(val("car")).replace(/[^a-zA-Z0-9_-]/g,"")+".json";a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);};
$("clear").onclick=()=>{epoch++;busy=0;invalidate();photos.clear();extras=[];drawExtras();for(const id of ids)if(!["kind","docs","keys"].includes(id))$(id).value="";for(const img of $("slots").querySelectorAll("img")){img.removeAttribute("src");img.hidden=true;}for(const x of $("slots").querySelectorAll("input")){x.value="";x.disabled=false;}for(const x of $("slots").querySelectorAll("small"))x.textContent="Фото отсутствует";$("extra").value="";$("extra").disabled=false;refresh();status("Данные очищены.");};
window.addEventListener("pagehide",()=>$("clear").click());window.addEventListener("pageshow",e=>{if(e.persisted)$("clear").click();});refresh();
})();
