// Student's phone: sends the phone's GPS position to the MannMitra device while this page is open.
import { initializeApp } from "https://www.gstatic.com/firebasejs/10.12.2/firebase-app.js";
import {
  getAuth, onAuthStateChanged, signInWithEmailAndPassword, createUserWithEmailAndPassword, signOut,
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-auth.js";
import {
  getDatabase, ref, onValue, set, remove, serverTimestamp,
} from "https://www.gstatic.com/firebasejs/10.12.2/firebase-database.js";

const $ = (id) => document.getElementById(id);
const show = (el, on = true) => el.classList.toggle("hidden", !on);
const MIN_GAP_MS = 15 * 1000;  // at most one update per 15 s while moving
const REFRESH_MS = 60 * 1000;  // a fresh fix every minute, also when standing still
const GPS = { enableHighAccuracy: true, maximumAge: 0, timeout: 30000 };

const app = initializeApp(window.FIREBASE_CONFIG);
const auth = getAuth(app);
const db = getDatabase(app);

let deviceId = null;
let stopDeviceWatch = null;
let watchId = null;
let timer = null;
let wakeLock = null;
let lastSent = 0;

// ---------------------------------------------------------------- sign in
let signUpMode = false;
$("toggle-mode").addEventListener("click", (e) => {
  e.preventDefault();
  signUpMode = !signUpMode;
  $("auth-submit").textContent = signUpMode ? "Create account" : "Sign in";
  $("toggle-mode").textContent = signUpMode ? "Already have an account? Sign in" : "New here? Create an account";
});

$("auth-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("auth-error").textContent = "";
  const signIn = signUpMode ? createUserWithEmailAndPassword : signInWithEmailAndPassword;
  try {
    await signIn(auth, $("email").value.trim(), $("password").value);
  } catch (err) {
    $("auth-error").textContent = err.message.replace("Firebase: ", "");
  }
});

$("logout").addEventListener("click", async () => {
  await stopSharing();
  await signOut(auth);
});

onAuthStateChanged(auth, (user) => {
  if (stopDeviceWatch) { stopDeviceWatch(); stopDeviceWatch = null; }
  halt();
  deviceId = null;
  show($("loading-view"), false);
  show($("logout"), !!user);
  show($("auth-view"), !user);
  show($("app-view"), !!user);
  if (!user) return;
  $("link-cmd").textContent = `python -m mannmitra link-student ${user.email}`;
  stopDeviceWatch = onValue(ref(db, `students/${user.uid}/deviceId`), (snap) => {
    deviceId = snap.val();
    if (!deviceId) halt();
    show($("no-device"), !deviceId);
    show($("share-card"), !!deviceId);
  });
});

// ---------------------------------------------------------------- sharing
const sharing = () => watchId !== null;

function render(message) {
  $("state").textContent = sharing() ? "Sharing" : "Off";
  $("state").className = `pill ${sharing() ? "ok" : "off"}`;
  $("toggle").textContent = sharing() ? "Stop sharing" : "📍 Share my location";
  $("toggle").classList.toggle("ghost", sharing());
  $("status").textContent = message;
}

async function send(position) {
  if (!sharing() || !deviceId || Date.now() - lastSent < MIN_GAP_MS) return;
  const previous = lastSent;
  lastSent = Date.now();
  const { latitude, longitude, accuracy } = position.coords;
  try {
    await set(ref(db, `phoneLocations/${deviceId}`), {
      lat: Number(latitude.toFixed(6)), lng: Number(longitude.toFixed(6)),
      accuracy: Math.round(accuracy), time: serverTimestamp(),
    });
    if (!sharing()) return;
    $("share-error").textContent = "";
    render(`Last sent at ${new Date().toLocaleTimeString()}, accurate to about ${Math.round(accuracy)} m.`);
  } catch (err) {
    lastSent = previous;
    $("share-error").textContent = `Could not send your location: ${err.message}`;
  }
}

function failed(err) {
  if (err.code === err.PERMISSION_DENIED) {
    halt();
    $("share-error").textContent = "Location is blocked. Allow location for this site in your browser settings, then try again.";
  } else {
    $("share-error").textContent = "Your phone can't find its location yet. Turn on location (GPS) or move near a window.";
  }
}

async function keepScreenOn() {
  try { wakeLock = await navigator.wakeLock.request("screen"); } catch { /* not supported: the user keeps it on */ }
}

function startSharing() {
  $("share-error").textContent = "";
  if (!navigator.geolocation) { $("share-error").textContent = "This browser cannot read your location."; return; }
  lastSent = 0;
  watchId = navigator.geolocation.watchPosition(send, failed, GPS);
  timer = setInterval(() => navigator.geolocation.getCurrentPosition(send, failed, GPS), REFRESH_MS);
  keepScreenOn();
  render("Finding your location…");
}

function halt() {
  if (watchId !== null) navigator.geolocation.clearWatch(watchId);
  clearInterval(timer);
  watchId = null;
  if (wakeLock) { wakeLock.release().catch(() => {}); wakeLock = null; }
  render("Your location is not being shared with your MannMitra.");
}

async function stopSharing() {
  halt();
  if (!deviceId) return;
  try {
    await remove(ref(db, `phoneLocations/${deviceId}`));
  } catch (err) {
    $("share-error").textContent = `Stopped, but the last location could not be deleted: ${err.message}`;
  }
}

$("toggle").addEventListener("click", () => (sharing() ? stopSharing() : startSharing()));

// Coming back to the page: the screen lock is released by the phone, and a new fix is due.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" || !sharing()) return;
  keepScreenOn();
  navigator.geolocation.getCurrentPosition(send, failed, GPS);
});
