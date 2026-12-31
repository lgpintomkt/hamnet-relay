const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
function setup(userAgent, secure = false) {
  const elements = {};
  class AudioContext {}
  AudioContext.prototype.audioWorklet = {};
  const window = { isSecureContext: secure, AudioContext, AudioWorkletNode: class {} };
  vm.runInNewContext(fs.readFileSync("web/mic-check.js", "utf8"), {
    document: {querySelector: id => elements[id] ||= {}},
    location: new URL("http://cr7cke-2.wg.hamnet.cloud/mic-check.html"),
    navigator: {userAgent, mediaDevices: {getUserMedia() { throw Error("unexpected capture"); }}},
    window, AudioContext,
  });
  return elements;
}
test("setup uses the station hostname for Firefox and exact origin for Chromium", () => {
  assert.equal(setup("Firefox/150")["#setting"].textContent, "cr7cke-2.wg.hamnet.cloud");
  assert.equal(setup("Chrome/140")["#setting"].textContent, "http://cr7cke-2.wg.hamnet.cloud");
  assert.equal(setup("iPhone Safari").button.hidden, true);
  assert.equal(typeof setup("Firefox/150", true).button.onclick, "function");
});

test("setup remains accessible after trust and explains how to undo", () => {
  const ui = setup("Firefox/150", true);
  assert.equal(ui["#setup"].hidden, false);
  assert.equal(ui["#setup"].open, false);
  assert.match(ui["#undo"].textContent, /remove only/);
  assert.match(setup("Chrome/140 Edg/140")["#steps"].textContent, /edge:\/\/flags/);
});
test("install dialog setup never starts a microphone test", () => {
  const elements = {};
  vm.runInNewContext(fs.readFileSync("web/mic-check.js", "utf8"), {
    document: {currentScript:{hasAttribute: () => true}, querySelector: id => elements[id] ||= {}},
    location: new URL("http://cr7cke-2.wg.hamnet.cloud/?code=private"),
    navigator: {userAgent:"Chrome/140"}, window: {},
  });
  assert.equal(elements["#setting"].textContent, "http://cr7cke-2.wg.hamnet.cloud");
  assert.equal(elements.button, undefined);
});

test("iOS shows the experimental loopback guide without starting capture", () => {
  for (const device of ["iPhone Safari", "iPad Safari"]) {
    const ui = setup(device);
    assert.match(ui["#method"].textContent, /Experimental/);
    assert.match(ui["#steps"].textContent, /127\.0\.0\.1:8080/);
    assert.match(ui["#steps"].textContent, /http:\/\/cr7cke-2\.wg\.hamnet\.cloud \(port 80\)/);
    assert.equal(ui["#setting"].textContent, "http://localhost:8080");
    assert.match(ui["#verify"].textContent, /Test microphone/);
    assert.equal(ui.button.hidden, true);
  }
});
