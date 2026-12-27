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

const stateTone = {
  "派发中": "muted", "已派发": "ansi4", "待验收": "ansi6", "已通过": "ansi2",
  "待答复": "ansi3", "需返修": "ansi3", "受阻": "ansi1", "派发异常": "ansi1",
};
const key = r => JSON.stringify([r.main, r.worker, r.batch]);

// Keep outstanding work visible even after a terminal disappears.
function groupRows(rows, live) {
  const current = [], unresolved = [], history = [];
  for (const row of rows) {
    if (row.historical) history.push(row);
    else if (row.address && live.has(row.address)) current.push(row);
    else if (row.state === "已通过") history.push(row);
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
    const { title = "批次", header } = props() ?? {};
    const label = "配置 Worker";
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
      const doc = {label, path, text: "正在读取…"};
      this.document = doc;
      cx.spawn(async cx => {
        try {
          const content = await readTextFile(path);
          doc.text = content === null ? "文件已移动或删除。" : content || "文件为空。";
        } catch {
          doc.text = "读取失败，请检查文件路径和读取权限。";
        }
        if (this.document === doc) cx.notify();
      });
    }
    cx.notify();
  }

  detail(body, row, live, t) {
    const report = row.delivery?.match(/^\[WORKER_COMPLETE\] batch=\S+ report=(.+)$/)?.[1];
    const message = row.delivery?.match(/^\[WORKER_(?:QUESTION|BLOCKED)\] batch=\S+ (.+)$/)?.[1];
    const headings = {"已通过":"验收结论", "需返修":"返修要求", "待答复":"待确认的问题",
      "受阻":"阻塞原因", "派发异常":"派发失败原因"};
    const summary = message || row.note;
    body.child(this.button("‹ 全部批次", "back", (_,cx) => this.select(null, cx)))
      .child(div().font_semibold().text_size(15).child(row.title))
      .child(this.metadata(row, live, t));
    if (summary) body.child(v_flex().py(8).gap(5)
      .child(div().text_size(11).font_semibold().text_color(this.tone(row,t))
        .child(headings[row.state] || "派发说明"))
      .child(div().text_size(14).child(summary)));
    if (row.profile) body.child(v_flex().gap(3)
      .child(div().text_color(t.muted).text_size(11).child("会话启动命令"))
      .child(row.profile.launch));
    for (const [label, path] of [["任务单", row.task], ["报告", report]]) {
      if (!path) continue;
      const expanded = this.document?.label === label && this.document.path === path;
      body.child(this.button((expanded ? "收起" : "查看") + label, "source-" + label,
        (_, cx) => this.toggleDocument(label, path, cx)));
      if (expanded) body.child(v_flex().gap(6).p(8).bg(t.raised)
        .child(div().text_size(10).text_color(t.muted).child(path))
        .child(this.document.text));
    }
    if (!row.historical && row.address && live.has(row.address)) body.child(this.button("跳到终端", "jump", () =>
      run(panes().some(p => p.terminal === row.address) ? "pane.focus" : "terminal.peek", {terminal: row.address})));
  }

  identity(row, live) {
    const p = live.get(row.address)?.program;
    return (p?.agent && p.icon ? p : null) || this.programs.get(row.program)
      || this.programs.get(row.worker) || (p?.shell ? null : p);
  }

  running(row) {
    const terminal = this.live.get(row.address);
    return (row.state === "已派发" || row.state === "派发中")
      && terminal?.status === "working" && terminal.labels?.batch === row.batch
      && terminal.labels.worker === row.worker;
  }

  tone(row, t) {
    if (this.running(row)) return palette().accent;
    if (!settings().dark) return t[stateTone[row.state]] || t.muted;
    return {ansi1:"#ff8995", ansi2:"#62e4b1", ansi3:"#ffca75", ansi4:"#89abff",
      ansi6:"#65e2f5"}[stateTone[row.state]] || t.muted;
  }

  overview(t) {
    const total = this.current.length;
    const passed = this.current.filter(r => r.state === "已通过").length;
    const rail = h_flex().gap(2).h(5);
    const recent = this.current.slice(0, 24);
    for (const r of recent) rail.child(div().flex_1().h(5).rounded(1).bg(this.tone(r,t))
      .when(this.running(r), el => el.loop("opacity", {from:0.35, to:1, period:1400})));
    return v_flex().gap(8).px(12).py(10).flex_none().bg(t.chrome)
      .child(h_flex().justify_between().text_size(11).text_color(t.muted)
        .child(total > 24 ? "当前 · 最近 24 批" : "当前批次  " + total)
        .child("已通过  " + passed + " / " + total))
      .child(rail);
  }

  metadata(row, live, t) {
    const p = this.identity(row, live);
    const icon = !p?.icon ? svg("icons/agent.svg").size(16).text_color(t.muted)
      : p.tint ? svg(p.icon).size(16).text_color(t.foreground) : image(p.icon).w(16).h(16);
    const tone = this.tone(row,t);
    const line = h_flex().items_center().gap(7)
      .child(div().id("icon-" + key(row)).flex_none().tooltip([p?.name, row.profile?.name || row.worker].filter(Boolean).join(" · ")).child(icon))
      .child(div().flex_1().truncate().text_color(t.muted).text_size(11).child(row.profile?.name || row.worker));
    const info = h_flex().items_center().justify_between().text_size(11).text_color(t.muted)
      .child(div().flex_1().truncate().child("#" + row.batch));
    if (row.created_at) {
      const d = new Date(row.created_at * 1000);
      const pad = n => String(n).padStart(2, "0");
      info.child(div().text_color(t.muted).text_size(10).child(`${d.getMonth()+1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`));
    }
    line.child(h_flex().items_center().gap(4).px(6).py(2).rounded(4).bg(t.raised)
      .child(div().size(7).rounded(4).bg(tone)
        .when(this.running(row), el => el.loop("opacity", {from:0.3, to:1, period:1400})))
      .child(div().text_size(11).font_semibold().text_color(tone).child(this.running(row) ? "执行中" : row.state)));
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
      if (history.includes(row)) body.child(div().text_color(t.muted).child("历史批次 · 当时的结果"));
      if (unresolved.includes(row)) body.child(div().text_color(t.muted).child("待核对 · 无活动终端"));
      this.detail(body, row, live, t);
    } else if (!this.rows.length && !this.error) {
      body.child(v_flex().items_center().py(38).gap(8)
        .child(svg("mods/nexus-orchestrate/network.svg").w(144).h(90).text_color(c.accent))
        .child(div().font_semibold().text_size(15).child(this.pending ? "正在同步批次…" : "等待派发"))
        .child(div().text_color(t.muted).child("派发后可在这里跟踪进度")));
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
          .child("待核对 · 无活动终端  " + unresolved.length));
        unresolved.forEach(card);
      }
      if (history.length) {
        body.child(h_flex().id("toggle-history").flex_none().items_center().justify_between()
          .border_t(1).border_color(t.border).py(9).cursor_pointer().text_color(t.muted)
          .hover(el => el.text_color(c.accent))
          .on_click((_, cx) => { this.showHistory = !this.showHistory; cx.notify(); })
          .child("历史批次  " + history.length).child(this.showHistory ? "收起  ▴" : "展开  ▾"));
        if (this.showHistory) for (const r of history) {
          body.child(h_flex().id(key(r)).flex_none().items_center().gap(6).px(6).py(6)
            .rounded(5).cursor_pointer().text_color(t.muted).hover(el => el.bg(t.hover))
            .on_click((_, cx) => this.select(r, cx))
            .child(v_flex().flex_1().gap(3)
              .child(div().truncate().child(r.title))
              .child(div().text_size(11).truncate().child((r.profile?.name || r.worker) + " · #" + r.batch)))
            .child(div().flex_none().text_size(11).child(r.state)));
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
