// Ctrl+H/J/K/L across Neovim windows and Herdr panes, like vim-tmux-navigator.
// keys.json binds ctrl-h/j/k/l to nvim-nav.<direction>; a copy must stay docked in
// a layout: layouts/main-nav.json (a clone of main) docks it as a 0px block. Without
// a shown copy the keys do nothing.
// If the focused terminal runs a Neovim that registered its socket in
// ~/.cache/herdr-nav/<terminal id> (nvim: lua/config/herdr_nav.lua), Neovim moves
// between its own windows and answers "edge" at its border. Otherwise, or on any
// failure, Herdr's pane.go moves to the neighboring pane.
import { View, div } from "gpui-kit";
import { nextCommand, focused, run, exec, checking } from "herdr";

const VIM_KEY = { left: "h", down: "j", up: "k", right: "l" };
const NVIM_TIMEOUT_MS = 1000;

// One shell round trip, so it also works for terminals on other machines ("dlco-1/t2f").
const ASK_NVIM = 'f="$HOME/.cache/herdr-nav/$1"; [ -r "$f" ] || exit 1; { read -r server; read -r nvim; } < "$f"; exec "${nvim:-nvim}" --server "$server" --remote-expr "v:lua.HerdrNav(\'$2\')"';

async function moveInNvim(terminal, key) {
  const slash = terminal.indexOf("/");
  const on = slash === -1 ? null : terminal.slice(0, slash);
  const id = slash === -1 ? terminal : terminal.slice(slash + 1);
  try {
    const r = await exec("sh", ["-c", ASK_NVIM, "sh", id, key], { on, timeout: NVIM_TIMEOUT_MS });
    return r.code === 0 && r.stdout.trim() === "moved";
  } catch {
    return false;
  }
}

async function go(direction) {
  const terminal = focused()?.terminal;
  if (terminal && (await moveInNvim(terminal, VIM_KEY[direction]))) return;
  run("pane.go", { direction });
}

export default class NvimNav extends View {
  render(cx) {
    if (!this.started && !checking()) {
      this.started = true;
      cx.spawn(async () => {
        for (;;) {
          const command = await nextCommand();
          if (command in VIM_KEY) await go(command);
        }
      });
    }
    return div().size_full();
  }
}
