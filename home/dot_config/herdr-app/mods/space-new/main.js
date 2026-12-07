// Pick a machine and open a new space there. keys.json binds alt-shift-n to
// mod.open:space-new. Type to filter, ↑/↓ or Tab to move, Enter to create, Esc to leave.
// Machines whose layout is "unavailable" (offline) are listed but dimmed and skipped.

import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { machines, spaces, run, theme, props, closeOverlay } from "herdr";

export default class SpaceNew extends View {
  init(_props, cx) {
    this.filter = "";
    this.at = null;
    this.input = InputState.new({ placeholder: "Machine…" });
    this.input.on("change", (_e, cx) => {
      this.filter = this.input.value();
      this.at = 0;
      cx.notify();
    });
    this.input.on("submit", () => this.go(this.rows().filter((r) => r.ok)[this.at ?? 0]));
    this.input.focus();
    cx.timer.after(600, () => this.input.focus());
    this.handle = cx.focus_handle();
  }

  close() {
    closeOverlay(props().overlay);
  }

  rows() {
    const f = this.filter.toLowerCase();
    const list = machines().length ? machines() : [{ name: null, layout: "ready" }];
    return list
      .map((m) => ({ machine: m.name, label: m.name ?? "this computer", ok: m.layout !== "unavailable", layout: m.layout }))
      .filter((r) => !f || r.label.toLowerCase().includes(f));
  }

  go(r) {
    if (!r) return;
    this.close();
    run("space.new", { machine: r.machine ?? "" });
  }

  render() {
    const t = theme();
    const rows = this.rows();
    const pickable = rows.filter((r) => r.ok);
    if (this.at === null) {
      const here = spaces().find((s) => s.active)?.machine ?? null;
      this.at = Math.max(0, pickable.findIndex((r) => r.machine === here));
    }
    this.at = Math.max(0, Math.min(this.at, pickable.length - 1));
    const sel = pickable[this.at];
    const count = (m) => spaces().filter((s) => (s.machine ?? null) === m).length;

    const row = (r) =>
      h_flex()
        .id(`sn-${r.label}`)
        .px(10)
        .h(32)
        .flex_none()
        .rounded(7)
        .gap(10)
        .items_center()
        .when(r.ok, (el) => el.cursor_pointer().hover((s) => s.bg(t.hover)).on_click(() => this.go(r)))
        .when(r === sel, (el) => el.bg(t.hover))
        .child(div().w(12).text_color(r.ok ? t.muted : t.dim).child("+"))
        .child(div().flex_1().truncate().text_color(r.ok ? t.foreground : t.dim).child(r.label))
        .child(div().text_size(11).text_color(t.dim).child(r.ok ? `${count(r.machine)} spaces` : r.layout));

    return v_flex()
      .id("space-new")
      .track_focus(this.handle)
      .w_full()
      .min_h(0)
      .p(18)
      .gap(10)
      .bg(t.popover)
      .text_size(13)
      .on_key_down((e, cx) => {
        const k = e.key;
        const n = Math.max(1, pickable.length);
        if (k === "escape") return this.close();
        if (k === "down" || (k === "tab" && !e.modifiers.shift)) this.at = (this.at + 1) % n;
        else if (k === "up" || (k === "tab" && e.modifiers.shift)) this.at = (this.at + n - 1) % n;
        else return;
        cx.stop_propagation();
        cx.notify();
      })
      .child(div().text_size(15).font_semibold().text_color(t.foreground).child("New space on…"))
      .child(
        h_flex().h(36).flex_none().px(10).items_center().rounded(9).border_1().border_color(t.accent).bg(t.background)
          .child(Input.new(this.input).flex_1().h_full().text_size(12.8).text_color(t.foreground)),
      )
      .child(v_flex().gap(2).children(rows.map(row)));
  }
}
