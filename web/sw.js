const shell = [
    "/",
    "/style.css",
    "/app.js",
    "/codec.js",
    "/voice.js",
    "/access.js",
    "/mic-check.js",
    "/mic-check.html",
    "/install.js",
    "/manifest.webmanifest",
    "/192.png",
    "/512.png",
  ],
  version = "relay-static-14";
self.oninstall = (e) =>
  e.waitUntil(caches.open(version).then((cache) => cache.addAll(shell)));
self.onactivate = (e) =>
  e.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((k) => k.startsWith("relay-static-") && k !== version)
            .map((k) => caches.delete(k)),
        ),
      ),
  );
self.onfetch = (e) => {
  const u = new URL(e.request.url);
  if (
    u.origin === location.origin &&
    e.request.method === "GET" &&
    shell.includes(u.pathname)
  )
    e.respondWith(fetch(e.request).catch(() => caches.match(u.pathname)));
};
