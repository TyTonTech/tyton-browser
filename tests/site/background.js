addEventListener("fetch", event => {
  if (event.request.url.endsWith("/from-the-background-script")) {
    event.respondWith(new Response("answered"));
  }
});
addEventListener("activate", event => event.waitUntil(clients.claim()));
