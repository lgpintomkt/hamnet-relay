// Exercise the shipped scripts with a small DOM and controllable standby replies.
const vm = require("node:vm"), fs = require("node:fs"), assert = require("node:assert/strict");
const elements = new Map(), sockets = [];
const element = id => {
  if (!elements.has(id)) elements.set(id, {
    hidden:true, style:{}, checked:false, firstChild:{}, setAttribute(){},
    classList:{add(){},remove(){}}, focus(){}, getContext(){return {drawImage(){}}}
  });
  return elements.get(id);
};
let state = "preparing";
const context = vm.createContext({
  setTimeout(){}, clearTimeout(){}, setInterval(){}, clearInterval(){},
  AbortSignal, console, navigator:{}, location:{protocol:"http:",host:"localhost:9443"},
  document:{querySelector:element, getElementById:id=>element("#"+id),body:element("body"),
    addEventListener(){}, documentElement:{}},
  fetch: async path => ({ok:true,json:async()=>path==="/health"?{standby:state}:{enabled:false}}),
  WebSocket:class {
    constructor(url){ this.url=url; this.readyState=1; this.sent=[]; sockets.push(this); }
    send(data){ this.sent.push(data); }
    close(){this.readyState=3}
  },
  addEventListener(){}, createImageBitmap:async()=>({width:720,height:1348,close(){}})
});
context.window=context;
for(const name of ["access","voice","app"])
  vm.runInContext(fs.readFileSync(__dirname+"/web/"+name+".js","utf8"),context);
const tick=()=>new Promise(resolve=>setImmediate(resolve));
(async()=>{
  await tick();
  assert(element("#idle").hidden);
  assert.equal(sockets.length,0);
  state="ready";
  await context.checkStandby(); await tick();
  assert(!element("#idle").hidden);
  assert(!element("#setup-options").hidden);
  element("#connect").onclick();
  assert.equal(sockets.length,0);
  element("#licensed").checked=true;
  element("#connect").onclick();
  const ws=sockets[0];
  assert.equal(ws.url,"ws://localhost:9443/session?setup=exclude");
  ws.onmessage({data:JSON.stringify({display:"png",voice:"one-use"})});
  await tick();
  assert.equal(sockets[1].url,"ws://localhost:9443/voice");
  assert.deepEqual(JSON.parse(ws.sent[0]),{type:"frame"});
  ws.onmessage({data:{}});
  await tick();
  assert(!element("#frames").hidden);
  state="preparing";
  element("#end").onclick();
  await tick();
  assert(element("#idle").hidden);
  assert.equal(sockets.length,2);
  assert.equal(JSON.parse(ws.sent.at(-1)).type,"stop");
  console.log("Warm gate, licence, screen, voice and disconnect passed");
})().catch(err=>{console.error(err);process.exitCode=1});
