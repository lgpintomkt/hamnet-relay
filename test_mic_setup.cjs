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
