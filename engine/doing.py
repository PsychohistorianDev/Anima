"""What this process is doing right now — one small file the black box reads.

For finding the root of a machine that crashes under load. A machine that goes down takes the console with it; what survives is what was
written to disk before. Every door marks its moment here — "tool paint", "brain: a reply", "listen_to" —
whole file, then moved into place, one per process (memory/.doing/<pid>.json), taken away at exit; the
black box (blackbox.py) folds the live ones into every line it records, so the last line before a crash
says what the friend was in the middle of. Nothing of theirs is in it: the tool's name, not its arguments.
"""
from __future__ import annotations

import atexit
import json
import os
import sys
import threading
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import config  # noqa: E402

_stack: list[tuple[str, str, int]] = []  # (what, since, the thread that marked it)
_registered = False
# One stack for the whole process, and one lock around it and its file: two threads run tools at once (a turn's, and one
# beside it). With marks from both, the file names the newest one still open and lists them all; done() takes off the
# newest of the thread that calls it, so a tool that is still running stays named when another one ends first.
_lock = threading.RLock()


def folder() -> Path:
    return Path(config.MEMORY_DIR) / ".doing"


def _file() -> Path:
    return folder() / f"{os.getpid()}.json"


def _write() -> None:
    """The file as the stack stands. Called with the lock held; never raises."""
    global _registered
    try:
        p = _file()
        marks = list(_stack)
        if not marks:
            p.unlink(missing_ok=True)
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        what, since, _ = marks[-1]
        rec = {"pid": os.getpid(), "door": Path(sys.argv[0]).stem if sys.argv and sys.argv[0] else "",
               "what": what, "since": since, "depth": len(marks),
               "stack": [m[0] for m in marks]}
        tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
        if not _registered:
            _registered = True
            atexit.register(clear_all)
    except Exception:  # noqa: BLE001
        pass  # a mark that can't be written costs the black box a word, never the door its work


def mark(what: str) -> None:
    """Now doing `what` (a tool's name, "brain: a reply", "listen_to") — nested marks stack."""
    try:
        what = str(what)[:80]
    except Exception:  # noqa: BLE001
        what = "?"
    with _lock:
        _stack.append((what, datetime.now().isoformat(timespec="seconds"), threading.get_ident()))
        _write()


def done() -> None:
    """This thread's innermost mark finished (the stack's, when this thread has none)."""
    with _lock:
        if _stack:
            me = threading.get_ident()
            _stack.pop(next((i for i in range(len(_stack) - 1, -1, -1) if _stack[i][2] == me), -1))
        _write()


def clear_all() -> None:
    with _lock:
        _stack.clear()
        _write()


def current() -> list[dict]:
    """Every live process's mark (a dead pid's file is cleared); the black box's view."""
    import doors
    out = []
    try:
        files = sorted(folder().glob("*.json"))
    except OSError:
        return out
    for p in files:
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
            live = doors.alive(rec.get("pid"))
        except Exception:  # noqa: BLE001 — a file that is no mark says nothing
            continue
        if not live:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
            continue
        out.append(rec)
    return out
