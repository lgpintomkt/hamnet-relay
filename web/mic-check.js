"use strict";
(() => {
  const ua = navigator.userAgent;
  const ios = /iPhone|iPad|iPod/.test(ua) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const remote = location.protocol === "http:" &&
    !["localhost", "127.0.0.1"].includes(location.hostname);
  const android = /Android/.test(ua);
  const firefox = /Firefox\//.test(ua);
  const chromium = /Chrome\/|Edg\//.test(ua);
  const ready = window.isSecureContext && navigator.mediaDevices?.getUserMedia &&
    window.AudioWorkletNode && window.AudioContext && "audioWorklet" in AudioContext.prototype;
  const node = id => document.querySelector("#" + id);
  const set = (id, value) => { node(id).textContent = value; };
  const inDialog = document.currentScript?.hasAttribute("data-install");
  const guide = node("setup");
  guide.hidden = !remote && (inDialog || !!ready);
  guide.open = !ready && !inDialog;
  set("guide-label", window.isSecureContext ? "Review browser settings" : "Set up this browser");
  const recommendation =
    "We recommend Firefox on desktop and Firefox Nightly on Android. " +
    "Both offer the same dom.securecontext.allowlist preference in about:config. " +
    "Standard Firefox for Android does not expose about:config.";
  if (ios) {
    set("method", "iPhone or iPad");
    if (remote) {
      set("method", "iPhone or iPad · Experimental setup");
      set("steps", [
        "Safari blocks microphone access on this HTTP address. You can still listen. Adding this page to the Home Screen alone won’t enable the microphone.",
        "This workaround hasn’t been tested on iOS. Use a trusted HAMNET connection. A local proxy does not encrypt HTTP traffic.",
        "1. Connect to HAMNET over RF or VPN.",
        "2. On this device, configure a trusted HTTP reverse proxy with WebSocket support. Bind it only to 127.0.0.1:8080 and forward to " + location.origin + " (port " + (location.port || "80") + ").",
        "3. Keep the proxy running. In Safari, open this local address:"
      ].join("\n\n"));
      set("setting", "http://localhost:8080");
      set("apply", "4. Use this same address each time. You may need fresh browser approval and OTP enrollment. If you see HTTP 403 or cannot connect, ask the station operator to check proxy support for the station’s Host and Origin checks.");
      set("verify", "5. Open Microphone setup, tap Test microphone and allow access. Speak for five seconds and check the meter. If access was denied, check Microphone in Safari’s Website Settings.");
      set("undo", "6. Return to Relay, connect, enable your microphone and hold QSO One’s PTT to talk. Disconnect before stopping the proxy.");
    } else {
      set("steps", "Check Microphone in Safari’s Website Settings. Allow access, reload Relay and try Test microphone again.");
    }
  } else if (remote && (firefox || chromium)) {
    node("caution").hidden = false;
    const firefoxName = android ? "Firefox Nightly for Android" : "Firefox desktop";
    set("method", firefox ? firefoxName : "Chromium browser");
    if (firefox) {
      set("steps", "1. In " + firefoxName + ", open a new tab and enter about:config. Accept the warning if prompted.\n2. Search for dom.securecontext.allowlist. Edit the existing string, keeping any other entries. Add a comma if the list already contains a hostname.\n3. Append only this hostname, without http:// or a trailing slash.");
      set("setting", location.hostname);
      set("apply", "4. Save with the checkmark. Restart Firefox and reopen this station using that hostname.");
      set("undo", "To undo, remove only this hostname from dom.securecontext.allowlist and restart Firefox.");
    } else {
      const flags = /Edg\//.test(ua) ? "edge://flags" : "chrome://flags";
      set("steps", "1. In a new tab type " + flags + "/#unsafely-treat-insecure-origin-as-secure\n2. Find “Insecure origins treated as secure”. If missing, this browser may not support the exception.\n3. Keep existing entries and add only this origin, separated by a comma.");
      set("setting", location.origin);
      set("apply", "4. Choose Enabled and relaunch the browser. Reopen this station.");
      set("undo", "To undo, remove this origin from the flag. Restore Default if the list is empty, then relaunch.");
    }
    set("verify", "5. For voice, open Microphone setup and choose Test microphone. Allow access when asked. For installation, choose Install app in Relay. The browser decides whether to offer installation.");
  } else {
    set("method", "Browser support");
    set("steps", "Relay needs microphone capture and AudioWorklet. Use a browser with HAMNET access.");
  }
  if (!ios) {
    set("steps", recommendation + "\n\n" + node("steps").textContent);
  }
  if (inDialog) return;
  const meter = document.querySelector("meter");
  const button = document.querySelector("button");
  const result = text => set("result", text);
  if (!ready) {
    button.hidden = meter.hidden = true;
    result(window.isSecureContext ? "The browser trusts this page but an audio feature is missing." :
      "This browser has not enabled microphone access for this station.");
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
