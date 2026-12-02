// Opens a tab with Neovim on the left (75%) and Claude Code on the right (25%),
// both in the focused terminal's folder. keys.json binds alt-shift-c to
// mod.open:nvim-claude.
// Herdr has no split-ratio argument, so this runs twice: as an overlay it reads the
// folder and opens a tab whose only pane is this mod; as that pane it measures the
// tab's width, splits Neovim beside itself, closes itself, splits Claude beside
// Neovim and drags the border so Claude keeps a quarter.
import { View, div } from "gpui-kit";
import { props, run, closeOverlay, focused, panes, settings, checking } from "herdr";

const NVIM_SHARE = 0.75;

function openTab() {
  const p = props();
  const from = focused();
  closeOverlay(p.overlay);
  run("tab.new", { space: from?.space, mod: "nvim-claude", props: { folder: from?.cwd ?? null } });
}

function buildSplit(width) {
  const self = panes().find((p) => p.mod === "nvim-claude" && p.focused) ?? panes().find((p) => p.mod === "nvim-claude");
  if (!self) return;
  const folder = props()?.folder ?? undefined;
  const before = new Set(panes().filter((p) => p.tab === self.tab).map((p) => p.pane));
  run("terminal.open", { argv: ["nvim"], folder, place: "right" });
  const nvim = panes().find((p) => p.tab === self.tab && !before.has(p.pane));
  run("pane.close", { pane: self.pane });
  if (!nvim) return;
  run("pane.split", { pane: nvim.pane, direction: "right", argv: ["claude"] });
  const zoom = Number(settings().zoom) || 1;
  run("pane.resize", { pane: nvim.pane, direction: "right", px: Math.round((width / zoom) * (NVIM_SHARE - 0.5)) });
}

export default class NvimClaude extends View {
  render() {
    if (checking()) return div();
    if (props()?.overlay) {
      if (!this.done) {
        this.done = true;
        openTab();
      }
      return div();
    }
    return div()
      .id("root")
      .size_full()
      .on_size_change((size) => {
        if (this.done || !size?.width) return;
        this.done = true;
        buildSplit(size.width);
      });
  }
}
