self.addEventListener("push", event => {
  event.waitUntil(self.registration.showNotification("Клевер Парк", {
    body: "Проверьте штрафы в личном кабинете.",
    icon: "/driver-icon.png", tag: "fleetai-fines", data: {url:"/d"}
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
