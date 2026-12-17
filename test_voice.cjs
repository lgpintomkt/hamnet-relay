const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const code = name => fs.readFileSync("web/" + name + ".js", "utf8");

for (const sampleRate of [44100, 48000]) {
  test("capture 440 Hz at " + sampleRate + " into 25 voice packets per second", () => {
    const packets = [];
    let Capture;
    const context = {
      sampleRate, AudioWorkletProcessor: class {
        port = {postMessage: buffer => packets.push(new Int8Array(buffer.slice(0)))};
      },
      registerProcessor(name, ctor) { Capture = ctor; },
    };
    vm.runInNewContext(code("codec"), context);
    const processor = new Capture();
    const sine = t => Math.sin(2 * Math.PI * 440 * t) * 0.6;
    for (let i = 0; i < sampleRate; i += 128)
      processor.process([[Float32Array.from({length: Math.min(128, sampleRate - i)},
        (_, k) => sine((i + k) / sampleRate))]]);
    assert.equal(packets.length, 25);
    for (const packet of packets) assert.equal(packet.length, 320);
    const decoded = packets.flatMap(p => Array.from(p, context.expandSample));
    const error = decoded.reduce((sum, v, i) => sum + (v - sine((i + 0.5) / 8000)) ** 2, 0);
    assert.ok(Math.sqrt(error / 8000) < 0.03);
  });
}

test("mic requires an explicit click, pending permission cannot outlive voice", async () => {
  const elements = {}, sockets = [];
  let requested = 0, captured = 0, stopped = 0, resolve;
  const $ = id => elements[id] ||= {setAttribute() {}};
  const mediaDevices = {getUserMedia() {
    requested++;
    return new Promise(r => { resolve = () => r({getAudioTracks: () => [{stop() { stopped++; }}]}); });
  }};
  const window = { isSecureContext: true, voicePipe: () => ({
    gain: {gain: {}}, close() {}, capture() { captured++; },
  }) };
  const ctx = {
    window, navigator: {mediaDevices}, document: {}, location: {}, $, valid: () => true,
    AudioContext: class { async resume() {} close() {} audioWorklet = {async addModule() {}}; },
    WebSocket: class { constructor() { sockets.push(this); } send() {} close() {} },
    mute() {}, notice() {},
  };
  vm.runInNewContext(code("voice"), ctx);
  const s = {active: true};
  window.startVoice(s, "key");
  sockets[0].onmessage({data: "ready"});
  assert.equal(requested, 0);
  const pending = $("#talk").onclick();
  await new Promise(setImmediate);
  assert.equal(requested, 1);
  sockets[0].onclose();
  resolve();
  await pending;
  assert.equal(stopped, 1);
  assert.equal(captured, 0);
});

test("bridge negotiates a synthetic microphone without capturing station hardware", async () => {
  const elements = {}, sockets = [], messages = [];
  let refresh, capturePacket;
  const track = {stop() {}};
  const description = type => ({toJSON: () => ({type, sdp: "test"})});
  class Peer {
    constructor() { this.connectionState = "connected"; this.signalingState = "stable"; }
    createDataChannel() {}
    async setRemoteDescription(data) { this.remoteDescription = data; this.signalingState = "stable"; }
    async createOffer() { return description("offer"); }
    async createAnswer() { return description("answer"); }
    async setLocalDescription(data) {
      this.localDescription = data;
      if (data.toJSON().type === "offer") this.signalingState = "have-local-offer";
    }
    addTrack(t) { assert.equal(t, track); return this.sender = {}; }
    getTransceivers() { return [{sender: this.sender, currentDirection: "sendrecv"}]; }
    close() {}
  }
  vm.runInNewContext(code("bridge"), {
    document: {querySelector: id => elements[id] ||= {}},
    location: {host: "localhost:9443"}, RTCPeerConnection: Peer,
    window: {voicePipe: (ctx, out, link) => {
      capturePacket = data => link.send(data);
      return {close() {}, play() {}};
    }}, setTimeout() {}, setInterval(fn) {refresh = fn;}, clearInterval() {},
    Int8Array, TextEncoder,
    AudioContext: class {
      async resume() {} audioWorklet = {async addModule() {}};
      createMediaStreamDestination() {
        return {stream: {getAudioTracks: () => [track], getTracks: () => [track]}};
      }
    },
    WebSocket: class {
      constructor() { sockets.push(this); } readyState = 1;
      send(x) { if (typeof x === "string") messages.push(JSON.parse(x)); }
    },
  });
  await elements["#arm"].onclick();
  const socket = sockets[0];
  const receive = x => socket.onmessage({data: JSON.stringify(x)});
  socket.onopen();
  receive({start: "abc"});
  receive({session: "abc", signal: {type: "offer"}});
  await new Promise(setImmediate);
  assert.deepEqual(messages.map(x => x.signal.type), ["request-offer", "answer", "offer"]);
  receive({session: "abc", signal: {type: "answer"}});
  await new Promise(setImmediate);
  assert.equal(messages.at(-1).ready, true);
  socket.onmessage({data: new Int8Array(320).fill(-72).buffer});
  capturePacket(new Int8Array(320).fill(25).buffer);
  await refresh();
  assert.equal(elements["#operator-level"].value, 72);
  assert.equal(elements["#android-level"].value, 25);
  await refresh();
  assert.equal(elements["#operator-level"].value, 0);
  receive({end: "abc"});
  assert.equal(elements["#levels"].hidden, true);
  assert.match(elements["#state"].textContent, /Waiting/);
});
