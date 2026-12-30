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

// GPUI reports window mouse events relative to the element listening for them.
// The element with the scrollbar moves up by the scroll offset.
let release;
const offset = 736;
function element() {
  let scrolls = false;
  const builder = new Proxy({}, {
    get(_, method) {
      if (method === "when") return (condition, branch) => condition ? branch(builder) : builder;
      if (method === "overflow_y_scrollbar") return () => {
        scrolls = true;
        return builder;
      };
      if (method === "on_window_mouse_up") return (_, handler) => {
        release = (y, cx) => handler({ local_position: { x: 35, y: y + (scrolls ? offset : 0) } }, cx);
        return builder;
      };
      return () => builder;
    }
  });
  return builder;
}

const workers = vm.runInNewContext(settings + "\nnew WorkerSettings()", {
  View: class {},
  Background: { linear_gradient() {} },
  PathBuilder: { fill: element },
  window: { paint_path: element },
  div: element,
  v_flex: element,
  h_flex: element,
  svg: element,
  settings: () => ({ zoom: 1 }),
  theme: () => ({}),
  setShared(key, order) {
    assert.equal(key, "nexus-dispatch.profileOrder");
    saved = Array.from(order);
  }
});
workers.scroll = {
  offset: () => ({ x: 0, y: offset }),
  viewport_size: () => ({ width: 538, height: 406 })
};
const initialOrder = Array.from({ length: 10 }, (_, i) => String(i));
workers.rows = initialOrder.map(id => ({ id }));
workers.agents = [];
workers.render();

const cx = { notify() {} };
workers.drag = { from: 9, over: 9 };
release(242, cx);
assert.deepEqual(saved, [...initialOrder.slice(0, 8), "9", "8"]);
workers.drag = { from: 8, over: 8 };
release(356, cx);
assert.deepEqual(saved, initialOrder);
workers.drag = { from: 9, over: 9 };
release(420, cx);
assert.equal(workers.drag, null);
assert.deepEqual(saved, initialOrder);
