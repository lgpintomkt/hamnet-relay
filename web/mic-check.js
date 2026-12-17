"use strict";
(() => {
  const meter = document.querySelector("meter");
  const button = document.querySelector("button");
  const result = text => { document.querySelector("#result").textContent = text; };
  const ready = window.isSecureContext && navigator.mediaDevices?.getUserMedia &&
    window.AudioWorkletNode && window.AudioContext && "audioWorklet" in AudioContext.prototype;
  if (!ready) {
    const set = (id, value) => { document.querySelector("#" + id).textContent = value; };
    document.querySelector("#setup").hidden = false;
    button.hidden = meter.hidden = true;
    const ua = navigator.userAgent;
    const ios = /iPhone|iPad|iPod/.test(ua) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
    result("Live microphone input is unavailable in this browser configuration.");
    if (ios) {
      set("method", "iPhone or iPad");
      set("steps", "You can still listen and control Android. For live microphone input, try desktop Firefox.");
    } else if (!window.isSecureContext && /Firefox\//.test(ua) && !/Android/.test(ua)) {
      document.querySelector("#caution").hidden = false;
      set("method", "Firefox desktop");
      set("steps", "Open about:config in a new tab. Find dom.securecontext.allowlist and add this hostname to the comma-separated list. Keep any existing entries.");
      set("setting", location.hostname);
      set("apply", "Restart Firefox and return to this page using the same hostname.");
    } else if (!window.isSecureContext && /Chrome\//.test(ua)) {
      document.querySelector("#caution").hidden = false;
      set("method", "Chromium browser");
      const flags = /Edg\//.test(ua) ? "edge://flags" : "chrome://flags";
      set("steps", "If available, open " + flags + "/#unsafely-treat-insecure-origin-as-secure and add only this station origin to the list.");
      set("setting", location.origin);
      set("apply", "Enable the setting, relaunch and return to this page. If unavailable, try desktop Firefox.");
    } else {
      set("method", "Browser support");
      set("steps", "Relay needs microphone capture and AudioWorklet. Try an up-to-date desktop Firefox profile with HAMNET access.");
    }
    return;
  }
  let active;
  function stop(message) {
    if (!active) return;
    clearTimeout(active.timer);
    active.stream?.getTracks().forEach(track => track.stop());
    active.pipe?.close();
    active.ctx.close();
    active = null;
    meter.value = 0;
    button.textContent = "Test microphone";
    result(message);
  }
  button.onclick = async () => {
    if (active) return stop("Stopped.");
    const ctx = new AudioContext();
    const test = active = {ctx};
    let peak = 0, count = 0;
    button.textContent = "Stop";
    try {
      await ctx.resume();
      await ctx.audioWorklet.addModule("/codec.js");
      if (test !== active) return;
      const stream = await navigator.mediaDevices.getUserMedia({audio: true});
      if (test !== active) return stream.getTracks().forEach(track => track.stop());
      test.stream = stream;
      test.pipe = window.voicePipe(ctx, ctx.destination, {
        readyState: 1, bufferedAmount: 0,
        send(data) {
          const samples = new Int8Array(data);
          meter.value = Math.max(...samples.map(Math.abs)) / 127;
          peak = Math.max(peak, meter.value);
          count++;
        },
      });
      test.pipe.capture(stream);
      result("Speak now…");
      test.timer = setTimeout(() => stop(!count ? "No audio frames received." :
        peak > 0.18 ? "Input detected. Microphone stopped." : "Very quiet. Check your selected microphone."), 5000);
    } catch (e) {
      if (test === active) stop("Check browser permission and audio input · " + e.name);
    }
  };
  document.onvisibilitychange = () => { if (document.hidden) stop("Stopped."); };
  window.onpagehide = () => stop("Stopped.");
})();
