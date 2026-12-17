"use strict";
(() => {
  const button = document.querySelector("#arm");
  const status = text => { document.querySelector("#state").textContent = text; };
  const automatic = location.hash === "#automatic";
  let ctx, socket, current, heartbeat;
  const node = id => document.querySelector("#" + id);
  function observe(s, side, data) {
    if (data.byteLength !== 320) return;
    const m = s.levels[side];
    m.count++;
    for (const sample of new Int8Array(data)) m.peak = Math.max(m.peak, Math.abs(sample));
  }
  async function refresh(s) {
    if (s !== current) return;
    const levels = {
      mic: s.levels.operator.count, micPeak: s.levels.operator.peak,
      output: s.levels.android.count, outputPeak: s.levels.android.peak,
    };
    if (automatic) send(s, {levels: {...levels, tx: s.tx || 0, rx: s.rx || 0}});
    for (const [side, m] of Object.entries(s.levels)) {
      node(side + "-level").value = m.peak;
      node(side + "-count").textContent = m.count + " packets · peak " + m.peak;
      m.peak = 0;
    }
    node("resume").hidden = ctx.state === "running";
    const line = "Audio " + ctx.state + " · WebRTC " + s.pc.connectionState;
    node("transport").textContent = line;
    if (!s.pc.getStats || s.readingStats) return;
    s.readingStats = true;
    try {
      const stats = await s.pc.getStats();
      if (s !== current) return;
      let sent = 0, received = 0;
      stats.forEach(r => {
        if ((r.kind || r.mediaType) !== "audio") return;
        if (r.type === "outbound-rtp") sent += r.packetsSent || 0;
        if (r.type === "inbound-rtp") received += r.packetsReceived || 0;
      });
      s.tx = sent; s.rx = received;
      node("transport").textContent = line + " · Audio packets to Android " + sent +
        " · from Android " + received;
    } catch { /* Some browsers limit stats. Packet meters still work. */ }
    finally { s.readingStats = false; }
  }
  node("resume").onclick = () => ctx?.resume().catch(() => status("Could not resume audio."));
  function end() {
    if (!current) return;
    clearInterval(current.timer);
    node("levels").hidden = true;
    if (current.sink) current.sink.srcObject = null;
    current.pipe.close();
    current.out.stream.getTracks().forEach(t => t.stop());
    current.pc.close();
    current = null;
  }
  function send(s, data) {
    if (current === s && socket.readyState === 1)
      socket.send(JSON.stringify({ session: s.key, ...data }));
  }
  function fail(s, reason) {
    if (current !== s) return;
    send(s, {failed: true});
    end();
    status("Audio failed · " + reason + ". Check the station and reconnect.");
  }
  function start(key) {
    end();
    status("Linking Android audio…");
    const pc = new RTCPeerConnection({iceServers: []});
    const out = ctx.createMediaStreamDestination();
    // Mark return packets with a session ID so delayed frames cannot cross guests.
    const pipe = window.voicePipe(ctx, out, {
      get readyState() { return socket?.readyState; },
      get bufferedAmount() { return socket?.bufferedAmount; },
      send(data) {
        if (current !== s) return;
        observe(s, "android", data);
        const frame = new Uint8Array(363);
        frame.set(new TextEncoder().encode(key));
        frame.set(new Uint8Array(data), 43);
        socket.send(frame);
      },
    });
    const s = current = {pc, pipe, out, key, pending: []};
    s.levels = {operator: {count:0, peak:0}, android: {count:0, peak:0}};
    node("levels").hidden = false;
    refresh(s);
    s.timer = setInterval(() => refresh(s), 750);
    s.channel = pc.createDataChannel("input-channel");
    pc.ontrack = ({track}) => {
      if (s !== current || track.kind !== "audio") return;
      const stream = new MediaStream([track]);
      // Keep remote WebRTC playout active for Web Audio without local monitoring.
      s.sink ||= document.createElement("audio");
      s.sink.muted = true;
      s.sink.srcObject = stream;
      s.sink.play().catch(() => {});
      pipe.capture(stream);
    };
    pc.onicecandidate = ({candidate}) => {
      if (candidate) send(s, {signal: {type: "ice-candidate", candidate: candidate.toJSON()}});
    };
    pc.onconnectionstatechange = () => {
      if (pc.connectionState === "failed") fail(s, "WebRTC connection");
      else if (pc.connectionState === "connected") check(s);
    };
    setTimeout(() => { if (!s.ready) fail(s, "WebRTC timed out"); }, 45000);
    send(s, {signal: {type: "request-offer", ice_servers: []}});
  }
  function check(s) {
    if (s !== current || s.ready || !s.sender || s.pc.connectionState !== "connected" ||
        s.pc.signalingState !== "stable") return;
    const tx = s.pc.getTransceivers().find(t => t.sender === s.sender);
    if (!["sendonly", "sendrecv"].includes(tx?.currentDirection))
      return fail(s, "Android rejected microphone");
    s.ready = true;
    send(s, {ready: true});
    status("Connected to Android · Audio bridge active");
  }
  async function signal(s, msg) {
    const {pc} = s;
    if (msg.type === "error") throw Error("Signaling error");
    if (msg.type === "ice-candidate") {
      const c = typeof msg.candidate === "string" ?
        {candidate: msg.candidate, sdpMid: msg.mid, sdpMLineIndex: msg.mLineIndex} : msg.candidate;
      if (pc.remoteDescription) await pc.addIceCandidate(c);
      else s.pending.push(c);
    } else if (msg.type === "offer" || msg.type === "answer") {
      await pc.setRemoteDescription({type: msg.type, sdp: msg.sdp});
      for (const c of s.pending.splice(0)) await pc.addIceCandidate(c);
      if (msg.type === "offer") {
        await pc.setLocalDescription(await pc.createAnswer());
        send(s, {signal: pc.localDescription.toJSON()});
        if (!s.sender) {
          s.sender = pc.addTrack(s.out.stream.getAudioTracks()[0], s.out.stream);
          await pc.setLocalDescription(await pc.createOffer());
          send(s, {signal: pc.localDescription.toJSON()});
        }
      }
      check(s);
    }
  }
  button.onclick = async () => {
    if (socket) return socket.close();
    button.disabled = true;
    try {
      ctx = new AudioContext();
      await ctx.resume();
      await ctx.audioWorklet.addModule("/codec.js");
      socket = new WebSocket("ws://" + location.host + "/bridge");
      socket.binaryType = "arraybuffer";
      socket.onopen = () => {
        if (automatic) {
          const beat = () => {
            if (socket?.readyState === 1 && ctx?.state === "running")
              socket.send(JSON.stringify({heartbeat: true}));
          };
          beat();
          heartbeat = setInterval(beat, 2000);
        }
        status("Ready · Waiting for a remote session");
        button.textContent = "Stop audio bridge";
        button.disabled = false;
      };
      let queue = Promise.resolve();
      socket.onmessage = ({data}) => {
        if (typeof data !== "string") {
          if (current) {
            observe(current, "operator", data);
            current.pipe.play(data);
          }
          return;
        }
        const m = JSON.parse(data);
        if (m.start) return start(m.start);
        if (m.end && current?.key === m.end) {
          end();
          status("Ready · Waiting for a remote session");
        }
        if (m.signal && current?.key === m.session) {
          const s = current;
          queue = queue.then(() => signal(s, m.signal)).catch(err => fail(s, err.message));
        }
      };
      socket.onclose = () => {
        clearInterval(heartbeat);
        if (automatic) setTimeout(() => location.reload(), 2000);
        end();
        ctx.close();
        socket = null;
        status("Bridge offline · Start again before connecting");
        button.textContent = "Start audio bridge";
        button.disabled = false;
      };
    } catch (e) {
      status(e.message);
      ctx?.close();
      button.disabled = false;
    }
  };
  if (automatic) button.onclick();
})();
