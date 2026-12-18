const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
test("onboarding choices are independent and consumed once", () => {
  const app = fs.readFileSync("web/app.js", "utf8");
  const nodes = {"#setup-options": {hidden:false}, "#licensed": {}, "#private-diag": {}};
  const query = vm.runInNewContext(app.slice(app.indexOf("function onboardingQuery()"),
    app.indexOf("function startSignal(s)")) + "onboardingQuery", {$: id => nodes[id]});
  for (const [yes, privacy, queryString] of [[false,false,""], [true,false,"?setup=licensed"],
      [false,true,"?setup=private"], [true,true,"?setup=both"]]) {
    nodes["#licensed"].checked = yes;
    nodes["#private-diag"].checked = privacy;
    assert.equal(query(),queryString);
    assert.equal(query(),"");
  }
});
