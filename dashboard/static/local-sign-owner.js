(()=>{
"use strict";
function mount(root){
root.innerHTML='<section><p id="status" role="status">Проверяем доступ…</p><p>Проверьте оригинал паспорта и полную версию договора на устройстве водителя. Сверьте контрольный номер на его экране. Код сообщите только этому водителю лично.</p><label>Контрольный номер с телефона водителя<textarea id="challenge" rows="3" maxlength="160" autocomplete="off"></textarea></label><label><input type="checkbox" id="original">Личность проверена по оригиналу.</label><label><input type="checkbox" id="approved">Я прочитал и подтверждаю именно представленную версию договора.</label><section id="assignment-options" hidden><h3>Назначение водителя</h3><p id="assignment-note">Можно указать служебное имя или оставить пустым: код водителя присвоится автоматически. Паспортные данные и телефон здесь не нужны.</p><label id="assignment-name-label">Имя для диспетчерской (необязательно)<input id="assignment-name" maxlength="100" autocomplete="off"></label><label><input id="assignment-approve" type="checkbox">После подтверждения договора и фотоконтроля назначить водителя, открыть кабинет и запустить аренду по действующим правилам. Стартовый баланс 0 ₽.</label></section><button id="issue" disabled type="button">Выдать одноразовый код</button><p id="code"></p><p id="expiry"></p></section><section><h2>Проверить сохранённый экземпляр</h2><p>Файл читается на этом устройстве. Сервер получает только контрольную сумму и квитанцию, не текст договора.</p><input type="file" id="signed-file" accept=".json,application/json"><button id="verify" disabled type="button">Проверить целостность</button><p id="result" role="status"></p><pre id="document"></pre><div id="photos"></div></section>';
const $=id=>root.querySelector("#"+id);let csrf="",rules="",enabled=false,previewMode=false,operationalMode=false;
async function api(url,body){
 const r=await fetch(url,{method:body?"POST":"GET",headers:body?{"Content-Type":"application/json","X-CSRF":csrf}:{},credentials:"same-origin",cache:"no-store",body:body?JSON.stringify(body):undefined});
 if(!r.ok){const j=await r.json().catch(()=>({}));throw Error(j.message||"Операция недоступна или срок кода истёк.");}return r.json();
}
async function sha(text){return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(text))),b=>b.toString(16).padStart(2,"0")).join("");}
api("/contract-local/owner/session").then(j=>{csrf=j.csrf;rules=j.rules;enabled=j.ready;previewMode=j.preview;operationalMode=Boolean(j.operational);$("assignment-options").hidden=!(enabled&&!previewMode);$("assignment-name-label").hidden=operationalMode;$("assignment-name").disabled=operationalMode;if(operationalMode)$("assignment-note").textContent="Служебный ID создаётся автоматически. Не вводите ФИО, паспорт, адрес или телефон водителя на сервере.";$("issue").disabled=!enabled;$("verify").disabled=!enabled;$("status").textContent=enabled?(previewMode?"ТЕСТОВЫЙ РЕЖИМ: проверяйте только вымышленные данные. Код не является юридической подписью.":operationalMode?"Рабочий режим. Проверьте согласованный договор и оригинал, примите экземпляр. Код подтверждает версию, но не гарантирует юридическую силу электронной подписи.":"Готово к подтверждению."):"Подписание ещё не разрешено для использования.";}).catch(e=>$("status").textContent=e.message);
$("issue").onclick=async()=>{
 if(!enabled)return;
 const m=$("challenge").value.trim().match(/^([a-f0-9]{32})\.([a-f0-9]{64})(?:\.([A-Za-z0-9_-]{32})\.(contract|handover))?$/);
 if(!m||!$("original").checked||!$("approved").checked){$("status").textContent="Сверьте номер, оригинал и документ.";return;}
 const name=operationalMode?"":$("assignment-name").value.trim(),approve=$("assignment-approve").checked;
 if(!previewMode&&(name||approve)&&(!m[3]||m[4]!=="contract"||!approve)){$("status").textContent="Подтвердите назначение только для договора.";return;}
 const assignment=!previewMode&&approve?{assignment_name:name,assignment_approved:true}:{};
 $("issue").disabled=true;$("code").textContent="";
 try{const j=await api("/contract-local/owner/issue",{nonce:m[1],digest:m[2],originals_checked:true,approved_document:true,rules,...(m[3]?{invite:m[3],purpose:m[4]}:{}),...assignment});$("code").textContent=j.code;$("expiry").textContent="Действует 10 минут, только для этой версии. Передайте лично.";$("status").textContent=j.car_code?"Код выдан для машины "+j.car_code+".":"Код выдан.";$("original").checked=$("approved").checked=false;$("challenge").value="";$("assignment-name").value="";$("assignment-approve").checked=false;}
 catch(e){$("status").textContent=e.message;}finally{$("issue").disabled=!enabled;}
};
$("verify").onclick=async()=>{
 const file=$("signed-file").files[0];if(!file||file.size>24*1024*1024){$("result").textContent="Выберите корректный файл подтверждения.";return;}
 $("document").textContent="";$("photos").replaceChildren();$("verify").disabled=true;
 try{
 const j=JSON.parse(await file.text());if(typeof j.document!=="string"||j.document.length>100000)throw Error("Некорректный файл.");
 const act=/^АКТ (ВОЗВРАТА|ПРИЁМА-ПЕРЕДАЧИ) АВТОМОБИЛЯ/.test(j.document);
 if(act){
   if(!Array.isArray(j.photos)||j.photos.length<7||j.photos.length>12)throw Error("Неполный комплект снимков.");
   const slots=new Set(),required=["front","rear","left","right","dash","interior","trunk"],lines=new Set(j.document.split("\n"));
   for(const p of j.photos){
     if(!p||typeof p.slot!=="string"||slots.has(p.slot)||!required.includes(p.slot)&&!/^extra-[a-f0-9]{16}$/.test(p.slot)||typeof p.image!=="string"||p.image.length>1800000||!/^data:image\/jpeg;base64,[A-Za-z0-9+/=]+$/.test(p.image)||typeof p.sha256!=="string"||typeof p.captured_at!=="string")throw Error("Некорректный снимок.");
     slots.add(p.slot);
     if(await sha(p.image)!==p.sha256||!lines.has(p.slot+" | "+p.sha256+" | "+p.captured_at))throw Error("Фото не соответствует подписанному акту.");
   }
   if(required.some(r=>!slots.has(r)))throw Error("Не хватает обязательного снимка.");
   const manifest=j.document.split("\n").filter(l=>/^(front|rear|left|right|dash|interior|trunk|extra-[a-f0-9]{16}) \| [a-f0-9]{64} \| /.test(l));
   if(manifest.length!==j.photos.length)throw Error("Список фотографий акта не совпадает.");
 }else if(j.photos)throw Error("Неожиданные вложения в договоре.");
 if(!j.receipt){$("result").textContent="Черновик, не подписан. Фотографии соответствуют указанным контрольным суммам.";}
 else{
  const r=await api("/contract-local/owner/verify",{digest:await sha(j.document),receipt:j.receipt});
  if(!r.valid)throw Error("Документ изменён или квитанция недействительна.");
  $("result").textContent=["driver-photo-check-evidence","operational-driver-photo-check"].includes(j.receipt.kind)?"Фотоконтроль подтверждён водителем, целостность проверена. Владелец отдельно фотоакт не подписывал.":previewMode?"Учебная квитанция и целостность проверены. Это не юридически подписанный документ.":operationalMode?"Целостность и подтверждение кодом проверены. Юридическая сила электронной подписи отдельно не заверена.":"Целостность документа, квитанция и вложения подтверждены. Сохраните экземпляр защищённо.";
 }
 $("document").textContent=j.document;
 if(act)for(const p of j.photos){const box=document.createElement("section"),title=document.createElement("p"),img=document.createElement("img");title.textContent=p.slot+" · "+p.captured_at;img.src=p.image;img.alt=p.slot;box.append(title,img);$("photos").append(box);}
 }catch(e){$("result").textContent=e.message;}finally{$("signed-file").value="";$("verify").disabled=!enabled;}
};
return ()=>{$("original").checked=$("approved").checked=$("assignment-approve").checked=false;$("photos").replaceChildren();for(const id of ["challenge","code","expiry","document","result","signed-file","assignment-name"]){const el=$(id);if("value" in el)el.value="";else el.textContent="";}};
}
window.mountLocalOwnerSigning=mount;
const standalone=document.getElementById("local-owner-signing");
if(standalone)window.addEventListener("pagehide",mount(standalone));
})();
