const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const code = name => fs.readFileSync("web/" + name + ".js", "utf8");

test("automatic worker arms, heartbeats while running and reloads after losing the backend", async () => {
  let socket, ctx, beat, retry, reload = false;
  const elements = {}, sent = [];
  vm.runInNewContext(code("bridge"), {
    document: {querySelector: id => elements[id] ||= {}},
    location: {host: "127.0.0.1:9443", hash:"#automatic", reload(){reload=true;}},
    WebSocket: class {
      constructor(url) { this.url = url; socket = this; }
      readyState = 1;
      send(text) {sent.push(JSON.parse(text));}
    },
    AudioContext: class {
      constructor(){ctx=this;}
      async resume(){this.state="running";}
      audioWorklet = {async addModule(){}};
      close(){}
    },
    setInterval(fn){beat=fn; return 1;}, clearInterval(){beat=null;},
    setTimeout(fn){retry=fn;},
  });
  await new Promise(setImmediate);
  assert.equal(socket.url,"ws://127.0.0.1:9443/bridge");
  socket.onopen();
  beat();
  assert.deepEqual(sent,[{heartbeat:true},{heartbeat:true}]);
  ctx.state="suspended";
  beat();
  assert.equal(sent.length,2);
  socket.onclose();
  assert.equal(beat,null);
  retry();
  assert.ok(reload);
});

test("station monitor never arms another bridge and shows boot, audio and failure", async () => {
  const elements = {};
  let poll;
  const state = {automatic:true, phase:"starting_android", levels:{}};
  vm.runInNewContext(code("audio-monitor"), {
    document:{getElementById:id=>elements[id] ||= {hidden:true}},
    location:{hash:""}, setTimeout(fn){poll=fn;},
    fetch:async ()=>({ok:true,json:async()=>state}),
  });
  await new Promise(setImmediate);
  assert.match(elements.state.textContent,/Starting Android/);
  state.phase="connected";
  state.operator=true;
  state.levels={mic:11,micPeak:42,output:12,outputPeak:23,rx:10,tx:14};
  await poll();
  assert.equal(elements["operator-level"].value,42);
  assert.equal(elements["android-level"].value,23);
  assert.equal(elements.arm,undefined);
  state.phase="signaling_failed";
  await poll();
  assert.match(elements.state.textContent,/signaling failed/);
  state.automatic=false;
  await poll();
  assert.equal(elements.arm.hidden,false);
});
