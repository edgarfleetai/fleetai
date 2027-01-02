self.addEventListener("install", e=>e.waitUntil(self.skipWaiting()));
self.addEventListener("activate", e=>e.waitUntil(self.clients.claim()));
const messages={
  owner_digest:["Утренняя сводка автопарка","Откройте диспетчерскую: баланс, ремонты и контроль парка.","/#alerts"],
  owner_critical:["Требуется внимание","В автопарке новая критическая ситуация. Проверьте уведомления.","/#alerts"],
  owner_fine:["Новый штраф на проверку","Откройте раздел штрафов и проверьте постановление.","/#fines"],
  owner_expense:["Новый чек на проверку","Откройте аренду и проверьте заявку водителя.","/#rent"],
  owner_test:["Уведомления подключены","Тестовое уведомление FleetAI.","/#alerts"]
};
self.addEventListener("push", e=>{
  let kind="owner_critical";
  try{const k=e.data?.json()?.kind;if(Object.hasOwn(messages,k))kind=k;}catch(_){}
  const [title,body,url]=messages[kind];
  e.waitUntil(self.registration.showNotification(title,{body,icon:"/driver-icon.png",tag:"fleetai-owner-"+kind,data:{url}}));
});
self.addEventListener("notificationclick",e=>{
  e.notification.close();
  e.waitUntil((async()=>{
    const target=["/#fines","/#rent"].includes(e.notification.data?.url)?e.notification.data.url:"/#alerts";
    const windows=await self.clients.matchAll({type:"window",includeUncontrolled:true});
    const owner=windows.find(w=>new URL(w.url).origin===self.location.origin&&new URL(w.url).pathname==="/");
    if(owner){await owner.navigate(target);await owner.focus();}
    else await self.clients.openWindow(target);
  })());
});
