self.addEventListener("install", event=>event.waitUntil(self.skipWaiting()));
self.addEventListener("activate", event=>event.waitUntil(self.clients.claim()));
self.addEventListener("message", event=>{if(event.data==="alert-version"&&event.ports[0])event.ports[0].postMessage({version:2});});
const ALERTS={
  fine:"Проверьте штрафы в личном кабинете.",
  balance:"Проверьте баланс аренды в личном кабинете.",
  payment:"Проверьте новое пополнение в личном кабинете.",
  service:"Проверьте напоминание о ТО в личном кабинете."
};
self.addEventListener("push", event => {
  let kind="fine";try{const k=event.data?.json()?.kind;if(Object.hasOwn(ALERTS,k))kind=k;}catch(_){}
  event.waitUntil(self.registration.showNotification("Клевер Парк", {
    body:ALERTS[kind],icon:"/driver-icon.png",tag:"fleetai-"+kind,data:{url:"/d"}
  }));
});
self.addEventListener("notificationclick", event => {
  event.notification.close();
  event.waitUntil((async () => {
    const windows = await self.clients.matchAll({type:"window", includeUncontrolled:true});
    const cabinet = windows.find(w => new URL(w.url).origin === self.location.origin && new URL(w.url).pathname === "/d");
    if (cabinet) { await cabinet.focus(); }
    else { await self.clients.openWindow("/d"); }
  })());
});
