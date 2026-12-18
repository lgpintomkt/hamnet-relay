"use strict";
const $ = (s) => document.querySelector(s),
  video = $("video"),
  frames = $("#frames"),
  audio = $("audio");
const operator = document.documentElement?.dataset?.operator === "voice";
const tunnel = operator || location.protocol === "http:" &&
  !["localhost", "127.0.0.1"].includes(location.hostname);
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
  if (s.ws?.readyState === 1) s.ws.send(JSON.stringify(data));
}
function input(s, data) {
  if (s.input?.readyState === "open") s.input.send(JSON.stringify(data));
}
function lift(s) {
  if (s?.finger == null) return;
  input(s, { ...s.point, down: 0 });
  s.finger = null;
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
  if (s.sender) s.sender.replaceTrack(null).catch(() => {});
  $("#talk").setAttribute("aria-pressed", "false");
  $("#talk span").textContent = "Mic off";
}
function resumeStore(value) {
  try {
    if (value === null) sessionStorage.removeItem("webdv.resume");
    else if (value) sessionStorage.setItem("webdv.resume", value);
    return sessionStorage.getItem("webdv.resume");
  } catch { return null; }
}

function stop(s, msg = "", detach = false) {
  if (!s || !valid(s)) return;
  current = null;
  clearTimeout(s.retryTimer);
  clearTimeout(s.watch);
  if (!detach && s.resume) resumeStore(null);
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
  lift(s);
  releaseKeys(s);
  mute(s);
  s.voice?.close();
  if (!detach) send(s, { type: "stop" });
  s.pc?.close();
  s.ws?.close();
  video.srcObject = null;
  audio.srcObject = null;
  $("#talk").disabled = false;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  $("#idle").hidden = false;
  $("#loading").hidden = true;
  $("#live").hidden = true;
  $("#toast").hidden = true;
  document.body.classList.remove("waiting", "connected");
  $("#intro").textContent = msg
    ? "Connection interrupted."
    : "Station disconnected.";
  $("#error").textContent = msg;
  if (tunnel && !detach) window.refreshAccess?.();
}
function soundState() {
  const off = audio.paused || audio.muted;
  $("#sound span").textContent = off ? "Enable audio" : "Mute";
  $("#sound").setAttribute("aria-pressed", String(!off));
}
$("#sound").onclick = async () => {
  if (!audio.srcObject) {
    notice("No Android audio track yet.");
    return;
  }
  if (!audio.paused && !audio.muted) audio.muted = true;
  else {
    audio.muted = false;
    await audio.play().catch(() => notice("Allow audio in your browser."));
  }
  soundState();
};
audio.onplay = audio.onpause = soundState;
$("#volume").oninput = () => (audio.volume = Number($("#volume").value));
$("#volume").oninput();
function requestFrame(s) {
  if (!s.resume || !document.hidden) send(s, { type: "frame" });
}
async function drawScreen(s, blob) {
  const bitmap = await createImageBitmap(blob);
  try {
    if (!valid(s) || s.saving) return;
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

// Keep only the live reservation in this tab. Never replay OTP, input or mic.
function recover(key, until = Date.now() + 150000, delay = 0) {
  if (current || !key) return;
  const s = current = { resume: key, until, delay, keys: new Set(), progress: 0 };
  $("#idle").hidden = true;
  $("#loading").hidden = false;
  document.body.classList.add("waiting");
  progress(s, "Reconnecting to your Android session…", 30);
  const left = until - Date.now();
  if (left <= 0) return stop(s, "Reconnect timed out. Request a new session.");
  s.timeout = setTimeout(() => stop(s, "Reconnect timed out. Request a new session."), left);
  s.retryTimer = setTimeout(() => {
    if (!valid(s)) return;
    try {
      startSignal(s, null);
      s.watch = setTimeout(() => interrupted(s), 15000);
    } catch { interrupted(s); }
  }, delay);
}

function interrupted(s) {
  if (!valid(s)) return;
  if (!s.resume) return stop(s, "Connection lost. Check the station and try again.");
  stop(s, "", true);
  recover(s.resume, s.until, Math.min(5000, (s.delay || 500) * 2));
}

function watchdog(s) {
  clearTimeout(s.watch);
  if (!document.hidden)
    s.watch = setTimeout(() => interrupted(s), 30000);
}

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
  let path = "/resume-session";
  if (!s.resume) {
    const query = onboardingQuery();
    path = (code ? "/otp-session" : s.useProfile ? "/profile-session" : "/session") + query;
    if (!s.useProfile && s.canResume)
      path += (query ? "&" : "?") + "resume=1";
  }
  const ws = (s.ws = new WebSocket(
    (location.protocol === "https:" ? "wss://" : "ws://") + location.host + path,
  ));
  if (s.resume) ws.onopen = () => { if (valid(s)) ws.send(s.resume); };
  else if (code) ws.onopen = () => {
    ws.onopen = null;
    if (valid(s)) ws.send(code);
    code = null;
  };
  ws.onclose = () => interrupted(s);
  let queue = Promise.resolve();
  ws.onmessage = (e) => {
    queue = queue
      .then(async () => {
        if (!valid(s)) return;
        if (s.frames && s.resume) watchdog(s);
        if (s.saving && typeof e.data !== "string") return;
        if (s.frames && typeof e.data !== "string") {
          await drawScreen(s, e.data);
          return;
        }
        const m = JSON.parse(e.data);
        if (m.display === "png" && tunnel) {
          s.frames = true;
          if (m.resume) {
            s.rejoined = !!s.resume;
            s.resume = m.resume;
            clearTimeout(s.timeout);
            resumeStore(m.resume);
            s.until = s.delay = undefined;
            watchdog(s);
            if (document.hidden) send(s, {type: "visibility", hidden: true});
          }
          if (m.voice) window.startVoice(s, m.voice);
          else {
            s.noBridge = true;
            s.joinMic?.cancel();
            s.joinMic = null;
          }
          requestFrame(s);
        }
        if (m.unchanged && s.frames && !s.saving) requestFrame(s);
        if (m.keyboardOK === false) notice("Android could not enter that key or text.");
        if (m.pointerOK === false) notice("Tap failed. Try again.");
        if (m.saved === true) {
          stop(s);
          $("#intro").textContent = "Profile saved on the station.";
          return;
        }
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
        if (m.ready) peer(s);
        if (m.signal) await signal(s, m.signal);
      })
      .catch((e) => stop(s, e.message));
  };
}
function connect(mic, useProfile = false, code = null) {
  if (current) return mic?.cancel?.();
  const s = (current = { useProfile: useProfile === true, progress: 0, candidates: [], keys: new Set() });
  try { s.canResume = tunnel && !!window.sessionStorage; } catch {}
  if (mic?.cancel) s.joinMic = mic;
  $("#error").textContent = "";
  $("#idle").hidden = true;
  $("#loading").hidden = false;
  document.body.classList.add("waiting");
  progress(s, "Connecting to the station…", 8);
  s.timeout = setTimeout(
    () =>
      stop(s, "Timed out waiting for Android video. Check Cuttlefish and ADB."),
    s.useProfile ? 780000 : tunnel ? 455000 : 335000,
  );
  try {
    startSignal(s, code);
  } catch (e) {
    stop(s, e.message);
  }
}
$("#connect").onclick = connect;
$("#cancel").onclick = () => stop(current);
$("#end").onclick = () => {
  const s = current;
  if (!s?.useProfile || !s.active) return stop(s);
  mute(s);
  s.voice?.close();
  s.saving = true;
  s.active = false;
  if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
  document.body.classList.remove("connected");
  document.body.classList.add("waiting");
  $("#cancel").hidden = true;
  $("#live").hidden = true;
  $("#loading").hidden = false;
  $("#idle").hidden = true;
  progress(s, "Saving Android disk… Keep this tab open.", 95);
  s.timeout = setTimeout(() => stop(s, "Save confirmation timed out."), 390000);
  send(s, {type: "stop", save: true});
};
$("#back").onclick = () => send(current, { type: "back" });
$("#full").onclick = async () => {
  try {
    if (document.fullscreenElement) await document.exitFullscreen();
    else await $("#live").requestFullscreen();
  } catch {
    notice("Full screen is unavailable in this browser.");
  }
};
async function playVideo(s) {
  const stream = video.srcObject;
  try {
    await video.play();
  } catch (error) {
    if (!valid(s) || stream !== video.srcObject || s.playing) return;
    if (error.name === "NotAllowedError" || error.name === "AbortError") {
      $("#play").hidden = false;
      progress(s, "Select Start video to continue", 85);
    } else {
      stop(s, "Video playback failed (" + error.name + ").");
    }
  }
}
$("#play").onclick = () => {
  if (current?.video) playVideo(current);
};
function peer(s) {
  const pc = (s.pc = new RTCPeerConnection({ iceServers: [] }));
  progress(s, "Connecting audio and video", 75);
  s.input = pc.createDataChannel("input-channel");
  s.input.onopen = () => reveal(s);
  s.input.onclose = () => stop(s, "Touch connection closed.");
  pc.ondatachannel = (e) => {
    if (e.channel.label === "device-control") s.control = e.channel;
  };
  pc.onicecandidate = (e) => {
    if (e.candidate)
      send(s, { type: "ice-candidate", candidate: e.candidate.toJSON() });
  };
  pc.onconnectionstatechange = () => {
    if (!valid(s)) return;
    if (pc.connectionState === "failed")
      return stop(s, "WebRTC failed. Check Cuttlefish networking.");
    if (pc.connectionState === "disconnected") {
      lift(s);
      mute(s);
      clearTimeout(s.lost);
      s.lost = setTimeout(() => stop(s, "Media link lost."), 5000);
    }
    if (pc.connectionState === "connected") {
      clearTimeout(s.lost);
      progress(s, "Waiting for the first frame", 90);
      reveal(s);
    }
  };
  pc.ontrack = ({ track, streams }) => {
    if (!valid(s)) return;
    if (track.kind === "audio") {
      audio.srcObject = new MediaStream([track]);
      audio.muted = false;
      audio.play().catch(soundState);
    } else if (!s.video || streams[0]?.id === "display_0") {
      if (s.video === track) return;
      s.playing = false;
      s.video = track;
      s.label = streams[0]?.id?.startsWith("display_")
        ? streams[0].id
        : "display_0";
      video.onplaying = () => {
        $("#play").hidden = true;
        s.playing = true;
        reveal(s);
      };
      video.srcObject = new MediaStream([track]);
      playVideo(s);
    }
  };
  send(s, { type: "request-offer", ice_servers: [] });
}
async function reveal(s) {
  if (
    !valid(s) ||
    s.active ||
    !s.playing ||
    s.pc.connectionState !== "connected" ||
    s.input.readyState !== "open"
  )
    return;
  s.active = true;
  clearTimeout(s.timeout);
  progress(s, "Station ready", 100);
  document.body.classList.add("connected");
  $("#live").hidden = false;
  video.focus({ preventScroll: true });
  soundState();
  if (audio.paused) notice("Select Enable audio to hear the station.");
}
async function signal(s, m) {
  const pc = s.pc;
  if (m.type === "error") throw Error("Cuttlefish rejected the media session.");
  if (m.type === "ice-candidate") {
    const c =
      typeof m.candidate === "string"
        ? { candidate: m.candidate, sdpMid: m.mid, sdpMLineIndex: m.mLineIndex }
        : m.candidate;
    if (!pc.remoteDescription) s.candidates.push(c);
    else await pc.addIceCandidate(c);
  } else if (m.type === "offer" || m.type === "answer") {
    await pc.setRemoteDescription({ type: m.type, sdp: m.sdp });
    for (const c of s.candidates.splice(0)) await pc.addIceCandidate(c);
    if (m.type === "offer") {
      const answer = await pc.createAnswer();
      await pc.setLocalDescription(answer);
      send(s, answer);
    } else {
      clearTimeout(s.micTimer);
      $("#talk").disabled = false;
    }
  }
}
$("#talk").onclick = async () => {
  const s = current;
  if (!s?.active) return;
  if (s.track) {
    mute(s);
    return;
  }
  $("#talk").disabled = true;
  let track;
  try {
    [track] = (
      await navigator.mediaDevices.getUserMedia({ audio: true })
    ).getAudioTracks();
    if (!valid(s) || document.hidden) {
      track.stop();
      return;
    }
    s.track = track;
    track.onended = () => {
      if (valid(s) && s.track === track) mute(s);
    };
    if (s.sender) await s.sender.replaceTrack(track);
    else {
      s.sender = s.pc.addTrack(track);
      const offer = await s.pc.createOffer();
      await s.pc.setLocalDescription(offer);
      send(s, offer);
      s.micTimer = setTimeout(() => {
        if (valid(s) && s.pc.signalingState !== "stable")
          stop(s, "Android did not accept the microphone.");
      }, 15000);
    }
    if (valid(s) && s.track === track && !s.pausedMic) {
      $("#talk").setAttribute("aria-pressed", "true");
      $("#talk span").textContent = "Mic on";
      notice("Mic on. Switching tabs pauses it until you return.");
    }
  } catch (e) {
    track?.stop();
    if (valid(s)) {
      mute(s);
      notice("Microphone unavailable. Check site permissions.");
    }
  } finally {
    if (valid(s)) $("#talk").disabled = false;
  }
};
function touch(e) {
  const s = current;
  if (!s?.active || !video.videoWidth) return;
  const r = video.getBoundingClientRect();
  const k = Math.min(r.width / video.videoWidth, r.height / video.videoHeight);
  const x = (e.clientX - r.left - r.width / 2) / k + video.videoWidth / 2;
  const y = (e.clientY - r.top - r.height / 2) / k + video.videoHeight / 2;
  if (x < 0 || y < 0 || x >= video.videoWidth || y >= video.videoHeight)
    return lift(s);
  if (e.type === "pointerdown") {
    video.focus({ preventScroll: true });
    s.finger = e.pointerId;
    video.setPointerCapture(e.pointerId);
  }
  s.point = {
    type: "multi-touch",
    id: [1],
    x: [Math.floor(x)],
    y: [Math.floor(y)],
    down: 1,
    device_label: s.label,
  };
  input(s, s.point);
}
video.onpointerdown = (e) => {
  if (current?.finger == null && e.button === 0) touch(e);
};
video.onpointermove = (e) => {
  if (current?.finger === e.pointerId) touch(e);
};
video.onpointerup =
  video.onpointercancel =
  video.onlostpointercapture =
    (e) => {
      if (current?.finger === e.pointerId) lift(current);
    };
video.oncontextmenu = (e) => e.preventDefault();
window.onblur = () => {
  releaseFrame(current);
  lift(current);
  releaseKeys(current);
};
window.onpagehide = () => stop(current, "", !!current?.resume);
window.addEventListener("offline", () => {
  if (current?.resume && current.frames) interrupted(current);
});
document.onvisibilitychange = async () => {
  const s = current;
  if (!s) return;
  if (s.resume && s.frames) {
    send(s, { type: "visibility", hidden: document.hidden });
    watchdog(s);
    if (!document.hidden) send(s, {type: "frame"});
  }
  if (document.hidden) {
    releaseFrame(s);
    lift(s);
    releaseKeys(s);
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

function releaseKeys(s) {
  if (!s) return;
  for (const code of s.keys)
    input(s, { type: "keyboard", keycode: code, event_type: "keyup" });
  s.keys.clear();
}
video.onkeydown = video.onkeyup = (e) => {
  const s = current;
  if (
    !s?.active ||
    e.metaKey ||
    e.ctrlKey ||
    e.altKey ||
    ["Tab", "Escape"].includes(e.code)
  )
    return;
  e.preventDefault();
  if (e.type === "keydown") s.keys.add(e.code);
  else s.keys.delete(e.code);
  input(s, { type: "keyboard", keycode: e.code, event_type: e.type });
};
video.onblur = () => releaseKeys(current);
window.addEventListener("pageshow", (e) => {
  if (tunnel && e.persisted) recover(resumeStore());
  if (!tunnel && e.persisted && !current) connect();
});
if (tunnel) {
  $("#loading").hidden = true;
  $("#idle").hidden = false;
  $("#talk").hidden = true;
  $("#intro").textContent = "The station owner must approve each session.";
  $("#connect").firstChild.textContent = "Request session ";
  if (!operator) {
    $("#mic-options").hidden = false;
    $("#mic-options a").textContent = window.isSecureContext &&
      navigator.mediaDevices?.getUserMedia && window.AudioWorkletNode
      ? "Test microphone" : "Set up microphone";
  }
  window.stationAccess?.(connect);
  recover(resumeStore());
  $("#sound").hidden = true;
  $("#volume").hidden = true;
  $("#badge").textContent = "WebDV · Checking station";
  fetch("/health", { cache: "no-store" })
    .then((response) => response.json())
    .then((state) => {
      if (!state.approval_required) throw Error();
      $("#badge").textContent = state.busy
        ? "WebDV · Station busy"
        : state.guest_socket ? "WebDV · Online" : "WebDV · Unavailable";
    })
    .catch(() => { $("#badge").textContent = "WebDV · Health check failed"; });
} else {
  connect();
}
