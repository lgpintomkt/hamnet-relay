const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
test("onboarding choices require licence confirmation and consumed once", () => {
  const app = fs.readFileSync("web/app.js", "utf8");
  const nodes = {"#setup-options": {hidden:false}, "#licensed": {}, "#include-diag": {}};
  const query = vm.runInNewContext(app.slice(app.indexOf("function onboardingQuery()"),
    app.indexOf("function startSignal(s, code)")) + "onboardingQuery", {$: id => nodes[id]});
  for (const [yes, privacy, queryString] of [[false,false,""], [true,false,"?setup=exclude"],
      [false,true,""], [true,true,"?setup=include"]]) {
    nodes["#licensed"].checked = yes;
    nodes["#include-diag"].checked = privacy;
    assert.equal(query(),queryString);
    assert.equal(query(),"");
  }
});
test("OTP goes in the first websocket frame, never in the URL or manual flow", () => {
  const app = fs.readFileSync("web/app.js", "utf8");
  const nodes = {"#setup-options": {}, "#licensed": {checked:true}, "#include-diag": {},
    "#auto-use": {checked:true}, "#qso-otp": {value:"123456"}};
  const calls = [];
  class WebSocket {
    constructor(url) { this.url=url; }
    send(text) { calls.push(text); }
  }
  const start = vm.runInNewContext(app.slice(app.indexOf("function onboardingQuery()"),
    app.indexOf("function connect(mic")) + "startSignal", {$: id => nodes[id], WebSocket,
      location:{host:"test", protocol:"http:"}, valid:()=>true});
  const session={};
  start(session,"123456");
  assert.equal(session.ws.url,"ws://test/otp-session?setup=exclude");
  assert.equal(nodes["#qso-otp"].value,"");
  session.ws.onopen();
  assert.deepEqual(calls,["123456"]);
  start(session,null);
  assert.equal(session.ws.url,"ws://test/session");
});
test("approved access offers enrollment, gates OTP and preserves manual access", async () => {
  const elements = {}, calls = [];
  const get = id => elements[id] ||= {firstChild: {}, replaceChildren() {}, focus(){}};
  const state = {enabled:true,status:"approved",callsign:"CT1ABC",station:{}, autoLogin:true,
                 enrollmentEmail:"operator@example.org",browserRef:"abcd",hasLogin:false,requireOtp:false};
  const ctx = {window:{},clearTimeout,setTimeout,
    document:{getElementById:get,addEventListener(){},body:{classList:{toggle(){}}}},
    fetch: async url=>{assert.equal(url,"/access");return {ok:true,json:async()=>state};}};
  vm.runInNewContext(fs.readFileSync("web/access.js","utf8"),ctx);
  ctx.window.stationAccess((...args)=>calls.push(args));
  await new Promise(setImmediate);
  assert.equal(get("enroll-help").hidden,false);
  const draft = new URL(get("enroll-mail").href);
  assert.equal(draft.protocol,"mailto:");
  assert.equal(draft.pathname,"operator@example.org");
  assert.match(draft.searchParams.get("body"), /Callsign: CT1ABC/);
  assert.match(draft.searchParams.get("body"), /Browser reference: abcd/);
  assert.equal(draft.searchParams.get("body"), get("enroll-text").value);
  assert.equal(get("manual-warning").hidden,false);
  assert.equal(get("auto-use").disabled,true);
  await get("connect").onclick();
  assert.equal(calls.length,1);
  state.hasLogin=state.requireOtp=true;
  await ctx.window.refreshAccess();
  assert.equal(get("enroll-mail").hidden,true);
  assert.equal(get("enroll-text").value,"");
  await get("connect").onclick();
  assert.equal(calls.length,1);
  get("licensed").checked=true;
  get("licensed").onchange();
  get("auto-use").checked=true;
  get("auto-use").onchange();
  assert.equal(get("auto-fields").hidden,false);
  get("qso-otp").value="12";
  await get("connect").onclick();
  assert.equal(calls.length,1);
  get("qso-otp").value="001234";
  await get("connect").onclick();
  assert.equal(calls[1][2],"001234");
  state.requireOtp=state.hasLogin=false;
  await get("connect").onclick();
  assert.equal(calls.length,2);
});
