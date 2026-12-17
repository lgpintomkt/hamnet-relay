const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");

function setup(userAgent, standalone = false) {
  const events = {}, ids = {};
  const html = fs.readFileSync("web/index.html", "utf8");
  const buttons = Array.from(html.matchAll(/<button class="install" hidden>([^<]+)/g),
    match => ({ textContent: match[1] }));
  const dialog = ids["add-app"] = {
    addEventListener(type, cb) { events[type] = cb; },
    showModal() { this.open = true; },
    close() { this.open = false; events.close(); },
  };
  const id = name => ids[name] ??= { removeAttribute(key) { delete this[key]; } };
  const blobs = new Map();
  vm.runInNewContext(fs.readFileSync("web/install.js", "utf8"), {
    navigator: { userAgent },
    location: new URL("http://cr7cke-2.wg.hamnet.cloud/?code=test#private"),
    Blob,
    URL: {
      createObjectURL(blob) { blobs.set("blob:test", blob); return "blob:test"; },
      revokeObjectURL(key) { blobs.delete(key); },
    },
    document: { querySelectorAll: () => buttons, getElementById: id },
    window: {
      addEventListener(type, cb) { events[type] = cb; },
      matchMedia: () => ({ matches: standalone, addEventListener() {} }),
    },
  });
  return { buttons, dialog, events, id, blobs };
}

test("Windows Firefox offers taskbar pinning and a clean station shortcut", async () => {
  const { buttons, dialog, id, blobs } = setup("Windows NT 10.0 Firefox/145");
  assert.equal(buttons.length, 2);
  for (const button of buttons) {
    assert.equal(button.hidden, false);
    assert.equal(button.textContent, "Install app");
    await button.onclick();
    assert.equal(dialog.open, true);
    assert.match(id("add-method").textContent, /Firefox/);
    const file = blobs.get(id("download-link").href);
    assert.equal(await file.text(), "[InternetShortcut]\r\nURL=http://cr7cke-2.wg.hamnet.cloud/\r\n");
    id("close-add").onclick();
    assert.equal(blobs.size, 0);
  }
});

test("mobile instructions omit the Windows download", async () => {
  for (const [ua, text] of [["iPhone Safari", /Safari/], ["Android", /Home screen/]]) {
    const { buttons, id, blobs } = setup(ua);
    await buttons[0].onclick();
    assert.match(id("add-steps").textContent, text);
    assert.equal(id("desktop-link").hidden, true);
    assert.equal(blobs.size, 0);
  }
});

test("native prompt runs only once and dismissal keeps the fallback", async () => {
  const { buttons, events, dialog } = setup("Chrome");
  let calls = 0;
  events.beforeinstallprompt({
    preventDefault() {}, prompt() { calls++; }, userChoice: Promise.resolve({ outcome: "dismissed" }),
  });
  assert.equal(buttons[0].textContent, "Install app");
  await buttons[1].onclick();
  await buttons[0].onclick();
  assert.equal(calls, 1);
  assert.equal(dialog.open, true);
  events.appinstalled();
  assert.ok(buttons.every(b => b.hidden));
  assert.equal(dialog.open, false);
});

test("standalone windows hide install buttons", () => {
  assert.ok(setup("Chrome", true).buttons.every(b => b.hidden));
});

test("unsupported native install opens browser instructions", async () => {
  const { buttons, events, id, dialog } = setup("Windows NT 10.0 Edg/134");
  events.beforeinstallprompt({ preventDefault() {}, async prompt() { throw Error(); } });
  await buttons[0].onclick();
  assert.equal(dialog.open, true);
  assert.match(id("add-method").textContent, /Edge/);
});
