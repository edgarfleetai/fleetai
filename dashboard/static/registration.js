(()=>{
  "use strict";
  const $=s=>document.querySelector(s),root=$("#stage"),msg=$("#msg");
  const esc=x=>String(x??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  let state;
  async function api(url,data,csrf){
    const headers={"Content-Type":"application/json"};if(csrf)headers["X-CSRF"]=csrf;
    const r=await fetch(url,{method:data===undefined?"GET":"POST",headers,credentials:"same-origin",cache:"no-store",body:data===undefined?undefined:JSON.stringify(data)});
    const j=await r.json().catch(()=>({}));if(!r.ok||!j.ok)throw Error(j.message||"Не удалось открыть заявку");
    return j;
  }
  function show(h){root.innerHTML=h;}
  function error(e){msg.textContent=e.message;}
  async function refresh(){try{state=await api("/api/registration/me");draw();}catch(e){
    // After the one-time handoff the real cabinet remains available, no new account.
    try{const r=await fetch("/api/d/me",{credentials:"same-origin",cache:"no-store"});
      if(r.ok){location.replace("/d");return;}
    }catch(_){}
    show('<section class="card"><h2>Нужна новая ссылка</h2><p class="muted">Попросите владельца выдать приглашение.</p><a class="btn" href="/d">Открыть имеющийся кабинет</a></section>');error(e);
  }}
  function draw(){
    msg.textContent="";
    if(state.status==="claimed"){
      show(`<section class="card"><h2>Контактные данные</h2><p class="muted">Автомобиль ${esc(state.car_code)}. Паспорт и права проверяются лично при встрече; фотографии и номера документов в этой анкете не запрашиваются.</p><label>Фамилия, имя, отчество<input id="name" class="inp" maxlength="128" autocomplete="name"></label><label>Основной телефон<input id="phone" class="inp" type="tel" inputmode="tel" maxlength="32" autocomplete="tel"></label><label>Ваш дополнительный телефон (необязательно)<input id="second" class="inp" type="tel" inputmode="tel" maxlength="32" autocomplete="off"></label><div class="note notice">${esc(state.notice_text)}</div><label class="check"><input type="checkbox" id="notice"> Я ознакомился с информацией об обработке данных.</label><button class="btn lime wide" id="submit">Отправить заявку</button></section>`);
      $("#submit").onclick=async()=>{const btn=$("#submit");btn.disabled=true;try{
        await api("/api/registration/submit",{full_name:$("#name").value,phone:$("#phone").value,secondary_phone:$("#second").value,notice_version:state.notice_version,acknowledged:$("#notice").checked},state.csrf);
        await refresh();}catch(e){error(e);btn.disabled=false;}};
    }else if(state.status==="submitted"||state.status==="verified"){
      show(`<section class="card"><h2>${state.status==="verified"?"Оригиналы проверены":"Заявка на проверке"}</h2><div class="note ok">Аренда не начисляется.</div><p class="muted">Владелец проверяет оригиналы документов при встрече, согласовывает условия и оформляет договор отдельно. После подписания, назначения машины и подтверждения передачи здесь появится вход в кабинет.</p><button class="btn wide" id="refresh">Проверить статус</button></section>`);
      $("#refresh").onclick=refresh;
    }else if(state.status==="ready"){
      show('<section class="card"><h2>Выдача подтверждена</h2><p class="muted">Договор подписан, машина назначена. Теперь можно войти в действующий кабинет водителя.</p><button class="btn lime wide" id="open">Войти в кабинет</button></section>');
      $("#open").onclick=async()=>{const b=$("#open");b.disabled=true;try{const r=await api("/api/registration/open-cabinet",{},state.csrf);const target=new URL(r.url);if(target.origin!==location.origin||target.pathname!=="/d")throw Error("Некорректная ссылка");location.replace(target.href);}catch(e){error(e);b.disabled=false;}};
    }else if(state.status==="rejected"){
      show('<section class="card"><h2>Заявка закрыта</h2><p class="muted">Для новой заявки обратитесь к владельцу.</p></section>');
    }else{show('<section class="card"><a class="btn" href="/d">Открыть кабинет</a></section>');}
  }
  (async()=>{const token=new URLSearchParams(location.hash.slice(1)).get("invite");
    if(token){history.replaceState(null,"","/d/register");try{await api("/api/registration/claim",{invite:token});}catch(e){error(e);}}
    refresh();
  })();
})();
