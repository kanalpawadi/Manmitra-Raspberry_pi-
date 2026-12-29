// MannMitra guardian dashboard: Firebase Auth + Realtime Database + Cloud Messaging + Leaflet map.
import { initializeApp } from "https://www.gstatic.com/firebasejs/10.12.2/firebase-app.js";
import {
  getAuth, onAuthStateChanged, signInWithEmailAndPassword, createUserWithEmailAndPassword,
  updateProfile, signOut,
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";
import {
  getDatabase, ref, onValue, set, update, query, limitToLast,
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-database.js";
import { getMessaging, getToken, onMessage, isSupported } from "https://www.gstatic.com/firebasejs/10.12.2/firebase-messaging.js";

const $ = (id) => document.getElementById(id);
const show = (el, on = true) => el.classList.toggle("hidden", !on);

if (!window.FIREBASE_CONFIG || window.FIREBASE_CONFIG.apiKey === "REPLACE_ME") {
  $("loading-view").innerHTML =
    '<p class="center error">Firebase is not configured. Edit <code>dashboard/public/firebase-config.js</code> first.</p>';
  throw new Error("Firebase config missing");
}

const app = initializeApp(window.FIREBASE_CONFIG);
const auth = getAuth(app);
const db = getDatabase(app);

const ONLINE_MS = 3 * 60 * 1000; // device heartbeat is every 60 s
const MOOD_EMOJI = { happy: "😊", excited: "🤩", neutral: "😐", sad: "😢", angry: "😠", stressed: "😣", anxious: "😟", crisis: "🆘" };

let unsubscribers = [];
let deviceId = null;
let device = {};
let map, marker;
let alertsLoaded = false;
let knownAlerts = new Set();

const escapeHtml = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtTime = (ms) => (ms ? new Date(ms).toLocaleString() : "—");
const ago = (ms) => {
  if (!ms) return "never";
  const s = Math.round((Date.now() - ms) / 1000);
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.round(s / 60)} min ago`;
  if (s < 86400) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
};

// ---------------------------------------------------------------- auth
let signUpMode = false;
$("toggle-mode").addEventListener("click", (e) => {
  e.preventDefault();
  signUpMode = !signUpMode;
  show($("name-row"), signUpMode);
  $("auth-submit").textContent = signUpMode ? "Create account" : "Sign in";
  $("toggle-mode").textContent = signUpMode ? "Already have an account? Sign in" : "New here? Create an account";
});

$("auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("auth-error").textContent = "";
  const email = $("email").value.trim();
  const password = $("password").value;
  try {
    if (signUpMode) {
      const cred = await createUserWithEmailAndPassword(auth, email, password);
      const name = $("name").value.trim() || email.split("@")[0];
      await updateProfile(cred.user, { displayName: name });
    } else {
      await signInWithEmailAndPassword(auth, email, password);
    }
  } catch (err) {
    $("auth-error").textContent = err.message.replace("Firebase: ", "");
  }
});

$("logout").addEventListener("click", () => signOut(auth));

onAuthStateChanged(auth, async (user) => {
  unsubscribers.forEach((u) => u());
  unsubscribers = [];
  show($("loading-view"), false);
  show($("logout"), !!user);
  show($("auth-view"), !user);
  show($("app-view"), !!user);
  if (!user) return;

  await set(ref(db, `guardians/${user.uid}/profile`), {
    name: user.displayName || user.email.split("@")[0],
    email: user.email,
  });
  $("link-cmd").textContent = `python -m mannmitra link-guardian ${user.email}`;

  unsubscribers.push(onValue(ref(db, `guardians/${user.uid}/deviceId`), (snap) => {
    const id = snap.val();
    if (id === deviceId) return;
    deviceId = id;
    show($("no-device"), !id);
    show($("grid"), !!id);
    if (id) watchDevice(id);
  }));
  setupNotifications(user, false);
});

// ---------------------------------------------------------------- device
function watchDevice(id) {
  initMap();
  alertsLoaded = false;
  knownAlerts = new Set();

  unsubscribers.push(onValue(ref(db, `devices/${id}`), (snap) => {
    device = snap.val() || {};
    $("student-name").textContent = device.studentName || "Student";
    renderOnline();
    renderLocation(device.location);
    renderRequest(device.locationRequest);
  }));

  unsubscribers.push(onValue(query(ref(db, `alerts/${id}`), limitToLast(50)), (snap) => {
    const alerts = [];
    snap.forEach((c) => { alerts.push({ id: c.key, ...c.val() }); });
    alerts.reverse();
    const fresh = alerts.filter((a) => !knownAlerts.has(a.id) && a.status === "new");
    if (alertsLoaded && fresh.length) announce(fresh[0]);
    alerts.forEach((a) => knownAlerts.add(a.id));
    alertsLoaded = true;
    renderAlerts(alerts);
  }));

  unsubscribers.push(onValue(query(ref(db, `moods/${id}`), limitToLast(20)), (snap) => {
    const moods = [];
    snap.forEach((c) => { moods.push(c.val()); });
    $("moods").innerHTML = moods.length
      ? moods.reverse().map((m) => `<span class="mood" title="${escapeHtml(m.emotion)} · ${fmtTime(m.time)}">${MOOD_EMOJI[m.emotion] || "•"}</span>`).join("")
      : '<span class="muted">No data yet.</span>';
  }));

  const timer = setInterval(renderOnline, 15000);
  unsubscribers.push(() => clearInterval(timer));
}

function renderOnline() {
  const online = device.lastSeen && Date.now() - device.lastSeen < ONLINE_MS;
  $("online").textContent = online ? "Online" : "Offline";
  $("online").className = `pill ${online ? "ok" : "off"}`;
  $("last-seen").textContent = `Device last seen ${ago(device.lastSeen)}`;
}

function renderRequest(req) {
  const el = $("request-status");
  if (!req) { el.textContent = ""; return; }
  const text = {
    pending: "⏳ Waiting for the student to answer…",
    shared: `✅ Location shared ${ago(req.respondedAt)}`,
    declined: `🙅 The student chose not to share location (${ago(req.respondedAt)})`,
    unavailable: `⚠️ No location was available (${ago(req.respondedAt)})`,
  }[req.status] || "";
  el.textContent = text;
}

$("request-location").addEventListener("click", async () => {
  if (!deviceId) return;
  await set(ref(db, `devices/${deviceId}/locationRequest`), {
    status: "pending", requestedAt: Date.now(), by: auth.currentUser.uid,
  });
});

// ---------------------------------------------------------------- map
function initMap() {
  if (map) return;
  map = L.map("map").setView([19.0, 76.0], 5); // Maharashtra until a location arrives
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, attribution: "&copy; OpenStreetMap contributors",
  }).addTo(map);
}

function renderLocation(loc) {
  if (!loc || loc.lat == null) { $("loc-time").textContent = "No location yet"; return; }
  const ll = [loc.lat, loc.lng];
  if (!marker) marker = L.marker(ll).addTo(map);
  const src = { simulated: " · simulated", laptop: " · laptop Wi-Fi location", gps: " · GPS", phone: " · phone GPS" }[loc.source] || "";
  const acc = loc.accuracy ? ` (±${loc.accuracy} m)` : "";
  marker.setLatLng(ll).bindPopup(`As of ${fmtTime(loc.time)}${src}${acc}`);
  map.setView(ll, 16);
  $("loc-time").textContent = `As of ${fmtTime(loc.time)} (${ago(loc.time)})${src}${acc}`;
}

// ---------------------------------------------------------------- alerts
function renderAlerts(alerts) {
  const ul = $("alerts");
  if (!alerts.length) { ul.innerHTML = '<li class="muted">No alerts yet.</li>'; return; }
  ul.innerHTML = alerts.map((a) => `
    <li class="alert ${a.status === "new" ? "new" : ""}">
      <div class="row">
        <strong>${a.type === "button" ? "🔴 Panic button" : a.type === "crisis" ? "💙 Support needed" : "🗣️ Voice alert"}</strong>
        <span class="muted small">${fmtTime(a.createdAt)}</span>
      </div>
      <p>${escapeHtml(a.message)}</p>
      <p class="muted small">Mood: ${MOOD_EMOJI[a.mood] || ""} ${escapeHtml(a.mood)}
        ${a.location ? ` · <a href="#" data-lat="${a.location.lat}" data-lng="${a.location.lng}" class="show-loc">show on map</a>
        · <a href="https://maps.google.com/?q=${a.location.lat},${a.location.lng}" target="_blank" rel="noopener">directions</a>${a.createdAt - a.location.time > 120000 ? ` · location was ${Math.round((a.createdAt - a.location.time) / 60000)} min old` : ""}` : " · no location"}</p>
      ${a.status === "new"
        ? `<button class="ack" data-id="${escapeHtml(a.id)}">I've seen this</button>`
        : `<p class="muted small">✔ Seen ${fmtTime(a.acknowledgedAt)}</p>`}
    </li>`).join("");

  ul.querySelectorAll(".ack").forEach((b) => b.addEventListener("click", () =>
    update(ref(db, `alerts/${deviceId}/${b.dataset.id}`), { status: "acknowledged", acknowledgedAt: Date.now() })));
  ul.querySelectorAll(".show-loc").forEach((a) => a.addEventListener("click", (e) => {
    e.preventDefault();
    const ll = [Number(a.dataset.lat), Number(a.dataset.lng)];
    map.setView(ll, 17);
    L.popup().setLatLng(ll).setContent("Alert location").openOn(map);
  }));
}

function announce(alert) {
  const b = $("banner");
  b.textContent = `🚨 New alert from ${device.studentName || "the student"}: ${alert.message}`;
  show(b, true);
  setTimeout(() => show(b, false), 30000);
  beep();
}

function beep() {
  try {
    const ctx = new AudioContext();
    [0, 0.35, 0.7].forEach((t) => {
      const o = ctx.createOscillator(); const g = ctx.createGain();
      o.frequency.value = 880; o.connect(g); g.connect(ctx.destination);
      g.gain.setValueAtTime(0.2, ctx.currentTime + t);
      o.start(ctx.currentTime + t); o.stop(ctx.currentTime + t + 0.2);
    });
  } catch { /* audio blocked until the user interacts with the page */ }
}

// ---------------------------------------------------------------- push notifications
async function setupNotifications(user, ask) {
  const status = $("notify-status");
  if (!(await isSupported())) { status.textContent = "This browser does not support push notifications."; return; }
  if (Notification.permission === "denied") { status.textContent = "Notifications are blocked in browser settings."; return; }
  if (Notification.permission !== "granted") {
    if (!ask) { status.textContent = "Turn on notifications so you get alerts even when this page is closed."; return; }
    if ((await Notification.requestPermission()) !== "granted") return;
  }
  try {
    const reg = await navigator.serviceWorker.register("firebase-messaging-sw.js");
    const messaging = getMessaging(app);
    const token = await getToken(messaging, { vapidKey: window.FIREBASE_VAPID_KEY, serviceWorkerRegistration: reg });
    await set(ref(db, `guardians/${user.uid}/fcmTokens/${token}`), true);
    status.textContent = "🔔 Notifications are on for this browser.";
    show($("enable-notify"), false);
    onMessage(messaging, (payload) => {
      const n = payload.notification || {};
      const b = $("banner");
      b.textContent = `${n.title || "MannMitra"}: ${n.body || ""}`;
      show(b, true);
      beep();
    });
  } catch (err) {
    status.textContent = `Could not enable notifications: ${err.message}`;
  }
}

$("enable-notify").addEventListener("click", () => auth.currentUser && setupNotifications(auth.currentUser, true));
