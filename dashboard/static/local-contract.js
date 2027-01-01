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
// Russian internal passport MRZ, MVD order 773, Appendix 24.
function parseRussianMRZ(text){
 const empty={name:"",series:"",number:""};
 const alphabet="ABVGDE2JZIQKLMNOPRSTUFHC34WXY9678";
 const cyr="АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯ";
 const similar={"А":"A","В":"B","С":"C","Е":"E","Н":"H","К":"K","М":"M","О":"O","Р":"P","Т":"T","Х":"X","У":"Y","І":"I"};
 const lines=String(text||"").toUpperCase().split(/\n/).map(x=>x.replace(/[«‹›»〈〉]/g,"<").replace(/[А-ЯЁІ]/g,c=>similar[c]||c).replace(/\s/g,"").replace(/[^A-Z0-9<]/g,"")).filter(Boolean);
 const result={...empty};
 const top=lines.find(x=>x.startsWith("PNRUS")&&x.length>=15&&x.length<=44&&x.includes("<<"));
 if(top){
  const payload=top.slice(5).replace(/<+$/,""),parts=payload.split("<<");
  const decode=v=>[...v].map(c=>c==="<"?" ":cyr[alphabet.indexOf(c)]||"?").join("").trim();
  if(parts.length===2){
   const last=decode(parts[0]),rest=decode(parts[1]);
   if(last&&rest&&!last.includes("?")&&!rest.includes("?")&&last.length>=2&&rest.length>=2)result.name=last+" "+rest;
  }
 }
 const digit=c=>({"O":"0","Q":"0","D":"0","I":"1","L":"1","Z":"2","S":"5","G":"6","B":"8"}[c]||c);
 const check=v=>[...v].reduce((n,c,i)=>n+(c==="<"?0:Number(c))*[7,3,1][i%3],0)%10;
 for(const raw of lines){
  if(raw.length!==44||!/^RU[S5]$/.test(raw.slice(10,13)))continue;
  const first=[...raw.slice(0,10)].map(digit).join(""),birth=[...raw.slice(13,20)].map(digit).join(""),extra=[...raw.slice(28,44)].map(digit).join("");
  if(!/^\d{10}$/.test(first)||!/^\d{7}$/.test(birth)||!/^[MF]$/.test(raw[20])||!/^<{7}$/.test(raw.slice(21,28))||!/^\d{13}<\d{2}$/.test(extra))continue;
  if(check(first.slice(0,9))!==Number(first[9])||check(birth.slice(0,6))!==Number(birth[6])||check(extra.slice(0,14))!==Number(extra[14]))continue;
  if(check(first+birth+raw.slice(21,28)+extra.slice(0,15))!==Number(extra[15]))continue;
  result.series=first.slice(0,3)+extra[0];result.number=first.slice(3,9);break;
 }
 return result;
}
// ICAO Doc 9303 Part 4, international two-line TD3 passports.
// Extended-length/TD1/TD2 cards may be entered manually; never infer missing characters.
function parseInternationalMRZ(text){
 const blank={name:"",series:"",number:"",nationality:"",expiry:""};
 const rows=String(text||"").toUpperCase().split(/\n/).map(x=>x.replace(/[«‹›»〈〉]/g,"<").replace(/\s/g,"").replace(/[^A-Z0-9<]/g,"")).filter(Boolean);
 const check=v=>[...v].reduce((n,c,i)=>n+(c==="<"?0:/^[0-9]$/.test(c)?Number(c):c.charCodeAt(0)-55)*[7,3,1][i%3],0)%10;
 const top=rows.find(x=>/^P[A-Z<][A-Z<]{3}[A-Z<]{10,50}$/.test(x)&&x.includes("<<"));
 if(!top)return blank;
 // OCR may misread repeated padding chevrons as L/I, or emit one extra
 // chevron. Ignore only the padding after a run of at least three, never
 // guess letters inside the names.
 const payload=top.slice(5),pad=payload.search(/<{3,}/);
 const meaningful=(pad>=0?payload.slice(0,pad):payload.replace(/<+$/,""));
 const names=meaningful.split("<<");
 const name=names.length===2&&names.every(x=>/^[A-Z]+(?:<[A-Z]+)*$/.test(x))?names.map(x=>x.replace(/<+/g," ").trim()).join(" "):"";
 for(const l of rows){
  if(l.length!==44||!(/^[A-Z0-9<]{9}[0-9][A-Z<]{3}[0-9]{7}[MF<][0-9]{7}[A-Z0-9<]{14}[0-9<][0-9]$/.test(l)))continue;
  if(check(l.slice(0,9))!==Number(l[9])||check(l.slice(13,19))!==Number(l[19])||check(l.slice(21,27))!==Number(l[27]))continue;
  if(l[42]==="<"?!/^<{14}$/.test(l.slice(28,42)):check(l.slice(28,42))!==Number(l[42]))continue;
  if(check(l.slice(0,10)+l.slice(13,20)+l.slice(21,43))!==Number(l[43]))continue;
  const number=l.slice(0,9).replace(/<+$/,"");
  if(!/^[A-Z0-9]+$/.test(number))continue;
  const expiry=l.slice(21,27),yy=Number(expiry.slice(0,2)),now=new Date().getFullYear();
  const year=Math.floor(now/100)*100+yy;
  const date=year+"-"+expiry.slice(2,4)+"-"+expiry.slice(4,6);
  const ts=Date.parse(date+"T00:00:00Z");
  const valid=Number.isFinite(ts)&&new Date(ts).toISOString().slice(0,10)===date&&year>=now-20&&year<=now+30;
  return {name,series:"",number,nationality:l.slice(10,13).replace(/<+$/,""),expiry:valid?date:""};
 }
 return {...blank,name};
}
function formatPhone(raw){
 const value=String(raw||"").trim(),digits=value.replace(/\D/g,"");
 if(!digits)return value.startsWith("+")?"+":"";
 if(value.startsWith("+")&&!digits.startsWith("7"))return "+"+digits.slice(0,15);
 if(!value.startsWith("+")&&!/^[789]/.test(digits))return "+"+digits.slice(0,15);
 const local=(/^[78]/.test(digits)?digits.slice(1):digits).slice(0,10);
 let result="+7";
 if(local.length)result+=" ("+local.slice(0,3);
 if(local.length>3)result+=") "+local.slice(3,6);
 if(local.length>6)result+="-"+local.slice(6,8);
 if(local.length>8)result+="-"+local.slice(8,10);
 return result;
}
if(typeof module!=="undefined"){module.exports={parsePassport,parseRussianMRZ,parseInternationalMRZ,formatPhone};return;}
const $=id=>document.getElementById(id);
for(const id of ["prephone","phone"]){
 const input=$(id);
 input.addEventListener("input",()=>{
  const old=input.value,caret=input.selectionStart,formatted=formatPhone(old);
  if(old===formatted)return;
  // Preserve cursor position when editing a digit inside the number.
  const digitsBefore=old.slice(0,caret??old.length).replace(/\D/g,"").length;
  input.value=formatted;
  if(caret!==null&&caret<old.length){const count=digitsBefore+Math.max(0,formatted.replace(/\D/g,"").length-old.replace(/\D/g,"").length);let pos=0,seen=0;while(pos<formatted.length&&seen<count){if(/\d/.test(formatted[pos]))seen++;pos++;}try{input.setSelectionRange(pos,pos);}catch(_){}}
 });
 input.addEventListener("blur",()=>{if(["+7","+"].includes(input.value))input.value="";});
}
let template="",worker=null,generation=0,busy=false,inviteToken="",inviteCar="",contractNumber="",contractDate="",publicSelection=false;
let signingReady=false,previewMode=false,operationalMode=false,rules="",proof=null,lockedText="",challenge=null,signEpoch=0;
const pdfExport=FleetPdf.exportControl($("download-pdf"),$("pdf-status"),()=>{if(operationalMode&&proof){$("photoact-link").hidden=false;$("download-pdf").classList.add("secondary");}});
const stages=["registration-start","choose-car","identity-step","review-step","signing","signed-step"];
const stageNames=["Начало","Автомобиль","Твои данные","Договор","Подтверждение","Договор готов"];
function showStage(id,scroll=true){
 for(const stage of stages)$(stage).hidden=stage!==id;
 const n=stages.indexOf(id);
 $("step-label").textContent="Шаг "+(n+1)+" из 6";
 $("step-title").textContent=stageNames[n];
 document.querySelectorAll(".steps span").forEach((el,i)=>el.classList.toggle("done",i<=n));
 if(scroll)window.scrollTo({top:0,behavior:"instant"});
}
function selectedSummary(){
 $("selected-car").hidden=!$("model").value;
 $("selected-model").textContent=$("model").value;$("selected-rate").textContent=$("daily").value+" ₽ / сутки";
}
$("edit-data").onclick=()=>showStage("identity-step");
$("continue-sign").onclick=()=>{if(challenge&&lockedText)showStage("signing");};
$("back-review").onclick=()=>{if(lockedText)showStage("review-step");};
const signApi=async(path,body)=>{
 const response=await fetch("/contract-local/"+path,{method:body?"POST":"GET",headers:body?{"Content-Type":"application/json"}:{},credentials:"omit",cache:"no-store",body:body?JSON.stringify(body):undefined});
 if(!response.ok)throw Error("Код недействителен, просрочен или подписание недоступно.");return response.json();
};
const hex=bytes=>Array.from(bytes,b=>b.toString(16).padStart(2,"0")).join("");
const hash=async text=>hex(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(text))));
function resetSign(){signEpoch++;proof=null;lockedText="";challenge=null;$("signing").hidden=true;$("signed-step").hidden=true;$("continue-sign").disabled=true;$("challenge").value="";$("sign-code").value="";$("sign-accept").checked=false;$("sign-confirm").disabled=true;$("download-signed").disabled=true;pdfExport.clear();$("photoact-link").hidden=true;$("photoact-link").removeAttribute("href");}
signApi("signing-status").then(j=>{signingReady=j.ready;previewMode=j.preview;operationalMode=Boolean(j.operational);rules=j.rules;$("preview-banner").hidden=!j.preview;$("operational-banner").hidden=!j.operational;if(j.ready&&!j.preview)$("sample").hidden=true;}).catch(()=>{});
async function setChallenge(){
 resetSign();if(!signingReady)return;
 const epoch=signEpoch;
 const doc=$("output").textContent;
 const digest=await hash(doc);
 if(epoch!==signEpoch||doc!==$("output").textContent)return;
 lockedText=doc;challenge={digest,nonce:hex(crypto.getRandomValues(new Uint8Array(16)))};if(inviteToken){challenge.invite=inviteToken;challenge.purpose="contract";}
 $("challenge").value=challenge.nonce+"."+challenge.digest+(inviteToken?"."+inviteToken+".contract":"");$("continue-sign").disabled=false;$("sign-confirm").disabled=false;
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
 $("photoact-link").href="/contract-local/photoact#"+new URLSearchParams({invite:inviteToken,contract:proof.nonce,car:$("car").value,vin:$("vin").value,kind:"handover",number:contractNumber}).toString();$("photoact-link").hidden=operationalMode;if(operationalMode)$("download-pdf").classList.remove("secondary");$("signed-status").textContent=previewMode?"Учебный код подтверждён. Договор юридически не подписан. Можно проверить следующий шаг.":operationalMode?"Код подтвердил согласованную версию. Сохрани PDF и передай экземпляр владельцу: договор не хранится на сервере.":"Сохрани экземпляр договора и продолжи к фотоконтролю.";showStage("signed-step");preparePdf();
 }catch(e){if(epoch===signEpoch){$("sign-status").textContent=e.message;$("sign-confirm").disabled=false;}}
};
function preparePdf(){
 if(!proof||!lockedText)return;
 return pdfExport.prepare(lockedText,proof,[],"Договор-"+contractNumber+".pdf");
}
$("download-pdf").onclick=()=>pdfExport.click(preparePdf);
$("download-signed").onclick=()=>{
 if(!proof||!lockedText)return;
 const blob=new Blob([JSON.stringify({document:lockedText,receipt:proof},null,2)],{type:"application/json"});
 FleetPdf.download(blob,"Klever-contract-"+proof.nonce.slice(0,8)+".json");
};

const assets=location.origin+"/contract-local/assets";
function russianInternal(){return $("doc-type").value==="ru-internal";}
function countryName(){const selected=$("country").selectedOptions[0];return $("country").value==="OTHER"?$("other-country").value.trim():selected.textContent;}
function invalidateDraft(){if($("output").textContent){resetSign();$("output").textContent="";$("print").disabled=true;}}
function configureDocument(clearIdentity=false){
 const isRu=russianInternal(),country=$("country").value;
 $("other-country-label").hidden=country!=="OTHER";
 $("expiry-label").hidden=isRu;$("registration-address-label").hidden=isRu;
 $("series-label").textContent=isRu?"Серия (4 цифры)":"Серия (если есть)";
 $("number-label").textContent=isRu?"Номер (6 цифр)":"Номер документа";
 $("series").maxLength=isRu?4:20;$("number").maxLength=isRu?6:30;
 $("series").inputMode=$("number").inputMode=isRu?"numeric":"text";
 $("ocr-mode").value=isRu?"visual":"mrz";
 $("ocr-tip").textContent=isRu?"Если обычное фото не распознаётся, выберите две строки внизу паспорта.":"Для паспорта с двумя машиночитаемыми строками снимите их крупно. Другие документы можно заполнить вручную.";
 if(clearIdentity){invalidateDraft();for(const id of ["name","series","number","expiry","mrz-text","registration-address"]){$(id).value="";}}
}
$("country").onchange=()=>{if($("country").value!=="RUS"&&russianInternal())$("doc-type").value="international";else if($("country").value==="RUS")$("doc-type").value="ru-internal";configureDocument(true);};
$("doc-type").onchange=()=>{if(russianInternal()&&$("country").value!=="RUS")$("doc-type").value="international";configureDocument(true);};
function fillRecognized(fields){
 invalidateDraft();
 // An explicit new scan replaces the whole identity together. Never retain
 // the old passport number when the new photograph only yields the name.
 for(const id of ["name","series","number","expiry"])$(id).value="";
 if(!russianInternal()&&fields.nationality&&$("country").value!=="OTHER"&&fields.nationality!==$("country").value){setStatus("Гражданство из документа не совпадает с выбранным. Проверьте страну и повторите.");return false;}
 for(const key of ["name","series","number","expiry"])if(fields[key])$(key).value=fields[key];
 return true;
}
configureDocument();
function setStatus(s){$("status").textContent=s;}
function todayMoscow(){return new Intl.DateTimeFormat("sv-SE",{timeZone:"Europe/Moscow",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());}
function dates(){
 const date=todayMoscow();
 $("start").value=date; endDate();
}
function endDate(){const [y,m,d]=$("start").value.split("-").map(Number);if(!y)return;const last=new Date(Date.UTC(y+1,m,0)).getUTCDate();$("end").value=[y+1,String(m).padStart(2,"0"),String(Math.min(d,last)).padStart(2,"0")].join("-");}
dates();$("start").addEventListener("change",endDate);
if(location.hash){
 const params=new URLSearchParams(location.hash.slice(1));
 const incoming=params.get("invite")||"";if(/^[A-Za-z0-9_-]{32}$/.test(incoming))inviteToken=incoming;
 if(params.get("car")){showStage("identity-step",false);if(!inviteToken)$("vehicle-conditions").open=true;}
 history.replaceState(null,"","/contract-local");
 for(const [id,max] of Object.entries({car:32,model:120,vin:17,plate:16,sts:25,daily:12,weekly:12,authority:180})){
  const value=params.get(id);if(value&&value.length<=max)$(id).value=value;
 }
 selectedSummary();
 if(inviteToken)signApi("invite-context",{invite:inviteToken}).then(j=>{inviteCar=j.car_code;$("car").value=inviteCar;$("car").readOnly=true;$("choose-car").hidden=true;}).catch(()=>setStatus("Приглашение недействительно или истекло. Попросите новую ссылку."));
}
$("begin-registration").onclick=()=>{$("phone").value=$("prephone").value.trim();showStage("choose-car");$("load-catalog").click();};
$("load-catalog").onclick=async()=>{
 const container=$("catalog-list");container.replaceChildren();$("load-catalog").disabled=true;
 try{
  const j=await signApi("catalog");
  $("catalog-status").textContent=j.preview?"Учебный список автомобилей. Реальные машины не бронируются.":j.cars.length?"Доступные автомобили":"Свободных автомобилей сейчас нет.";
  for(const car of j.cars){
   const b=document.createElement("button");b.type="button";b.className="secondary car-choice";
   const info=document.createElement("span"),title=document.createElement("strong"),rate=document.createElement("small"),arrow=document.createElement("span");
   title.textContent=car.model;rate.textContent=car.daily+" ₽ / сутки";arrow.textContent="›";arrow.className="arrow";info.append(title,rate);b.append(info,arrow);
   b.onclick=async()=>{b.disabled=true;try{
    const v=await signApi("select-car",{id:car.id});inviteToken=v.invite;inviteCar=v.car;publicSelection=true;invalidateDraft();
    for(const id of ["car","model","vin","plate","sts","daily","weekly","authority"])$(id).value=v[id]??"";
    $("car").readOnly=true;$("vehicle-conditions").open=false;if(!v.preview){for(const id of ["model","vin","plate","sts","daily","weekly","authority"])$(id).readOnly=true;}selectedSummary();container.replaceChildren();$("catalog-status").textContent="Выбран автомобиль.";
    $("load-catalog").disabled=true;showStage("identity-step");
   }catch(e){b.disabled=false;$("catalog-status").textContent="Автомобиль недоступен. Обновите список.";}};
   container.append(b);
  }
 }catch(e){$("catalog-status").textContent="Не удалось загрузить список автомобилей.";}
 finally{if(!inviteToken)$("load-catalog").disabled=false;}
};
fetch(assets+"/contract-template.txt",{credentials:"omit",cache:"no-store",referrerPolicy:"no-referrer"}).then(r=>{if(!r.ok)throw Error();return r.text();}).then(t=>{template=t;$("prepare").disabled=false;}).catch(()=>setStatus("Шаблон не загрузился. Обновите страницу."));
function timeout(promise,ms,message){let timer;return Promise.race([promise,new Promise((_,reject)=>{timer=setTimeout(()=>reject(Error(message)),ms);})]).finally(()=>clearTimeout(timer));}
async function smallPhoto(file,mode){
 const url=URL.createObjectURL(file),img=new Image();
 try{
  img.src=url;await timeout(img.decode(),15000,"Не удалось открыть снимок. Попробуйте JPEG или PNG.");
  const w=img.naturalWidth,h=img.naturalHeight;if(!w||!h)throw Error("Не удалось определить размер фотографии.");
  const scale=Math.min(1,(mode==="mrz"?2200:1450)/Math.max(w,h),Math.sqrt(1800000/(w*h))),canvas=document.createElement("canvas");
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
$("ocr-mode").onchange=()=>{const isMrz=$("ocr-mode").value==="mrz";$("ocr-tip").textContent=isMrz?"Сфотографируйте именно две длинные строки из букв, цифр и знаков < внизу страницы, без обрезания краёв.":"Снимите страницу с фотографией. Если не получится, используйте две строки внизу.";};
$("mrz-paste").onclick=()=>{if($("output").textContent){resetSign();$("output").textContent="";$("print").disabled=true;}const fields=(russianInternal()?parseRussianMRZ:parseInternationalMRZ)($("mrz-text").value);$("mrz-text").value="";if(!fillRecognized(fields))return;setStatus(Object.values(fields).some(Boolean)?"Проверьте распознанные реквизиты по оригиналу.":"Строки не прошли проверку. Скопируйте обе строки полностью либо введите данные вручную.");};
$("photo").addEventListener("change",()=>{const f=$("photo").files[0];$("scan").disabled=busy||!f;if(f&&!busy)setStatus("Снимок выбран. Нажмите «Распознать на телефоне».");});
$("scan").onclick=async()=>{
 if(busy)return;
 let file=$("photo").files[0];if(!file)return;const mode=$("ocr-mode").value,internal=russianInternal();
 invalidateDraft();for(const id of ["name","series","number","expiry"])$(id).value="";
 if(file.size>35*1024*1024){setStatus("Фото слишком большое. Сделайте новый снимок до 35 МБ.");$("photo").value="";$("scan").disabled=true;return;}
 if($("output").textContent){resetSign();$("output").textContent="";$("print").disabled=true;}
 const epoch=++generation;busy=true;$("scan").disabled=true;$("photo").disabled=true;
 let active=null,canvas=null,strip=null,createPromise=null;
 try{
  try{sessionStorage.setItem("fa-ocr-running","1");}catch(_){}
  setStatus("Подготовка снимка: уменьшаем размер для телефона…");
  canvas=await smallPhoto(file,mode);file=null;$("photo").value="";
  if(epoch!==generation)return;
  setStatus(mode==="mrz"?"Загрузка распознавания машиночитаемых строк…":"Загрузка русского распознавания…");
  let rejectWorker;
  const workerFailure=new Promise((_,reject)=>{rejectWorker=reject;});
  workerFailure.catch(()=>{});
  createPromise=Tesseract.createWorker(mode==="mrz"?"eng":"rus",1,{workerPath:assets+"/worker.min.js",corePath:assets+"/tesseract-core-lstm.wasm.js",langPath:assets,workerBlobURL:false,cacheMethod:"none",
   errorHandler:()=>rejectWorker(Error("Движок распознавания остановился. Сделайте новый, более чёткий снимок.")),
   logger:m=>{if(epoch===generation){if(m.status==="recognizing text")setStatus("Распознавание: "+Math.round(m.progress*100)+"%");else if(m.status&&m.progress!==undefined)setStatus("Подготовка распознавания: "+Math.round(m.progress*100)+"%");}}});
  createPromise.then(w=>{if(epoch!==generation||!busy)w.terminate().catch(()=>{});}).catch(()=>{});
  active=await timeout(Promise.race([createPromise,workerFailure]),40000,"Распознавание не запустилось. Проверьте соединение и попробуйте снова.");
  worker=active;
  if(epoch!==generation)return;
  await active.setParameters(mode==="mrz"?{tessedit_pageseg_mode:"6",tessedit_char_whitelist:"ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<"}:{tessedit_pageseg_mode:"11"});
  const result=await timeout(Promise.race([active.recognize(canvas),workerFailure]),40000,"Обработка слишком долгая. Снимите разворот ровно, без бликов и лишнего фона.");
  if(epoch!==generation)return;
  const fields=mode==="mrz"?(internal?parseRussianMRZ:parseInternationalMRZ)(result.data.text):parsePassport(result.data.text);
  // Real Russian passports often print the series and number vertically.
  // Read only a narrow rotated edge, not another full-resolution image.
  if(mode!=="mrz"&&(!fields.series||!fields.number)){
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
  if(!fillRecognized(fields))return;
  const count=Object.values(fields).filter(Boolean).length;
  setStatus(count?"Проверьте ФИО, серию и номер по оригиналу. Нераспознанные поля заполните вручную.":(mode==="mrz"?"Две строки не прошли проверку. Снимите их крупнее, целиком, или вставьте текст с помощью iPhone.":"Не удалось выделить поля. Выберите способ «Две длинные строки внизу паспорта» и снимите их крупно."));
 }catch(e){if(epoch===generation)setStatus(e?.message&&/^(Не удалось|Распознавание|Движок|Обработка|Серия)/.test(e.message)?e.message:"Распознавание не удалось. Попробуйте новый снимок или введите поля вручную.");}
 finally{
  file=null;if(canvas){canvas.width=1;canvas.height=1;}if(strip){strip.width=1;strip.height=1;}
  if(active)try{await timeout(active.terminate(),3000,"Остановка распознавания");}catch(_){}
  if(worker===active)worker=null;if(epoch===generation){$("photo").value="";$("photo").disabled=false;$("scan").disabled=true;busy=false;try{sessionStorage.removeItem("fa-ocr-running");}catch(_){}}
 }
};
$("prepare").onclick=()=>{
 if(busy){setStatus("Дождитесь распознавания или введите данные после его завершения.");return;}
 const val=id=>$(id).value.trim();
 if(inviteToken&&(!inviteCar||val("car")!==inviteCar)){setStatus("Приглашение ещё не проверено. Обновите ссылку у владельца.");return;}
 const internal=russianInternal(),citizenship=countryName();
 if(!val("name")||!citizenship||!internal&&!val("registration-address")||(internal?(!/^\d{4}$/.test(val("series"))||!/^\d{6}$/.test(val("number"))):(!/^[A-ZА-ЯЁ0-9 .-]{2,30}$/iu.test(val("number"))||val("series")&&!/^[A-ZА-ЯЁ0-9 .-]{1,20}$/iu.test(val("series"))))){setStatus("Проверьте гражданство, имя и реквизиты документа.");return;}
 const identity=(internal?"паспорт РФ":"документ, удостоверяющий личность ("+citizenship+")")+" "+[val("series"),val("number")].filter(Boolean).join(" ")+(val("expiry")?", действителен до "+val("expiry"):"");
 if(!val("car")||!val("model")||!val("vin")||!val("plate")||!val("sts")||!val("daily")||!val("weekly")||!val("start")||!val("end")||val("end")<=val("start")){$("vehicle-conditions").open=true;setStatus(publicSelection&&!previewMode?"В карточке машины не заполнены реквизиты или ставки. Сообщите владельцу.":"Проверьте реквизиты машины, обе ставки и срок.");return;}
 const today=todayMoscow();
 if(!contractNumber||today!==contractDate){contractDate=today;contractNumber="КП-"+today.replace(/-/g,"")+"-"+hex(crypto.getRandomValues(new Uint8Array(5))).toUpperCase();}
 const displayDate=today.split("-").reverse().join(".");
 const values={
 "№ ________        «___» __________ 20___ г.":"№ "+contractNumber+"    "+displayDate,
 "Договор № ______":"Договор № "+contractNumber,
 "[ФИО, статус при коммерческой деятельности, серия и номер паспорта из проверенного оригинала, основной телефон]":val("name")+", гражданство "+citizenship+", "+identity+", адрес регистрации "+(val("registration-address")||"не указан")+", телефон "+(val("phone")||"не указан"),
 "[марка, модель, год выпуска, цвет, VIN, госномер, серия и номер СТС, код парка]":val("model")+", VIN "+val("vin")+", госномер "+val("plate")+", СТС "+val("sts")+", код "+val("car"),
 "[собственность / договор / согласие собственника / доверенность]":val("authority")||"[основание требуется проверить]",
 "[дата оформления по МСК]":val("start"),"[дата окончания через один год]":val("end"),
 "Суточная ставка: [из карточки Автомобиля]":"Суточная ставка: "+val("daily"),
 "недельная ставка: [из карточки Автомобиля]":"недельная ставка: "+val("weekly"),
 "[суточная и недельная ставки из карточки]":val("daily")+" ₽/сутки, "+val("weekly")+" ₽/неделю",
 "[основной телефон из анкеты]":val("phone")||"[не указан]",
 "Арендатор: ______________________________":"Арендатор: "+val("name"),
 "Основной телефон: _______________________":"Основной телефон: "+(val("phone")||"[не указан]"),
 "[из проверенного оригинала, только в подписанном экземпляре]":identity
 };
 let doc=template;for(const [k,v] of Object.entries(values))doc=doc.split(k).join(v);if(!internal)doc=doc.replace("Серия и номер паспорта арендатора:","Документ, удостоверяющий личность арендатора:").replace("ФИО и серия и номер паспорта Арендатора","ФИО и реквизиты документа Арендатора");
 if(operationalMode)doc="РАБОЧИЙ ЭКЗЕМПЛЯР ДЛЯ СОГЛАСОВАНИЯ. Подтверждение кодом фиксирует согласованную версию; юридическая сила электронной подписи зависит от согласованных правил.\n\n"+doc;
 if(previewMode)doc="УЧЕБНЫЙ ЭКЗЕМПЛЯР — НЕ ПОДПИСАННЫЙ ДОГОВОР\n\n"+doc;
 $("output").textContent=doc.replace(/^#{1,2} /gm,"").replace(/\*\*/g,"");
 $("print").disabled=false;setStatus("Черновик готов. Он не подписан, аренда не началась.");
 setChallenge().catch(()=>resetSign());
 showStage("review-step");
};
$("print").onclick=()=>window.print();
function clear(){contractDate="";contractNumber="";const kept={};if(inviteToken)for(const id of ["car","model","vin","plate","sts","daily","weekly","authority"])kept[id]=$(id).value;
 $("registration-address").value="";$("country").value="RUS";$("doc-type").value="ru-internal";configureDocument();$("mrz-text").value="";resetSign();generation++;try{sessionStorage.removeItem("fa-ocr-running");}catch(_){}if(worker){worker.terminate().catch(()=>{});worker=null;}busy=false;for(const el of document.querySelectorAll("input"))el.value="";for(const [id,value] of Object.entries(kept))$(id).value=value;$("photo").disabled=false;$("scan").disabled=true;$("output").textContent="";$("print").disabled=true;dates();selectedSummary();showStage("identity-step",false);setStatus("Данные удалены из этой страницы.");}
$("clear").onclick=clear;
$("sample").onclick=()=>{clear();for(const [id,value] of Object.entries({name:"ТЕСТОВ ТЕСТ ТЕСТОВИЧ",series:"1234",number:"567890",phone:""}))$(id).value=value;if(inviteCar)$("car").value=inviteCar;setStatus("Подставлены вымышленные реквизиты. Проверьте и сформируйте договор.");};
for(const el of document.querySelectorAll("input"))if(!["challenge","sign-code","sign-accept","photo"].includes(el.id)){el.addEventListener("input",()=>{if($("output").textContent){resetSign();$("output").textContent="";$("print").disabled=true;setStatus("Данные изменились. Сформируйте новую версию.");}});}
window.addEventListener("pagehide",clear);
window.addEventListener("pageshow",e=>{if(e.persisted)clear();});
})();
