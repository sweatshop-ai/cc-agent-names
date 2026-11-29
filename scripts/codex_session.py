"""Reserve Codex session names in the Claude agent-names registry on Linux."""
import fcntl
import json
import os
from pathlib import Path
import random
import re
import sys
import time

import pick_name as picker
import registry


def codex_pid():
    pid = os.getppid()
    while pid > 1:
        fields = registry._stat(pid, "/proc")
        if not fields:
            break
        if Path(f"/proc/{pid}/comm").read_text().strip() == "codex":
            return pid
        pid = int(fields[1])
    raise RuntimeError("No Codex ancestor for the naming hook")


def update(event, sid, cwd, pid, preferred=None):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", sid):
        raise ValueError("Invalid Codex session ID")
    fields = registry._stat(pid, "/proc")
    if not fields or fields[0] == "Z":
        raise RuntimeError("Codex process is no longer live")

    record = picker.cfg / "sessions" / f"codex-{pid}-{sid}.json"
    picker.state.mkdir(parents=True, exist_ok=True)
    with (picker.state / "pick.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if event == "SessionEnd":
            record.unlink(missing_ok=True)
            return None

        existing = registry._read(record)
        if existing and registry.is_live(existing):
            return existing["name"]

        pool = picker.load_pool()
        if not pool:
            raise RuntimeError("The shared agent name pool is empty")
        taken = picker.live_names()
        held = picker.load_map(picker.state / "reservations.json")
        now = time.time()
        taken.update(name for name, entry in held.items()
                     if now - picker.reservation(entry)[0] < picker.RESERVE_TTL)
        free = [name for name in pool if name not in taken]
        if preferred in free:
            name = preferred
        else:
            name = random.choice(free) if free else picker.suffixed(pool, taken)

        record.parent.mkdir(parents=True, exist_ok=True)
        tmp = record.with_suffix(".tmp")
        tmp.write_text(json.dumps({
            "pid": pid, "procStart": fields[19], "sessionId": sid,
            "cwd": cwd, "name": name, "kind": "codex", "entrypoint": "codex",
        }), encoding="utf-8")
        tmp.replace(record)
        return name


def main(argv, stdin):
    payload = json.load(stdin)
    event = payload["hook_event_name"]
    if event not in ("SessionStart", "SessionEnd"):
        return 0
    try:
        pid = int(argv[0]) if argv else codex_pid()
        preferred = argv[1] if len(argv) > 1 else None
        name = update(event, payload["session_id"], payload["cwd"], pid, preferred)
    except (ValueError, RuntimeError) as err:
        print(f"codex_session: {err}", file=sys.stderr)
        return 1
    if name:
        print(f"Your shared agent name for this Codex session is {name}. "
              "Use it when identifying yourself to other agents.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], sys.stdin))
