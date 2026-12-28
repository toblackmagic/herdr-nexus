// Exercise the actual card methods without a desktop or a running helper.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const source = fs.readFileSync(require.resolve("../mods/nexus-orchestrate/main.js"), "utf8")
  .replace(/^import .*$/gm, "").replace("export default class", "class");
const panel = vm.runInNewContext(source + "\nnew Batches()", {View: class {}});
const current = {address: "t2", batch: "03-ui", worker: "ui", state: "dispatched"};
const failed = {...current, state: "dispatch_failed", unsent: 1};
const terminal = {labels: {batch: "03-ui", worker: "ui"}, status: "blocked"};
panel.live = new Map([["t2", terminal]]);

assert.equal(panel.label(current), "Blocked · Check terminal");
assert.equal(panel.label(failed), "Unsent · Check terminal");
assert.equal(panel.label({...failed, state: "dispatching"}), "Unsent · Check terminal");
assert.equal(panel.label({...current, state: "approved"}), "Approved");
for (const change of [{unsent: 0}, {historical: true}, {batch: "04"}, {worker: "other"}, {address: "t3"}]) {
  assert.equal(panel.label({...failed, ...change}), "Dispatch failed");
}
terminal.status = "working";
assert.equal(panel.label(current), "Running");
assert.equal(panel.label({...current, historical: true}), "Dispatched");
assert.equal(panel.label(failed), "Unsent");
assert.equal(panel.running(failed), false);
assert.equal(panel.label({...failed, state: "dispatching"}), "Waiting for readiness");
terminal.status = "idle";
assert.equal(panel.label(failed), "Unsent");
assert.equal(panel.label(current), "Dispatched");
assert.equal(failed.state, "dispatch_failed");
assert.equal(failed.unsent, 1);

// Loading profiles only reads the saved order. New roles follow in creation order.
const settings = fs.readFileSync(require.resolve("../mods/nexus-dispatch/main.js"), "utf8")
  .replace(/^import .*$/gm, "").replace("export default class", "class");
let saved;
const order = vm.runInNewContext(settings + "\nordered", {
  View: class {},
  shared(key) {
    assert.equal(key, "nexus-dispatch.profileOrder");
    return saved;
  }
});
const ids = (...items) => order(items.map(id => ({id}))).map(row => row.id);
assert.deepEqual(ids(), []);
assert.deepEqual(ids("x", "y"), ["x", "y"]);
saved = Object.freeze(["b", "removed", "a"]);
assert.deepEqual(ids("a", "z", "b", "c"), ["b", "a", "z", "c"]);
saved = ["c"];
assert.deepEqual(ids("a", "b", "c"), ["c", "a", "b"]);
