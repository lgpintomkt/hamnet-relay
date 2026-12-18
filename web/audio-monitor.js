"use strict";
(() => {
  if (location.hash === "#automatic") return;
  const node = id => document.getElementById(id);
  const phases = {
    offline: "Automatic bridge offline · Checking again…",
    waiting: "Ready · Waiting for a HAMNET session",
    starting_android: "Operator connected · Starting Android",
    local_session: "Local session · Audio goes directly to the local browser",
    signaling: "Android ready · Contacting Cuttlefish",
    negotiating: "Connecting WebRTC audio",
    connected: "Connected to Android",
    signaling_failed: "Cuttlefish signaling failed · Check backend logs and reconnect",
    webrtc_failed: "WebRTC audio failed · Check the station network and reconnect",
    reconnect: "Audio was unavailable at startup · Reconnect the operator",
  };
  async function poll() {
    try {
      const response = await fetch("/audio-status", {cache: "no-store"});
      if (!response.ok) throw Error();
      const state = await response.json();
      if (!state.automatic) {
        node("arm").hidden = false;
        node("state").textContent = "Start before the operator connects. Keep this tab open.";
        return;
      }
      const m = state.levels;
      node("state").textContent = phases[state.phase] + (state.phase === "connected"
        ? (state.operator ? " · Operator audio linked" : " · Waiting for operator audio") : "");
      node("levels").hidden = m.mic === undefined;
      if (!node("levels").hidden) {
        node("operator-level").value = m.micPeak;
        node("android-level").value = m.outputPeak;
        node("operator-count").textContent = m.mic + " packets · peak " + m.micPeak;
        node("android-count").textContent = m.output + " packets · peak " + m.outputPeak;
        const d = state.display;
        node("transport").textContent = "WebRTC packets to Android " + m.tx + " · from Android " + m.rx +
          " · video decoded " + (m.decoded || 0) +
          (d?.samples ? " · " + d.source + " " + d.captureMs + " ms · " + d.frames +
            "/" + d.samples + " sent · " + Math.round(d.bytes / 1024) + " KiB · misses " + d.misses : "");
      }
    } catch {
      node("levels").hidden = true;
      node("state").textContent = "Station unavailable · Retrying…";
    }
    setTimeout(poll, 750);
  }
  poll();
})();
