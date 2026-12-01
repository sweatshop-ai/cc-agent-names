"""Fake processes for tests: they replace `registry.process`, the one place
liveness is read, so a test runs the same on Linux and on macOS.

A world is named by whatever the test passes as `proc`; a call for any other
`proc` still reaches the real function.
"""
import registry

PTS = (136 << 8) | 4          # /dev/pts/4, as the kernel numbers it
_worlds = {}
_real = registry.process


def _process(pid, proc="/proc"):
    table = _worlds.get(str(proc))
    if table is None:
        return _real(pid, proc)
    try:
        info = table.get(int(pid))
    except (TypeError, ValueError, OverflowError):
        return None
    return dict(info) if info else None


registry.process = _process


def add(proc, pid, start=1000, state="S", tty=PTS, ppid=1):
    _worlds.setdefault(str(proc), {})[pid] = {
        "pid": pid, "state": state, "ppid": ppid, "tty": tty, "start": str(start)}


def world(proc):
    _worlds.setdefault(str(proc), {})
