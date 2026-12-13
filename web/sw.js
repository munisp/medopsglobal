// No application state, downloads, API responses or credentials go into Cache Storage.
const fallback =
  '<!doctype html><html lang="en"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Offline · MedOps</title><main><h1>MedOps Global</h1><h2>You are offline</h2><p>Reconnect to load current records. No changes are queued.</p><a href="/">Try again</a></main></html>';
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (e) => {
  const r = e.request;
  if (
    r.mode === "navigate" &&
    r.method === "GET" &&
    r.url === self.location.origin + "/"
  ) {
    e.respondWith(
      fetch(r).catch(
        () =>
          new Response(fallback, {
            headers: {
              "Content-Type": "text/html; charset=utf-8",
              "Cache-Control": "no-store",
            },
          }),
      ),
    );
  }
});
self.addEventListener("push", (e) =>
  e.waitUntil(
    self.registration.showNotification("MedOps Global", {
      body: "Your workspace needs review.",
      tag: "medops-attention",
      icon: "/icon-192.png",
    }),
  ),
);
self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  e.waitUntil(self.clients.openWindow("/#alerts"));
});
