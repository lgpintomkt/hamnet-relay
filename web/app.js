"use strict";
const $ = (s) => document.querySelector(s),
  video = $("video"),
  frames = $("#frames"),
  audio = $("audio");
const operator = document.documentElement?.dataset?.operator === "voice";
let current, toastTimer;
function clock() {
  $("time").textContent = new Date().toISOString().slice(11, 19) + " UTC";
}
clock();
setInterval(clock, 1000);
if (!operator && "serviceWorker" in navigator)
  navigator.serviceWorker.register("/sw.js").catch(() => {});
function valid(s) {
  return current === s;
}
function progress(s, msg, pct) {
  if (!valid(s)) return;
  s.progress = Math.max(s.progress || 0, pct);
  $(".meter div").style.width = s.progress + "%";
  $("#phase").textContent = msg;
}
function notice(msg) {
  clearTimeout(toastTimer);
  $("#toast").hidden = false;
  $("#toast").textContent = msg;
  toastTimer = setTimeout(() => ($("#toast").hidden = true), 4200);
}
function send(s, data) {
  if (s?.ws?.readyState === 1) s.ws.send(JSON.stringify(data));
}
function mute(s) {
  if (!s) return;
  s.pausedMic = null;
  releaseFrame(s);
  s.joinMic?.cancel();
  s.joinMic = null;
  s.voice?.mute();
  s.track?.stop();
  s.track = null;
  $("#talk").setAttribute("aria-pressed", "false");
  $("#talk span").textContent = "Mic off";
}
function stop(s, msg = "") {
  if (!s || !valid(s)) return;
  current = null;
  clearTimeout(s.retryTimer);
  clearTimeout(s.watch);
  clearTimeout(s.typingTimer);
  s.typing = "";
  softKeys.value = "";
  keyboardButton.hidden = true;
  frames.hidden = true;
  frames.width = 0;
  $("#play").hidden = true;
  $("#cancel").hidden = false;
  $("#approval").hidden = true;
  clearTimeout(s.timeout);
  clearTimeout(s.lost);
  clearTimeout(s.micTimer);
  mute(s);
  s.voice?.close();
  send(s, { type: "stop" });
  s.ws?.close();
  video.srcObject = null;
  audio.srcObject = null;
  $("#talk").disabled = false;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  $("#idle").hidden = true;
  $("#loading").hidden = false;
  $("#live").hidden = true;
  $("#toast").hidden = true;
  document.body.classList.remove("waiting", "connected");
  $("#intro").textContent = msg
    ? "Connection interrupted."
    : "Station disconnected.";
  $("#error").textContent = msg;
  checkStandby();
}
function requestFrame(s) {
  if (!document.hidden) send(s, { type: "frame" });
}
async function drawScreen(s, blob) {
  const bitmap = await createImageBitmap(blob);
  try {
    if (!valid(s)) return;
    if (frames.width !== bitmap.width || frames.height !== bitmap.height) {
      frames.width = bitmap.width;
      frames.height = bitmap.height;
    }
    frames.getContext("2d").drawImage(bitmap, 0, 0);
    if (!s.active) {
      clearTimeout(s.timeout);
      s.active = true;
      video.hidden = true;
      frames.hidden = false;
      frames.style.cursor = "grab";
      document.body.classList.add("connected");
      $("#live").hidden = false;
      keyboardButton.hidden = false;
      frames.focus?.({preventScroll: true});
      s.voice?.activate();
      if (s.rejoined && s.voice) notice("Session restored. Enable audio and mic when ready.");
      if (s.noBridge) notice("Station audio bridge offline. Ask the owner to start it and reconnect.");
    }
    requestFrame(s);
  } finally {
    bitmap.close();
  }
}

function framePoint(e, clamp = false) {
  const r = frames.getBoundingClientRect();
  const scale = Math.min(r.width / frames.width, r.height / frames.height);
  if (!Number.isFinite(scale) || scale <= 0) return;
  const x = (e.clientX - r.left - r.width / 2) / (scale * frames.width) + 0.5;
  const y = (e.clientY - r.top - r.height / 2) / (scale * frames.height) + 0.5;
  if (!clamp && (x < 0 || x >= 1 || y < 0 || y >= 1)) return;
  const unit = n => Math.max(0, Math.min(65535, Math.floor(n * 65536)));
  return {u: unit(x), v: unit(y)};
}
frames.onpointerdown = e => {
  const s = current;
  if (!s?.frames || !s.active || e.button !== 0 || s.frameFinger != null) return;
  const point = framePoint(e);
  if (!point) return;
  e.preventDefault();
  flushTyping(s);
  frames.focus({preventScroll: true});
  frames.setPointerCapture(e.pointerId);
  s.frameFinger = e.pointerId;
  s.lastPoint = s.originPoint = point;
  s.originX = e.clientX;
  s.originY = e.clientY;
  s.nextMove = 0;
  s.gesture = "pending";
  frames.style.cursor = "grabbing";
  // A moving finger gets one Android swipe. A stationary press must stay
  // down until release for PTT, long presses and live dragging.
  s.pressTimer = setTimeout(() => {
    if (!valid(s) || s.gesture !== "pending" || s.frameFinger == null) return;
    s.gesture = "hold";
    s.hold = setInterval(() => send(s, {type: "hold"}), 1000);
    send(s, {type: "pointer", action: "down", ...point});
  }, 160);
};
function moveFrame(e, final) {
  const s = current;
  if (!s || s.frameFinger !== e.pointerId) return;
  const point = framePoint(e, true);
  if (!point || (s.lastPoint.u === point.u && s.lastPoint.v === point.v)) return;
  if (s.gesture !== "hold") {
    if (Math.hypot(e.clientX - s.originX, e.clientY - s.originY) >= 6) {
      clearTimeout(s.pressTimer);
      s.gesture = "swipe";
    }
    s.lastPoint = point;
    return;
  }
  const now = performance.now();
  if (!final && (now < s.nextMove || s.ws.bufferedAmount > 8192)) return;
  s.nextMove = now + 120;
  s.lastPoint = point;
  send(s, {type: "pointer", action: "move", ...point});
}
frames.onpointermove = e => moveFrame(e, false);
function releaseFrame(s, action = "cancel") {
  if (s?.frameFinger == null) return;
  clearTimeout(s.pressTimer);
  clearInterval(s.hold);
  s.frameFinger = null;
  frames.style.cursor = "grab";
  const gesture = s.gesture;
  s.gesture = null;
  if (gesture === "hold") send(s, {type: "pointer", action});
  else if (action === "up" && gesture === "swipe")
    send(s, {type: "pointer", action: "swipe", ...s.originPoint,
      endU: s.lastPoint.u, endV: s.lastPoint.v});
  else if (action === "up") send(s, {type: "pointer", action: "tap", ...s.originPoint});
}
frames.onpointerup = frames.onpointercancel = frames.onlostpointercapture = e => {
  if (!current || current.frameFinger !== e.pointerId) return;
  if (e.type === "pointerup") moveFrame(e, true);
  releaseFrame(current, e.type === "pointerup" ? "up" : "cancel");
};
frames.onwheel = e => {
  const s = current;
  if (!s?.frames || !s.active || e.ctrlKey || s.frameFinger != null) return;
  const point = framePoint(e);
  if (!point) return;
  e.preventDefault();
  const now = performance.now();
  if (now < s.nextWheel) return;
  const dx = e.deltaX || (e.shiftKey ? e.deltaY : 0);
  const dy = e.shiftKey ? 0 : e.deltaY;
  if (!dx && !dy) return;
  s.nextWheel = now + 350;
  const horizontal = Math.abs(dx) > Math.abs(dy);
  const offset = Math.sign(horizontal ? dx : dy) * 9500;
  const center = Math.max(10500, Math.min(55000, horizontal ? point.u : point.v));
  flushTyping(s);
  send(s, {type: "pointer", action: "swipe", ...point, endU: point.u, endV: point.v,
    ...(horizontal ? {u: center + offset, endU: center - offset}
                   : {v: center + offset, endV: center - offset})});
};
frames.oncontextmenu = e => e.preventDefault();

// The HAMNET canvas has no WebRTC input channel. Forward only intentional
// typing on the focused display or the on-demand mobile input.
const softKeys = $("#soft-keys"), keyboardButton = $("#keyboard-button");
function flushTyping(s) {
  if (!s?.typing) return;
  clearTimeout(s.typingTimer);
  const text = s.typing;
  s.typing = "";
  if (valid(s) && s.active) send(s, {type: "keyboard", text});
}
function typeText(text) {
  const s = current;
  if (!s?.frames || !s.active || !text) return;
  if (text.length > 128 || /[^ -~]/.test(text)) {
    notice("Use the Android keyboard for accented characters. Paste up to 128 printable ASCII characters.");
    return;
  }
  if ((s.typing || "").length + text.length > 128) flushTyping(s);
  s.typing = (s.typing || "") + text;
  if (s.typing.length === text.length)
    s.typingTimer = setTimeout(() => flushTyping(s), 65);
}
function sendKey(key) {
  if (!current?.frames || !current.active) return;
  flushTyping(current);
  send(current, {type: "keyboard", key});
}
function keyboardEvent(e) {
  if (!current?.frames || !current.active || e.isComposing || e.key === "Process") return;
  const altGr = e.getModifierState?.("AltGraph");
  if ((e.ctrlKey || e.metaKey) && !altGr && e.key.toLowerCase() === "a") {
    e.preventDefault();
    return sendKey("SelectAll");
  }
  if ((e.ctrlKey || e.metaKey || e.altKey) && !altGr) return;
  if (["Enter", "Backspace", "Delete", "Tab", "Escape", "ArrowUp", "ArrowDown",
       "ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
    e.preventDefault();
    sendKey(e.key === "Tab" && e.shiftKey ? "Previous" : e.key);
  } else if (e.currentTarget !== softKeys && e.key.length === 1) {
    e.preventDefault();
    typeText(e.key);
  }
}
frames.onkeydown = softKeys.onkeydown = keyboardEvent;
frames.onpaste = softKeys.onpaste = e => {
  if (!current?.frames || !current.active || !e.clipboardData) return;
  e.preventDefault();
  typeText(e.clipboardData.getData("text/plain"));
};
frames.onblur = () => flushTyping(current);
function resetSoftKeys() {
  // A placeholder keeps mobile Backspace available in an otherwise empty field.
  softKeys.value = " ";
  softKeys.setSelectionRange?.(1, 1);
}
keyboardButton.onclick = () => {
  if (!current?.frames || !current.active) return;
  resetSoftKeys();
  softKeys.focus();
};
softKeys.oninput = e => {
  if (e.isComposing) return;
  if (e.inputType === "deleteContentBackward") sendKey("Backspace");
  else if (e.inputType === "deleteContentForward") sendKey("Delete");
  else if (e.inputType === "insertLineBreak") sendKey("Enter");
  else typeText(e.data || softKeys.value.slice(1));
  resetSoftKeys();
};
softKeys.onblur = () => {
  softKeys.value = "";
  flushTyping(current);
};

function onboardingQuery() {
  const panel = $("#setup-options");
  if (!panel || panel.hidden) return "";
  const license = $("#licensed"), privacy = $("#include-diag");
  const choice = license.checked ? (privacy.checked ? "include" : "exclude") : "";
  const login = $("#auto-use");
  if ($("#qso-otp")) $("#qso-otp").value = "";
  if (login) login.checked = false;
  license.checked = privacy.checked = false;
  license.onchange?.();
  return choice ? "?setup=" + choice : "";
}

function startSignal(s, code) {
  const path = (code ? "/otp-session" : "/session") + onboardingQuery();
  const ws = (s.ws = new WebSocket(
    (location.protocol === "https:" ? "wss://" : "ws://") + location.host + path,
  ));
  if (code) ws.onopen = () => {
    ws.onopen = null;
    if (valid(s)) ws.send(code);
    code = null;
  };
  ws.onclose = () => stop(s, "Session closed. Check station readiness.");
  let queue = Promise.resolve();
  ws.onmessage = (e) => {
    queue = queue
      .then(async () => {
        if (!valid(s)) return;
        if (s.frames && typeof e.data !== "string") {
          await drawScreen(s, e.data);
          return;
        }
        const m = JSON.parse(e.data);
        if (m.display === "png" && !m.voice) throw Error("Station audio bridge unavailable.");
        if (m.display === "png" && m.voice) {
          s.frames = true;
          window.startVoice(s, m.voice);
          requestFrame(s);
        }
        if (m.unchanged && s.frames) requestFrame(s);
        if (m.keyboardOK === false) notice("Android could not enter that key or text.");
        if (m.pointerOK === false) notice("Tap failed. Try again.");
        if (m.error) throw Error(m.error);
        if (m.approval) {
          $("#code").textContent = m.approval;
          $("#approval").hidden = false;
          progress(s, "Waiting for station approval", 15);
        }
        if (m.stage) {
          $("#approval").hidden = true;
          progress(s, m.stage, Math.min(70, s.progress + 12));
        }
      })
      .catch((e) => stop(s, e.message));
  };
}
function connect(mic, useProfile = false, code = null) {
  if (current) return mic?.cancel?.();
  if (!available || !$("#licensed").checked) {
    mic?.cancel?.();
    $("#error").textContent = "Wait for the station and confirm your amateur radio licence.";
    return;
  }
  available = false;
  clearTimeout(poll);
  const s = (current = { progress: 0 });
  if (mic?.cancel) s.joinMic = mic;
  $("#error").textContent = "";
  $("#idle").hidden = true;
  $("#loading").hidden = false;
  document.body.classList.add("waiting");
  progress(s, "Connecting to the station…", 8);
  s.timeout = setTimeout(
    () =>
      stop(s, "Timed out waiting for Android video. Check station readiness."),
    455000,
  );
  try {
    startSignal(s, code);
  } catch (e) {
    stop(s, e.message);
  }
}
$("#connect").onclick = connect;
$("#cancel").onclick = () => stop(current);
$("#end").onclick = () => stop(current);
$("#back").onclick = () => send(current, { type: "back" });
$("#full").onclick = async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await $("#live").requestFullscreen();
  } catch {
    notice("Full screen is unavailable in this browser.");
  }
};
window.onblur = () => releaseFrame(current);
window.onpagehide = () => stop(current);
window.addEventListener("offline", () => stop(current, "Connection lost."));
document.onvisibilitychange = async () => {
  const s = current;
  if (!s) return;
  if (s.frames) {
    send(s, { type: "visibility", hidden: document.hidden });

    if (!document.hidden) send(s, {type: "frame"});
  }
  if (document.hidden) {
    releaseFrame(s);
    const track = s.track;
    if (!s.active || !track || track.readyState !== "live" ||
        (!track.enabled && s.pausedMic?.track !== track)) return mute(s);
    // Keep the existing grant and sender. Invalidate any earlier resume attempt.
    track.enabled = false;
    s.pausedMic = { track };
    $("#talk").setAttribute("aria-pressed", "false");
    $("#talk span").textContent = "Mic paused";
    return;
  }
  const pause = s.pausedMic;
  if (!pause) return;
  const { track } = pause;
  const pending = () => valid(s) && s.pausedMic === pause &&
    s.track === track && !document.hidden;
  let timer;
  try {
    if (s.voice) await Promise.race([
      s.voice.resume(),
      new Promise((_, reject) => { timer = setTimeout(reject, 3000); }),
    ]);
    if (!pending()) return;
    if (!s.active || track.readyState !== "live" || track.muted)
      throw Error("Mic unavailable");
    s.pausedMic = null;
    track.enabled = true;
    $("#talk").setAttribute("aria-pressed", "true");
    $("#talk span").textContent = "Mic on";
    notice("Mic resumed. Hold QSO One’s PTT to talk.");
  } catch {
    if (pending()) {
      mute(s);
      notice("Mic off. Tap the mic button to reconnect.");
    }
  } finally {
    clearTimeout(timer);
  }
};


let poll, available = false, initialized = false;
async function checkStandby() {
  clearTimeout(poll);
  if (current) return;
  let state = "offline";
  try {
    const response = await fetch("/health", {cache: "no-store", signal: AbortSignal.timeout(7000)});
    if (response.ok) state = (await response.json()).standby;
  } catch {}
  if (current) return;
  const show = state === "ready";
  $("#idle").hidden = !show;
  $("#loading").hidden = show;
  $("#cancel").hidden = !show;
  $("#approval").hidden = true;
  $("#badge").textContent = "WebDV · " + (show ? "Ready" : state);
  if (!show) {
    $("#phase").textContent = ({
      occupied: "Station in use. Waiting for the next guest…",
      offline: "Waiting for QSO One Headless…",
      upgrade: "Station needs QSO One Headless 0.9.3 or later.",
      disabled: "Station standby is disabled.",
    })[state] || "Preparing a clean QSO One session…";
  } else if (!available) {
    if (!initialized) {
      initialized = true;
      window.stationAccess(connect);
    } else window.refreshAccess();
  }
  available = show;
  poll = setTimeout(checkStandby, show ? 5000 : 2000);
}
$("#talk").hidden = $("#sound").hidden = true;
$("#mic-options").hidden = false;
$("#cancel").hidden = true;
window.addEventListener("pageshow", e => { if (e.persisted) checkStandby(); });
checkStandby();
