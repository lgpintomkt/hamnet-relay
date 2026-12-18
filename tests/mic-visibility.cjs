const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
function setup() {
  const elements = {}, sent = [];
  const document = { querySelector: id => elements[id] ||= {
    firstChild: {}, style: {}, setAttribute() {}, addEventListener() {},
  }};
  const track = { enabled: true, readyState: "live", stop() { this.readyState = "ended"; } };
  const session = { active: true, track, keys: new Set(["Space"]), frameFinger: 1,
    gesture: "hold", ws: { readyState: 1, send: data => sent.push(JSON.parse(data)) },
    input: { readyState: "open", send: data => sent.push(JSON.parse(data)) } };
  const context = vm.createContext({document, session, window: { addEventListener() {} },
    navigator: {}, location: { protocol: "http:", hostname: "station" },
    fetch: () => new Promise(() => {}), setInterval() {}, clearInterval,
    setTimeout() {}, clearTimeout });
  vm.runInContext(fs.readFileSync(__dirname + "/../web/app.js", "utf8") +
    "\ncurrent = session;", context);
  return { track, session, sent, context, change(hidden) {
    document.hidden = hidden;
    return document.onvisibilitychange();
  }};
}
test("tab switch releases PTT and keys, resumes only mic", async () => {
  const { track, change, sent } = setup();
  await change(true);
  assert.equal(track.enabled, false);
  assert.equal(track.readyState, "live");
  await change(false);
  assert.equal(track.enabled, true);
  assert.deepEqual(sent.map(x => x.action || x.event_type), ["cancel", "keyup"]);
});
test("manual mute wins during voice resume", async () => {
  const { track, change, session, context } = setup();
  let resolve;
  session.voice = { resume: () => new Promise(r => resolve = r), mute() {} };
  await change(true);
  const resumed = change(false);
  context.mute(session);
  resolve();
  await resumed;
  assert.equal(track.enabled, false);
  assert.equal(session.track, null);
});
test("lost device or rejected audio resume leaves mic off", async () => {
  for (const disconnected of [true, false]) {
    const { track, change, session } = setup();
    await change(true);
    if (disconnected) track.readyState = "ended";
    else session.voice = { resume: () => Promise.reject(Error()), mute() {} };
    await change(false);
    assert.equal(session.track, null);
    assert.equal(track.enabled, false);
  }
});
test("a second tab switch invalidates delayed resume", async () => {
  const { track, change, session } = setup();
  let resolve;
  session.voice = { resume: () => new Promise(r => resolve = r) };
  await change(true);
  const resumed = change(false);
  await change(true);
  resolve();
  await resumed;
  assert.equal(track.enabled, false);
});
