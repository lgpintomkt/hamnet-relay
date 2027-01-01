// Run with node --test test_client.cjs. No additional dependencies.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

function client(origin, sessionStorage) {
  const window = {sessionStorage, addEventListener() {}, stationAccess(){}, refreshAccess(){},
    startVoice(s) { s.voice = { activate(){}, close(){}, mute(){} }; }};
  const elements = new Map(), sockets = [], timers = [];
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
    send(data) { this.sent.push(this.url.endsWith("/resume-session") && !this.sent.length ? data : JSON.parse(data)); }
  }
  const document = { querySelector: element, querySelectorAll: () => [], body: element("body") };
  vm.runInNewContext(fs.readFileSync("web/app.js", "utf8"), {
    createImageBitmap: async () => ({width: 360, height: 720, close() {}}),
    location: new URL(origin), navigator: {}, WebSocket,
    document,
    window, sessionStorage, performance, AbortSignal, clearInterval() {}, setInterval() {}, setTimeout(fn, ms) { timers.push({fn, ms}); }, clearTimeout() {},
    fetch: async () => ({ok:true, json: async () => ({ approval_required: true, standby:"ready" }) }),
  });
  return { element, sockets, timers, window, document };
}

test("HTTP visitors initiate a request and see approval before boot", async () => {
  const { element, sockets } = client("http://44.148.209.191");
  const tick = () => new Promise(resolve => setImmediate(resolve));
  await tick();
  assert.equal(sockets.length, 0);
  assert.match(element("#badge").textContent, /Ready/);
  assert.equal(element("#talk").hidden, true);
  await tick();
  element("#licensed").checked = true;
  element("#connect").onclick();
  const ws = sockets[0];
  assert.equal(ws.url, "ws://44.148.209.191/session?setup=exclude");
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

test("localhost and HTTPS require a new licence confirmation", async () => {
  for (const [origin, scheme] of [["http://localhost:9443","ws:"], ["https://relay.example.org","wss:"]]) {
    const {element,sockets} = client(origin);
    await new Promise(setImmediate);
    element("#connect").onclick();
    assert.equal(sockets.length, 0);
    element("#licensed").checked = true;
    element("#connect").onclick();
    assert.equal(sockets[0].url, scheme+"//"+new URL(origin).host+"/session?setup=exclude");
    assert.equal(element("#licensed").checked, false);
  }
});

test("named station renders frames and maps taps inside the display", async () => {
  const { element, sockets, timers } = client("http://cr7cke-2.wg.hamnet.cloud");
  const tick = () => new Promise(resolve => setImmediate(resolve));
  await tick();
  element("#licensed").checked = true;
  element("#connect").onclick();
  const ws = sockets[0];
  assert.equal(ws.url, "ws://cr7cke-2.wg.hamnet.cloud/session?setup=exclude");
  const canvas = element("#frames");
  let draws = 0;
  canvas.getContext = () => ({ drawImage() { draws++; } });
  canvas.getBoundingClientRect = () => ({left: 0, top: 0, width: 800, height: 720});
  ws.onmessage({data: '{"display":"png","voice":"test"}'});
  await tick();
  assert.deepEqual(ws.sent, [{type: "frame"}]);
  ws.onmessage({data: {}});
  await tick();
  assert.equal(draws, 1);
  assert.equal(canvas.hidden, false);
  assert.equal(element("#live").hidden, false);
  assert.equal(ws.sent.length, 2);
  canvas.focus = canvas.setPointerCapture = () => {};
  const point = {pointerId:1, button:0, clientX:400, clientY:360, preventDefault() {}};
  canvas.onpointerdown({...point, clientX:10});
  assert.equal(ws.sent.length, 2);
  canvas.onpointerdown(point);
  canvas.onpointermove({...point, clientX:450, clientY:280});
  canvas.onpointerup({...point, type:"pointerup", clientX:900});
  assert.deepEqual(ws.sent[2], {type:"pointer", action:"swipe", u:32768, v:32768,
    endU:65535, endV:32768});
  canvas.onpointerdown(point);
  canvas.onpointerup({...point, type:"pointerup", clientY:180});
  assert.equal(ws.sent[3].endV, 16384);
  canvas.onpointerdown(point);
  canvas.onpointercancel({...point, type:"pointercancel"});
  assert.equal(ws.sent.length, 4);
  canvas.onpointerdown(point);
  canvas.onpointerup({...point,type:"pointerup"});
  assert.equal(ws.sent[4].action, "tap");
  canvas.onpointerdown(point);
  timers.filter(t => t.ms === 160).at(-1).fn();
  canvas.onpointermove({...point, clientX:450, clientY:280});
  canvas.onpointerup({...point, type:"pointerup", clientX:900});
  assert.deepEqual(ws.sent[5], {type:"pointer", action:"down", u:32768, v:32768});
  assert.ok(ws.sent[6].u > 32768 && ws.sent[6].v < 32768);
  assert.equal(ws.sent[7].u, 65535);
  assert.equal(ws.sent[8].action, "up");
  canvas.onwheel({...point, deltaY:50, shiftKey:true});
  assert.ok(ws.sent[9].endU < ws.sent[9].u);
  ws.onmessage({data:'{"unchanged":true}'});
  await tick();
  assert.deepEqual(ws.sent[10], {type:"frame"});
  element("#end").onclick();
  assert.equal(canvas.width, 0);
});

test("HAMNET keyboard forwards layout characters before navigation and handles mobile input", async () => {
  const { element, sockets } = client("http://cr7cke-2.wg.hamnet.cloud");
  const tick = () => new Promise(resolve => setImmediate(resolve));
  const canvas = element("#frames"), soft = element("#soft-keys");
  canvas.getContext = () => ({drawImage() {}});
  let focus = 0;
  canvas.focus = () => focus++;
  soft.focus = () => focus++;
  const key = (key, options = {}) => canvas.onkeydown({key, preventDefault() {}, ...options});
  key("z");
  await tick();
  element("#licensed").checked = true;
  element("#connect").onclick();
  const ws = sockets[0];
  ws.onmessage({data: '{"display":"png","voice":"test"}'});
  await tick();
  ws.onmessage({data: {}});
  await tick();
  assert.equal(focus, 1);
  ws.sent.length = 0;
  key("r", {ctrlKey: true});
  key("Shift");
  key("A");
  key("@", {ctrlKey:true, altKey:true, getModifierState: () => true});
  key(" ");
  key("Enter");
  key("Tab", {shiftKey:true});
  key("ArrowLeft");
  element("#keyboard-button").onclick();
  assert.equal(focus, 2);
  soft.oninput({data:"x",inputType:"insertText"});
  soft.oninput({inputType:"deleteContentBackward"});
  canvas.onpaste({clipboardData: {getData: () => "CR7CKE-2"}, preventDefault() {}});
  canvas.onblur();
  assert.deepEqual(ws.sent, [
    {type:"keyboard",text:"A@ "}, {type:"keyboard",key:"Enter"},
    {type:"keyboard",key:"Previous"}, {type:"keyboard",key:"ArrowLeft"},
    {type:"keyboard",text:"x"}, {type:"keyboard",key:"Backspace"},
    {type:"keyboard",text:"CR7CKE-2"},
  ]);
  element("#end").onclick();
  key("x");
  assert.equal(element("#keyboard-button").hidden, true);
  assert.equal(ws.sent.at(-1).type, "stop");
});

test("page exit releases the lease and never replays input after refresh", async () => {
  const values = new Map(), storage = {
    getItem: k => values.get(k), setItem: (k,v) => values.set(k,v), removeItem: k => values.delete(k),
  };
  const host = "http://44.148.209.191";
  const first = client(host, storage);
  await new Promise(setImmediate);
  first.element("#licensed").checked = true;
  first.element("#connect").onclick();
  const ws = first.sockets[0];
  ws.onmessage({data: '{"display":"png","voice":"test"}'});
  await new Promise(setImmediate);
  first.window.onpagehide();
  assert.ok(ws.closed);
  assert.deepEqual(ws.sent, [{type:"frame"}, {type:"stop"}]);
  const next = client(host, storage);
  await new Promise(setImmediate);
  assert.equal(next.sockets.length, 0);
  assert.equal(values.size, 0);
});

test("hidden tab pauses frame requests and keeps its display socket", async () => {
  const values = new Map();
  const storage = {getItem: k => values.get(k), setItem: (k,v) => values.set(k,v)};
  const page = client("http://44.148.209.191", storage);
  await new Promise(setImmediate);
  page.element("#licensed").checked = true;
  page.element("#connect").onclick();
  const ws = page.sockets[0];
  ws.onmessage({data: '{"display":"png","voice":"test"}'});
  await new Promise(setImmediate);
  page.document.hidden = true;
  await page.document.onvisibilitychange();
  ws.onmessage({data: '{"unchanged":true}'});
  await new Promise(setImmediate);
  assert.deepEqual(ws.sent, [{type:"frame"}, {type:"visibility",hidden:true}]);
  page.document.hidden = false;
  await page.document.onvisibilitychange();
  assert.deepEqual(ws.sent.slice(-2), [{type:"visibility",hidden:false}, {type:"frame"}]);
  assert.ok(!ws.closed);
});
