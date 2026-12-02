// Opens a tab with Neovim on the left (75%) and Claude Code on the right (25%),
// both in the focused terminal's folder. keys.json binds alt-shift-c to
// mod.open:nvim-claude.
// Herdr has no split-ratio argument, so the work is split between two copies:
// the overlay copy (a 2px window) runs every step, and the pane copy only exists to
// measure the new tab's width. The overlay must run the steps: the pane copy stops
// as soon as its own pane closes. Each step waits for the pane it made to show up,
// because commands land after run() returns.
import { View, div } from "gpui-kit";
import { props, run, closeOverlay, focused, panes, settings, checking, shared, setShared, notify } from "herdr";

const NVIM_SHARE = 0.75;
const WAIT_MS = 5000;
const POLL_MS = 50;

async function waitFor(cx, find) {
  for (let waited = 0; waited < WAIT_MS; waited += POLL_MS) {
    const found = find();
    if (found) return found;
    await cx.sleep(POLL_MS);
  }
  throw new Error("timed out");
}

const paneIds = () => new Set(panes().map((p) => p.pane));
const newPane = (before, test = () => true) => panes().find((p) => !before.has(p.pane) && test(p));

async function build(cx, overlay) {
  const from = focused();
  const folder = from?.cwd ?? undefined;
  const token = String(Date.now());
  const key = `nvim-claude:${token}`;
  try {
    let before = paneIds();
    run("tab.new", { space: from?.space, mod: "nvim-claude", props: { token } });
    const self = await waitFor(cx, () => newPane(before, (p) => p.mod === "nvim-claude"));
    const width = await waitFor(cx, () => shared(key));

    before = paneIds();
    run("pane.focus", { pane: self.pane });
    run("terminal.open", { argv: ["nvim"], folder, place: "right" });
    const nvim = await waitFor(cx, () => newPane(before, (p) => p.tab === self.tab));

    run("pane.close", { pane: self.pane });
    await waitFor(cx, () => !panes().some((p) => p.pane === self.pane));

    before = paneIds();
    run("pane.focus", { pane: nvim.pane });
    run("terminal.open", { argv: ["claude"], folder, place: "right" });
    await waitFor(cx, () => newPane(before, (p) => p.tab === self.tab));

    const zoom = Number(settings().zoom) || 1;
    run("pane.resize", { pane: nvim.pane, direction: "right", px: Math.round((width / zoom) * (NVIM_SHARE - 0.5)) });
  } catch (e) {
    notify({ title: "Neovim + Claude", body: String(e?.message ?? e), level: "error" });
  } finally {
    setShared(key, null);
    closeOverlay(overlay);
  }
}

export default class NvimClaude extends View {
  render(cx) {
    if (checking()) return div();
    const p = props() ?? {};
    if (p.overlay) {
      if (!this.started) {
        this.started = true;
        cx.spawn((cx) => build(cx, p.overlay));
      }
      return div();
    }
    return div()
      .id("root")
      .size_full()
      .on_size_change((size) => {
        if (p.token && size?.width && !this.reported) {
          this.reported = true;
          setShared(`nvim-claude:${p.token}`, size.width);
        }
      });
  }
}
