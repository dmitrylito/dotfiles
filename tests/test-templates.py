#!/usr/bin/env python3
# Isolated Chezmoi validation; invoke tests/test-templates.sh from any directory.
# Requires Python 3.11+, chezmoi, uv, bash, zsh and luac. No personal keys or config needed.

import argparse
import ast
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib


SOURCE = Path(__file__).resolve().parent.parent
FIXTURES = SOURCE / "tests/fixtures"
ENCRYPTED_FIXTURES = {
    "home/docker-appdata/homepage/encrypted_private_services.yaml.age": "[]\n",
    "home/dot_agents/skills/bambu-printer/encrypted_SKILL.md.age": "validation-only-skill\n",
    "home/.secrets.yaml.age": "".join(
        f"{group}:\n  VALIDATION_ONLY: '1'\n"
        + ("  GITHUB_PERSONAL_ACCESS_TOKEN: validation-only-token\n  OPS_CENTER_MCP_API_KEY: validation-only-ops-token\n" if group == "shared" else "")
        + ("  USERNAME: validation-only-user\n  PASSWORD: validation-only-pass\n" if group == "adguard" else "")
        + ("  KOMODO_URL: https://komodo.example.invalid\n  KOMODO_API_KEY: validation-only-key\n  KOMODO_API_SECRET: validation-only-secret\n" if group == "komodo" else "")
        for group in ("shared", "omada-mcp", "adguard", "gluetun", "caddy", "fc-api", "komodo")
    ),
    "secrets/moshi-pairing-token.age": "validation-only-token\n",
    "secrets/window-time-chrome-extension.pem.age": "validation-only-key\n",
    "secrets/codex-config-baseline.toml.age": (FIXTURES / "codex-config.toml").read_text(),
}
COMMAND_TIMEOUT = 120
APPLE_OMARCHY = "DLCO-5"


def run(command, env, cwd, input=None):
    result = subprocess.run(
        command, input=input, text=True, capture_output=True,
        env=env, cwd=cwd, timeout=COMMAND_TIMEOUT,
    )
    if result.returncode:
        raise RuntimeError(f"{command[0]} failed ({result.returncode}):\n{result.stderr[-8000:]}")
    return result.stdout


def check_syntax(name, contents, env, cwd):
    first = contents.splitlines()[0] if contents else ""
    if name.endswith(".py") or (first.startswith("#!") and "python" in first):
        ast.parse(contents, filename=name)
    elif name.endswith(".lua"):
        run(["luac", "-p", "-"], env, cwd, contents)
    elif name in (".aliases", ".zshrc", ".zshenv") or name.endswith(".zsh") or "zsh" in first:
        run(["zsh", "-f", "-n"], env, cwd, contents)
    elif name.endswith(".sh") or (first.startswith("#!") and "sh" in first):
        run(["bash", "-n"], env, cwd, contents)
    elif name.endswith(".toml"):
        tomllib.loads(contents)


def validate_case(profile, work, hostname, staged, scratch, base_env, age):
    label = f"{profile}-{str(work).lower()}-{hostname}"
    # debug is stored as omarchy plus the flag; other configs predate the key entirely.
    debug = profile == "debug"
    debug_data = {"debug": True} if debug else {}
    if debug:
        profile = "omarchy"
    home = scratch / label
    config_dir = home / ".config/chezmoi"
    config_dir.mkdir(parents=True)
    env = base_env | {
        "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
        "XDG_DATA_HOME": str(home / ".local/share"),
        "XDG_STATE_HOME": str(home / ".local/state"),
        "XDG_CACHE_HOME": str(home / ".cache"),
    }
    config = {
        "sourceDir": str(staged), "workingTree": str(staged), "destDir": str(home),
        "encryption": "age", "useBuiltinAge": True, "age": age,
        "data": {"profile": profile, "work": work} | debug_data,
        "git": {"autoCommit": False, "autoPush": False},
    }
    (config_dir / "chezmoi.json").write_text(json.dumps(config))
    override = json.dumps({"chezmoi": {"hostname": hostname, "os": "darwin" if profile == "mac" else "linux", "arch": "arm64" if profile == "mac" or hostname == APPLE_OMARCHY else "amd64"}})
    command = ["chezmoi", "--no-tty", "--override-data", override]
    print(f"validating {label}", flush=True)
    rendered_config = run(
        command + ["execute-template", "--init"], env, home,
        (staged / "home/.chezmoi.toml.tmpl").read_text(),
    )
    rendered_data = tomllib.loads(rendered_config)["data"]
    assert (rendered_data["profile"], rendered_data["debug"]) == (profile, debug), label
    state = json.loads(run(command + ["dump", "--format=json"], env, home))
    for name, entry in state.items():
        if "contents" in entry:
            check_syntax(name, entry["contents"], env, home)
    for path in (staged / "home").rglob("modify_*"):
        if path.is_file():
            contents = path.read_text()
            if path.suffix == ".tmpl":
                contents = run(command + ["execute-template"], env, home, contents)
            check_syntax(path.name.removesuffix(".tmpl"), contents, env, home)
    plugins = state[".zshrc"]["contents"].split("plugins=(", 1)[1].split(")", 1)[0].split()
    assert ("archlinux" in plugins) == (profile != "mac"), label
    tools = tomllib.loads(state[".config/mise/config.toml"]["contents"])["tools"]
    if profile == "server" and hostname != "DLCO-1":
        assert tools == {}, label
    else:
        assert ("agy" in tools) == (not debug) and ("codex" in tools) == (profile != "server"), label
    if debug:
        for target in (".config/systemd/user/moshi-transcript-repair.service", ".config/voxtype/config.toml",
                       ".config/opencode/opencode.json", ".config/chromium/NativeMessagingHosts/dev.dmitrylito.window_time.json",
                       ".config/google-chrome/NativeMessagingHosts/dev.dmitrylito.window_time.json"):
            assert target not in state, f"{label}: {target}"
        for target in (".zshrc", ".config/herdr-app/keys.json",
                       ".config/nvim/init.lua", ".config/git/config"):
            assert target in state, f"{label}: {target}"
    assert (".config/hypr/hyprland.lua" in state) == (profile == "omarchy"), label
    if profile == "omarchy":
        apple = hostname == APPLE_OMARCHY
        thinkpad = hostname == "DLCO-TP"
        superwhisper = apple or thinkpad
        bindings = state[".config/hypr/bindings.lua"]["contents"]
        assert ("voxtype record" in bindings) == (not superwhisper), label
        assert ("superwhisper start" in bindings) == superwhisper, label
        assert ("voxtype record" in state[".config/hypr/chezmoi.lua"]["contents"]) == (not superwhisper), label
        shell = json.loads(state[".config/omarchy/shell.json"]["contents"])
        bar = shell["bar"]["layout"]
        assert any(widget["id"] == "superwhisper.panel" for widget in bar["right"] + bar["tray"]) == apple, label
        assert (shell["bar"]["background"] == "opaque") == thinkpad, label
        assert "switch:on:Lid Switch" not in bindings, label
        assert ("allow_tearing = false" in state[".config/hypr/looknfeel.lua"]["contents"]) == thinkpad, label
        assert ("solaar" in state[".config/hypr/autostart.lua"]["contents"]) != thinkpad, label
        assert ("scale = 1 })" in state[".config/hypr/chezmoi.lua"]["contents"]) != apple, label
        if not debug:
            for target in (".config/voxtype/config.toml", ".config/systemd/user/dotoold.service"):
                assert (target in state) == (not apple and not thinkpad), f"{label}: {target}"
            assert (".config/systemd/user/autoframe.service" in state) == (hostname in ("DLCO-Home", "fcoffice")), f"{label}: autoframe"
    assert (".config/secrets/github-mcp.env" in state) == (profile == "server"), label
    assert (".config/secrets/adguard.env" in state) == (profile == "server"), label
    if profile == "server":
        assert state[".config/secrets/github-mcp.env"]["contents"].strip() == "GITHUB_PERSONAL_ACCESS_TOKEN=validation-only-token", label
        adguard_env = state[".config/secrets/adguard.env"]["contents"]
        assert "USERNAME=validation-only-user" in adguard_env and "ORIGIN_PASSWORD=validation-only-pass" in adguard_env and "<no value>" not in adguard_env, label
    assert ("ROCR_VISIBLE_DEVICES=0" in state[".zshenv"]["contents"]) == (profile == "omarchy" and hostname == "fcoffice"), label
    for unit in ("minecraft-save.service", "minecraft-save.timer", "timers.target.wants/minecraft-save.timer"):
        assert (f".config/systemd/user/{unit}" in state) == (profile == "server" and hostname == "DLCO-1"), f"{label}: {unit}"
    is_dlco1 = profile == "server" and hostname == "DLCO-1"
    for target in (
        ".config/secrets/komodo.env",
        ".local/bin/dlco-askpass",
        ".local/bin/fleet",
        ".local/libexec/fleet-tui.py",
        ".zsh/completions/_fleet",
        ".agents/skills/dlco-fleet/SKILL.md",
        ".claude/skills/dlco-fleet",
        ".codex/skills/dlco-fleet",
    ):
        assert (target in state) == is_dlco1, f"{label}: {target}"
    if is_dlco1:
        komodo_env = state[".config/secrets/komodo.env"]["contents"]
        assert "KOMODO_URL=https://komodo.example.invalid" in komodo_env and "KOMODO_API_KEY=validation-only-key" in komodo_env and "KOMODO_API_SECRET=validation-only-secret" in komodo_env and "<no value>" not in komodo_env, label
    for name, entry in state.items():
        if name.startswith(".agents/rules/") and name.endswith(".md"):
            contents = entry["contents"]
            assert contents.startswith("---\ntrigger:"), f"{label}: {name} missing trigger frontmatter"
            assert len(contents.encode("utf-8")) < 24000, f"{label}: {name} exceeds 24KB"
    assert (".agents/rules/hyprland.md" in state) == (profile == "omarchy"), f"{label}: .agents/rules/hyprland.md"
    assert (".claude/rules/hyprland.md" in state) == (profile == "omarchy"), f"{label}: .claude/rules/hyprland.md"
    assert (".gemini/config/config.json" in state) == (not debug), f"{label}: config.json"
    assert (".gemini/config/rules.json" in state) == (not debug), f"{label}: rules.json"
    assert (".gemini/config/skills.json" in state) == (not debug), f"{label}: skills.json"
    if not debug:
        agy_cfg = json.loads(state[".gemini/config/config.json"]["contents"])
        assert agy_cfg["plugins"]["swarm"]["enabled"] is False, f"{label}: agy swarm"
        rules_cfg = json.loads(state[".gemini/config/rules.json"]["contents"])
        skills_cfg = json.loads(state[".gemini/config/skills.json"]["contents"])
        assert rules_cfg == {"entries": [{"path": f"{home}/.agents/rules"}]}, f"{label}: rules.json"
        assert skills_cfg == {"entries": [{"path": f"{home}/.agents/skills"}]}, f"{label}: skills.json"
    assert ".gemini/config/agents/implementer.md" not in state, f"{label}: stale agy agent"
    assert ".config/herdr-core/templates/agy.md" not in state, f"{label}: stale agy template"
    for tmpl in ("scout", "implementer", "reviewer", "orch"):
        key = f".config/herdr-core/templates/{tmpl}.md"
        assert key in state and state[key]["contents"].strip(), f"{label}: {key}"
    assert "docker-appdata/homepage/services.yaml" not in state, label
    assert ".config/systemd/user/codex-remote.service" not in state, label
    if profile == "server" and hostname != "DLCO-1":
        assert ".codex/config.toml" not in state, label
        assert ".config/carapace/specs" not in state, label
    else:
        codex = tomllib.loads(state[".codex/config.toml"]["contents"])
        assert codex["features"]["daemon_auto_start"] is False, label
        assert codex["project_doc_max_bytes"] == 65536, label
        for plugin in (
            "github@openai-curated",
            "slack@openai-curated",
            "sites@openai-bundled",
            "code-simplifier@claude-plugins-official",
        ):
            assert codex["plugins"][plugin]["enabled"] is False, f"{label}: codex plugin {plugin}"
        assert "browser@openai-bundled" not in codex["plugins"], label
        assert "pdf@openai-primary-runtime" not in codex["plugins"], label
        codex_agents = state[".codex/AGENTS.md"]["contents"]
        assert "# Say it plainly" in codex_agents and "# Build features" in codex_agents, label
        assert "trigger:" not in codex_agents, label
        ops_mcp = codex["mcp_servers"]["ops-center"]
        assert ops_mcp["url"] == "http://127.0.0.1:8052/mcp", label
        assert ops_mcp["enabled"] is True, label
        assert ops_mcp["http_headers"]["Authorization"] == "Bearer validation-only-ops-token", label
    settings = json.loads(state[".claude/settings.json"]["contents"])
    assert settings["env"]["CLAUDE_CODE_SUBAGENT_MODEL"] == "sonnet", label
    for plugin in (
        "security-guidance@claude-plugins-official",
        "code-simplifier@claude-plugins-official",
        "github@claude-plugins-official",
        "linear@claude-plugins-official",
        "sentry@claude-plugins-official",
    ):
        assert settings["enabledPlugins"][plugin] is False, f"{label}: claude plugin {plugin}"
    assert settings["enabledPlugins"]["pyright-lsp@claude-plugins-official"] is True, label
    assert any(f"under {home} with" in rule for rule in settings["autoMode"]["allow"]), label
    hook_modifier = run(
        command + ["execute-template"], env, home,
        (staged / "home/dot_codex/modify_hooks.json.tmpl").read_text(),
    )
    hook_script = home / "check-codex-hooks.py"
    hook_script.write_text(hook_modifier)
    events = ("PermissionRequest", "SessionStart", "Stop", "UserPromptSubmit")
    custom = {"type": "command", "command": "custom-hook"}
    stale = {"type": "command", "command": "'/old/bin/moshi-hook' codex-hook"}
    fixture = {"description": "preserved", "hooks": {
        event: [{"matcher": "startup", "hooks": [custom, stale, stale]}]
        for event in events
    }}
    fixture["hooks"]["PostToolUse"] = [{"hooks": [custom]}]
    for initial in ({}, fixture):
        output = run([sys.executable, str(hook_script)], env, home, json.dumps(initial))
        merged = json.loads(output)
        for event in events:
            expected = [{"matcher": "startup", "hooks": [custom]}] if initial else []
            expected.append({"hooks": [{
                "type": "command",
                "command": f"'{home}/.local/bin/moshi-hook' codex-hook",
            }]})
            assert merged["hooks"].get(event, []) == expected, f"{label}: {event} hooks"
        if initial:
            assert merged["description"] == fixture["description"], label
            assert merged["hooks"]["PostToolUse"] == fixture["hooks"]["PostToolUse"], label
        assert run([sys.executable, str(hook_script)], env, home, output) == output, label


def main():
    parser = argparse.ArgumentParser(description="Validate disposable Chezmoi renders without personal configuration.")
    parser.add_argument("--installed-omarchy", action="store_true", help="also validate against the installed Omarchy entrypoint")
    args = parser.parse_args()
    tools = {}
    for tool in ("chezmoi", "uv", "bash", "zsh", "luac"):
        if shutil.which(tool) is None:
            parser.error(f"missing prerequisite: {tool}; see docs/validation.md")
        tools[tool] = shutil.which(tool)
    with tempfile.TemporaryDirectory(prefix="chezmoi-validation-") as directory:
        scratch = Path(directory)
        binaries = scratch / "bin"
        binaries.mkdir()
        for name, path in tools.items():
            (binaries / name).symlink_to(path)
        (binaries / "python3").symlink_to(sys.executable)
        staged = scratch / "source"
        shutil.copytree(SOURCE, staged, symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        found = {
            str(path.relative_to(staged)) for path in staged.rglob("*")
            if path.is_file() and (path.name.startswith("encrypted_") or path.suffix == ".age")
        }
        if found != ENCRYPTED_FIXTURES.keys():
            raise RuntimeError(f"Update encrypted fixture inventory: {found ^ ENCRYPTED_FIXTURES.keys()}")
        home = scratch / "bootstrap"
        home.mkdir()
        env = {
            "PATH": f"{binaries}:/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(home), "LANG": "C.UTF-8",
            "XDG_CONFIG_HOME": str(home / ".config"), "XDG_DATA_HOME": str(home / ".local/share"),
            "XDG_CACHE_HOME": str(home / ".cache"), "XDG_STATE_HOME": str(home / ".local/state"),
            "UV_CACHE_DIR": str(scratch / "uv-cache"), "UV_PYTHON": sys.executable,
            "UV_PYTHON_DOWNLOADS": "never", "OMARCHY_PATH": str(scratch / "omarchy"),
        }
        identity = scratch / "identity.txt"
        run(["chezmoi", "age-keygen", "-o", str(identity)], env, home)
        recipient = next(line.split(": ", 1)[1] for line in identity.read_text().splitlines() if line.startswith("# public key: "))
        age = {"identity": str(identity), "recipient": recipient}
        config_dir = home / ".config/chezmoi"
        config_dir.mkdir(parents=True)
        (config_dir / "chezmoi.json").write_text(json.dumps({"encryption": "age", "useBuiltinAge": True, "age": age}))
        for name, contents in ENCRYPTED_FIXTURES.items():
            (staged / name).write_text(run(["chezmoi", "encrypt"], env, home, contents))
        upstream = Path(env["OMARCHY_PATH"]) / "config/hypr/hyprland.lua"
        upstream.parent.mkdir(parents=True)
        shutil.copyfile(FIXTURES / "hyprland.lua", upstream)
        for profile, hostname in (("omarchy", "validation-host"), ("debug", "validation-host"), ("server", "validation-host"), ("mac", "validation-host"), ("omarchy", "fcoffice"), ("omarchy", APPLE_OMARCHY), ("omarchy", "DLCO-TP"), ("server", "DLCO-1"), ("server", "DLCO-2"), ("server", "DLCO-3")):
            for work in (False, True):
                validate_case(profile, work, hostname, staged, scratch, env, age)
        if args.installed_omarchy:
            installed = Path(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy"))
            contents = run([sys.executable, str(staged / "home/dot_config/hypr/modify_hyprland.lua")], env | {"OMARCHY_PATH": str(installed)}, home, "")
            check_syntax("hyprland.lua", contents, env, home)
            print(f"installed Omarchy entrypoint validated: {installed}")
    print("all 20 fixture-based profile/role/host combinations passed")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.TimeoutExpired, AssertionError, SyntaxError, ValueError) as error:
        sys.exit(str(error))
