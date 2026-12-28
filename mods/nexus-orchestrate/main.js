import { PathBuilder, Background, View, div, image, svg } from "gpui-kit";
import { v_flex, h_flex } from "gpui-base";
import { settings, appHome, checking, exec, knownAgents, spaces, terminals, openOverlay, panes, props, readTextFile, run, theme } from "herdr";

function headerFill(fill) {
  const rect = PathBuilder.fill().move_to("0%", "0%").line_to("100%", "0%").line_to("100%", "100%").line_to("0%", "100%").close().build();
  return globalThis.window.paint_path(rect, fill).absolute().top(0).left(0).size_full();
}

function palette() {
  const dark = settings().dark;
  const accent = dark ? "#65e2f5" : "#006c85";
  const tint = dark ? "#163443" : "#daf4fa";
  return { accent, tint, edge: dark ? "#285565" : "#96cbd6" };
}

// The helper migrates legacy keys before returning the timeline.
const states = {
  "dispatching": {label: "Dispatching", tone: "muted"},
  "dispatched": {label: "Dispatched", tone: "ansi4"},
  "awaiting_review": {label: "Awaiting review", tone: "ansi6"},
  "approved": {label: "Approved", tone: "ansi2", heading: "Review decision"},
  "needs_input": {label: "Needs input", tone: "ansi3", heading: "Question"},
  "needs_revision": {label: "Needs revision", tone: "ansi3", heading: "Requested changes"},
  "blocked": {label: "Blocked", tone: "ansi1", heading: "Blocker"},
  "dispatch_failed": {label: "Dispatch failed", tone: "ansi1", heading: "Dispatch error"},
  "superseded": {label: "Superseded", tone: "muted"},
};
const stateLabel = row => states[row.state]?.label ?? "Unknown";

const key = r => JSON.stringify([r.main, r.worker, r.batch]);

// Only these notes are written by the helper. Keep reviews and Worker messages verbatim.
function dispatchNote({state, note}) {
  if (!note || (state !== "dispatched" && state !== "dispatch_failed")) return note;
  return note
    .replace(/^已派发，窗格放置待核实：/, "Task sent. Check the pane placement. ")
    .replace(/终端 (\S+) 的放置尚未确认。/, "Could not confirm placement of $1.")
    .replace(/终端 (\S+) 的移出尚未确认。/, "Could not confirm removal of $1.")
    .replace(/无法确认 (\S+) 的空余分格。请检查布局后重试 place。/, "Check for space on $1 and retry place.")
    .replace(/无法确认 (\S+) 的分格尺寸。请检查布局后重试 place。/, "Check the pane sizes on $1 and retry place.")
    .replace("无法确认主窗格尺寸，请检查布局后重试 place。", "Check the lead pane size and retry place.")
    .replace(/无法唯一定位终端 (\S+) 的窗格。/, "Could not identify a single pane for $1.")
    .replace(/找不到主终端 (\S+) 的窗格。请核对当前会话，再显式传入 --main 终端地址。/, "Check the lead pane for $1 and pass its address with --main.")
    .replace(/(\S+) 不是该主会话的在运行 worker。/, "$1 is not an active Worker of this lead.")
    .replace(/worker (\S+) 已在另一个 Space 中，请核对归属。/, "Worker $1 belongs to another Space.")
    .replace(/worker (\S+) 的放置位置发生变化，请核对其实际页签。/, "Worker $1 moved. Check its tab.")
    .replace(/worker (\S+) 的新页签尚未确认。/, "Could not confirm the new tab for Worker $1.")
    .replace("当前主会话需要独占 master 页签。请核对布局后重新 register。", "Give the lead its own master tab and register it again.")
    .replace("无法读取本机 core 的程序搜索路径。", "Could not read the local core's executable search path.")
    .replace("启动回执中断，请先按父终端及批次标签核对实际终端。", "Launch confirmation was interrupted. Check the parent and batch labels.")
    .replace(/(\S+) 首条消息未送达：/, "The first message did not reach $1. ")
    .replace("core 未提供原因", "The core did not provide a reason.")
    .replace(/(\S+) 首条任务尚未发送，请检查就绪界面：/, "The first task is unsent. Check whether $1 is ready. ")
    .replace(/(\S+) 尚未就绪：/, "Worker $1 is not ready. ")
    .replace("Worker 配置已删除，请重新核对角色并新开会话。", "The profile was deleted. Check the role and start a new session.")
    .replace("Worker 配置版本或职责已变更，请重新核对角色并新开会话。", "The profile changed. Check the role and start a new session.")
    .replace("原主会话登记已变更，请核对批次归属。", "The lead changed. Check the batch owner.")
    .replace("批次状态已变化，请核对台账，避免重复派发。", "The batch changed. Check the timeline before retrying.")
    .replace(/(\S+) 启动后退出（(-?\d+)），请用 hc read \1 查看程序输出。/, "$1 exited with code $2. Run hc read $1 to see the output.")
    .replace("终端的父项、角色、批次标签或启动目录与记录不符。", "The parent, role, batch, or directory differs from the recorded Worker.")
    .replace("原 worker 已退出或被替换，请按原配置新开终端。", "The Worker exited or was replaced. Start a new terminal with its profile.")
    .replace("worker 前台工作目录已离开本批项目。", "The Worker is outside the project directory.")
    .replace("无法核对 worker 启动命令。", "Could not verify the Worker launch command.")
    .replace("worker 模板与原启动记录不符。", "The Worker template has changed.")
    .replace("worker 启动命令与原记录不符。", "The Worker launch command has changed.")
    .replace("前台程序与原 worker 不符或无法确认，请核对终端后新开批次。", "Could not verify the foreground program. Check the terminal and start a new batch.");
}

// Keep outstanding work visible even after a terminal disappears.
function groupRows(rows, live) {
  const current = [], unresolved = [], history = [];
  for (const row of rows) {
    if (row.historical) history.push(row);
    else if (row.address && live.has(row.address)) current.push(row);
    else if (row.state === "approved") history.push(row);
    else unresolved.push(row);
  }
  return {current, unresolved, history};
}

export default class Batches extends View {
  init(_, cx) {
    this.rows = [];
    this.programs = new Map();
    this.selection = null;
    this.error = "";
    if (!checking()) {
      cx.spawn(async cx => {
        for (const p of await knownAgents().catch(() => [])) {
          this.programs.set(p.key, p);
          if (p.run?.length) this.programs.set(p.run[0].split("/").pop(), p);
        }
        cx.notify();
      });
      cx.timer.every(3000, cx => this.refresh(cx));
    }
  }

  refresh(cx) {
    const space = this.space;
    if (!space || this.pending) return;
    const request = {};
    this.pending = request;
    cx.spawn(async cx => {
      try {
        const out = await exec("python3", [appHome() + "/mods/nexus-orchestrate/batches.py", "list", "--space", space]);
        if (request !== this.pending) return;
        if (out.code) throw Error(out.stderr);
        this.rows = JSON.parse(out.stdout).map(row => ({...row, profile: JSON.parse(row.snapshot || "null")}));
        this.error = "";
      } catch (err) {
        if (request === this.pending) this.error = String(err);
      } finally {
        if (request === this.pending) {
          this.pending = null;
          cx.notify();
        }
      }
    });
  }

  button(label, id, action) {
    const c = palette();
    return div().id(id).cursor_pointer().px(8).py(5).rounded(5).bg(c.tint)
      .border(1).border_color(c.edge).hover(el => el.border_color(c.accent)).text_color(c.accent).on_click(action).child(label);
  }

  header(t, c) {
    const { title = "Task Batches", header } = props() ?? {};
    const label = "Configure Workers";
    const configure = () => openOverlay({ mod: "nexus-dispatch", kind: "dialog", width: 540, height: 530 });
    if (header !== "nexus") {
      return h_flex().p(11).flex_none().items_center().relative()
        .child(headerFill(Background.linear_gradient(110, c.tint, t.chrome))).border_b(1).border_color(c.edge).gap(8)
        .child(h_flex().items_center().gap(2).child(div().w(3).h(17).bg(c.accent)).child(div().w(3).h(11).bg(t.accent)))
        .child(div().flex_1().font_semibold().text_size(16).child(title))
        .child(this.button(label, "settings", configure));
    }

    const dark = settings().dark;
    const foreground = dark ? "#e1edf5" : t.foreground;
    const fill = Background.linear_gradient(105, dark ? "#153745" : c.tint, dark ? "#0e141b" : t.chrome);
    return h_flex().relative().h(36).pl(14).pr(10).flex_none().items_center().justify_between()
      .child(headerFill(fill)).text_size(13).text_color(c.accent)
      .child(h_flex().gap(8).items_center().min_w(0)
        .child(svg("mods/nexus-workspace-chrome/layers.svg").size(16).flex_none())
        .child(div().font_semibold().text_color(foreground).truncate().child(title)))
      .child(div().id("settings").size(26).flex_none().flex().items_center().justify_center().rounded(6)
        .cursor_pointer().accessibility_label(label).tooltip(label)
        .hover(s => s.bg(dark ? "#1a303f" : "#e5f3f8").text_color(foreground))
        .on_click(configure).child(svg("mods/nexus-workspace-chrome/settings.svg").size(15)));
  }

  select(row, cx) {
    this.selection = row ? key(row) : null;
    this.document = null;
    cx.notify();
  }

  toggleDocument(label, path, cx) {
    if (this.document?.label === label && this.document.path === path) {
      this.document = null;
    } else {
      const doc = {label, path, text: "Loading…"};
      this.document = doc;
      cx.spawn(async cx => {
        try {
          const content = await readTextFile(path);
          doc.text = content === null ? "This file has moved or been deleted." : content || "This file is empty.";
        } catch {
          doc.text = "Could not read this file. Check the path and file permissions.";
        }
        if (this.document === doc) cx.notify();
      });
    }
    cx.notify();
  }

  detail(body, row, live, t) {
    const report = row.delivery?.match(/^\[WORKER_COMPLETE\] batch=\S+ report=(.+)$/)?.[1];
    const message = row.delivery?.match(/^\[WORKER_(?:QUESTION|BLOCKED)\] batch=\S+ (.+)$/)?.[1];
    const summary = message || dispatchNote(row);
    body.child(this.button("‹ All batches", "back", (_,cx) => this.select(null, cx)))
      .child(div().font_semibold().text_size(15).child(row.title))
      .child(this.metadata(row, live, t));
    if (summary) body.child(v_flex().py(8).gap(5)
      .child(div().text_size(11).font_semibold().text_color(this.tone(row,t))
        .child(states[row.state]?.heading || "Dispatch details"))
      .child(div().text_size(14).child(summary)));
    if (row.profile) body.child(v_flex().gap(3)
      .child(div().text_color(t.muted).text_size(11).child("Launch command"))
      .child(row.profile.launch));
    for (const [label, path] of [["task brief", row.task], ["report", report]]) {
      if (!path) continue;
      const expanded = this.document?.label === label && this.document.path === path;
      body.child(this.button((expanded ? "Hide " : "View ") + label, "source-" + label,
        (_, cx) => this.toggleDocument(label, path, cx)));
      if (expanded) body.child(v_flex().gap(6).p(8).bg(t.raised)
        .child(div().text_size(10).text_color(t.muted).child(path))
        .child(this.document.text));
    }
    if (!row.historical && row.address && live.has(row.address)) body.child(this.button("Go to terminal", "jump", () =>
      run(panes().some(p => p.terminal === row.address) ? "pane.focus" : "terminal.peek", {terminal: row.address})));
  }

  identity(row, live) {
    const p = live.get(row.address)?.program;
    return (p?.agent && p.icon ? p : null) || this.programs.get(row.program)
      || this.programs.get(row.worker) || (p?.shell ? null : p);
  }

  matchingTerminal(row) {
    const terminal = this.live.get(row.address);
    return !row.historical && terminal?.labels?.batch === row.batch
      && terminal.labels.worker === row.worker ? terminal : null;
  }

  liveStatus(row) {
    if (row.state !== "dispatched" && row.state !== "dispatching") return null;
    return this.matchingTerminal(row)?.status;
  }

  running(row) {
    return !row.unsent && this.liveStatus(row) === "working";
  }

  label(row) {
    if (row.unsent && (row.state === "dispatch_failed" || row.state === "dispatching")) {
      const terminal = this.matchingTerminal(row);
      if (terminal?.status === "blocked") return "Unsent · Check terminal";
      if (terminal) return row.state === "dispatching" ? "Waiting for readiness" : "Unsent";
    }
    if (this.liveStatus(row) === "blocked") return "Blocked · Check terminal";
    return this.running(row) ? "Running" : stateLabel(row);
  }

  tone(row, t) {
    if (this.running(row)) return palette().accent;
    const tone = this.liveStatus(row) === "blocked" ? states.blocked.tone : states[row.state]?.tone;
    if (!settings().dark) return t[tone] || t.muted;
    return {ansi1:"#ff8995", ansi2:"#62e4b1", ansi3:"#ffca75", ansi4:"#89abff",
      ansi6:"#65e2f5"}[tone] || t.muted;
  }

  overview(t) {
    const total = this.current.length;
    const passed = this.current.filter(r => r.state === "approved").length;
    const rail = h_flex().gap(2).h(5);
    const recent = this.current.slice(0, 24);
    for (const r of recent) rail.child(div().flex_1().h(5).rounded(1).bg(this.tone(r,t))
      .when(this.running(r), el => el.loop("opacity", {from:0.35, to:1, period:1400})));
    return v_flex().gap(8).px(12).py(10).flex_none().bg(t.chrome)
      .child(h_flex().justify_between().text_size(11).text_color(t.muted)
        .child(total > 24 ? "Latest 24" : "Current  " + total)
        .child("Approved  " + passed + " / " + total))
      .child(rail);
  }

  metadata(row, live, t) {
    const p = this.identity(row, live);
    const icon = !p?.icon ? svg("icons/agent.svg").size(16).text_color(t.muted)
      : p.tint ? svg(p.icon).size(16).text_color(t.foreground) : image(p.icon).w(16).h(16);
    const tone = this.tone(row,t);
    const role = row.profile?.name || row.worker;
    // A long status can wrap as a unit without squeezing out the role.
    const line = h_flex().flex_wrap().items_center().gap(7)
      .child(h_flex().id("role-" + key(row)).flex_1().min_w(104).items_center().gap(7)
        .tooltip([p?.name, role].filter(Boolean).join(" · "))
        .child(div().flex_none().child(icon))
        .child(div().flex_1().min_w(0).truncate().text_color(t.muted).text_size(11).child(role)));
    const info = h_flex().items_center().justify_between().text_size(11).text_color(t.muted)
      .child(div().flex_1().truncate().child("#" + row.batch));
    if (row.created_at) {
      const d = new Date(row.created_at * 1000);
      const pad = n => String(n).padStart(2, "0");
      info.child(div().text_color(t.muted).text_size(10).child(`${d.getMonth()+1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`));
    }
    line.child(h_flex().flex_none().items_center().gap(4).px(6).py(2).rounded(4).bg(t.raised)
      .child(div().size(7).rounded(4).bg(tone)
        .when(this.running(row), el => el.loop("opacity", {from:0.3, to:1, period:1400})))
      .child(div().text_size(11).font_semibold().text_color(tone).child(this.label(row))));
    return v_flex().gap(6).child(line).child(info);
  }

  render(cx) {
    const space = spaces().find(s => s.active)?.id;
    if (space !== this.space) {
      this.space = space;
      this.showHistory = false;
      this.pending = this.selection = this.document = null;
      this.rows = [];
      this.error = "";
      if (!checking()) this.refresh(cx);
    }
    const t = theme();
    const live = this.live = new Map(terminals().filter(t => t.state === "live").map(t => [t.address, t]));
    const {current, unresolved, history} = groupRows(this.rows, live);
    this.current = current;
    const row = this.rows.find(r => key(r) === this.selection);
    const c = palette();
    const body = v_flex().id("batch-body").flex_1().overflow_y_scrollbar().p(10).gap(10);
    if (row) {
      if (history.includes(row)) body.child(div().text_color(t.muted).child("Batch history"));
      if (unresolved.includes(row)) body.child(div().text_color(t.muted).child("Unresolved · No live terminal"));
      this.detail(body, row, live, t);
    } else if (!this.rows.length && !this.error) {
      body.child(v_flex().items_center().py(38).gap(8)
        .child(svg("mods/nexus-orchestrate/network.svg").w(144).h(90).text_color(c.accent))
        .child(div().font_semibold().text_size(15).child(this.pending ? "Loading batches…" : "No batches yet"))
        .child(div().text_color(t.muted).text_center().child("Dispatch a task to track it here.")));
    } else {
      const card = r => body.child(v_flex().id(key(r)).flex_none().cursor_pointer().gap(9).p(11)
        .rounded(7).bg(t.surface).border(1).border_color(t.border)
        .when(this.running(r), el => el.bg(c.tint).border_color(c.accent))
        .hover(el => el.bg(t.hover).border_color(this.tone(r,t))).on_click((_,cx) => this.select(r,cx))
        .child(div().font_semibold().text_size(14).child(r.title))
        .child(this.metadata(r, live, t)));
      current.forEach(card);
      if (unresolved.length) {
        body.child(div().text_size(12).font_semibold().text_color(t.muted)
          .child("No live terminal  " + unresolved.length));
        unresolved.forEach(card);
      }
      if (history.length) {
        body.child(h_flex().id("toggle-history").flex_none().items_center().justify_between()
          .border_t(1).border_color(t.border).py(9).cursor_pointer().text_color(t.muted)
          .hover(el => el.text_color(c.accent))
          .on_click((_, cx) => { this.showHistory = !this.showHistory; cx.notify(); })
          .child("History  " + history.length).child(this.showHistory ? "Collapse  ▴" : "Expand  ▾"));
        if (this.showHistory) for (const r of history) {
          body.child(h_flex().id(key(r)).flex_none().flex_wrap().items_center().gap(6).px(6).py(6)
            .rounded(5).cursor_pointer().text_color(t.muted).hover(el => el.bg(t.hover))
            .on_click((_, cx) => this.select(r, cx))
            .child(v_flex().flex_1().min_w(104).gap(3)
              .child(div().truncate().child(r.title))
              .child(div().text_size(11).truncate().child((r.profile?.name || r.worker) + " · #" + r.batch)))
            .child(div().flex_none().text_size(11).child(stateLabel(r))));
        }
      }
    }
    if (this.error) body.child(div().text_color(t.blocked).child(this.error));
    return v_flex().size_full().bg(t.chrome).text_color(t.foreground).text_size(12)
      .child(this.header(t, c))
      .when(!row && current.length > 0, el => el.child(this.overview(t)))
      .child(body);
  }
}
