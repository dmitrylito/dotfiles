{{ if eq (.profile | lower) "omarchy" -}}
- For authorized commands that require root on the Omarchy desktop, agents must use
  `pkexec <command> [args]`. Omarchy's Polkit dialog lets Dmitry authorize the command.
  Set a short reason with `omarchy-shell -q omarchy.polkit expect` using the command
  and arguments joined by spaces. Run tools that already handle elevation directly.
{{ else -}}
- Avoid commands that trigger interactive `sudo` prompts unless asked.
- When a command needs root, run plain `sudo <cmd>` (not `sudo -n`, not `pkexec`): the cc-askpass
  plugin asks Dmitry for the password in a pane, here and for `ssh host sudo …`. The pane cannot
  show in the mobile app or Remote Control from a phone; there, sudo fails and he runs it himself.
{{ end -}}
