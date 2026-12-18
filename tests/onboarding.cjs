const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
test("onboarding choices require licence confirmation and consumed once", () => {
  const app = fs.readFileSync("web/app.js", "utf8");
  const nodes = {"#setup-options": {hidden:false}, "#licensed": {}, "#include-diag": {}};
  const query = vm.runInNewContext(app.slice(app.indexOf("function onboardingQuery()"),
    app.indexOf("function startSignal(s)")) + "onboardingQuery", {$: id => nodes[id]});
  for (const [yes, privacy, queryString] of [[false,false,""], [true,false,"?setup=exclude"],
      [false,true,""], [true,true,"?setup=include"]]) {
    nodes["#licensed"].checked = yes;
    nodes["#include-diag"].checked = privacy;
    assert.equal(query(),queryString);
    assert.equal(query(),"");
  }
});
test("approved browser submits only the opt-in flag on the websocket", () => {
  const app = fs.readFileSync("web/app.js", "utf8");
  const nodes = {"#setup-options": {}, "#licensed": {checked:true}, "#include-diag": {},
    "#auto-use": {checked:true}, "#auto-box": {hidden:false}};
  const query = vm.runInNewContext(app.slice(app.indexOf("function onboardingQuery()"),
    app.indexOf("function startSignal(s)")) + "onboardingQuery", {$: id => nodes[id]});
  assert.equal(query(), "?setup=exclude&login=1");
  assert.equal(query(), "");
});
test("first connect saves once, reconnect reuses the saved login without a password", async () => {
  const elements = {}, requests = [], calls = [];
  const get = id => elements[id] ||= {firstChild: {}, replaceChildren() {}, checkValidity:()=>true};
  let saved = false;
  const ctx = {
    window:{}, clearTimeout, setTimeout, $:id=>get(id.slice(1)),
    document:{getElementById:get, addEventListener(){}, body:{classList:{toggle(){}}}},
    fetch: async (url, opts) => {
      if (url === "/access/save-login") {
        requests.push(JSON.parse(opts.body)); saved = true;
      }
      return {ok:true, json:async()=>({enabled:true, status:"approved", callsign:"CT1ABC",
        station:{}, autoLogin:true, hasLogin:saved})};
    }
  };
  const app = fs.readFileSync("web/app.js","utf8");
  const query = vm.runInNewContext(app.slice(app.indexOf("function onboardingQuery()"),
    app.indexOf("function startSignal(s)")) + "onboardingQuery",ctx);
  vm.runInNewContext(fs.readFileSync("web/access.js","utf8"),ctx);
  ctx.window.stationAccess(()=>calls.push(query()));
  await new Promise(setImmediate);
  for (let i=0; i<2; ++i) {
    get("licensed").checked=true;
    get("licensed").onchange();
    get("auto-use").checked=true;
    get("auto-use").onchange();
    assert.equal(get("auto-fields").hidden, i===1);
    if (!i) {
      get("qso-email").value="test@example.invalid";
      get("qso-pass").value="test word";
    }
    await get("connect").onclick();
    assert.equal(get("qso-pass").value,"");
  }
  assert.equal(requests.length,1);
  assert.deepEqual(calls, ["?setup=exclude&login=1","?setup=exclude&login=1"]);
});
