// Shows that an answer is ready, on phones where only a worker may do so. It reads and keeps nothing of the page.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const to = event.notification.data;
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((open) => {
      const same = open.find((c) => c.url === to);
      return same ? same.focus() : self.clients.openWindow(to);
    }),
  );
});
