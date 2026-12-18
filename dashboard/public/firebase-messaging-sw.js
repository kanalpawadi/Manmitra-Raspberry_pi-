// Service worker: shows MannMitra alerts as notifications even when the dashboard tab is closed.
importScripts("https://www.gstatic.com/firebasejs/10.12.2/firebase-app-compat.js");
importScripts("https://www.gstatic.com/firebasejs/10.12.2/firebase-messaging-compat.js");
importScripts("firebase-config.js");

firebase.initializeApp(self.FIREBASE_CONFIG);
// Messages sent by the device include a "notification" block, which the browser
// displays automatically in the background; initialising messaging is enough.
firebase.messaging();

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(
    clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
      const open = wins.find((w) => w.url.startsWith(self.registration.scope));
      return open ? open.focus() : clients.openWindow("./");
    }),
  );
});
