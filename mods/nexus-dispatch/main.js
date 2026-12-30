import { PathBuilder, Background, View, div, image, svg } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, ScrollHandle } from "gpui-base";
import { shared, setShared, settings, appHome, checking, closeOverlay, exec, knownAgents, props, theme } from "herdr";

function headerFill(fill) {
  const rect = PathBuilder.fill().move_to("0%", "0%").line_to("100%", "0%").line_to("100%", "100%").line_to("0%", "100%").close().build();
  return globalThis.window.paint_path(rect, fill).absolute().top(0).left(0).size_full();
}

function palette() {
  const dark = settings().dark;
  const accent = dark ? "#65e2f5" : "#006c85";
  const tint = dark ? "#163443" : "#daf4fa";
  return { accent, tint, edge: dark ? "#285565" : "#96cbd6",
    header: Background.linear_gradient(110, tint, theme().chrome) };
}

const orderKey = "nexus-dispatch.profileOrder";
const cardHeight = 100, gap = 14, inset = 16;
function ordered(rows) {
  const ids = shared(orderKey);
  if (!Array.isArray(ids)) return rows;
  // Stable sort keeps new profiles in creation order after the saved roles.
  const rank = new Map(ids.map((id, i) => [id, i]));
  return rows.sort((a,b) => (rank.get(a.id) ?? ids.length) - (rank.get(b.id) ?? ids.length));
}

const labels = { name: "Role name", duty: "Responsibilities", launch: "Launch command" };
const hints = { name: "e.g. Frontend developer", duty: "What should this Worker handle?", launch: "pi --model deepseek/deepseek-flash --thinking max" };
const quote = s => /^[\w./+-]+$/.test(s) ? s : "'" + s.replace(/'/g, "'\\''") + "'";

// Show profile validation errors in the language of the dialog.
const profileErrors = {
  "请填写名称、职责、Agent 和启动命令。": "Enter a role name, responsibilities, agent, and launch command.",
  "请填写启动命令。": "Enter a launch command.",
  "配置已变更，请重新打开后再编辑。": "This profile has changed. Reopen it before editing.",
  "No closing quotation": "Close the quotation marks in the launch command.",
};

async function registry(...args) {
  const out = await exec("python3", [appHome() + "/mods/nexus-orchestrate/batches.py", ...args]);
  if (out.code) {
    const error = out.stderr.trim();
    throw Error(profileErrors[error] || error || "Could not access Worker profiles.");
  }
  return out.stdout;
}

export default class WorkerSettings extends View {
  init(_, cx) {
    this.scroll = ScrollHandle.new();
    this.rows = [];
    this.agents = [];
    this.fields = {};
    this.editing = false;
    this.busy = true;
    this.error = "";
    for (const key of Object.keys(labels))
      this.fields[key] = InputState.new({value:"", placeholder:hints[key]});
    if (!checking()) cx.spawn(async cx => {
      try {
        const [data, agents] = await Promise.all([registry("profiles"), knownAgents()]);
        this.rows = ordered(JSON.parse(data));
        this.agents = agents.filter(a => a.installed && a.run?.length);
        if (!this.rows.length && this.agents.length) this.edit(null, cx);
      } catch (e) { this.error = String(e.message || e); }
      finally { this.busy = false; cx.notify(); }
    });
  }

  edit(row, cx) {
    this.editing = true;
    this.row = row;
    const agent = this.agents[0];
    this.agent = row?.agent || agent?.key;
    this.fields.name.set_value(row?.name || "");
    this.fields.duty.set_value(row?.duty || "");
    this.fields.launch.set_value(row?.launch || agent?.run.map(quote).join(" ") || "");
    this.confirmRemove = false;
    this.error = "";
    this.fields.name.focus();
    cx.notify();
  }

  save(remove, cx) {
    if (this.busy) return;
    if (remove && !this.confirmRemove) {
      this.confirmRemove = true;
      cx.notify();
      return;
    }
    const args = [remove ? "remove-profile" : "save-profile"];
    if (this.row) args.push("--id", this.row.id, "--version", String(this.row.version));
    if (!remove) {
      if (!this.agents.some(a => a.key === this.agent)) {
        this.error = "Select an agent installed on this machine.";
        cx.notify();
        return;
      }
      args.push("--agent", this.agent);
      for (const [key, field] of Object.entries(this.fields)) args.push("--" + key, field.value().trim());
    }
    this.busy = true;
    cx.spawn(async cx => {
      try {
        await registry(...args);
        this.editing = false;
        this.error = "";
        this.rows = ordered(JSON.parse(await registry("profiles")));
      } catch (e) { this.error = String(e.message || e); }
      finally { this.busy = false; cx.notify(); }
    });
  }

  action(label, id, fn, primary = false) {
    const t = theme();
    const c = palette();
    const ink = id === "remove" ? t.ansi1 : c.accent;
    return div().id(id).px(11).py(6).rounded(6).cursor_pointer().font_semibold()
      .border(1).border_color(primary ? c.accent : t.input)
      .bg(primary ? c.accent : t.surface).text_color(primary ? t.chrome : id === "remove" ? ink : t.foreground)
      .hover(el => primary ? el.bg(t.solid).text_color(t.solid_foreground) : el.border_color(ink))
      .on_click((_,cx) => { if (!this.busy) fn(cx); }).child(label);
  }

  field(key) {
    const t = theme();
    return v_flex().gap(6).flex_none().child(div().font_semibold().child(labels[key]))
      .child(Input.new(this.fields[key]).h(36).px(10).items_center().bg(t.background)
        .border(1).border_color(t.input).rounded(5).text_color(t.foreground));
  }

  target(e) {
    if (!e.local_position) return -1;
    const {width, height} = this.scroll.viewport_size();
    const zoom = settings().zoom || 1;
    const x = e.local_position.x / zoom, y = e.local_position.y / zoom;
    if (x < 0 || x > width || y < 0 || y > height) return -1;
    const index = Math.floor((y + this.scroll.offset().y - inset + gap/2) / (cardHeight + gap));
    return Math.max(0, Math.min(index, this.rows.length - 1));
  }

  track(e, cx) {
    const drag = this.drag;
    if (!drag) return;
    if (e.pressed_button !== "left") {
      this.drag = null;
      cx.notify();
      return;
    }
    drag.event = e;
    const over = this.target(e);
    if (drag.over !== over) {
      drag.over = over;
      cx.notify();
    }
    if (over < 0 || drag.scrolling) return;
    const y = e.local_position.y / (settings().zoom || 1);
    const height = this.scroll.viewport_size().height;
    const step = y < 26 ? -1 : y > height - 26 ? 1 : 0;
    if (!step || over + step < 0 || over + step >= this.rows.length) return;
    drag.scrolling = true;
    cx.timer.after(220, cx => {
      if (this.drag !== drag) return;
      const point = drag.event.local_position;
      const current = point.y / (settings().zoom || 1);
      if (this.target(drag.event) === over && (step < 0 ? current < 26 : current > height - 26)) {
        this.scroll.scroll_to_item(over + step);
        cx.notify();
      }
      cx.timer.after(50, cx => {
        if (this.drag !== drag) return;
        drag.scrolling = false;
        this.track(drag.event, cx);
      });
    });
  }

  drop(e, cx) {
    if (!this.drag) return;
    const {from} = this.drag;
    this.drag = null;
    const to = this.target(e);
    if (to >= 0 && to !== from) {
      const [row] = this.rows.splice(from, 1);
      this.rows.splice(to, 0, row);
      setShared(orderKey, this.rows.map(r => r.id));
    }
    cx.notify();
  }

  render() {
    const t = theme();
    const c = palette();
    const body = v_flex().id(this.editing ? "settings-form" : "settings-scroll")
      .overflow_y_scrollbar().flex_1().min_h(0).p(inset).gap(gap)
      .when(!this.editing, el => el.track_scroll(this.scroll));
    const footer = h_flex().flex_none().items_center().gap(8).px(16).py(12).border_t(1).border_color(t.border).justify_end();
    if (this.editing) {
      body.child(this.field("name")).child(this.field("duty"));
      const choices = h_flex().flex_wrap().gap(5);
      for (const a of this.agents) choices.child(this.action(a.name, a.key, cx => {
        if (this.agent !== a.key) this.fields.launch.set_value(a.run.map(quote).join(" "));
        this.agent = a.key;
        cx.notify();
      }, this.agent === a.key));
      body.child(v_flex().gap(4).child(div().text_color(t.muted).child("Agent")).child(choices));
      if (!this.agents.length || (this.agent && !this.agents.some(a => a.key === this.agent)))
        body.child(div().text_color(t.blocked).child("This agent is unavailable. Check that it is installed on this machine."));
      body.child(this.field("launch"));
      if (this.row) footer.child(this.action(this.confirmRemove ? "Confirm deletion" : "Delete profile", "remove", cx => this.save(true,cx)));
      footer.child(div().flex_1()).child(this.action("Cancel", "cancel", cx => { this.editing = false; this.error = ""; cx.notify(); }))
        .child(this.action("Save", "save", cx => this.save(false,cx), true));
    } else {
      if (!this.rows.length) body.child(div().text_color(t.muted).child(this.busy ? "Loading profiles…" : "No Worker profiles yet."));
      for (const [index,row] of this.rows.entries()) {
        const a = this.agents.find(agent => agent.key === row.agent);
        const mark = !a?.icon ? svg("icons/agent.svg").size(20).text_color(c.accent)
          : a.tint ? svg(a.icon).size(20).text_color(t.foreground) : image(a.icon).w(20).h(20);
        const drag = this.drag;
        const target = drag?.over === index && drag.from !== index;
        body.child(h_flex().id(row.id).relative().flex_none().h(cardHeight).items_center()
          .rounded(8).border(1).border_color(t.border).bg(t.surface)
          .when(!drag, el => el.hover(el => el.bg(t.hover).border_color(c.accent)))
          .when(drag?.from === index, el => el.bg(c.tint).opacity(0.65))
          .when(target, el => el.child(div().absolute().left(0).right(0).h(3).bg(c.accent)
            .when(drag.from < index, line => line.bottom(0))
            .when(drag.from > index, line => line.top(0))))
          .child(h_flex().id("grip-"+row.id).w(34).h_full().flex_none().items_center().justify_center()
            .cursor_grab().text_color(t.muted).hover(el => el.text_color(c.accent))
            .on_mouse_down("left", (_,cx) => {
              if (this.busy || this.rows.length < 2) return;
              this.drag = {from:index, over:index};
              cx.stop_propagation();
              cx.notify();
            }).child(svg("mods/nexus-dispatch/grip.svg").w(16).h(20)))
          .child(h_flex().id("edit-"+row.id).flex_1().min_w(0).h_full().items_center().gap(12).pr(12).cursor_pointer()
          .on_click((_,cx) => { if (!this.busy && !this.drag) this.edit(row,cx); })
          .child(v_flex().size(36).rounded(8).bg(t.chrome).items_center().justify_center().child(mark))
          .child(v_flex().flex_1().min_w(0).gap(5)
            .child(h_flex().items_center().gap(8)
              .child(div().truncate().font_semibold().text_size(15).child(row.name))
              .child(div().flex_none().rounded(4).px(6).py(2).bg(c.tint).text_size(11).text_color(c.accent).child(a?.name || row.agent)))
            .child(div().truncate().child(row.duty))
            .child(div().id("cmd-"+row.id).truncate().tooltip(row.launch).text_size(11).text_color(t.muted).child("›_  " + row.launch)))
          .child(div().text_size(18).text_color(c.accent).child("›"))));
      }
      footer.child(div().flex_1().text_color(t.muted).child(this.rows.length + (this.rows.length === 1 ? " role" : " roles")
        + (this.rows.length > 1 ? "  ·  Drag to reorder" : "")))
        .child(this.action("+ Add Worker", "new", cx => this.edit(null,cx), true));
    }
    // The scroll element's event bounds move with its content. Listen on the fixed viewport.
    const viewport = v_flex().id("settings-viewport").flex_1().min_h(0).child(body)
      .when(!this.editing, el => el
        .on_window_mouse_move((e,cx) => this.track(e,cx))
        .on_window_mouse_up("left", (e,cx) => this.drop(e,cx)));
    return v_flex().size_full().bg(t.popover).text_color(t.foreground).text_size(13)
      .child(h_flex().flex_none().px(16).py(13).gap(10).items_center().relative().child(headerFill(c.header)).border_b(1).border_color(c.edge)
        .child(svg("icons/agent.svg").size(22).text_color(c.accent))
        .child(div().flex_1().text_size(17).font_semibold().child(this.editing ? (this.row ? "Edit Worker" : "Add Worker") : "Configure Workers"))
        .child(this.action("Close","close", () => closeOverlay(props().overlay))))
      .child(viewport).when(Boolean(this.error), el => el.child(div().px(16).text_color(t.blocked).child(this.error))).child(footer);
  }
}
