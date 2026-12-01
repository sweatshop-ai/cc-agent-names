#!/usr/bin/env python3
"""A plugin install wires the status line itself, from the SessionStart hook.

Run: python3 tests/test_statusline_plugin.py

Each case lays this checkout out as Claude Code's plugin cache does
(`<config>/plugins/cache/<marketplace>/agent-names/<version>/`) under a throwaway
CLAUDE_CONFIG_DIR, runs the hook as a plugin hook, and then reads what is in
settings.json and what its status line command prints.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
failures = []


def check(label, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {label}{'' if condition else f'  -- {detail}'}")
    if not condition:
        failures.append(label)


def plugin(cfg, version="1.0.0"):
    """This checkout, installed in the config's plugin cache as `version`."""
    root = Path(cfg) / "plugins" / "cache" / "mkt" / "agent-names" / version
    for part in ("hooks", "scripts", "data"):
        shutil.copytree(ROOT / part, root / part,
                        ignore=shutil.ignore_patterns("__pycache__"))
    return root


def env_for(cfg, **more):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("CLAUDE_", "CAN_", "AGENT_NAME")) and k != "TMUX_PANE"}
    return dict(env, CLAUDE_CONFIG_DIR=str(cfg), **more)


def hook(cfg, root, event="SessionStart", plugin_env=True):
    """Run the hook of `root`; the text it adds to the session's context."""
    more = {"CLAUDE_PLUGIN_ROOT": str(root)} if plugin_env else {}
    sid = "s-1"
    record(cfg, sid)
    r = subprocess.run(
        [sys.executable, str(root / "hooks" / "session_start_name.py")],
        input=json.dumps({"session_id": sid, "hook_event_name": event, "cwd": str(cfg)}),
        env=env_for(cfg, **more), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout else ""


def record(cfg, sid):
    """A live peer record for this process, so the hook does not wait for one."""
    sessions = Path(cfg) / "sessions"
    sessions.mkdir(parents=True, exist_ok=True)
    start = ""
    if Path("/proc/self/stat").exists():
        start = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19]
    (sessions / f"{os.getpid()}.json").write_text(json.dumps(
        {"pid": os.getpid(), "procStart": start, "sessionId": sid, "kind": "interactive",
         "cwd": str(cfg), "name": "app-1f", "nameSource": "derived"}))


def settings(cfg):
    return json.loads((Path(cfg) / "settings.json").read_text())


def bar(cfg, name="Yuki"):
    """What the configured statusLine command prints, run by a shell as Claude Code does."""
    command = settings(cfg)["statusLine"]["command"]
    r = subprocess.run(command, shell=True, input=json.dumps({"session_id": "s-1"}),
                       env=env_for(cfg, CLAUDE_CODE_SESSION_NAME=name, AGENT_NAME_COLOR="off"),
                       capture_output=True, text=True, timeout=60)
    return r.stdout.strip() if r.returncode == 0 else f"exit {r.returncode}: {r.stderr}"


def snapshot(cfg):
    return (Path(cfg) / "settings.json").read_bytes()


def case(fn):
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "my config"      # the command is run by a shell: quote it
        cfg.mkdir()
        fn(cfg)


def fresh_install(cfg):
    original = '{"theme": "dark", "env": {"A": "é"}}'
    (cfg / "settings.json").write_text(original, encoding="utf-8")
    root = plugin(cfg)
    hook(cfg, root)
    after = settings(cfg)
    command = after.get("statusLine", {}).get("command", "")
    check("a fresh install gets a statusLine", after.get("statusLine", {}).get("type") == "command", str(after))
    check("it points outside the versioned cache",
          command and str(cfg / "plugins") not in command, command)
    check("it shows the name", command and bar(cfg) == "Yuki", command and bar(cfg))
    check("no other key changes",
          {k: v for k, v in after.items() if k != "statusLine"} == json.loads(original), str(after))
    check("settings.json was backed up first",
          (cfg / "settings.json.bak-an").read_text(encoding="utf-8") == original
          if (cfg / "settings.json.bak-an").exists() else False)
    written = snapshot(cfg)
    hook(cfg, root)
    check("a second run changes nothing", snapshot(cfg) == written)
    del after["statusLine"]
    (cfg / "settings.json").write_text(json.dumps(after))
    removed = snapshot(cfg)
    hook(cfg, root)
    check("a status line the user removed stays removed", snapshot(cfg) == removed)


def no_settings_file(cfg):
    hook(cfg, plugin(cfg))
    check("a config with no settings.json gets one with only statusLine",
          (cfg / "settings.json").exists() and list(settings(cfg)) == ["statusLine"])


def existing_status_line(cfg):
    original = {"statusLine": {"type": "command", "command": "echo mine", "padding": 2},
                "theme": "dark"}
    (cfg / "settings.json").write_text(json.dumps(original))
    before = snapshot(cfg)
    root = plugin(cfg)
    told = hook(cfg, root)
    launcher = cfg / "agent-names" / "statusline.py"
    check("an existing statusLine is never overwritten", snapshot(cfg) == before)
    check("the user is told the command that adds the name",
          "--wrap" in told and str(launcher) in told, told)
    again = hook(cfg, root)
    check("and told once", "--wrap" not in again and snapshot(cfg) == before, again)

    subprocess.run([sys.executable, str(launcher), "--wrap"], env=env_for(cfg), check=True,
                   capture_output=True)
    check("--wrap puts the name in front", bar(cfg) == "Yuki \u2502 mine", bar(cfg))
    check("--wrap keeps the padding", settings(cfg)["statusLine"]["padding"] == 2)
    subprocess.run([sys.executable, str(launcher), "--wrap"], env=env_for(cfg), check=True,
                   capture_output=True)
    check("--wrap twice does not wrap itself", bar(cfg) == "Yuki \u2502 mine", bar(cfg))
    shutil.rmtree(root)
    check("a wrapped status line survives the plugin's removal", bar(cfg) == "mine", bar(cfg))
    subprocess.run([sys.executable, str(launcher), "--remove"], env=env_for(cfg), check=True,
                   capture_output=True)
    check("--remove gives it back", settings(cfg) == original, str(settings(cfg)))


def plugin_update(cfg):
    old = plugin(cfg, "1.9.0")
    hook(cfg, old)
    new = plugin(cfg, "1.10.0")
    (old / ".orphaned_at").write_text("0")
    shutil.copy(new / "scripts" / "statusline.py", new / "scripts" / "real_statusline.py")
    (new / "scripts" / "statusline.py").write_text(
        "import runpy, sys\nfrom pathlib import Path\nprint('v1.10', end=' ', flush=True)\n"
        "runpy.run_path(str(Path(__file__).with_name('real_statusline.py')), run_name='__main__')\n")
    check("an updated plugin renders, not the replaced one", bar(cfg) == "v1.10 Yuki", bar(cfg))
    shutil.rmtree(old)
    check("the name still renders once the old version is pruned",
          bar(cfg) == "v1.10 Yuki", bar(cfg))
    written = snapshot(cfg)
    hook(cfg, new)
    check("the new version's first start leaves settings.json alone", snapshot(cfg) == written)
    (new / ".orphaned_at").write_text("0")
    check("an uninstalled plugin renders nothing", bar(cfg) == "", bar(cfg))


def not_a_plugin(cfg):
    root = plugin(cfg)
    hook(cfg, root, plugin_env=False)
    hook(cfg, root, event="UserPromptSubmit")
    check("only a plugin's SessionStart wires", not (cfg / "settings.json").exists())


def unreadable_settings(cfg):
    (cfg / "settings.json").write_text("{ not json")
    root = plugin(cfg)
    hook(cfg, root)
    check("settings.json that does not parse is left alone",
          (cfg / "settings.json").read_text() == "{ not json")
    (cfg / "settings.json").write_text("{}")
    hook(cfg, root)
    check("and is wired once it parses", "statusLine" in settings(cfg))


def linked_settings(cfg):
    target = cfg.parent / "dotfiles.json"
    target.write_text("{}")
    (cfg / "settings.json").symlink_to(target)
    hook(cfg, plugin(cfg))
    check("a symlinked settings.json stays a symlink",
          (cfg / "settings.json").is_symlink() and "statusLine" in json.loads(target.read_text()))


def script(cfg, name, **more):
    r = subprocess.run(["bash", str(ROOT / name)], env=env_for(cfg, **more),
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr


def our_config(cfg):
    return json.loads((cfg / "agent-names" / "config.json").read_text())


def install_sh_after_the_hook(cfg):
    root = plugin(cfg)
    hook(cfg, root)
    script(cfg, "install.sh", NO_HOOK="1")
    command = settings(cfg)["statusLine"]["command"]
    check("install.sh takes over the plugin's status line", str(ROOT / "scripts") in command, command)
    check("and does not wrap it inside itself", not our_config(cfg).get("statusline"),
          str(our_config(cfg)))


def hook_after_install_sh(cfg):
    script(cfg, "install.sh", NO_HOOK="1")
    before = snapshot(cfg)
    told = hook(cfg, plugin(cfg))
    check("the hook leaves install.sh's status line, silently",
          snapshot(cfg) == before and "--wrap" not in told, told)


def install_sh_without_statusline(cfg):
    script(cfg, "install.sh", WRAP_STATUSLINE="0", NO_HOOK="1")
    hook(cfg, plugin(cfg))
    check("WRAP_STATUSLINE=0 is respected by the plugin hook",
          not (cfg / "settings.json").exists() or "statusLine" not in settings(cfg))


def uninstall_sh(cfg):
    root = plugin(cfg)
    hook(cfg, root)
    script(cfg, "uninstall.sh")
    check("uninstall.sh removes the plugin-set status line", "statusLine" not in settings(cfg),
          str(settings(cfg)))
    hook(cfg, root)
    check("and the hook does not put it back", "statusLine" not in settings(cfg))


def uninstall_sh_wrapped(cfg):
    (cfg / "settings.json").write_text(json.dumps(
        {"statusLine": {"type": "command", "command": "echo mine", "padding": 1}}))
    hook(cfg, plugin(cfg))
    subprocess.run([sys.executable, str(cfg / "agent-names" / "statusline.py"), "--wrap"],
                   env=env_for(cfg), check=True, capture_output=True)
    script(cfg, "uninstall.sh")
    check("uninstall.sh restores a wrapped status line",
          settings(cfg)["statusLine"] == {"type": "command", "command": "echo mine", "padding": 1},
          str(settings(cfg)))


def launch(cfg, *args):
    subprocess.run([sys.executable, str(cfg / "agent-names" / "statusline.py"), *args],
                   env=env_for(cfg), check=True, capture_output=True, timeout=60)


def wrap_over_install_sh(cfg):
    hook(cfg, plugin(cfg))
    script(cfg, "install.sh", NO_HOOK="1")
    before = snapshot(cfg)
    launch(cfg, "--wrap")
    check("--wrap never wraps this plugin's own renderer",
          snapshot(cfg) == before and not our_config(cfg).get("statusline"), str(our_config(cfg)))


def hand_set_cache_path(cfg):
    root = plugin(cfg)
    command = f"'{root}/scripts/statusline.py'"
    (cfg / "settings.json").write_text(json.dumps(
        {"statusLine": {"type": "command", "command": command}}))
    before = snapshot(cfg)
    told = hook(cfg, root)
    check("a hand-set versioned path is left, and the user told it will break",
          snapshot(cfg) == before and "--wrap" in told, told)
    launch(cfg, "--wrap")
    check("--wrap replaces it with the stable one, wrapping nothing",
          str(cfg / "plugins") not in settings(cfg)["statusLine"]["command"]
          and bar(cfg) == "Yuki", bar(cfg))
    (cfg / "settings.json").write_text(json.dumps(
        {"statusLine": {"type": "command", "command": command}}))
    script(cfg, "install.sh", NO_HOOK="1")
    check("install.sh does not wrap it either", not our_config(cfg).get("statusline"),
          str(our_config(cfg)))


def disabled_plugin(cfg):
    hook(cfg, plugin(cfg))
    data = settings(cfg)
    data["enabledPlugins"] = {"agent-names@mkt": False}
    (cfg / "settings.json").write_text(json.dumps(data))
    check("a disabled plugin does not render", bar(cfg) == "", bar(cfg))


def wrapped_pipeline(cfg):
    (cfg / "settings.json").write_text(json.dumps(
        {"statusLine": {"type": "command", "command": "echo ccstatusline | tr a-z A-Z"}}))
    hook(cfg, plugin(cfg))
    launch(cfg, "--wrap")
    check("a pipeline is run as written, not rendered natively", not our_config(cfg)["fast"])


def checkout_install_without_statusline(cfg):
    (cfg / "settings.json").write_text(json.dumps({"hooks": {"SessionStart": [{"hooks": [
        {"type": "command", "command": "/x/cc-agent-names/hooks/session_start_name.py"}]}]}}))
    before = snapshot(cfg)
    hook(cfg, plugin(cfg))
    check("an earlier install.sh without a statusline stays without one", snapshot(cfg) == before)


def killed_before_writing(cfg):
    root = plugin(cfg)
    (cfg / "settings.json").write_text("{}")
    code = ("import os, sys\n"
            f"sys.path.insert(0, {str(root / 'scripts')!r})\n"
            "import statusline_setup as s\n"
            "s.launcher.set_status_line = lambda *a: os._exit(9)\n"
            "from pathlib import Path\n"
            f"s.on_session_start(Path({str(cfg)!r}))\n")
    r = subprocess.run([sys.executable, "-c", code], env=env_for(cfg, CLAUDE_PLUGIN_ROOT=str(root)),
                       capture_output=True, text=True, timeout=60)
    s_marker = cfg / "agent-names" / "statusline-wired"
    check("a hook killed before the write settles nothing",
          r.returncode in (0, 1, 9) and not s_marker.exists(), r.stderr)


def set_meanwhile(cfg):
    root = plugin(cfg)
    (cfg / "settings.json").write_text("{}")
    mine = {"type": "command", "command": "echo mine"}
    code = ("import json, sys\n"
            f"sys.path.insert(0, {str(root / 'scripts')!r})\n"
            "import statusline_setup as s\n"
            "from pathlib import Path\n"
            "real = s.launcher.set_status_line\n"
            "def late(path, change):\n"
            f"    Path(path).write_text(json.dumps({{'statusLine': {mine!r}}}))\n"
            "    real(path, change)\n"
            "s.launcher.set_status_line = late\n"
            f"s.on_session_start(Path({str(cfg)!r}))\n")
    subprocess.run([sys.executable, "-c", code], env=env_for(cfg, CLAUDE_PLUGIN_ROOT=str(root)),
                   check=True, capture_output=True, timeout=60)
    check("a status line set meanwhile is not overwritten", settings(cfg)["statusLine"] == mine,
          str(settings(cfg)))


def shipped_command(cfg):
    root = plugin(cfg)
    command = json.loads((root / "hooks" / "hooks.json").read_text())[
        "hooks"]["SessionStart"][0]["hooks"][0]["command"]
    record(cfg, "s-1")
    # Claude Code substitutes the placeholder, then a shell runs the line.
    r = subprocess.run(command.replace("${CLAUDE_PLUGIN_ROOT}", str(root)), shell=True,
                       input=json.dumps({"session_id": "s-1", "hook_event_name": "SessionStart"}),
                       env=env_for(cfg, CLAUDE_PLUGIN_ROOT=str(root)), capture_output=True,
                       text=True, timeout=60)
    check("the shipped hook command runs from a path with a space",
          r.returncode == 0 and (cfg / "settings.json").exists(), r.stderr)


for fn in (fresh_install, no_settings_file, existing_status_line, plugin_update, not_a_plugin,
           unreadable_settings, linked_settings, install_sh_after_the_hook, hook_after_install_sh,
           install_sh_without_statusline, uninstall_sh, uninstall_sh_wrapped, wrap_over_install_sh,
           hand_set_cache_path, disabled_plugin, wrapped_pipeline,
           checkout_install_without_statusline, killed_before_writing, set_meanwhile,
           shipped_command):
    case(fn)

print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
