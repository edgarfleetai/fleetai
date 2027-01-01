(()=>{
"use strict";const $=id=>document.getElementById(id);let csrf="",rules="",enabled=false;
async function api(url,body){
 const r=await fetch(url,{method:body?"POST":"GET",headers:body?{"Content-Type":"application/json","X-CSRF":csrf}:{},credentials:"same-origin",cache:"no-store",body:body?JSON.stringify(body):undefined});
 if(!r.ok)throw Error("Операция недоступна или срок кода истёк.");return r.json();
}
async function sha(text){return Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(text))),b=>b.toString(16).padStart(2,"0")).join("");}
api("/contract-local/owner/session").then(j=>{csrf=j.csrf;rules=j.rules;enabled=j.ready;$("issue").disabled=!enabled;$("verify").disabled=!enabled;$("status").textContent=enabled?"Готово к подтверждению.":"Подписание ещё не разрешено для использования.";}).catch(e=>$("status").textContent=e.message);
$("issue").onclick=async()=>{
 if(!enabled)return;
 const m=$("challenge").value.trim().match(/^([a-f0-9]{32})\.([a-f0-9]{64})$/);
 if(!m||!$("original").checked||!$("approved").checked){$("status").textContent="Сверьте номер, оригинал и документ.";return;}
 $("issue").disabled=true;$("code").textContent="";
 try{const j=await api("/contract-local/owner/issue",{nonce:m[1],digest:m[2],originals_checked:true,approved_document:true,rules});$("code").textContent=j.code;$("expiry").textContent="Действует 10 минут, только для этой версии. Передайте лично.";$("status").textContent="Код выдан.";$("original").checked=$("approved").checked=false;$("challenge").value="";}
 catch(e){$("status").textContent=e.message;}finally{$("issue").disabled=!enabled;}
};
$("verify").onclick=async()=>{
 const file=$("signed-file").files[0];if(!file||file.size>2*1024*1024){$("result").textContent="Выберите корректный файл подтверждения.";return;}
 $("document").textContent="";$("verify").disabled=true;
 try{const j=JSON.parse(await file.text());if(typeof j.document!=="string"||!j.receipt)throw Error("Некорректный файл.");
 const r=await api("/contract-local/owner/verify",{digest:await sha(j.document),receipt:j.receipt});
 $("result").textContent=r.valid?"Целостность документа и квитанция подтверждены. Сохраните экземпляр защищённо.":"Документ изменён или квитанция недействительна.";
 if(r.valid)$("document").textContent=j.document;
 }catch(e){$("result").textContent=e.message;}finally{$("signed-file").value="";$("verify").disabled=!enabled;}
};
window.addEventListener("pagehide",()=>{for(const id of ["challenge","code","expiry","document","result","signed-file"]){const el=$(id);if("value" in el)el.value="";else el.textContent="";}});
})();
