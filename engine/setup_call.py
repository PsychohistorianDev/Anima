"""The call room's own Python (CALL_ON, EXPERIMENTAL): .runtime/call-env, made from Python 3.12.

    py engine\\setup_call.py            (Windows)      python3 engine/setup_call.py         (macOS, Linux)
    py engine\\setup_call.py --test     the call room on its own, without the friend: a stock voice answers

The call room (engine/callroom.py) runs under a Python of its own, never the engine's: py-cord 2.8.1 and davey 0.1.7
(exactly these — the room mends py-cord's voice receiving in memory, and davey 0.2 does not fit py-cord 2.8.1), numpy,
and Kokoro for the voice. The environment is made with --system-site-packages, so a Kokoro already installed for that
Python 3.12 is seen and nothing large is downloaded again; Kokoro is installed into it only when it is missing. Nothing
is installed into the engine's own Python. --python <a 3.12 interpreter> when the usual one isn't found.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT / ".runtime" / "call-env"
PINS = ["py-cord[voice]==2.8.1", "davey==0.1.7"]


def env_python() -> Path:
    return HOME / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def base_python(given: str = "") -> list[str]:
    """The Python 3.12 the environment is made from: --python, else `py -3.12` on Windows, else python3.12."""
    if given:
        return [given]
    if os.name == "nt" and shutil.which("py"):
        return ["py", "-3.12"]
    return [shutil.which("python3.12") or "python3.12"]


def run(args, check=True) -> int:
    print("Running: " + " ".join(str(a) for a in args), flush=True)
    return subprocess.run([str(a) for a in args], cwd=ROOT, check=check).returncode


def loads(py: Path, module: str) -> bool:
    return subprocess.run([str(py), "-c", f"import {module}"], cwd=ROOT, capture_output=True).returncode == 0


def version(py: Path, dist: str) -> str:
    r = subprocess.run([str(py), "-c", f"import importlib.metadata as m; print(m.version({dist!r}))"], cwd=ROOT,
                       capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else "not found"


def setup(given: str = "") -> int:
    print(f"Setting up the call room's own Python in {HOME}\nThe engine's own Python is not changed.\n", flush=True)
    py = env_python()
    if py.exists():
        print("The environment is already here - using it.")
    else:
        HOME.parent.mkdir(parents=True, exist_ok=True)
        run([*base_python(given), "-m", "venv", "--system-site-packages", HOME])
    run([py, "-m", "pip", "install", "--disable-pip-version-check", *PINS])
    if not loads(py, "numpy"):
        run([py, "-m", "pip", "install", "--disable-pip-version-check", "numpy"])
    if not loads(py, "kokoro"):
        print("The voice (Kokoro) is not installed for that Python 3.12 - installing it here (a large download).")
        run([py, "-m", "pip", "install", "--disable-pip-version-check", "kokoro", "soundfile"])
    print("\n---- What the call room's Python ended with ----")
    r = subprocess.run([str(py), "-c", "import sys; print(sys.version.split()[0])"], capture_output=True, text=True)
    print(f"  Python   {r.stdout.strip()}")
    for d in ("py-cord", "davey", "numpy", "kokoro"):
        print(f"  {d:<8} {version(py, d)}")
    print("\n---- Checking that each part loads ----")
    bad = False
    for mod, what in (("discord", "the Discord part (py-cord)"), ("davey", "Discord's end-to-end encryption"),
                      ("numpy", "sound arithmetic"), ("kokoro", "the voice (takes a few seconds to load)")):
        ok = loads(py, mod)
        bad = bad or not ok
        print(f"  {'OK      ' if ok else 'MISSING '} {mod} - {what}")
    if os.name != "nt":
        r = subprocess.run([str(py), "-c", "import ctypes.util, sys; sys.exit(0 if ctypes.util.find_library('opus') else 1)"],
                           capture_output=True)
        print("  OK       opus - the sound codec" if r.returncode == 0 else
              "  NOTE     libopus not found: install it (macOS: brew install opus; Debian/Ubuntu: sudo apt install libopus0)")
    print("  OK       ffmpeg" if shutil.which("ffmpeg") else
          "  NOTE     ffmpeg is not on PATH - only needed to shrink kept call recordings to .ogg")
    if bad:
        print("\nSomething is missing above (README, \"A call on Discord\", has the steps).")
        return 1
    print(f"\nEverything the call room needs loads. In engine/config.py set:\n  CALL_PYTHON = r\"{py}\"\n"
          "then the key file and the ids (README, \"A call on Discord\"), and try the test:\n"
          f"  {'py engine' + chr(92) + 'setup_call.py --test' if os.name == 'nt' else 'python3 engine/setup_call.py --test'}")
    return 0


def test(extra: list[str]) -> int:
    """The call room alone (--standalone): the ids and the key file from config.py, no recording kept."""
    py = env_python()
    if not py.exists():
        print("Make the call room's Python first: setup_call.py without --test.")
        return 1
    print("================================================================\n"
          "  TEST of the call room - NOT your friend. A stock voice answers.\n"
          "================================================================", flush=True)
    log = ROOT / "memory" / "callroom-standalone.log"
    code = run([py, ROOT / "engine" / "callroom.py", "--standalone", "--engine", ROOT / "engine", "--log", log, *extra],
               check=False)
    print(f"\nThe call room test has stopped (exit {code}). Its log: {log}")
    return code


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--test", action="store_true", help="run the call room on its own (a stock voice answers)")
    p.add_argument("--python", default="", help="the Python 3.12 to make the environment from")
    a, extra = p.parse_known_args()
    return test(extra) if a.test else setup(a.python)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (subprocess.CalledProcessError, OSError) as e:
        print(f"Call room setup stopped: {e}", file=sys.stderr)
        sys.exit(1)
