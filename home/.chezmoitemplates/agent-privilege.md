{{ if eq (.profile | lower) "omarchy" -}}
- For authorized commands that require root on the Omarchy desktop, agents must use
  `pkexec <command> [args]`. Omarchy's Polkit dialog lets Dmitry authorize the command.
  Set a short reason with `omarchy-shell -q omarchy.polkit expect` using the command
  and arguments joined by spaces. Run tools that already handle elevation directly.
{{ else -}}
- Avoid commands that trigger interactive `sudo` prompts unless asked.
{{ if eq .chezmoi.hostname "DLCO-1" -}}
- When a command needs root here or on DLCO-2/3, run `fleet auth` first, then plain `sudo <cmd>`
  or `ssh dlco-2 sudo <cmd>` (not `pkexec`). `fleet auth` pops a password prompt on the
  desktop/laptop Dmitry is connected from and unlocks sudo on all three servers for 15 minutes.
  From a phone the popup cannot show; there, he runs it himself. If sudo over ssh still asks for
  a password, the shared connection is stale: `ssh -O exit <host>` and retry.
{{ else -}}
- When a command needs root and sudo asks for a password, give Dmitry the command to run himself.
{{ end -}}
{{ end -}}
