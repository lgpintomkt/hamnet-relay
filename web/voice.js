"use strict";
window.canShareMic = () => !!(window.isSecureContext && navigator.mediaDevices?.getUserMedia &&
  window.AudioContext && window.AudioWorkletNode && "audioWorklet" in AudioContext.prototype);

// Start permission and unlock audio on the approved operator's Connect click.
// Nothing is connected to the voice socket while Android is starting.
window.prepareMic = function () {
  if (document.hidden) return;
  let ctx, stream, cancelled = false;
  function hide() { if (document.hidden) cancel(); }
  function detach() {
    document.removeEventListener("visibilitychange", hide);
    window.removeEventListener("pagehide", cancel);
  }
  function cancel() {
    if (cancelled) return;
    cancelled = true;
    detach();
    stream?.getTracks().forEach(t => t.stop());
    ctx?.close();
    ctx = null;
  }
  document.addEventListener("visibilitychange", hide);
  window.addEventListener("pagehide", cancel);
  const result = (async () => {
    try {
      ctx = new AudioContext();
      ctx.resume().catch(() => {});
      const input = await navigator.mediaDevices.getUserMedia({audio: true});
      if (cancelled || document.hidden) {
        input.getTracks().forEach(t => t.stop());
        cancel();
        return;
      }
      stream = input;
      for (const track of input.getAudioTracks()) track.enabled = false;
      return {stream};
    } catch (error) {
      return {error};
    }
  })();
  return {
    result, cancel,
    get cancelled() { return cancelled; },
    takeContext() {
      const audio = ctx;
      ctx = null;
      return audio;
    },
    release() { stream = null; detach(); },
  };
};

window.startVoice = function (s, key) {
  const socket = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/voice");
  const talk = $("#talk"), sound = $("#sound");
  let ctx = s.joinMic?.takeContext(), pipe, ready = false, muted = true, loading, pending;
  let attempted = false;
  socket.binaryType = "arraybuffer";
  socket.onopen = () => socket.send(key);
  socket.onmessage = ({ data }) => {
    if (!valid(s)) return;
    if (data === "ready") {
      ready = true;
      sound.hidden = false;
      $("#sound span").textContent = "Enable audio";
      talk.hidden = !window.isSecureContext || !navigator.mediaDevices?.getUserMedia;
      activate();
    } else if (!muted && data instanceof ArrayBuffer) pipe?.play(data);
  };
  function update() {
    if (pipe) pipe.gain.gain.value = muted ? 0 : Number($("#volume").value);
    $("#sound span").textContent = muted ? "Enable audio" : "Mute";
    sound.setAttribute("aria-pressed", String(!muted));
  }
  async function enable() {
    ctx ||= new AudioContext();
    pipe ||= window.voicePipe(ctx, ctx.destination, socket);
    const audio = ctx;
    await audio.resume();
    if (ctx !== audio || !valid(s) || !ready) return;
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
  function activate() {
    if (attempted || !ready || !s.active || !valid(s) || document.hidden) return;
    attempted = true;
    if (s.joinMic && !s.joinMic.cancelled) share(s.joinMic);
  }
  talk.onclick = () => {
    if (s.track || pending) return mute(s);
    return share();
  };
  async function share(join) {
    if (!ready || !s.active || pending || !valid(s) || document.hidden) return;
    const token = pending = {};
    const live = () => pending === token && ready && valid(s) && !document.hidden;
    $("#talk span").textContent = "Cancel mic";
    let track;
    try {
      let stream;
      if (join) {
        const result = await join.result;
        if (!live() || join.cancelled || !result) return;
        if (result.error) throw result.error;
        stream = result.stream;
      }
      await enable();
      if (!live()) return;
      loading ||= ctx.audioWorklet.addModule("/codec.js").catch(error => {
        loading = null;
        throw error;
      });
      await loading;
      if (!live()) return;
      stream ||= await navigator.mediaDevices.getUserMedia({ audio: true });
      [track] = stream.getAudioTracks();
      if (!live()) return track?.stop();
      if (!track || track.readyState === "ended") throw Error("Input ended");
      track.enabled = true;
      pipe.capture(stream);
      s.track = track;
      join?.release();
      track.onended = () => { if (s.track === track) mute(s); };
      talk.setAttribute("aria-pressed", "true");
      $("#talk span").textContent = "Mic on";
      notice("Mic on. Switching tabs pauses it until you return.");
    } catch (e) {
      track?.stop();
      if (live()) {
        pipe?.mute();
        notice(e.name === "NotAllowedError"
          ? "Allow microphone access in site permissions, then select Mic off to retry."
          : "Microphone unavailable · " + e.name + ". Select Mic off to retry.");
      }
    } finally {
      if (join && s.joinMic === join) {
        s.joinMic = null;
        join.cancel();
      }
      if (pending === token) {
        pending = null;
        if (valid(s) && !s.track) $("#talk span").textContent = "Mic off";
      }
    }
  }
  function close() {
    ready = false;
    pending = null;
    s.joinMic?.cancel();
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
  s.voice = {
    close, activate,
    async resume() {
      if (ctx?.state !== "running") await ctx.resume();
      if (!ready || ctx?.state !== "running") throw Error("Voice unavailable");
    },
    mute: () => { pending = null; pipe?.mute(); },
  };
};
