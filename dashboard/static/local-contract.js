/* All passport processing is local. No submit, storage, analytics, or upload. */
(function(){
"use strict";
function parsePassport(text){
  const upper=String(text||"").toUpperCase().replace(/\r/g,"").replace(/[\t|]+/g," ");
  const lines=upper.split("\n").map(x=>x.trim()).filter(Boolean);
  const name=/^[А-ЯЁ]{2,}(?:[- ][А-ЯЁ]{2,}){0,2}$/u;
  const prohibited=/^(ФАМИЛИЯ|ИМЯ|ОТЧЕСТВО|РОССИЙСКАЯ|ФЕДЕРАЦИЯ|ПАСПОРТ|ПОЛ|ДАТА|МЕСТО|РОЖДЕНИЯ|МУЖ|ЖЕН|ГРАЖДАНИН|ОБРАЗЕЦ|КОД|ПОДРАЗДЕЛЕНИЯ)$/u;
  function clean(x){const v=x.trim().replace(/^[.:–—-]+|[.:–—-]+$/g,"").trim();return name.test(v)&&!v.split(/[ -]+/).some(w=>prohibited.test(w))?v:"";}
  function labelled(label){
    const re=new RegExp("(?:^|\\s)"+label+"(?:[\\s:.–—-]+|$)","u");
    for(let i=0;i<lines.length;i++){
      const m=lines[i].match(re);if(!m)continue;
      const tail=lines[i].slice(m.index+m[0].length).trim();
      const v=clean(tail);if(v)return v;
      if(!tail){const next=clean(lines[i+1]||"");if(next)return next;}
    }
    return "";
  }
  const last=labelled("ФАМИЛИ[ЯА]"),first=labelled("ИМЯ"),middle=labelled("ОТЧЕСТВ[О0]");
  const m=upper.match(/(?:^|[^\d])(?:([0-9]{2})[ \n-]+([0-9]{2})|([0-9]{4}))[ \n-]+([0-9]{6})(?![0-9])/);
  return {name:last&&first?[last,first,middle].filter(Boolean).join(" "):"",series:m?(m[3]||m[1]+m[2]):"",number:m?m[4]:""};
}
if(typeof module!=="undefined"){module.exports={parsePassport};return;}
const $=id=>document.getElementById(id);
let template="",worker=null,generation=0,busy=false;
let signingReady=false,previewMode=false,rules="",proof=null,lockedText="",challenge=null,signEpoch=0;
const signApi=async(path,body)=>{
 const response=await fetch("/contract-local/"+path,{method:body?"POST":"GET",headers:body?{"Content-Type":"application/json"}:{},credentials:"omit",cache:"no-store",body:body?JSON.stringify(body):undefined});
 if(!response.ok)throw Error("Код недействителен, просрочен или подписание недоступно.");return response.json();
};
const hex=bytes=>Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
const hash=async text=>hex(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(text))));
function resetSign(){signEpoch++;proof=null;lockedText="";challenge=null;$("signing").hidden=true;$("challenge").value="";$("sign-code").value="";$("sign-accept").checked=false;$("sign-confirm").disabled=true;$("download-signed").disabled=true;$("photoact-link").hidden=true;$("photoact-link").removeAttribute("href");}
signApi("signing-status").then(j=>{signingReady=j.ready;previewMode=j.preview;rules=j.rules;}).catch(()=>{});
async function setChallenge(){
 resetSign();if(!signingReady)return;
 const epoch=signEpoch;
 const doc=$("output").textContent;
 const digest=await hash(doc);
 if(epoch!==signEpoch||doc!==$("output").textContent)return;
 lockedText=doc;challenge={digest,nonce:hex(crypto.getRandomValues(new Uint8Array(16)))};
 $("challenge").value=challenge.nonce+"."+challenge.digest;$("signing").hidden=false;$("sign-confirm").disabled=false;
 $("sign-status").textContent="Покажите владельцу весь договор и контрольный номер. После проверки получите одноразовый код.";
}
$("copy-challenge").onclick=async()=>{try{await navigator.clipboard.writeText($("challenge").value);}catch(_){$("challenge").select();}};
$("sign-confirm").onclick=async()=>{
 if(!challenge||!$("sign-accept").checked||!/^\d{8}$/.test($("sign-code").value.trim())){$("sign-status").textContent="Подтвердите договор и введите восемь цифр кода.";return;}
 const epoch=signEpoch,current=lockedText,c=challenge;
 if(current!==$("output").textContent||await hash(current)!==c.digest){resetSign();return;}
 $("sign-confirm").disabled=true;const code=$("sign-code").value.trim();$("sign-code").value="";
 try{const j=await signApi("sign",{...c,code,accepted_document:true,rules});
 if(epoch!==signEpoch)return;
 proof=j.receipt;$("sign-status").textContent=previewMode?"Учебный код подтверждён. Это НЕ электронная подпись и не начало аренды.":"Подтверждение получено. Сохраните экземпляр и передайте владельцу лично. Это не запускает аренду.";
 $("download-signed").disabled=false;$("print").disabled=true;
 $("photoact-link").href="/contract-local/photoact#"+new URLSearchParams({contract:proof.nonce,car:$("car").value,vin:$("vin").value,kind:"handover"}).toString();$("photoact-link").hidden=false;
 }catch(e){if(epoch===signEpoch){$("sign-status").textContent=e.message;$("sign-confirm").disabled=false;}}
};
$("download-signed").onclick=()=>{
 if(!proof||!lockedText)return;
 const blob=new Blob([JSON.stringify({document:lockedText,receipt:proof},null,2)],{type:"application/json"});
 const url=URL.createObjectURL(blob),a=document.createElement("a");a.href=url;a.download="Klever-contract-"+proof.nonce.slice(0,8)+".json";a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
};

const assets=location.origin+"/contract-local/assets";
function setStatus(s){$("status").textContent=s;}
function dates(){
 const date=new Intl.DateTimeFormat("sv-SE",{timeZone:"Europe/Moscow",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
 $("start").value=date; endDate();
}
function endDate(){const [y,m,d]=$("start").value.split("-").map(Number);if(!y)return;const last=new Date(Date.UTC(y+1,m,0)).getUTCDate();$("end").value=[y+1,String(m).padStart(2,"0"),String(Math.min(d,last)).padStart(2,"0")].join("-");}
dates();$("start").addEventListener("change",endDate);
if(location.hash){
 const params=new URLSearchParams(location.hash.slice(1));
 history.replaceState(null,"","/contract-local");
 for(const [id,max] of Object.entries({car:32,model:120,vin:17,plate:16,sts:25,daily:12,weekly:12,authority:180})){
  const value=params.get(id);if(value&&value.length<=max)$(id).value=value;
 }
}
fetch(assets+"/contract-template.txt",{credentials:"omit",cache:"no-store",referrerPolicy:"no-referrer"}).then(r=>{if(!r.ok)throw Error();return r.text();}).then(t=>{template=t;$("prepare").disabled=false;}).catch(()=>setStatus("Шаблон не загрузился. Обновите страницу."));
function timeout(promise,ms,message){let timer;return Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error(message)),ms);})]).finally(()=>clearTimeout(timer));}
async function smallPhoto(file){
 const url=URL.createObjectURL(file),img=new Image();
 try{
  img.src=url;await timeout(img.decode(),15000,"Не удалось открыть снимок. Попробуйте JPEG или PNG.");
  const w=img.naturalWidth,h=img.naturalHeight;if(!w||!h)throw Error("Не удалось определить размер фотографии.");
  const scale=Math.min(1,1450/Math.max(w,h)),canvas=document.createElement("canvas");
  canvas.width=Math.max(1,Math.round(w*scale));canvas.height=Math.max(1,Math.round(h*scale));
  const ctx=canvas.getContext("2d",{alpha:false});ctx.fillStyle="#fff";ctx.fillRect(0,0,canvas.width,canvas.height);ctx.drawImage(img,0,0,canvas.width,canvas.height);
  return canvas;
 }finally{img.src="";URL.revokeObjectURL(url);}
}
function rotatedStrip(canvas,side){
 const w=canvas.width,h=canvas.height,strip=Math.round(w*.28),out=document.createElement("canvas");
 out.width=h;out.height=strip;
 const ctx=out.getContext("2d",{alpha:false});ctx.fillStyle="#fff";ctx.fillRect(0,0,h,strip);
 if(side==="right"){ctx.translate(h,0);ctx.rotate(Math.PI/2);ctx.drawImage(canvas,w-strip,0,strip,h,0,0,strip,h);}
 else{ctx.translate(0,strip);ctx.rotate(-Math.PI/2);ctx.drawImage(canvas,0,0,strip,h,0,0,strip,h);}
 return out;
}
try{if(sessionStorage.getItem("fa-ocr-running")==="1"){sessionStorage.removeItem("fa-ocr-running");setStatus("Предыдущая обработка прервалась. Попробуйте новый снимок или введите поля вручную.");}}catch(_){}
$("photo").addEventListener("change",()=>{const f=$("photo").files[0];$("scan").disabled=busy||!f;if(f&&!busy)setStatus("Снимок выбран. Нажмите «Распознать на телефоне».");});
$("scan").onclick=async()=>{
 if(busy)return;
 let file=$("photo").files[0];if(!file)return;
 if(file.size>35*1024*1024){setStatus("Фото слишком большое. Сделайте новый снимок до 35 МБ.");$("photo").value="";$("scan").disabled=true;return;}
 if($("output").textContent){resetSign();$("output").textContent="";$("print").disabled=true;}
 const epoch=++generation;busy=true;$("scan").disabled=true;$("photo").disabled=true;
 let active=null,canvas=null,strip=null,createPromise=null;
 try{
  try{sessionStorage.setItem("fa-ocr-running","1");}catch(_){}
  setStatus("Подготовка снимка: уменьшаем размер для телефона…");
  canvas=await smallPhoto(file);file=null;$("photo").value="";
  if(epoch!==generation)return;
  setStatus("Загрузка русского распознавания…");
  let rejectWorker;
  const workerFailure=new Promise((_,reject)=>{rejectWorker=reject;});
  workerFailure.catch(()=>{});
  createPromise=Tesseract.createWorker("rus",1,{workerPath:assets+"/worker.min.js",corePath:assets+"/tesseract-core-lstm.wasm.js",langPath:assets,workerBlobURL:false,cacheMethod:"none",
   errorHandler:()=>rejectWorker(Error("Движок распознавания остановился. Сделайте новый, более чёткий снимок.")),
   logger:m=>{if(epoch===generation){if(m.status==="recognizing text")setStatus("Распознавание: "+Math.round(m.progress*100)+"%");else if(m.status&&m.progress!==undefined)setStatus("Подготовка распознавания: "+Math.round(m.progress*100)+"%");}}});
  createPromise.then(w=>{if(epoch!==generation||!busy)w.terminate().catch(()=>{});}).catch(()=>{});
  active=await timeout(Promise.race([createPromise,workerFailure]),40000,"Распознавание не запустилось. Проверьте соединение и попробуйте снова.");
  worker=active;
  if(epoch!==generation)return;
  await active.setParameters({tessedit_pageseg_mode:"11"});
  const result=await timeout(Promise.race([active.recognize(canvas),workerFailure]),40000,"Обработка слишком долгая. Снимите разворот ровно, без бликов и лишнего фона.");
  if(epoch!==generation)return;
  const fields=parsePassport(result.data.text);
  // Real Russian passports often print the series and number vertically.
  // Read only a narrow rotated edge, not another full-resolution image.
  if(!fields.series||!fields.number){
   setStatus("Проверяем серию и номер отдельно…");
   for(const side of ["right","left"]){
    if(epoch!==generation)break;
    strip=rotatedStrip(canvas,side);
    try{
     const edge=await timeout(Promise.race([active.recognize(strip),workerFailure]),15000,"Серия и номер не распознаны.");
     const p=parsePassport(edge.data.text);if(p.series&&p.number){fields.series=p.series;fields.number=p.number;break;}
    }catch(_){break;}finally{strip.width=1;strip.height=1;strip=null;}
   }
  }
  if(epoch!==generation)return;
  for(const key of ["name","series","number"])if(fields[key]&&!$(key).value)$(key).value=fields[key];
  const count=Object.values(fields).filter(Boolean).length;
  setStatus(count?"Проверьте ФИО, серию и номер по оригиналу. Нераспознанные поля заполните вручную.":"Не удалось выделить поля. Снимите только разворот с фотографией, ровно и без бликов, или введите данные вручную.");
 }catch(e){if(epoch===generation)setStatus(e?.message&&/^(Не удалось|Распознавание|Движок|Обработка|Серия)/.test(e.message)?e.message:"Распознавание не удалось. Попробуйте новый снимок или введите поля вручную.");}
 finally{
  file=null;if(canvas){canvas.width=1;canvas.height=1;}if(strip){strip.width=1;strip.height=1;}
  if(active)try{await timeout(active.terminate(),3000,"Остановка распознавания");}catch(_){}
  if(worker===active)worker=null;if(epoch===generation){$("photo").value="";$("photo").disabled=false;$("scan").disabled=true;busy=false;try{sessionStorage.removeItem("fa-ocr-running");}catch(_){}}
 }
};
$("prepare").onclick=()=>{
 const val=id=>$(id).value.trim();
 if(!val("name")||!/^\d{4}$/.test(val("series"))||!/^\d{6}$/.test(val("number"))){setStatus("Проверьте ФИО и паспортные реквизиты.");return;}
 if(!val("car")||!val("model")||!val("vin")||!val("plate")||!val("sts")||!val("daily")||!val("weekly")||!val("start")||!val("end")||val("end")<=val("start")){setStatus("Заполните реквизиты машины, обе ставки и срок.");return;}
 const values={
 "[ФИО, статус при коммерческой деятельности, серия и номер паспорта из проверенного оригинала, основной телефон]":val("name")+", паспорт "+val("series")+" "+val("number")+", телефон "+(val("phone")||"не указан"),
 "[марка, модель, год выпуска, цвет, VIN, госномер, серия и номер СТС, код парка]":val("model")+", VIN "+val("vin")+", госномер "+val("plate")+", СТС "+val("sts")+", код "+val("car"),
 "[собственность / договор / согласие собственника / доверенность]":val("authority")||"[основание требуется проверить]",
 "[дата оформления по МСК]":val("start"),"[дата окончания через один год]":val("end"),
 "Суточная ставка: [из карточки Автомобиля]":"Суточная ставка: "+val("daily"),
 "недельная ставка: [из карточки Автомобиля]":"недельная ставка: "+val("weekly"),
 "[суточная и недельная ставки из карточки]":val("daily")+" ₽/сутки, "+val("weekly")+" ₽/неделю",
 "[основной телефон из анкеты]":val("phone")||"[не указан]",
 "Арендатор: ______________________________":"Арендатор: "+val("name"),
 "Основной телефон: _______________________":"Основной телефон: "+(val("phone")||"[не указан]"),
 "[из проверенного оригинала, только в подписанном экземпляре]":val("series")+" "+val("number")
 };
 let doc=template;for(const [k,v] of Object.entries(values))doc=doc.split(k).join(v);
 if(previewMode)doc="УЧЕБНЫЙ ЭКЗЕМПЛЯР — НЕ ПОДПИСАННЫЙ ДОГОВОР\n\n"+doc;
 $("output").textContent=doc.replace(/^#{1,2} /gm,"").replace(/\*\*/g,"");
 $("print").disabled=false;setStatus("Черновик готов. Он не подписан, аренда не началась.");
 setChallenge().catch(()=>resetSign());
 $("output").scrollIntoView({behavior:"smooth"});
};
$("print").onclick=()=>window.print();
function clear(){resetSign();generation++;try{sessionStorage.removeItem("fa-ocr-running");}catch(_){}if(worker){worker.terminate().catch(()=>{});worker=null;}busy=false;for(const el of document.querySelectorAll("input"))el.value="";$("photo").disabled=false;$("scan").disabled=true;$("output").textContent="";$("print").disabled=true;dates();setStatus("Данные удалены из этой страницы.");}
$("clear").onclick=clear;
$("sample").onclick=()=>{clear();for(const [id,value] of Object.entries({name:"ТЕСТОВ ТЕСТ ТЕСТОВИЧ",series:"1234",number:"567890",phone:"",car:"DEMO",model:"Учебный автомобиль · 2026 · белый",vin:"X0000000000000000",plate:"DEMO",sts:"DEMO",daily:"1857",weekly:"13000",authority:"Учебный образец"}))$(id).value=value;setStatus("Подставлены вымышленные реквизиты. Проверьте и сформируйте договор.");};
for(const el of document.querySelectorAll("input"))if(!["challenge","sign-code","sign-accept","photo"].includes(el.id)){el.addEventListener("input",()=>{if($("output").textContent){resetSign();$("output").textContent="";$("print").disabled=true;setStatus("Данные изменились. Сформируйте новую версию.");}});}
window.addEventListener("pagehide",clear);
window.addEventListener("pageshow",e=>{if(e.persisted)clear();});
})();
