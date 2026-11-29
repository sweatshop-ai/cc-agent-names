#!/usr/bin/env python3
"""scripts/codex_session.py names a Codex session from the shared registry.

Run: python3 tests/test_codex_session.py

Every case runs the script as a subprocess against its own CLAUDE_CONFIG_DIR and
its own roster (CAN_NAMES), so nothing of the owner's registry is read or
written. The "Codex process" is a live process the test starts; a case that
needs the script to find its Codex ancestor runs the whole chain under an
interpreter symlinked as `codex`, which is what /proc/<pid>/comm then reports.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "codex_session.py"
SID = "019ab3c4-1111-7222-8333-444455556666"


class CodexSession(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.cfg = self.tmp / "claude"
        (self.cfg / "sessions").mkdir(parents=True)
        self.roster = self.tmp / "names.txt"
        self.roster.write_text("Anna\nBert\n", encoding="utf-8")
        self.env = {**os.environ, "CLAUDE_CONFIG_DIR": str(self.cfg),
                    "CAN_NAMES": str(self.roster)}
        self.env.pop("CAN_NAME", None)
        # A live stand-in for the Codex process.
        self.codex = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(self._stop, self.codex)

    @staticmethod
    def _stop(proc):
        proc.kill()
        proc.wait()

    def hook(self, event, sid=SID, pid=None, preferred=None, env=None, exe=None):
        args = [exe or sys.executable, str(SCRIPT)]
        if pid is not False:
            args.append(str(pid or self.codex.pid))
            if preferred:
                args.append(preferred)
        payload = {"hook_event_name": event, "session_id": sid, "cwd": "/tmp/project"}
        return subprocess.run(args, input=json.dumps(payload), text=True,
                              capture_output=True, env=env or self.env, timeout=30)

    def record(self, sid=SID, pid=None):
        return self.cfg / "sessions" / f"codex-{pid or self.codex.pid}-{sid}.json"

    def test_start_reserves_a_name_from_the_roster(self):
        r = self.hook("SessionStart")
        self.assertEqual(r.returncode, 0, r.stderr)
        rec = json.loads(self.record().read_text())
        self.assertIn(rec["name"], ("Anna", "Bert"))
        self.assertEqual((rec["sessionId"], rec["kind"], rec["entrypoint"]),
                         (SID, "codex", "codex"))
        self.assertIn(rec["name"], r.stdout)

    def test_start_again_keeps_the_same_name(self):
        self.hook("SessionStart")
        first = json.loads(self.record().read_text())["name"]
        second = self.hook("SessionStart")
        self.assertIn(first, second.stdout)
        self.assertEqual(json.loads(self.record().read_text())["name"], first)

    def test_a_second_session_gets_the_other_name(self):
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(self._stop, other)
        self.hook("SessionStart")
        self.hook("SessionStart", sid="other-session", pid=other.pid)
        a = json.loads(self.record().read_text())["name"]
        b = json.loads(self.record("other-session", other.pid).read_text())["name"]
        self.assertEqual({a, b}, {"Anna", "Bert"})

    def test_preferred_name_is_taken_when_free(self):
        self.hook("SessionStart", preferred="Bert")
        self.assertEqual(json.loads(self.record().read_text())["name"], "Bert")

    def test_end_releases_the_name(self):
        self.hook("SessionStart")
        self.assertTrue(self.record().exists())
        r = self.hook("SessionEnd")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.record().exists())
        self.assertEqual(r.stdout, "")

    def test_end_without_a_start_is_harmless(self):
        r = self.hook("SessionEnd")
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_other_events_do_nothing(self):
        r = self.hook("UserPromptSubmit")
        self.assertEqual((r.returncode, r.stdout), (0, ""))
        self.assertFalse(self.record().exists())

    def test_invalid_session_id_is_refused_without_a_file(self):
        for bad in ("../../escape", "with space", "", "x" * 129, "a/b"):
            with self.subTest(sid=bad):
                r = self.hook("SessionStart", sid=bad)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn("Invalid Codex session ID", r.stderr)
                self.assertNotIn("Traceback", r.stderr)
                self.assertEqual(list((self.cfg / "sessions").iterdir()), [])
        self.assertFalse((self.cfg.parent / "escape.json").exists())

    def test_no_codex_ancestor_is_a_clear_error(self):
        r = self.hook("SessionStart", pid=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("No Codex ancestor", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertEqual(list((self.cfg / "sessions").iterdir()), [])

    def test_a_dead_codex_process_is_a_clear_error(self):
        pid = self.codex.pid
        self.codex.kill()
        self.codex.wait()
        r = self.hook("SessionStart", pid=pid)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no longer live", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_the_codex_ancestor_is_found_when_no_pid_is_given(self):
        fake = self.tmp / "codex"
        fake.symlink_to(sys.executable)
        wrapper = (
            "import json, subprocess, sys\n"
            "p = {'hook_event_name': 'SessionStart', 'session_id': %r, 'cwd': '/tmp/p'}\n"
            "r = subprocess.run([sys.executable, %r], input=json.dumps(p), text=True,\n"
            "                   capture_output=True)\n"
            "print(r.returncode); print(r.stdout); print(r.stderr)\n"
        ) % (SID, str(SCRIPT))
        r = subprocess.run([str(fake), "-c", wrapper], capture_output=True, text=True,
                           env=self.env, timeout=30)
        self.assertTrue(r.stdout.startswith("0\n"), r.stdout + r.stderr)
        made = list((self.cfg / "sessions").glob(f"codex-*-{SID}.json"))
        self.assertEqual(len(made), 1, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
