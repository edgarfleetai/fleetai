window.fleetOwnerPush=async function(root,csrf){
  if(!root)return;
  const status=root.querySelector("[data-push-status]"),enable=root.querySelector("[data-push-enable]"),disable=root.querySelector("[data-push-disable]"),test=root.querySelector("[data-push-test]"),all=root.querySelector("[data-push-all]");
  const endpoint="/api/v4/owner-push";
  async function call(method,data){
    const res=await fetch(endpoint,{method,credentials:"same-origin",headers:{"X-CSRF":csrf,"Content-Type":"application/json"},body:data===undefined?undefined:JSON.stringify(data)});
    const j=await res.json().catch(()=>({}));if(!res.ok||!j.ok)throw Error(j.message||"Не удалось подключить уведомления");return j;
  }
  function show(msg){status.textContent=msg;}
  let reg,key;
  all.onclick=async()=>{if(!confirm("Отключить уведомления владельца на всех устройствах?"))return;try{await call("DELETE",{all:true});if(reg){const s=await reg.pushManager.getSubscription();if(s)await s.unsubscribe();}await refresh();}catch(e){show(e.message);}};
  if(!("serviceWorker" in navigator)||!("PushManager" in window)||!("Notification" in window)){
    show("На iPhone откройте сайт через Safari, добавьте его на экран «Домой» как веб-приложение и откройте ярлык.");return;
  }
  async function refresh(){
    const sub=reg?await reg.pushManager.getSubscription():null;
    const active=sub?(await call("POST",{endpoint:sub.endpoint,status:true})).enabled:false;
    enable.disabled=active||!reg;disable.disabled=!sub;test.disabled=!active;
    show(active?"Уведомления подключены на этом устройстве. Проверьте тест.":"Нажмите «Включить на телефоне» и разрешите уведомления.");
  }
  try{
    key=(await call("GET")).public_key;
    reg=await navigator.serviceWorker.register("/owner-sw.js",{scope:"/"});
    await navigator.serviceWorker.ready;
    await refresh();
  }catch(e){show(e.message);return;}
  enable.onclick=async()=>{
    try{
      // Permission request is the first async operation in the direct tap handler.
      if(await Notification.requestPermission()!=="granted")throw Error("Уведомления не разрешены. Проверьте настройки телефона.");
      const base=key.replace(/-/g,"+").replace(/_/g,"/");const bytes=Uint8Array.from(atob(base+"=".repeat((4-base.length%4)%4)),c=>c.charCodeAt(0));
      const sub=await reg.pushManager.getSubscription()||await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:bytes});
      await call("POST",sub.toJSON());await refresh();
    }catch(e){show(e.message);}
  };
  disable.onclick=async()=>{try{const sub=await reg.pushManager.getSubscription();if(sub){await call("DELETE",{endpoint:sub.endpoint});await sub.unsubscribe();}await refresh();}catch(e){show(e.message);}};
  test.onclick=async()=>{try{const sub=await reg.pushManager.getSubscription();if(!sub)throw Error("Сначала подключите уведомления");await call("POST",{endpoint:sub.endpoint,test:true});show("Тест отправлен. Проверьте, появилось ли уведомление на телефоне.");}catch(e){show(e.message);}};
};

window.fleetOwnerLogout=async function(csrf){
  let sub=null;
  try {
    const reg=await navigator.serviceWorker?.getRegistration("/");
    sub=reg?await reg.pushManager.getSubscription():null;
  }catch(_){}
  const r=await fetch("/logout",{method:"POST",credentials:"same-origin",headers:{"X-CSRF":csrf,"Content-Type":"application/json"},body:JSON.stringify({push_endpoint:sub?.endpoint})});
  if(!r.ok)throw Error("Не удалось выйти, повторите");
  if(sub)try{await sub.unsubscribe();}catch(_){}
  location.href="/login";
};
