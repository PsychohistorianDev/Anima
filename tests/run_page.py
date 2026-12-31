"""What a test file says on GitHub's run page: failures as annotations, readable without opening the log (which needs a
sign-in). As tests/test_smoke.py does it, for the smaller files beside it. Off a hosted runner nothing here prints."""
from __future__ import annotations

import os
import sys
import threading
import time
import traceback

ON_RUNNER = os.environ.get("GITHUB_ACTIONS") == "true"
_time = time.time  # (some checks stub the module's own)
_began = _time()
DETAIL = 600  # characters of a failure's detail


def annotation(kind, title, text):
    """One workflow command line: an annotation on the run's summary page."""
    def esc(v, prop=False):
        v = str(v).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        return v.replace(":", "%3A").replace(",", "%2C") if prop else v
    if ON_RUNNER:
        print(f"::{kind} title={esc(title, True)}::{esc(text)}", flush=True)


def said_of(e, frames=3):
    """An exception in short: its type and message, then its last frames, the innermost first."""
    tb = traceback.extract_tb(e.__traceback__)[-frames:]
    at = " < ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}: {(f.line or '')[:90]}" for f in reversed(tb))
    return f"{type(e).__name__}: {str(e)[:300]}" + (f"  at {at}" if at else "")


def failed(name, extra=""):
    """One failed check: its name, and up to 600 characters of its detail."""
    annotation("error", "FAIL", f"{name}" + (f"  [{str(extra)[:DETAIL]}]" if extra else ""))


def closing(passed, total, names=(), skipped=0, early=False):
    """The last line: how many passed, in how long, where. GitHub shows ten errors a step, so the failed are named here too."""
    text = [f"{skipped} skipped"] * bool(skipped) + ["an exception ended the file before its last check"] * early
    text.append("failed: " + " | ".join(str(n)[:110] for n in names) if names else "no check failed")
    annotation("notice", f"{passed}/{total} passed in {_time() - _began:.0f} s on {sys.platform}{' — STOPPED EARLY' if early else ''}",
               "; ".join(text))


def watch(count=None):
    """An exception nothing caught is told on the page too: one that ends the file, as an error; one that ends a thread, as a
    warning. The traceback goes to the log as ever. count: () → (passed, total, the failed's names) so far, for the last line."""
    for stream in (sys.stdout, sys.stderr):  # a Windows console (cp1252) would crash printing some names
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    hook0, thread0 = sys.excepthook, threading.excepthook

    def hook(kind, e, tb):
        hook0(kind, e, tb)
        if issubclass(kind, Exception):
            annotation("error", "EXCEPTION", said_of(e))
            if count is not None:
                closing(*count(), early=True)

    def thread(args):
        thread0(args)
        if args.exc_value is not None and issubclass(args.exc_type, Exception):
            annotation("warning", "EXCEPTION in a thread", f"{getattr(args.thread, 'name', '')}: {said_of(args.exc_value)}")
    sys.excepthook, threading.excepthook = hook, thread
