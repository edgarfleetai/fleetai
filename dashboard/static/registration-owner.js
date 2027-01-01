(()=>{
  "use strict";
  const $=s=>document.querySelector(s),stage=$("#stage"),msg=$("#msg");
  const esc=x=>String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  let csrf="";
  $("#car").value=(new URLSearchParams(location.search).get("car")||"").slice(0,32);
  async function api(url,body){
    const h={"Content-Type":"application/json","X-CSRF":csrf};
    const r=await fetch(url,{method:body===undefined?"GET":"POST",headers:h,credentials:"same-origin",cache:"no-store",body:body===undefined?undefined:JSON.stringify(body)});
    const j=await r.json().catch(()=>({}));if(!r.ok||!j.ok)throw Error(j.message||"Не удалось выполнить действие");
    return j;
  }
  const labels={invited:"Приглашение",claimed:"Заполнение",submitted:"На проверке",verified:"Оригиналы проверены",ready:"Кабинет готов",rejected:"Закрыта",handed_off:"Кабинет выдан"};
  async function refresh(){try{
    const r=await api("/api/v4/registrations");csrf=r.csrf;$("#inviteBtn").disabled=!csrf;
    stage.innerHTML=r.applications.map(a=>`<section class="card" data-id="${esc(a.id)}"><h2>${esc(a.car_code)} · ${esc(labels[a.status]||a.status)}</h2>
      ${a.full_name?`<div class="row"><span>ФИО</span><b class="v">${esc(a.full_name)}</b></div><div class="row"><span>Телефон</span><b class="v">${esc(a.phone)}</b></div>${a.secondary_phone?`<div class="row"><span>Доп. телефон</span><b class="v">${esc(a.secondary_phone)}</b></div>`:""}`:""}
      ${a.status==="submitted"?'<label><input type="checkbox" data-originals> Проверил оригиналы паспорта, прав и основной номер лично, без фотографирования.</label><button class="btn lime" data-action="verify">Подтвердить проверку</button>':""}
      ${a.status==="verified"?'<p class="note">Оформите согласованный договор отдельно, назначьте водителя обычным способом, оформите акт передачи. Никаких автоматических начислений из заявки.</p><a class="btn" href="/#contracts">Открыть договоры</a><label>ID подписанного договора<input class="inp" data-contract autocomplete="off" maxlength="64"></label><label><input type="checkbox" data-handover> Машина выдана, акт передачи оформлен.</label><button class="btn lime" data-action="activate">Открыть доступ в кабинет</button>':""}
      ${["invited","claimed","submitted","verified","ready"].includes(a.status)?'<button class="btn" data-action="reject" style="margin-top:8px">Закрыть заявку</button>':""}</section>`).join("")||"Пока заявок нет.";
    stage.querySelectorAll("[data-action]").forEach(b=>b.onclick=async()=>{const card=b.closest("[data-id]"),action=b.dataset.action;if(action==="reject"&&!confirm("Закрыть только заявку? Аренда не меняется."))return;
      const body=action==="verify"?{originals_checked:card.querySelector("[data-originals]").checked}:action==="activate"?{contract_id:card.querySelector("[data-contract]").value,handover_confirmed:card.querySelector("[data-handover]").checked}:{};
      b.disabled=true;try{await api("/api/v4/registrations/"+encodeURIComponent(card.dataset.id)+"/"+action,body);await refresh();}catch(e){msg.textContent=e.message;b.disabled=false;}});
  }catch(e){msg.textContent=e.message;}}
  $("#inviteBtn").onclick=async()=>{const b=$("#inviteBtn");b.disabled=true;try{
    const r=await api("/api/v4/registrations/invite",{car_code:$("#car").value});const box=$("#invite");box.replaceChildren();
    const a=document.createElement("a");const u=new URL(r.url);if(u.origin!==location.origin||u.pathname!=="/d/register")throw Error("Некорректная ссылка");
    a.href=u.href;a.textContent=u.href;box.append(a);const copy=document.createElement("button");copy.className="btn";copy.textContent="Скопировать";copy.onclick=async()=>{try{await navigator.clipboard.writeText(u.href);msg.textContent="Ссылка сохранена в буфер."; }catch(e){msg.textContent="Скопируйте ссылку вручную.";}};box.append(copy);await refresh();
  }catch(e){msg.textContent=e.message;}finally{b.disabled=false;}};
  $("#refresh").onclick=refresh;refresh();
})();
