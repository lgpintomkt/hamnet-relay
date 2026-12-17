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
  async function fetch(url, options) {
    if (url === "/access/request") {
      assert.equal(JSON.parse(options.body).callsign, "CT1ABC");
      status = "pending";
    }
    if (url === "/access/forget") status = "new";
    return { ok: true, json: async () => ({
      enabled: true, automatic_alerts: automatic, status, callsign: "CT1ABC", expires: 2000000000,
      code: status === "pending" ? "00123456" : null,
      station: { name: "CR7CKE-2", operator: "CR7CKE" },
      contact: {
        echolink: {callsign: "CQ0ULR"},
        rf: [{name: "Serra da Estrela", callsign: "CQ0VSE", frequency: "145.600 MHz"}],
        hamnet_voip: { extension: "237370235232", voice: true, text: true },
        winlink: { address: "CR7CKE@winlink.org", hamnet: true, show_instructions: true,
          gateways: [{ callsign: "DB0BT", host: "44.149.130.136", port: 8772 }] },
      },
    }) };
  }
  vm.runInNewContext(fs.readFileSync("web/access.js", "utf8"), {
    document, window, fetch, setTimeout(fn) { poll = fn; }, clearTimeout() {},
  });
  window.stationAccess(() => starts++);
  await new Promise(setImmediate);
  elements.callsign.value = "CT1ABC";
  await elements.connect.onclick();
  const children = elements.contacts.children;
  assert.equal(children[0].textContent, "00123456");
  assert.ok(children.some(n => n.textContent === "237370235232"));
  const link = new URL(children.find(n => n.href).href);
  assert.equal(link.protocol, "mailto:");
  assert.equal(link.searchParams.get("subject"), "//WL2K HAMNET Relay - Access Request");
  assert.match(link.searchParams.get("body"), /CT1ABC.*00123456/);
  children.find(n => n.textContent === "Copy request message").onclick();
  assert.equal(children.at(-1).textContent, link.searchParams.get("body"));
  assert.match(JSON.stringify(children), /44.149.130.136:8772/);
  await poll();
  assert.equal(elements.contacts.children, children);
  status = "approved";
  await poll();
  assert.equal(starts, 0);
  assert.equal(elements.contacts.hidden, true);
  await elements.connect.onclick();
  assert.equal(starts, 1);
  await elements["forget-browser"].onclick();
  assert.equal(elements["call-label"].hidden, false);
  automatic = true;
  await elements.connect.onclick();
  const panel = JSON.stringify(elements.contacts.children);
  assert.match(panel, /EchoLink · CQ0ULR/);
  assert.match(panel, /Serra da Estrela · CQ0VSE/);
  assert.match(panel, /No email is needed/);
  assert.match(panel, /Send a Winlink follow-up/);
  assert.match(panel, /237370235232/);
});
