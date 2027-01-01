/* All passport processing is local. No submit, storage, analytics, or upload. */
(function(){
"use strict";
function parsePassport(text){
  const upper=String(text||"").toUpperCase().replace(/\r/g,"");
  const lines=upper.split("\n").map(x=>x.trim()).filter(Boolean);
  function labelled(label){
    const re=new RegExp("^"+label+"[\\s:.–-]*([А-ЯЁ-]{2,}(?:[ -][А-ЯЁ-]{2,})?)$","u");
    for(let i=0;i<lines.length;i++){
      const m=lines[i].match(re); if(m)return m[1];
      if(new RegExp("^"+label+"[\\s:.–-]*$","u").test(lines[i])&&/^[А-ЯЁ-]{2,}(?:[ -][А-ЯЁ-]{2,})?$/u.test(lines[i+1]||""))return lines[i+1];
    }return "";
  }
  const last=labelled("ФАМИЛИЯ"),first=labelled("ИМЯ"),middle=labelled("ОТЧЕСТВО");
  const m=upper.match(/(?:^|[^\d])(?:([0-9]{2})[ \t]+([0-9]{2})|([0-9]{4}))[ \t]+([0-9]{6})(?![0-9])/);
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
$("photo").addEventListener("change",()=>{$("scan").disabled=busy||!$("photo").files.length;});
$("scan").onclick=async()=>{
 if(busy)return;
 let file=$("photo").files[0];if(!file)return;
 if(file.size>20*1024*1024){setStatus("Фото слишком большое. Сделайте новый снимок до 20 МБ.");$("photo").value="";$("scan").disabled=true;return;}
 if($("output").textContent){resetSign();$("output").textContent="";$("print").disabled=true;}
 const epoch=++generation;busy=true;$("scan").disabled=true;$("photo").disabled=true;
 let active=null;
 try{
  setStatus("Загрузка русского распознавания…");
  active=await Tesseract.createWorker("rus",1,{workerPath:assets+"/worker.min.js",corePath:assets+"/tesseract-core-lstm.wasm.js",langPath:assets,workerBlobURL:false,cacheMethod:"none",logger:m=>{if(epoch===generation&&m.status==="recognizing text")setStatus("Распознавание: "+Math.round(m.progress*100)+"%");}});
  worker=active;
  if(epoch!==generation)return;
  const result=await active.recognize(file);
  if(epoch!==generation)return;
  const fields=parsePassport(result.data.text);
  for(const key of ["name","series","number"])if(fields[key]&&!$(key).value)$(key).value=fields[key];
  setStatus("Проверьте ФИО, серию и номер по оригиналу. Нераспознанные поля заполните вручную.");
 }catch(_){if(epoch===generation)setStatus("Распознавание не удалось. Попробуйте новый снимок или введите поля вручную.");}
 finally{file=null;if(active)await active.terminate().catch(()=>{});if(worker===active)worker=null;if(epoch===generation){$("photo").value="";$("photo").disabled=false;$("scan").disabled=true;busy=false;}}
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
function clear(){resetSign();generation++;if(worker){worker.terminate().catch(()=>{});worker=null;}busy=false;for(const el of document.querySelectorAll("input"))el.value="";$("photo").disabled=false;$("scan").disabled=true;$("output").textContent="";$("print").disabled=true;dates();setStatus("Данные удалены из этой страницы.");}
$("clear").onclick=clear;
$("sample").onclick=()=>{clear();for(const [id,value] of Object.entries({name:"ТЕСТОВ ТЕСТ ТЕСТОВИЧ",series:"1234",number:"567890",phone:"",car:"DEMO",model:"Учебный автомобиль · 2026 · белый",vin:"X0000000000000000",plate:"DEMO",sts:"DEMO",daily:"1857",weekly:"13000",authority:"Учебный образец"}))$(id).value=value;setStatus("Подставлены вымышленные реквизиты. Проверьте и сформируйте договор.");};
for(const el of document.querySelectorAll("input"))if(!["challenge","sign-code","sign-accept","photo"].includes(el.id)){el.addEventListener("input",()=>{if($("output").textContent){resetSign();$("output").textContent="";$("print").disabled=true;setStatus("Данные изменились. Сформируйте новую версию.");}});}
window.addEventListener("pagehide",clear);
window.addEventListener("pageshow",e=>{if(e.persisted)clear();});
})();
