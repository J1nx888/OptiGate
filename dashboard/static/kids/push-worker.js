// OptiGate Kids: alerts on this device (internal #265, the internal design notes).
// Push only. It never answers a request and keeps nothing: there is
// deliberately no fetch listener, no cache and no other script.
"use strict";

const NEWS = "/kids#news";

self.addEventListener("push", (event) => {
  let alert = {};

  try {
    alert = event.data ? event.data.json() : {};
  } catch (error) {
    alert = {};
  }

  const title = typeof alert.title === "string" && alert.title ? alert.title : "Something new is ready for you";
  const options = {
    body: typeof alert.body === "string" ? alert.body : "",
    tag: typeof alert.tag === "string" ? alert.tag : "optigate-new",
    icon: typeof alert.icon === "string" ? alert.icon : undefined,
    renotify: true,
  };

  event.waitUntil(self.registration.showNotification(title, options));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();

  event.waitUntil((async () => {
    const pages = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const open = pages.find((page) => new URL(page.url).pathname === "/kids");

    // The page is outside this worker's scope, so it can't be navigated;
    // it is told instead and opens "New for you" itself.
    if (open) {
      open.postMessage({ type: "optigate-open-news" });
      return open.focus();
    }

    return self.clients.openWindow(NEWS);
  })());
});
