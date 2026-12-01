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


@unittest.skipUnless(sys.platform.startswith("linux"), "codex_session.py is Linux only (/proc)")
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
        for var in ("CAN_NAME", "CAN_AREAS", "CAN_CWD", "CAN_SESSION"):
            self.env.pop(var, None)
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

    def test_an_empty_proc_directory_sweeps_nothing(self):
        self.hook("SessionStart")
        empty = self.tmp / "empty-proc"
        empty.mkdir()
        r = self._run_py("import io\nc.PROC = %r\n"
                         "sys.exit(c.main(['1'], io.StringIO(json.dumps({'hook_event_name': 'SessionStart',"
                         " 'session_id': 'x', 'cwd': '/'}))))" % str(empty))
        self.assertEqual(r.returncode, 1)
        self.assertIn("Linux only", r.stderr)
        self.assertTrue(self.record().exists())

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

    @staticmethod
    def _fake_processes(procs):
        """Code that gives `c` these processes: {pid: (comm, tty, start, cwd, ppid)}."""
        return ("P = %r\n"
                "def process(pid, proc='/proc'):\n"
                "    if pid not in P: return None\n"
                "    comm, tty, start, cwd, ppid = P[pid]\n"
                "    return {'pid': pid, 'state': 'S', 'ppid': ppid, 'tty': tty, 'start': str(start)}\n"
                "c.registry.process = process\n"
                "c.registry.comm = lambda pid, proc='/proc': P.get(pid, ('',))[0]\n"
                "c.registry.cwd = lambda pid, proc='/proc': P[pid][3] if pid in P else None\n"
                "c.registry.pids = lambda proc='/proc': list(P)\n") % (procs,)

    def _fake_chain(self, chain, comms):
        """Processes where `chain` is the ancestry of the hook, nearest first."""
        return self._fake_processes({
            pid: (comms[i], 0, 0, None, chain[i + 1] if i + 1 < len(chain) else 0)
            for i, pid in enumerate(chain)})

    def _walk(self, fake, hook_ppid):
        r = self._run_py("%sos.getppid = lambda: %d\n"
                         "try: print(c.codex_pid())\n"
                         "except RuntimeError as e: print('ERR', e)" % (fake, hook_ppid))
        return r.stdout.strip()

    def test_no_codex_ancestor_is_a_clear_error(self):
        proc = self._fake_chain([40, 30, 1], ["bash", "node", "systemd"])
        self.assertIn("ERR No Codex ancestor", self._walk(proc, 40))
        r = self.hook("SessionStart", pid=False, env={**self.env, "PATH": os.environ["PATH"]})
        # The real tree: whatever it is, the outcome is a clean exit, never a traceback.
        self.assertNotIn("Traceback", r.stderr)

    def test_codex_as_pid_1_is_found(self):
        proc = self._fake_chain([40, 1], ["bash", "codex"])
        self.assertEqual(self._walk(proc, 40), "1")

    def test_a_release_binary_name_counts_as_codex(self):
        proc = self._fake_chain([40, 1], ["bash", "codex-x86_64-unknown-linux-musl"])
        self.assertEqual(self._walk(proc, 40), "1")

    def test_a_name_held_by_a_codex_session_is_taken_for_the_claude_pick(self):
        self.roster.write_text("Anna\n", encoding="utf-8")
        self.hook("SessionStart")
        self.assertIn("Anna", self.record().read_text())
        env = {**self.env, "CAN_SESSION": "a-claude-session", "CAN_CWD": "/tmp/elsewhere"}
        out = subprocess.run([sys.executable, str(ROOT / "scripts" / "pick_name.py")],
                             capture_output=True, text=True, env=env, timeout=30).stdout.strip()
        self.assertEqual(out, "Anna-2")

    def test_a_resident_keeps_its_name_and_the_clash_with_a_codex_session_is_reported(self):
        self.roster.write_text("Anna\n", encoding="utf-8")
        self.hook("SessionStart")
        env = {**self.env, "CAN_NAME": "Anna", "CAN_SESSION": "the-resident",
               "CAN_CWD": "/tmp/elsewhere"}
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "pick_name.py")],
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual(r.stdout.strip(), "Anna")
        self.assertIn("held by a live session", r.stderr)

    def test_a_resident_with_a_free_name_says_nothing(self):
        env = {**self.env, "CAN_NAME": "Zed", "CAN_SESSION": "the-resident",
               "CAN_CWD": "/tmp/elsewhere"}
        r = subprocess.run([sys.executable, str(ROOT / "scripts" / "pick_name.py")],
                           capture_output=True, text=True, env=env, timeout=30)
        self.assertEqual((r.stdout.strip(), r.stderr), ("Zed", ""))

    def test_two_starts_at_once_both_succeed(self):
        procs = [subprocess.Popen([sys.executable, str(SCRIPT), str(self.codex.pid)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True, env=self.env)
                 for _ in range(4)]
        payload = json.dumps({"hook_event_name": "SessionStart", "session_id": SID,
                              "cwd": "/tmp/project"})
        for p in procs:                 # all four hooks have the input before any is waited on
            p.stdin.write(payload)
            p.stdin.close()
        outs = [(p.wait(timeout=30), p.stderr.read()) for p in procs]
        self.assertEqual([p.returncode for p in procs], [0] * 4, outs)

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
        sys.path.insert(0, str(ROOT / "scripts"))
        import registry
        return registry.process(pid)["start"]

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

    # --- a record follows its session's client, not the app-server daemon -----

    def _run_py(self, body):
        """Run `body` in an interpreter that has codex_session imported as `c`."""
        code = ("import sys, os, json; sys.path.insert(0, %r); import codex_session as c\n%s\n"
                % (str(ROOT / "scripts"), body))
        return subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                              env=self.env, timeout=30)

    def _client(self, fake, cwd, daemon, taken="[]", parent=999):
        r = self._run_py("%sos.getppid = lambda: %d\n"
                         "print(json.dumps(c.client_for(%r, %d, set(map(tuple, %s)))))"
                         % (fake, parent, cwd, daemon, taken))
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_the_client_is_the_terminal_codex_in_the_session_cwd(self):
        proc = self._fake_processes({
            100: ("codex", 0, 10, None, 1),                       # the daemon: no terminal
            200: ("codex", 34817, 20, "/tmp/project", 1),         # a TUI elsewhere in time
            201: ("codex", 34818, 30, "/tmp/other", 1),           # another cwd
            202: ("codex-linux-sandbox", 0, 40, "/tmp/project", 1),
            999: ("python3", 0, 50, None, 100),                   # the hook's parent
        })
        self.assertEqual(self._client(proc, "/tmp/project", 100), [200, "20"])

    def test_two_tuis_in_one_cwd_are_told_apart_by_what_is_taken(self):
        proc = self._fake_processes({
            100: ("codex", 0, 10, None, 1),
            200: ("codex", 34817, 20, "/tmp/project", 1),
            201: ("codex", 34818, 30, "/tmp/project", 1),
            999: ("python3", 0, 50, None, 100),
        })
        self.assertEqual(self._client(proc, "/tmp/project", 100), [201, "30"])
        self.assertEqual(self._client(proc, "/tmp/project", 100, "[[201, \"30\"]]"), [200, "20"])
        # Both taken (a /new inside a TUI): the newest is shared rather than none.
        both = "[[200, \"20\"], [201, \"30\"]]"
        self.assertEqual(self._client(proc, "/tmp/project", 100, both), [201, "30"])

    def test_an_ancestor_tui_is_the_client_when_the_server_runs_below_it(self):
        proc = self._fake_processes({
            300: ("codex", 34817, 20, "/tmp/project", 1),         # the TUI
            301: ("codex", 0, 21, None, 300),                     # its embedded app-server
            999: ("python3", 0, 50, None, 301),
        })
        self.assertEqual(self._client(proc, "/tmp/project", 301), [300, "20"])

    def test_no_terminal_codex_means_no_client(self):
        proc = self._fake_processes({100: ("codex", 0, 10, None, 1), 999: ("python3", 0, 50, None, 100)})
        self.assertIsNone(self._client(proc, "/tmp/project", 100))

    def _start_with_client(self, sid, daemon, client):
        r = self._run_py(
            "print(c.update('SessionStart', %r, '/tmp/project', %d, client=(%d, %r)))"
            % (sid, daemon, client.pid, self._start(client.pid)))
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.strip()

    def _pick_for_claude(self, session="a-claude-session"):
        env = {**self.env, "CAN_SESSION": session, "CAN_CWD": "/tmp/elsewhere"}
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "pick_name.py")],
                              capture_output=True, text=True, env=env, timeout=30).stdout.strip()

    def test_a_name_returns_to_the_pool_when_the_client_is_gone_but_the_daemon_runs(self):
        self.roster.write_text("Anna\n", encoding="utf-8")
        tui = self._other()
        self.assertEqual(self._start_with_client(SID, self.codex.pid, tui), "Anna")
        self.assertEqual(self._pick_for_claude(), "Anna-2")      # held while the TUI lives
        self._stop(tui)
        self.assertIsNone(self.codex.poll())                     # the daemon is still there
        self.assertEqual(self._pick_for_claude("a-second-claude-session"), "Anna")  # free again

    def test_a_client_pid_taken_over_by_another_process_does_not_hold_the_name(self):
        rec = {"pid": self.codex.pid, "procStart": self._start(self.codex.pid),
               "sessionId": SID, "cwd": "/tmp/project", "name": "Anna", "kind": "codex",
               "entrypoint": "codex", "clientPid": self._other().pid, "clientStart": "1"}
        self.roster.write_text("Anna\n", encoding="utf-8")
        self.record().write_text(json.dumps(rec))
        self.assertEqual(self._pick_for_claude(), "Anna")

    def test_whois_finds_the_survivor_when_one_of_two_sessions_under_a_daemon_ends(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import registry
        a, b = self._other(), self._other()
        self._start_with_client("sid-a", self.codex.pid, a)
        self._start_with_client("sid-b", self.codex.pid, b)
        names = {s["sessionId"]: s["name"] for s in
                 registry.sessions_of(self.codex.pid, self.cfg)}
        self.assertEqual(len(set(names.values())), 2)
        self.assertEqual(len(registry.own_sessions(self.codex.pid, self.cfg, env={})), 2)
        self._stop(a)
        left = registry.own_sessions(self.codex.pid, self.cfg, env={})
        self.assertEqual([s["sessionId"] for s in left], ["sid-b"])

    def _stale_record(self):
        gone = self._other()
        pid, start = gone.pid, self._start(gone.pid)
        self._stop(gone)
        path = self.cfg / "sessions" / f"codex-{pid}-old-session.json"
        path.write_text(json.dumps({"pid": pid, "procStart": start, "sessionId": "old-session",
                                    "cwd": "/tmp/p", "name": "Lucas", "kind": "codex",
                                    "entrypoint": "codex"}))
        return path

    def test_a_start_sweeps_records_whose_session_is_gone(self):
        stale = self._stale_record()
        orphan_client = self._other()
        self._start_with_client("orphaned", self.codex.pid, orphan_client)
        self._stop(orphan_client)
        claude = self.cfg / "sessions" / f"{self.codex.pid}.json"
        claude.write_text(json.dumps({"pid": self.codex.pid, "sessionId": "claude-one",
                                      "procStart": "1", "cwd": "/tmp/p", "name": "Bert",
                                      "kind": "interactive", "entrypoint": "cli"}))
        keeper = self._other()
        self._start_with_client("keeper", self.codex.pid, keeper)
        self.assertFalse(stale.exists())
        self.assertFalse(self.record("orphaned").exists())
        self.assertTrue(self.record("keeper").exists())
        self.assertTrue(claude.exists())              # not Codex: never touched

    def test_a_resumed_0_9_0_record_gets_its_client_and_keeps_its_name(self):
        self.roster.write_text("Anna\n", encoding="utf-8")
        old = {"pid": self.codex.pid, "procStart": self._start(self.codex.pid),
               "sessionId": SID, "cwd": "/tmp/project", "name": "Anna", "kind": "codex",
               "entrypoint": "codex"}
        self.record().write_text(json.dumps(old))
        tui = self._other()
        self.assertEqual(self._start_with_client(SID, self.codex.pid, tui), "Anna")
        rec = json.loads(self.record().read_text())
        self.assertEqual((rec["name"], rec["clientPid"]), ("Anna", tui.pid))
        self._stop(tui)
        self.assertEqual(self._pick_for_claude(), "Anna")

    def test_a_sweep_leaves_a_record_rewritten_since_it_was_read(self):
        stale = self._stale_record()
        fresh = json.loads(stale.read_text())
        fresh.update(pid=self.codex.pid, procStart=self._start(self.codex.pid))
        code = ("import sys; sys.path.insert(0, %r); import codex_session as c\n"
                "from pathlib import Path\n"
                "c.registry.is_live = lambda rec, proc: False\n"
                "orig = Path.read_text\n"
                "def swap(path, *a, **k):\n"
                "    text = orig(path, *a, **k)\n"
                "    if str(path) == %r: open(%r, 'w').write(%r)\n"
                "    return text\n"
                "Path.read_text = swap\n"
                "c.sweep()\n") % (str(ROOT / "scripts"), str(stale), str(stale), json.dumps(fresh))
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                           env=self.env, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(stale.exists())

    def test_an_end_sweeps_too(self):
        stale = self._stale_record()
        self.assertEqual(self.hook("SessionEnd").returncode, 0)
        self.assertFalse(stale.exists())


if __name__ == "__main__":
    unittest.main()
