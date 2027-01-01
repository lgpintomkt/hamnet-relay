const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const tick = () => new Promise(resolve => setImmediate(resolve));

async function setup({checked = true, status = "approved", delayed, deny} = {}) {
  const elements = {}, sockets = [], events = {}, calls = [];
  const node = id => elements[id] ||= {
    firstChild: {}, style: {}, classList: {add(){}, remove(){}, toggle(){}},
    replaceChildren(){}, setAttribute(){}, focus(){}, getContext: () => ({drawImage(){}}),
  };
  node("share-mic").checked = checked;
  const document = {
    hidden: false, body: node("body"), getElementById: node,
    querySelector: id => node(id.replace(/^#/, "")),
    addEventListener(name, fn) { (events[name] ||= new Set()).add(fn); },
    removeEventListener(name, fn) { events[name]?.delete(fn); },
  };
  const window = {isSecureContext: true, addEventListener(){}, removeEventListener(){},
    AudioWorkletNode: class {}, voicePipe: () => ({
      gain: {gain: {}}, close(){}, mute(){}, capture() { calls.push("capture"); },
    }),
  };
  window.AudioContext = class {
    get audioWorklet() { return {async addModule(){}}; }
    async resume() {}
    close() { calls.push("close"); }
  };
  const track = {enabled: true, stop(){calls.push("stop");}};
  const stream = {getTracks: () => [track], getAudioTracks: () => [track]};
  let grant;
  const navigator = {mediaDevices: {async getUserMedia() {
    calls.push("ask");
    if (deny) throw {name:"NotAllowedError"};
    if (delayed) await new Promise(resolve => { grant = resolve; });
    return stream;
  }}};
  const ctx = vm.createContext({window, document, navigator, AudioContext: window.AudioContext,
    AbortSignal, location: new URL("http://cr7cke-2.wg.hamnet.cloud"), performance,
    WebSocket: class {
      constructor() { sockets.push(this); }
      send() {} close() {}
    },
    createImageBitmap: async () => ({width: 360, height: 720, close(){}}),
    setInterval(){}, setTimeout(){}, clearTimeout(){},
    fetch: async url => ({ok:true, json: async () => url === "/health" ?
      {approval_required: true, standby:"ready"} : {enabled:true, status, station:{name:"Relay"}}}),
  });
  for (const name of ["access","voice","app"])
    vm.runInContext(fs.readFileSync("web/" + name + ".js","utf8"),ctx);
  await tick();
  node("licensed").checked = true;
  return {node, sockets, track, calls, grant: () => grant(), setStatus: v => status = v,
    hide() {
      document.hidden = true;
      document.onvisibilitychange();
      for (const fn of events.visibilitychange) fn();
    },
    async display(voice = "key") {
      sockets[0].onmessage({data:JSON.stringify({display:"png", voice})});
      await tick();
    },
    async frame() { sockets[0].onmessage({data:{}}); await tick(); },
    async ready() { sockets[1].onmessage({data:"ready"}); await tick(); },
  };
}

for (const first of ["ready", "frame"]) {
  test("approved Connect waits for both voice and video, " + first + " first", async () => {
    const ui = await setup();
    assert.equal(ui.node("join-mic").hidden, false);
    assert.deepEqual(ui.calls, []);
    const start = ui.node("connect").onclick();
    assert.deepEqual(ui.calls, ["ask"]);
    await start;
    await ui.display();
    await ui[first]();
    assert.equal(ui.track.enabled, false);
    assert.deepEqual(ui.calls, ["ask"]);
    await ui[first === "ready" ? "frame" : "ready"]();
    assert.deepEqual(ui.calls, ["ask", "capture"]);
    assert.equal(ui.track.enabled, true);
    assert.equal(ui.node("talk span").textContent, "Mic on");
    ui.hide();
    assert.equal(ui.node("talk span").textContent, "Mic off");
    assert.ok(ui.calls.includes("stop"));
  });
}
test("no prompt for access requests or unchecked connections", async () => {
  for (const opts of [{status:"new"}, {checked:false}]) {
    const ui = await setup(opts);
    await ui.node("connect").onclick();
    assert.deepEqual(ui.calls, []);
  }
});
test("revoked approval and absent bridge release the mic", async () => {
  for (const revoked of [true,false]) {
    const ui = await setup();
    if (revoked) ui.setStatus("new");
    await ui.node("connect").onclick();
    if (!revoked) await ui.display(null);
    assert.deepEqual(ui.calls, ["ask", "stop", "close"]);
  }
});
test("late permission never starts sharing after hiding or disconnecting", async () => {
  for (const action of ["hide","cancel"]) {
    const ui = await setup({delayed:true});
    await ui.node("connect").onclick();
    await ui.display(); await ui.frame(); await ui.ready();
    if (action === "hide") ui.hide();
    else ui.node("cancel").onclick();
    ui.grant(); await tick();
    assert.ok(ui.calls.includes("stop"));
    assert.ok(!ui.calls.includes("capture"));
  }
});
test("denied mic leaves display connected and permits a retry", async () => {
  const ui = await setup({deny:true});
  await ui.node("connect").onclick();
  await ui.display(); await ui.frame(); await ui.ready();
  assert.equal(ui.node("live").hidden, false);
  assert.equal(ui.node("talk span").textContent, "Mic off");
  assert.match(ui.node("toast").textContent, /site permissions/);
  await ui.node("talk").onclick();
  assert.deepEqual(ui.calls, ["ask","ask"]);
});
