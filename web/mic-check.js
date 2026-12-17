"use strict";
(() => {
  const meter = document.querySelector("meter");
  const button = document.querySelector("button");
  const result = text => { document.querySelector("#result").textContent = text; };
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
