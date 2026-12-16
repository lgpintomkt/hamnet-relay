// Run with node --test test_client.cjs. No additional dependencies.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

function client(origin) {
  const elements = new Map(), sockets = [];
  function element(selector) {
    if (!elements.has(selector)) {
      elements.set(selector, {
        firstChild: {}, style: {}, setAttribute() {},
        classList: { add() {}, remove() {} },
      });
    }
    return elements.get(selector);
  }
  class WebSocket {
    constructor(url) {
      this.url = url;
      sockets.push(this);
    }
    close() { this.closed = true; }
    sent = [];
    readyState = 1;
    send(data) { this.sent.push(JSON.parse(data)); }
  }
  vm.runInNewContext(fs.readFileSync("web/app.js", "utf8"), {
    createImageBitmap: async () => ({width: 360, height: 720, close() {}}),
    location: new URL(origin), navigator: {}, WebSocket,
    document: { querySelector: element, querySelectorAll: () => [], body: element("body") },
    window: { addEventListener() {} }, setInterval() {}, setTimeout() {}, clearTimeout() {},
    fetch: async () => ({ json: async () => ({ approval_required: true, guest_socket: true }) }),
  });
  return { element, sockets };
}

test("HTTP visitors initiate a request and see approval before boot", async () => {
  const { element, sockets } = client("http://44.148.209.191");
  const tick = () => new Promise(resolve => setImmediate(resolve));
  await tick();
  assert.equal(sockets.length, 0);
  assert.match(element("#badge").textContent, /Online/);
  assert.equal(element("#talk").hidden, true);
  element("#connect").onclick();
  const ws = sockets[0];
  assert.equal(ws.url, "ws://44.148.209.191/session");
  ws.onmessage({ data: JSON.stringify({ approval: "0012345678" }) });
  await tick();
  assert.equal(element("#code").textContent, "0012345678");
  assert.equal(element("#approval").hidden, false);
  ws.onmessage({ data: JSON.stringify({ stage: "Booting" }) });
  await tick();
  assert.equal(element("#approval").hidden, true);
  element("#cancel").onclick();
  assert.equal(ws.closed, true);
});

test("localhost and HTTPS retain automatic connection", () => {
  assert.equal(client("http://localhost:9443").sockets[0].url, "ws://localhost:9443/session");
  assert.equal(client("https://relay.example.org").sockets[0].url, "wss://relay.example.org/session");
});

test("named station renders frames and maps taps inside the display", async () => {
  const { element, sockets } = client("http://cr7cke-2.wg.hamnet.cloud");
  const tick = () => new Promise(resolve => setImmediate(resolve));
  element("#connect").onclick();
  const ws = sockets[0];
  assert.equal(ws.url, "ws://cr7cke-2.wg.hamnet.cloud/session");
  const canvas = element("#frames");
  let draws = 0;
  canvas.getContext = () => ({ drawImage() { draws++; } });
  canvas.getBoundingClientRect = () => ({left: 0, top: 0, width: 800, height: 720});
  ws.onmessage({data: '{"display":"png"}'});
  await tick();
  assert.deepEqual(ws.sent, [{type: "frame"}]);
  ws.onmessage({data: {}});
  await tick();
  assert.equal(draws, 1);
  assert.equal(canvas.hidden, false);
  assert.equal(element("#live").hidden, false);
  assert.equal(ws.sent.length, 2);
  canvas.onclick({clientX: 10, clientY: 10});
  assert.equal(ws.sent.length, 2);
  canvas.onclick({clientX: 400, clientY: 360});
  assert.deepEqual(ws.sent[2], {type:"pointer", action:"tap", u:32768, v:32768});
  ws.onmessage({data:'{"unchanged":true}'});
  await tick();
  assert.deepEqual(ws.sent[3], {type:"frame"});
  element("#end").onclick();
  assert.equal(canvas.width, 0);
});
