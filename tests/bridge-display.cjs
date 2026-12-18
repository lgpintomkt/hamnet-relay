// Run with node --test tests/bridge-display.cjs. No guest or microphone required.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

test("bridge only samples fresh video for the current operator", async () => {
  let pc, socket, tick, encode;
  const elements = {}, sent = [];
  const video = {
    videoWidth: 720, videoHeight: 1348, readyState: 2,
    requestVideoFrameCallback(cb) { tick = cb; }, play: async () => {},
  };
  const canvas = {
    getContext: () => ({drawImage() {}}),
    toBlob(cb, type) { assert.equal(type, "image/jpeg"); encode = cb; },
  };
  const env = {
    document: {
      querySelector: id => elements[id] ||= {},
      createElement: tag => tag === "video" ? video : canvas,
    },
    location: {hash: ""}, Blob, performance, TextEncoder,
    setInterval() {}, clearInterval() {}, setTimeout() {},
    AudioContext: class {
      audioWorklet = {addModule: async () => {}};
      async resume() {}
      createMediaStreamDestination() { return {stream: {getTracks: () => []}}; }
    },
    window: {voicePipe: () => ({close() {}})},
    MediaStream: class {},
    WebSocket: class {
      constructor() { socket = this; }
      readyState = 1;
      bufferedAmount = 0;
      send(data) { sent.push(data instanceof Blob ? data : JSON.parse(data)); }
    },
    RTCPeerConnection: class {
      constructor() { pc = this; }
      createDataChannel() {}
      close() {}
    },
  };
  vm.runInNewContext(fs.readFileSync("web/bridge.js", "utf8"), env);
  await elements["#arm"].onclick();
  const msg = m => socket.onmessage({data: JSON.stringify(m)});
  msg({start: "abc", display: "balanced"});
  pc.ontrack({track: {kind: "video", readyState: "live"}});
  tick();
  assert.equal(sent.at(-1).video, true);
  const pull = {pull: "00" + "ab".repeat(16), width: 540, quality: 0.76};
  msg({...pull, session: "old"});
  assert.equal(encode, undefined);
  msg({...pull, session: "abc"});
  assert.deepEqual([canvas.width, canvas.height], [540, 1011]);
  const jpeg = new Blob(["payload"], {type: "image/jpeg"});
  encode(jpeg);
  await new Promise(setImmediate);
  const result = Buffer.from(await sent.at(-1).arrayBuffer());
  assert.equal(result.subarray(0, 17).toString("hex"), pull.pull);
  assert.equal(result.subarray(17).toString(), "payload");
  video.readyState = 0;
  msg({...pull, session: "abc"});
  assert.equal(sent.at(-1).size, 17);
  video.readyState = 2;
  msg({...pull, session: "abc"});
  const count = sent.length;
  msg({end: "abc"});
  encode(jpeg);
  await new Promise(setImmediate);
  assert.equal(sent.length, count);
});
