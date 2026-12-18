const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

test("profile is opt-in per connection even if the browser restored checkbox state", async () => {
  const elements = {};
  const get = id => elements[id] ||= {firstChild: {}, replaceChildren() {}};
  get("save-login").checked = true;
  const calls = [];
  const ctx = {
    window: {}, clearTimeout, setTimeout,
    document: {getElementById: get, addEventListener() {}, body: {classList: {toggle() {}}}},
    fetch: async () => ({ok: true, json: async () => ({enabled:true, profiles:true,
      status:"approved", callsign:"CT1ABC", station:{}, saved:true})}),
  };
  vm.runInNewContext(fs.readFileSync("web/access.js","utf8"), ctx);
  ctx.window.stationAccess((mic, use) => calls.push(use));
  await new Promise(setImmediate);
  assert.equal(get("save-login").checked, false);
  assert.equal(get("delete-profile").hidden, false);
  await get("connect").onclick();
  get("save-login").checked = true;
  await get("connect").onclick();
  await get("connect").onclick();
  assert.deepEqual(calls, [false,true,false]);
});
