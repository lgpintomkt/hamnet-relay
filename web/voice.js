"use strict";
window.startVoice = function (s, key) {
  const socket = new WebSocket("ws://" + location.host + "/voice");
  const talk = $("#talk"), sound = $("#sound");
  let ctx, pipe, ready = false, muted = true, loading, pending = false;
  socket.binaryType = "arraybuffer";
  socket.onopen = () => socket.send(key);
  socket.onmessage = ({ data }) => {
    if (!valid(s)) return;
    if (data === "ready") {
      ready = true;
      sound.hidden = false;
      $("#sound span").textContent = "Enable audio";
      talk.hidden = !window.isSecureContext || !navigator.mediaDevices?.getUserMedia;
    } else if (!muted && data instanceof ArrayBuffer) pipe?.play(data);
  };
  function update() {
    if (pipe) pipe.gain.gain.value = muted ? 0 : Number($("#volume").value);
    $("#sound span").textContent = muted ? "Enable audio" : "Mute";
    sound.setAttribute("aria-pressed", String(!muted));
  }
  async function enable() {
    if (!ctx) {
      ctx = new AudioContext();
      pipe = window.voicePipe(ctx, ctx.destination, socket);
    }
    await ctx.resume();
    muted = false;
    update();
  }
  sound.onclick = async () => {
    if (!ready) return;
    if (!muted) {
      muted = true;
      update();
    } else {
      try { await enable(); } catch { notice("Allow playback and retry."); }
    }
  };
  $("#volume").oninput = update;
  talk.onclick = async () => {
    if (s.track) return mute(s);
    if (!ready || !s.active || pending || !valid(s)) return;
    pending = talk.disabled = true;
    let track;
    try {
      await enable();
      loading ||= ctx.audioWorklet.addModule("/codec.js");
      await loading;
      if (!ready || !valid(s) || document.hidden) return;
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      [track] = stream.getAudioTracks();
      if (!ready || !valid(s) || document.hidden) return track.stop();
      pipe.capture(stream);
      s.track = track;
      track.onended = () => { if (s.track === track) mute(s); };
      talk.setAttribute("aria-pressed", "true");
      $("#talk span").textContent = "Mic on";
      notice("Microphone shared. Hold QSO One’s PTT to talk.");
    } catch (e) {
      track?.stop();
      if (valid(s)) notice("Microphone unavailable · " + e.name);
    } finally {
      pending = false;
      if (valid(s)) talk.disabled = false;
    }
  };
  function close() {
    ready = false;
    pipe?.close();
    pipe = null;
    ctx?.close();
    ctx = null;
    socket.onclose = null;
    socket.close();
    sound.hidden = talk.hidden = true;
  }
  socket.onclose = () => {
    if (!valid(s)) return;
    mute(s);
    close();
    notice("Audio link closed. Reconnect to restore audio.");
  };
  s.voice = { close, mute: () => pipe?.mute() };
};
