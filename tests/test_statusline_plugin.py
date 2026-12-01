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


def plugin(cfg, version="1.0.0", user=True):
    """This checkout, installed in the config's plugin cache as `version`."""
    root = Path(cfg) / "plugins" / "cache" / "mkt" / "agent-names" / version
    for part in ("hooks", "scripts", "data"):
        shutil.copytree(ROOT / part, root / part,
                        ignore=shutil.ignore_patterns("__pycache__"))
    if user and not (Path(cfg) / "settings.json").exists():
        enable(cfg)
    return root


def enable(cfg, on=True):
    """What a user-scope install records in the user settings."""
    path = Path(cfg) / "settings.json"
    data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    data.setdefault("enabledPlugins", {})["agent-names@mkt"] = on
    path.write_text(json.dumps(data), encoding="utf-8")


ENABLED = {"enabledPlugins": {"agent-names@mkt": True}}


def put_settings(cfg, data):
    """settings.json as a user-scope install leaves it."""
    (Path(cfg) / "settings.json").write_text(json.dumps({**ENABLED, **data}), encoding="utf-8")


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


def bar(cfg, name="Yuki", payload=None):
    """What the configured statusLine command prints, run by a shell as Claude Code does."""
    command = settings(cfg)["statusLine"]["command"]
    r = subprocess.run(command, shell=True, input=json.dumps(payload or {"session_id": "s-1"}),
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


def run(cfg, *args):
    """The launcher, as the user runs it; what it prints."""
    return subprocess.run(
        [sys.executable, str(cfg / "agent-names" / "statusline.py"), *args],
        env=env_for(cfg), check=True, capture_output=True, text=True, timeout=60).stdout


def script(cfg, name, **more):
    r = subprocess.run(["bash", str(ROOT / name)], env=env_for(cfg, **more),
                       capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr


def our_config(cfg):
    return json.loads((cfg / "agent-names" / "config.json").read_text())


def fresh_install(cfg):
    original = json.dumps({"theme": "dark", "env": {"A": "é"}, **ENABLED}, ensure_ascii=False)
    (cfg / "settings.json").write_text(original, encoding="utf-8")
    root = plugin(cfg)
    told = hook(cfg, root)
    launcher = cfg / "agent-names" / "statusline.py"
    check("the hook never writes settings.json",
          (cfg / "settings.json").read_text(encoding="utf-8") == original)
    check("and tells the command that adds the name",
          "--add" in told and str(launcher) in told, told)
    check("once", "--add" not in hook(cfg, root))
    run(cfg, "--add")
    after = settings(cfg)
    command = after.get("statusLine", {}).get("command", "")
    check("--add points outside the versioned cache",
          command and str(cfg / "plugins") not in command, command)
    check("it shows the name", command and bar(cfg) == "Yuki", command and bar(cfg))
    check("no other key changes",
          {k: v for k, v in after.items() if k != "statusLine"} == json.loads(original), str(after))
    check("settings.json was backed up first",
          (cfg / "settings.json.bak-an").read_text(encoding="utf-8") == original)
    written = snapshot(cfg)
    run(cfg, "--add")
    check("a second --add changes nothing", snapshot(cfg) == written)
    run(cfg, "--remove")
    check("--remove takes it out", settings(cfg) == json.loads(original), str(settings(cfg)))


def existing_status_line(cfg):
    put_settings(cfg, {"statusLine": {"type": "command", "command": "echo mine"}})
    before = snapshot(cfg)
    root = plugin(cfg)
    told = hook(cfg, root)
    check("the user with a status line is told once, without a command",
          "README" in told and "--add" not in told and "README" not in hook(cfg, root), told)
    said = run(cfg, "--add")
    check("an existing statusLine is never overwritten",
          snapshot(cfg) == before and "nothing changed" in said, said)
    run(cfg, "--remove")
    check("nor removed", snapshot(cfg) == before)


def plugin_update(cfg):
    old = plugin(cfg, "1.9.0")
    hook(cfg, old)
    run(cfg, "--add")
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
    (new / ".orphaned_at").write_text("0")
    check("an uninstalled plugin renders nothing", bar(cfg) == "", bar(cfg))


def disabled_plugin(cfg):
    hook(cfg, plugin(cfg))
    run(cfg, "--add")
    enable(cfg, False)
    check("a disabled plugin does not render", bar(cfg) == "", bar(cfg))


def says_nothing(cfg):
    root = plugin(cfg, user=False)
    (cfg / "settings.json").write_text("{}")
    check("a project or local install says nothing", "--add" not in hook(cfg, root))
    enable(cfg)
    check("nor a checkout", "--add" not in hook(cfg, root, plugin_env=False))
    check("nor a later prompt", "--add" not in hook(cfg, root, event="UserPromptSubmit"))
    (cfg / "settings.json").write_text("{ not json")
    hook(cfg, root)
    check("nor settings that do not parse, left alone",
          (cfg / "settings.json").read_text() == "{ not json")
    enable_text = json.dumps(ENABLED)
    (cfg / "settings.json").write_text(enable_text)
    check("and the user install is told once it can be read", "--add" in hook(cfg, root))


def linked_settings(cfg):
    target = cfg.parent / "dotfiles.json"
    target.write_text(json.dumps(ENABLED))
    (cfg / "settings.json").symlink_to(target)
    hook(cfg, plugin(cfg))
    run(cfg, "--add")
    check("a symlinked settings.json stays a symlink",
          (cfg / "settings.json").is_symlink() and "statusLine" in json.loads(target.read_text()))


def install_sh_after_add(cfg):
    hook(cfg, plugin(cfg))
    run(cfg, "--add")
    script(cfg, "install.sh", NO_HOOK="1")
    command = settings(cfg)["statusLine"]["command"]
    check("install.sh takes over the added status line", str(ROOT / "scripts") in command, command)
    check("and does not wrap it inside itself", not our_config(cfg).get("statusline"),
          str(our_config(cfg)))


def install_sh_over_other_spellings(cfg):
    hook(cfg, plugin(cfg))
    put_settings(cfg, {"statusLine": {"type": "command",
                                      "command": f"python3 '{cfg}/agent-names/statusline.py'"}})
    script(cfg, "install.sh", NO_HOOK="1")
    check("install.sh does not wrap the launcher run through python3",
          not our_config(cfg).get("statusline"), str(our_config(cfg)))


def hook_after_install_sh(cfg):
    script(cfg, "install.sh", NO_HOOK="1")
    told = hook(cfg, plugin(cfg))
    check("the hook is silent after install.sh", "--add" not in told and "README" not in told, told)


def failed_install_sh(cfg):
    (cfg / "settings.json").write_text("{ not json")
    r = subprocess.run(["bash", str(ROOT / "install.sh")], env=env_for(cfg, NO_HOOK="1"),
                       capture_output=True, timeout=120)
    check("an install.sh that failed settles nothing",
          r.returncode != 0 and not (cfg / "agent-names" / "statusline-wired").exists())


def uninstall_sh(cfg):
    hook(cfg, plugin(cfg))
    run(cfg, "--add")
    script(cfg, "uninstall.sh")
    check("uninstall.sh removes the added status line", "statusLine" not in settings(cfg),
          str(settings(cfg)))


def mode_restored(cfg):
    root = plugin(cfg)
    hook(cfg, root)
    run(cfg, "--add")
    (cfg / "agent-names" / "statusline.py").chmod(0o644)
    hook(cfg, root)
    check("a launcher that lost its executable bit gets it back", bar(cfg) == "Yuki", bar(cfg))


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
          r.returncode == 0 and (cfg / "agent-names" / "statusline.py").exists(), r.stderr)


def cached_pipeline(cfg):
    root = plugin(cfg)
    command = f"'{root}/scripts/statusline.py'|cat"
    put_settings(cfg, {"statusLine": {"type": "command", "command": command}})
    before = snapshot(cfg)
    script(cfg, "install.sh", NO_HOOK="1")
    check("install.sh leaves a pipeline around our renderer as it is, saving nothing",
          snapshot(cfg) == before and not (cfg / "agent-names" / "config.json").exists())


def launcher_pipeline(cfg):
    hook(cfg, plugin(cfg))
    put_settings(cfg, {"statusLine": {
        "type": "command", "command": f"python3 '{cfg}/agent-names/statusline.py' | tr a-z A-Z"}})
    before = snapshot(cfg)
    script(cfg, "install.sh", NO_HOOK="1")
    check("nor does it replace a pipeline around the launcher", snapshot(cfg) == before)


def project_disabled(cfg):
    hook(cfg, plugin(cfg))
    run(cfg, "--add")
    project = cfg.parent / "project"
    (project / ".claude").mkdir(parents=True)
    local = project / ".claude" / "settings.local.json"
    local.write_text(json.dumps({"enabledPlugins": {"agent-names@mkt": False}}))
    payload = {"session_id": "s-1", "workspace": {"project_dir": str(project)}}
    check("a project that disables the plugin gets no name", bar(cfg, payload=payload) == "",
          bar(cfg, payload=payload))
    local.unlink()
    check("and elsewhere it still does", bar(cfg, payload=payload) == "Yuki",
          bar(cfg, payload=payload))


def add_that_fails(cfg):
    hook(cfg, plugin(cfg))
    (cfg / "agent-names" / "config.json").write_text(json.dumps({"statusline": "echo mine"}))
    code = ("import sys\n"
            f"sys.path.insert(0, {str(ROOT / 'scripts')!r})\n"
            "import statusline_launcher as l\n"
            "from pathlib import Path\n"
            "def fail(*a): raise OSError('disk full')\n"
            "l.set_status_line = fail\n"
            f"l.add(Path({str(cfg / 'agent-names')!r}))\n")
    r = subprocess.run([sys.executable, "-c", code], env=env_for(cfg), capture_output=True,
                       text=True, timeout=60)
    check("a failed --add keeps the remembered command",
          "disk full" in r.stderr and our_config(cfg).get("statusline") == "echo mine", r.stderr)


def add_keeps_config(cfg):
    """A config.json an older install.sh left: the user's own bar, remembered."""
    hook(cfg, plugin(cfg))
    mine = {"statusline": "echo MYBAR", "statusline_original": "npx -y ccstatusline@latest",
            "fast": True, "other": {"kept": 1}}
    (cfg / "agent-names" / "config.json").write_text(json.dumps(mine))
    before = snapshot(cfg)
    run(cfg, "--add")
    check("--add keeps every key of config.json it does not own", our_config(cfg) == mine,
          str(our_config(cfg)))
    check("and the bar is the user's own, plus the name", bar(cfg) == "Yuki \u2502 MYBAR", bar(cfg))
    run(cfg, "--remove")
    check("--remove gives back settings.json and config.json as they were",
          json.loads(before) == settings(cfg) and our_config(cfg) == mine,
          f"{settings(cfg)} {our_config(cfg)}")


def hand_set_cache_path(cfg):
    root = plugin(cfg)
    put_settings(cfg, {"statusLine": {"type": "command",
                                      "command": f"'{root}/scripts/statusline.py'"}})
    told = hook(cfg, root)
    check("a versioned path is reported as breaking, with the way out",
          "--add" in told and "update" in told, told)


for fn in (fresh_install, existing_status_line, plugin_update, disabled_plugin, says_nothing,
           linked_settings, install_sh_after_add, install_sh_over_other_spellings,
           hook_after_install_sh, failed_install_sh, uninstall_sh, mode_restored,
           shipped_command, cached_pipeline, launcher_pipeline, project_disabled,
           add_that_fails, add_keeps_config, hand_set_cache_path):
    case(fn)

print()
if failures:
    print(f"{len(failures)} failing: " + ", ".join(failures))
    raise SystemExit(1)
print("all passing")
