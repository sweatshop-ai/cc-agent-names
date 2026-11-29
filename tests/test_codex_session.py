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

    def hook(self, event, sid=SID, pid=None, env=None, exe=None):
        args = [exe or sys.executable, str(SCRIPT)]
        if pid is not False:
            args.append(str(pid or self.codex.pid))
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

    def test_a_resumed_session_gets_its_name_back(self):
        self.hook("SessionStart")
        first = json.loads(self.record().read_text())["name"]
        self.hook("SessionEnd")
        # A new Codex process, the same Codex session id, and the other name
        # was taken meanwhile by nobody: stickiness must still return `first`.
        again = self._other()
        self.hook("SessionStart", pid=again.pid)
        self.assertEqual(json.loads(self.record(pid=again.pid).read_text())["name"], first)
        remembered = json.loads((self.cfg / "agent-names" / "sessions.json").read_text())
        self.assertEqual(remembered[SID]["name"], first)

    def test_a_work_area_roster_applies_to_codex(self):
        self.roster.write_text("Anna\nBert\nCleo\n", encoding="utf-8")
        area = self.tmp / "client"
        area.mkdir()
        (self.cfg / "agent-names").mkdir()
        (self.cfg / "agent-names" / "areas.json").write_text(json.dumps(
            {"areas": {"client": {"paths": [str(area)], "roster": ["Cleo"]}}}))
        payload = {"hook_event_name": "SessionStart", "session_id": SID, "cwd": str(area)}
        r = subprocess.run([sys.executable, str(SCRIPT), str(self.codex.pid)],
                           input=json.dumps(payload), text=True, capture_output=True,
                           env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(self.record().read_text())["name"], "Cleo")

    def test_without_proc_it_says_linux_only(self):
        code = ("import sys; sys.path.insert(0, %r); import codex_session as c, io\n"
                "c.PROC = '/nonexistent-proc'\n"
                "sys.exit(c.main([], io.StringIO('{}')))\n") % str(ROOT / "scripts")
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           env=self.env, timeout=30)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Linux only", r.stderr)
        self.assertNotIn("Traceback", r.stderr)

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

    def test_malformed_input_is_a_one_line_error(self):
        for raw in ("not json", "{}", '{"hook_event_name": "SessionStart"}'):
            with self.subTest(raw=raw):
                r = subprocess.run([sys.executable, str(SCRIPT), str(self.codex.pid)],
                                   input=raw, text=True, capture_output=True,
                                   env=self.env, timeout=30)
                self.assertEqual(r.returncode, 1)
                self.assertNotIn("Traceback", r.stderr)
                self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)

    def test_a_name_held_by_a_claude_session_is_not_handed_out(self):
        (self.cfg / "sessions" / f"{self.codex.pid}.json").write_text(json.dumps({
            "pid": self.codex.pid, "sessionId": "claude-one", "cwd": "/tmp/p",
            "procStart": self._start(self.codex.pid), "kind": "interactive",
            "entrypoint": "sdk", "name": "Anna"}))
        self.hook("SessionStart", pid=self._other().pid)
        # The record above makes Anna taken; the only free name is Bert.
        made = list((self.cfg / "sessions").glob("codex-*.json"))
        self.assertEqual(json.loads(made[0].read_text())["name"], "Bert")

    def _other(self):
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(self._stop, proc)
        return proc

    @staticmethod
    def _start(pid):
        text = Path(f"/proc/{pid}/stat").read_text()
        return text[text.rindex(")") + 2:].split()[19]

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
