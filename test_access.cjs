const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

test("contact choices, pending reload, approval and explicit connect", async () => {
  const elements = {};
  const element = () => ({
    firstChild: {}, children: [], append(child) { this.children.push(child); },
    replaceChildren() { this.children = []; }, select() {},
  });
  const document = {
    getElementById(id) { return elements[id] ||= element(); },
    createElement: element, addEventListener() {}, execCommand() { return false; },
    body: { classList: { toggle() {} } },
  };
  const window = {};
  let status = "new", starts = 0, poll, automatic = false;
  let linked = false;
  async function fetch(url, options) {
    if (url === "/access/link-phone") linked = true;
    if (url === "/access/unlink-phone") linked = false;
    if (url === "/access/request") {
      assert.equal(JSON.parse(options.body).callsign, "CT1ABC");
      status = "pending";
    }
    if (url === "/access/forget") status = "new";
    return { ok: true, json: async () => ({
      enabled: true, automatic_alerts: automatic, status, callsign: "CT1ABC", expires: 2000000000,
      code: status === "pending" ? "00123456" : null,
      telephone: status === "approved" ? {number:"012345", id:"test-id", linked} : null,
      hasLogin: status === "approved",
      station: { name: "CR7CKE-2", operator: "CR7CKE" },
      contact: {
        echolink: {callsign: "CQ0USE"},
        rf: [{name: "Serra da Estrela", callsign: "CQ0VSE", frequency: "145.600 MHz"}],
        hamnet_voip: { extension: "237370235232", voice: true, text: true },
        winlink: { address: "CR7CKE@winlink.org", hamnet: true, show_instructions: true,
          gateways: [{ callsign: "DB0BT", host: "44.149.130.136", port: 8772 }] },
      },
    }) };
  }
  vm.runInNewContext(fs.readFileSync("web/access.js", "utf8"), {
    document, window, fetch, confirm: () => true, setTimeout(fn) { poll = fn; }, clearTimeout() {},
  });
  window.stationAccess(() => starts++);
  await new Promise(setImmediate);
  elements.callsign.value = "CT1ABC";
  await elements.connect.onclick();
  const children = elements.contacts.children;
  assert.equal(children[0].textContent, "00123456");
  assert.ok(children.some(n => n.textContent === "237370235232"));
  assert.match(JSON.stringify(children), /CR7CKE@winlink.org/);
  children.find(n => n.textContent === "Copy request message").onclick();
  assert.match(children.at(-1).textContent, /CT1ABC.*00123456/);
  assert.doesNotMatch(JSON.stringify(children), /44.149.130.136|mailto:/);
  await poll();
  assert.equal(elements.contacts.children, children);
  status = "approved";
  await poll();
  assert.equal(elements.telephone.hidden, false);
  assert.equal(elements["phone-number"].textContent, "012345");
  await elements["phone-action"].onclick();
  assert.equal(linked, true);
  await elements["phone-action"].onclick();
  assert.equal(linked, false);
  assert.equal(starts, 0);
  assert.equal(elements.contacts.hidden, true);
  await elements.connect.onclick();
  assert.equal(starts, 1);
  await elements["forget-browser"].onclick();
  assert.equal(elements["call-label"].hidden, false);
  automatic = true;
  await elements.connect.onclick();
  const panel = JSON.stringify(elements.contacts.children);
  assert.match(panel, /EchoLink · CQ0USE/);
  assert.match(panel, /Serra da Estrela · CQ0VSE/);
  assert.match(panel, /No email is needed/);
  assert.doesNotMatch(panel, /mailto:|8772|DB0BT|CR7CKE@winlink.org/);
  assert.match(panel, /237370235232/);
});
