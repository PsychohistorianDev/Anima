#!/usr/bin/env python3
"""callroom.py - the call room: the Discord half of a voice call with the friend (EXPERIMENTAL; CALL_ON).

It joins the keeper in a Discord voice channel, hears the keeper's account only, cuts what the keeper says into
utterances and hands each one (a 16 kHz wav) to the bridge; it speaks the sentences the bridge sends in the friend's
voice (Kokoro through the engine's own voice.py), plays a soft tone while the friend thinks (only if asked for), and
stops when the keeper speaks over the friend. It knows nothing of the friend's mind. The link: JSON lines over TCP on
127.0.0.1 (port and secret in ANIMA_CALL_PORT / ANIMA_CALL_SECRET, never on the command line).

It runs under its OWN Python (CALL_PYTHON: 3.12 with py-cord 2.8.1 + davey 0.1.7 + numpy, made with
--system-site-packages so a Kokoro already installed for that Python is seen) — never the engine's — normally as a
child process of the Telegram bridge, without a console:

    python callroom.py --engine <engine folder> --key <key file> --log <log file>
    python callroom.py --standalone --user-id N --guild-id N --engine ... --key ... [--log ...] [--think-sound]

py-cord 2.8.1's voice RECEIVING does not work as shipped (its sink, and its decryption of Discord's end-to-end
encrypted voice); two mends of its receive path are applied in memory at start, after checking that the installed
library is exactly the code they were written for (a different library: a plain note and exit 6, never silent
deafness).

Exit codes: 0 done (bye) | 1 crashed | 2 bad start (arguments, environment, numpy missing) |
3 key file missing or empty | 4 the bridge could not be reached / link lost for 60 s |
5 Discord refused the key | 6 the voice library is not the one the mends were written for |
7 Discord could not be reached.

The bot key is never printed, logged, sent over the link or put in an error message.
"""
from __future__ import annotations

import argparse
import asyncio
import collections
import concurrent.futures
import hashlib
import importlib
import importlib.metadata
import importlib.util
import inspect
import io
import json
import logging
import logging.handlers
import os
import platform
import re
import shutil
import socket
import struct
import subprocess
import sys
import threading
import time
import traceback
import wave
from dataclasses import dataclass, field
from pathlib import Path

try:
    import numpy as np
except Exception as _np_exc:  # pragma: no cover - depends on the PC
    np = None
    _NUMPY_IMPORT_ERROR = _np_exc
else:
    _NUMPY_IMPORT_ERROR = None

try:  # the room must still start (and say what is missing) without py-cord
    import discord
    import discord.sinks
except Exception as _imp_exc:  # pragma: no cover - depends on the PC
    discord = None
    _DISCORD_IMPORT_ERROR = _imp_exc
else:
    _DISCORD_IMPORT_ERROR = None

HERE = Path(__file__).resolve().parent

EXIT_OK, EXIT_CRASH, EXIT_START, EXIT_KEY, EXIT_LINK, EXIT_KEY_REFUSED, EXIT_LIBRARY, EXIT_DISCORD = 0, 1, 2, 3, 4, 5, 6, 7

PYCORD_WANTED = "2.8.1"
INSTALL_CMD = f'"{sys.executable}" -m pip install "py-cord[voice]==2.8.1" "davey==0.1.7"'

# Discord voice PCM: 48 kHz, 2 channels, signed 16-bit little endian, 20 ms frames.
RATE = 48000
CHANNELS = 2
SAMPLE_BYTES = 2
FRAME_SAMPLES = 960
FRAME_BYTES = FRAME_SAMPLES * CHANNELS * SAMPLE_BYTES  # 3840
FRAME_S = 0.02
CLIP_RATE = 16000
OPUS_SILENCE = b"\xf8\xff\xfe"

# `spoken` "failed" reasons the bridge keys on (fixed strings). Anything else = the friend's voice failed, with its reason.
FAIL_NOT_IN_CALL = "not in a call"
FAIL_NOT_ALONE = "not alone"
FAIL_NOT_CONNECTED = "not connected"

STANDALONE_VOICE = "am_michael"  # a stock Kokoro voice, and the test says it is a test: nobody takes it for the friend

# Every value the room reads from `welcome` (and its default). The first block, and "echo_guard", "voice" and
# "speed", the bridge sets from its CALL_ knobs and its own constants. Every other key — from "# room-only" on — can be
# set with CALL_ROOM_EXTRA in engine/config.py (unknown keys are ignored; a value out of _BOUNDS is held to them).
DEFAULTS: dict = {
    "user_id": None,
    "guild_id": None,
    "end_silence_s": 1.0,
    "min_speech_s": 0.3,
    "max_utterance_s": 60.0,
    "barge_in": True,
    "barge_min_s": 0.5,
    "think_sound": False,       # the quiet sound: off unless asked for (CALL_THINK_SOUND)
    "think_sound_after_s": 1.5,
    "quiet_end_min": 30.0,
    "tmp_dir": "",
    "sound_dir": "",
    "keep_sound": True,
    # room-only
    "voice_floor": 0.008,       # a 20 ms frame is "voiced" when its RMS is >= this fraction of full scale (0.8 %, ~-42 dBFS)
    "pre_roll_s": 0.2,          # kept before the first voiced frame, when there is contiguous sound before it
    "tail_s": 0.3,              # kept after the last voiced frame
    "think_level_db": -30.0,    # peak level of the quiet sound
    "think_period_s": 2.5,      # it repeats every this many seconds
    "sentence_gap_s": 0.12,     # between two sentences
    "echo_guard": True,         # the friend's own voice coming back through the keeper's loudspeaker is not the keeper
    "echo_corr_min": 0.5,       # envelope likeness at or above which sound during/after the friend's voice is the friend's echo
    "echo_tail_s": 0.6,         # the guard covers the friend's voice + the largest lag searched (1.2 s) + this
    "echo_window_s": 1.0,       # room-only: how much of the keeper's sound the decision looks at (and a barge waits for)
    "echo_excess_max": 0.35,    # room-only: share of the keeper's frames louder than the friend's echo could be, above which it is the keeper
    "echo_lag_max_s": 2.0,      # the largest round trip searched (and the tail and histories follow from it)
    "echo_keeper_run_s": 0.5,   # room-only: this much of the keeper's frames (louder than the friend's echo could be) ...
    "echo_keeper_strong_s": 0.5,  # room-only: ... or this much of strong ones (4+ of 6 bands) ...
    "echo_keeper_within_s": 0.5,   # room-only: ... within this long = it is the keeper NOW (once a delay is learned)
    "echo_keeper_corr_max": 0.35,  # room-only: once a delay is learned, the WINDOW says "the keeper" only at or under this
    "voice": "",                # the friend's chosen voice at the bridge's start: used for the warm-up ("" -> af_heart)
    "speed": 1.0,               # ...and its speed
}
_BOUNDS = {
    "end_silence_s": (0.2, 10.0), "min_speech_s": (0.0, 5.0), "max_utterance_s": (2.0, 600.0),
    "barge_min_s": (0.04, 5.0), "think_sound_after_s": (0.0, 30.0), "quiet_end_min": (0.0, 24 * 60.0),
    "voice_floor": (0.0005, 0.2), "pre_roll_s": (0.0, 1.0), "tail_s": (0.0, 1.0),
    "think_level_db": (-60.0, -12.0), "think_period_s": (0.5, 30.0), "sentence_gap_s": (0.0, 2.0),
    "speed": (0.5, 2.0),
    "echo_corr_min": (0.0, 1.0), "echo_tail_s": (0.0, 3.0), "echo_window_s": (0.4, 2.0), "echo_excess_max": (0.0, 1.0),
    "echo_lag_max_s": (0.5, 3.0), "echo_keeper_run_s": (0.04, 1.0), "echo_keeper_within_s": (0.1, 1.5),
    "echo_keeper_strong_s": (0.02, 1.0),
    "echo_keeper_corr_max": (0.0, 1.0),
}

log = logging.getLogger("callroom")


# ----------------------------------------------------------------------------------------
# console + config
# ----------------------------------------------------------------------------------------
_CONSOLE = False


_SECRETS: list[str] = []  # the key and the link secret: never written anywhere


def add_secret(secret: str | None) -> None:
    if secret and secret not in _SECRETS:
        _SECRETS.append(secret)


def redact(text) -> str:
    s = text if isinstance(text, str) else str(text)
    for sec in _SECRETS:
        if sec in s:
            s = s.replace(sec, "[REDACTED]")
    return s


def say(msg: str) -> None:
    """A plain line: to the console in --standalone, always to the log."""
    if _CONSOLE:
        try:
            print(redact(msg), flush=True)
        except Exception:
            pass
    log.info("SAY: %s", msg)


def make_config(given: dict | None, base: dict | None = None) -> dict:
    """DEFAULTS (or `base`) overlaid with the known keys of `given`, each coerced to its default's type
    and kept in bounds. Unknown keys are ignored; a bad value keeps the default and is logged."""
    cfg = dict(base or DEFAULTS)
    for k, v in (given or {}).items():
        if k not in DEFAULTS:
            continue
        d = DEFAULTS[k]
        try:
            if k in ("user_id", "guild_id"):
                v = int(v) if v is not None else None
            elif isinstance(d, bool):
                if not isinstance(v, bool):
                    raise ValueError("not true/false")
            elif isinstance(d, float):
                v = float(v)
                lo, hi = _BOUNDS.get(k, (float("-inf"), float("inf")))
                v = min(hi, max(lo, v))
            elif isinstance(d, str):
                v = str(v or "")
        except Exception as e:
            log.warning("config %s=%r not usable (%s); keeping %r", k, v, e, cfg[k])
            continue
        cfg[k] = v
    return cfg


# ----------------------------------------------------------------------------------------
# the bot key
# ----------------------------------------------------------------------------------------
class KeyFileError(Exception):
    """A problem with the key file, worded for a non-programmer. Never contains the key."""


def read_key(path) -> str:
    p = Path(path)
    where = (f"Put the bot key (Discord calls it the 'token') into this file, on one line, nothing else:  {p}")
    try:
        raw = p.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        raise KeyFileError("The call room's key file does not exist. " + where) from None
    except IsADirectoryError:
        raise KeyFileError("The call room's key path is a folder, not a file. " + where) from None
    except OSError as e:
        raise KeyFileError(f"The call room could not read its key file ({e.__class__.__name__}). " + where) from None
    key = raw.strip()
    if key.lower().startswith("bot "):
        key = key[4:].strip()
    if not key:
        raise KeyFileError("The call room's key file is empty. " + where)
    if any(c.isspace() for c in key):
        raise KeyFileError("The call room's key file holds more than one word or line; it must hold only the key. " + where)
    return key


# ----------------------------------------------------------------------------------------
# logging: one rotating file, secrets redacted, library floods digested
# ----------------------------------------------------------------------------------------
class RedactingFormatter(logging.Formatter):
    """The last line of defence: the whole formatted line, traceback included, is redacted."""

    def __init__(self, fmt: str):
        super().__init__(fmt)

    def add_secret(self, secret: str) -> None:
        add_secret(secret)

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


class RedactFilter(logging.Filter):
    """On every handler: the record's message is made (args merged) and redacted BEFORE the handler
    does anything with it, and so is its traceback text. So even a handler that fails (rotation
    refused, disk full) has nothing raw left to print; and logging.raiseExceptions is False."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            try:
                msg = record.getMessage()
            except Exception:
                msg = f"{record.msg!s} [unformattable arguments]"
            record.msg, record.args = redact(msg), None
            if record.exc_info and not record.exc_text:
                record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)).rstrip("\n"))
            if record.stack_info:
                record.stack_info = redact(record.stack_info)
        except Exception:
            record.msg, record.args, record.exc_info, record.exc_text = "[a log line that could not be made safe]", None, None, None
        return True


class RedactingStream:
    """sys.stdout / sys.stderr: what is written is redacted first (the bridge keeps them in callroom.out.log)."""

    def __init__(self, inner):
        self._inner = inner

    def write(self, s):
        try:
            return self._inner.write(redact(s))
        except Exception:
            return 0

    def flush(self):
        try:
            self._inner.flush()
        except Exception:
            pass

    def __getattr__(self, name):
        return getattr(self._inner, name)


def install_redaction() -> None:
    """Redacted stdout/stderr, no raw record ever printed by a failing handler, and an uncaught
    exception printed as type + redacted message + traceback (which carries no local values)."""
    logging.raiseExceptions = False
    for name in ("stdout", "stderr"):
        st = getattr(sys, name)
        if st is not None and not isinstance(st, RedactingStream):
            setattr(sys, name, RedactingStream(st))

    def hook(etype, value, tb):
        text = redact("".join(traceback.format_exception(etype, value, tb)))
        try:
            log.error("uncaught %s: %s\n%s", etype.__name__, redact(value), text)
        except Exception:
            pass
        try:
            sys.stderr.write(text)
        except Exception:
            pass

    sys.excepthook = hook


class FloodGuard(logging.Filter):
    """The library's own lines: the same message at most `burst` times per `window` seconds; the
    rest are counted and the count is written with the next one let through."""

    def __init__(self, burst: int = 10, window: float = 60.0):
        super().__init__()
        self.burst, self.window = burst, window
        self._st: dict = {}
        self._lock = threading.Lock()

    def filter(self, record: logging.LogRecord) -> bool:
        if not record.name.startswith("discord"):
            return True
        key = (record.name, str(record.msg))
        now = time.monotonic()
        with self._lock:
            st = self._st.get(key)
            if st is None or now - st[0] > self.window:
                held = st[2] if st else 0
                self._st[key] = [now, 1, 0]
                if held:
                    record.msg = f"{record.msg} [{held} more like this were not written]"
                return True
            st[1] += 1
            if st[1] <= self.burst:
                return True
            st[2] += 1
            return False


class PatchCounter(logging.Handler):
    """Takes the mends' per-packet DEBUG lines: counts them (one summary per utterance), passes
    WARNING and above on to the file."""

    def __init__(self, target: logging.Handler | None):
        super().__init__(logging.DEBUG)
        self.target = target
        self._lock2 = threading.Lock()
        self.counts: collections.Counter = collections.Counter()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            with self._lock2:
                self.counts[str(record.msg).replace("PATCH ", "").split(":")[0]] += 1
            if record.levelno >= logging.WARNING and self.target is not None:
                self.target.handle(record)
        except Exception:
            self.handleError(record)

    def take(self) -> dict:
        with self._lock2:
            c, self.counts = self.counts, collections.Counter()
        return dict(c)


@dataclass
class LogSetup:
    formatter: RedactingFormatter
    file_handler: logging.Handler
    patch_counter: PatchCounter


_PLOG_NAME = "discord.voice.receive.patch"
_plog = logging.getLogger(_PLOG_NAME)  # the mends log here


def setup_logging(log_path: Path) -> LogSetup:
    log_path = Path(log_path)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fmt = RedactingFormatter("%(asctime)s.%(msecs)03d %(levelname)-7s %(threadName)s %(name)s: %(message)s")
    fmt.datefmt = "%Y-%m-%d %H:%M:%S"
    fh = logging.handlers.RotatingFileHandler(log_path, maxBytes=2_000_000, backupCount=1, encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh.setFormatter(fmt)
    fh.addFilter(FloodGuard())
    fh.addFilter(RedactFilter())
    fh._callroom = True  # type: ignore[attr-defined]
    root = logging.getLogger()
    for h in list(root.handlers):
        if getattr(h, "_callroom", False):
            root.removeHandler(h)
            h.close()
    root.addHandler(fh)
    root.setLevel(logging.INFO)
    log.setLevel(logging.INFO)
    logging.getLogger("discord").setLevel(logging.WARNING)
    logging.getLogger("discord.http").setLevel(logging.WARNING)
    for name in ("discord.client", "discord.gateway", "discord.state", "discord.voice", "discord.player", "discord.opus"):
        logging.getLogger(name).setLevel(logging.INFO)
    counter = PatchCounter(fh)
    counter.addFilter(RedactFilter())
    counter._callroom = True  # type: ignore[attr-defined]
    for h in list(_plog.handlers):
        if getattr(h, "_callroom", False):
            _plog.removeHandler(h)
    _plog.setLevel(logging.DEBUG)
    _plog.propagate = False
    _plog.addHandler(counter)
    logging.raiseExceptions = False  # a failing handler must never print the raw record to stderr
    logging.captureWarnings(True)
    import warnings

    # py-cord warns "Voice reception is currently broken..." on every start/stop_recording: known, mended here.
    warnings.filterwarnings("ignore", message="Voice reception is currently broken")
    return LogSetup(fmt, fh, counter)


def install_thread_and_loop_hooks() -> None:
    def thread_hook(args: threading.ExceptHookArgs) -> None:
        name = getattr(args.thread, "name", "?")
        exc = args.exc_value
        if ("packet-router" in name and exc is not None and exc.__class__.__name__ == "RecordingException"
                and "not recording" in str(exc)):
            # py-cord 2.8.1 router.py:124 calls client.stop_recording() again after we stopped (harmless).
            log.info("Known harmless py-cord quirk in thread %s: %r", name, exc)
            return
        log.error("Unhandled exception in thread %s", name, exc_info=(args.exc_type, exc, args.exc_traceback))

    threading.excepthook = thread_hook


def loop_exception_handler(loop, context: dict) -> None:
    exc = context.get("exception")
    log.error("asyncio: %s", context.get("message"), exc_info=(type(exc), exc, exc.__traceback__) if exc else None)


# ----------------------------------------------------------------------------------------
# the library: versions, the two receive mends, their checks
# ----------------------------------------------------------------------------------------
def _dist_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except Exception:
        return None


def _version_tuple(v: str | None) -> tuple:
    if not v:
        return ()
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def davey_too_new(version: str | None) -> bool:
    """davey >= 0.2.0 needs prepare_transition()/execute_transition(), which py-cord 2.8.1 never calls."""
    return _version_tuple(version)[:2] >= (0, 2)


# sha1 of inspect.getsource() (LF line ends) of the two py-cord 2.8.1 functions the mends replace.
STOCK_SOURCE_SHA1 = {
    "decrypt_rtp": "c3a874a3ef06270aa869d2a0dc95ba2512a06730",
    "_decrypt_rtp_aead_xchacha20_poly1305_rtpsize": "9385982e4d6d45444dab9f00e4088ceb0bdd1678",
}
# What the room's own sink relies on in the receiver.
SINK_CONTRACT = [
    ("discord.voice.receive.router", "SinkEventRouter._register_listeners", "sink.__sink_listeners__"),
    ("discord.voice.receive.router", "SinkEventRouter.register_events", "self.sink.walk_children()"),
    ("discord.voice.receive.router", "PacketRouter._do_run", "self.sink.write(data, data.source)"),
    ("discord.opus", "PacketDecoder.__init__", "self.sink.is_opus()"),
    ("discord.opus", "PacketDecoder._decode_packet", "self.sink.client._connection.dave_session"),
]


def _source_sha1(func) -> str:
    return hashlib.sha1(inspect.getsource(func).replace("\r\n", "\n").encode("utf-8")).hexdigest()


def check_library() -> list[str]:
    """Plain-word problems that would make the room deaf; [] when the mends fit the installed code.
    Run at start (a changed library is noticed there, not as silent deafness)."""
    if discord is None:
        return [f"py-cord is not installed in the call room's Python ({_DISCORD_IMPORT_ERROR.__class__.__name__}). Fix: {INSTALL_CMD}"]
    problems = []
    ver = getattr(discord, "__version__", "?")
    if ver != PYCORD_WANTED:
        problems.append(f"py-cord {ver} is installed; the call room's receive mends were written for {PYCORD_WANTED}. Fix: {INSTALL_CMD}")
    dv = _dist_version("davey")
    try:
        import davey  # noqa: F401
    except Exception as e:
        problems.append(f"davey (Discord's end-to-end encryption) is missing ({e.__class__.__name__}). Fix: {INSTALL_CMD}")
    else:
        if davey_too_new(dv):
            problems.append(f"davey {dv} is too new for py-cord 2.8.1 (the encryption would never be ready). Fix: {INSTALL_CMD}")
    try:
        from discord.voice.packets.core import OPUS_SILENCE as _S  # noqa: F401
        from discord.voice.packets.rtp import RTPPacket
        from discord.voice.receive import reader as R
    except Exception as e:
        return problems + [f"py-cord's voice receiver could not be imported ({e.__class__.__name__}: {e})."]
    PD = getattr(R, "PacketDecryptor", None)
    if PD is None:
        return problems + ["py-cord's voice receiver has no PacketDecryptor any more; the mends do not fit."]
    if not getattr(PD, "_callroom_patched", False):
        for name, want in STOCK_SOURCE_SHA1.items():
            fn = PD.__dict__.get(name)
            if fn is None:
                problems.append(f"py-cord's PacketDecryptor.{name} is gone; the mends do not fit.")
                continue
            try:
                got = _source_sha1(fn)
            except Exception as e:
                problems.append(f"could not read the source of PacketDecryptor.{name} ({e.__class__.__name__}).")
                continue
            if got != want:
                problems.append(f"py-cord's PacketDecryptor.{name} is not the 2.8.1 code the mends replace (it was changed).")
    for attr in ("adjust_rtpsize", "update_extended_header"):
        if not hasattr(RTPPacket, attr):
            problems.append(f"py-cord's RTPPacket has no {attr}(); the mends use it.")
    if not hasattr(R, "CryptoError"):
        problems.append("py-cord's receiver has no CryptoError; the mends use it.")
    if getattr(R, "davey", None) is None:
        problems.append("py-cord's receiver did not load davey; the encrypted call could not be heard.")
    for modname, qual, needle in SINK_CONTRACT:
        try:
            obj = importlib.import_module(modname)
            for part in qual.split("."):
                obj = getattr(obj, part)
            src = inspect.getsource(obj)
        except Exception as e:
            problems.append(f"could not check {qual} ({e.__class__.__name__}).")
            continue
        if needle not in src:
            problems.append(f"py-cord's {qual} no longer uses {needle!r}; the room's sink may not fit.")
    return problems


def apply_mends() -> list[str]:
    """The two mends of py-cord 2.8.1's receive path:
    1. _decrypt_rtp_aead_xchacha20_poly1305_rtpsize strips exactly the header extension (4 * length
       bytes) after transport decryption, not a fixed 8.
    2. decrypt_rtp: no DAVE session -> transport payload; DAVE ready and sender known -> dave.decrypt()
       once, nothing stripped afterwards; not ready / sender unknown -> dropped; DAVE error -> Opus silence."""
    from discord.voice.packets.core import OPUS_SILENCE as LIB_OPUS_SILENCE
    from discord.voice.receive import reader as R

    if getattr(discord, "__version__", "") != PYCORD_WANTED:
        raise RuntimeError(f"the mends were written against py-cord {PYCORD_WANTED}, found {discord.__version__}")
    if getattr(R.PacketDecryptor, "_callroom_patched", False):
        return ["(mends already applied)"]

    def _decrypt_rtp_aead_xchacha20_poly1305_rtpsize(self, packet):
        packet.adjust_rtpsize()
        nonce = bytes(packet.nonce) + b"\x00" * 20
        try:
            result = self.box.decrypt(bytes(packet.data), bytes(packet.header), nonce)
        except Exception as exc:
            _plog.error("PATCH transport decrypt failed: %s", exc)
            raise R.CryptoError(exc)
        if packet.extended:
            offset = packet.update_extended_header(result)  # rtpsize: 4 * extension length
            result = result[offset:]
        return result

    def decrypt_rtp(self, packet):
        state = self.client._connection
        dave = state.dave_session
        payload = self._decryptor_rtp(packet)
        if dave is None:
            _plog.debug("PATCH no e2ee session: transport payload passed on")
            return payload
        uid = state.ssrc_user_map.get(packet.ssrc)
        if not dave.ready:
            _plog.debug("PATCH dropped: e2ee session not ready")
            return None
        if not uid:
            _plog.debug("PATCH dropped: sender (ssrc) not known yet")
            return None
        try:
            out = dave.decrypt(uid, R.davey.MediaType.audio, payload)
            _plog.debug("PATCH e2ee decrypt ok")
            return bytes(out)
        except Exception as exc:
            _plog.debug("PATCH e2ee decrypt failed, silence substituted: %s", exc)
            return LIB_OPUS_SILENCE

    R.PacketDecryptor._decrypt_rtp_aead_xchacha20_poly1305_rtpsize = _decrypt_rtp_aead_xchacha20_poly1305_rtpsize
    R.PacketDecryptor.decrypt_rtp = decrypt_rtp
    R.PacketDecryptor._callroom_patched = True
    return ["py-cord's voice receiver is mended in memory for this run (header-extension stripping, no-DAVE case)."]


def mends_in_place() -> bool:
    try:
        from discord.voice.receive import reader as R
    except Exception:
        return False
    PD = R.PacketDecryptor
    return bool(getattr(PD, "_callroom_patched", False)) and all(
        getattr(PD.__dict__.get(n), "__module__", "") == __name__ for n in STOCK_SOURCE_SHA1)


def ensure_opus() -> tuple[bool, str]:
    """Load libopus if py-cord has not yet; returns (loaded, how)."""
    if discord is None:
        return False, "py-cord not importable"
    try:
        if discord.opus.is_loaded():
            return True, "already loaded"
    except Exception as e:
        return False, f"is_loaded() failed: {e!r}"
    candidates: list[str] = []
    if sys.platform == "win32":
        bits = struct.calcsize("P") * 8
        candidates.append(str(Path(discord.opus.__file__).parent / "bin" / f"libopus-0.{'x64' if bits > 32 else 'x86'}.dll"))
    else:
        import ctypes.util

        found = ctypes.util.find_library("opus")
        if found:
            candidates.append(found)
    errors = []
    for c in candidates:
        try:
            discord.opus.load_opus(c)
            if discord.opus.is_loaded():
                return True, f"loaded {c}"
        except Exception as e:
            errors.append(f"{c}: {e!r}")
    return False, "not loaded (" + ("; ".join(errors) or "no candidate library found") + ")"


def versions() -> dict:
    return {
        "python": platform.python_version(),
        "pycord": getattr(discord, "__version__", None) if discord is not None else None,
        "davey": _dist_version("davey"),
        "kokoro": _find("kokoro"),
    }


def _find(mod: str) -> bool:
    try:
        return importlib.util.find_spec(mod) is not None
    except Exception:
        return False


# ----------------------------------------------------------------------------------------
# sound: levels, rate changes, wav, the quiet sound
# ----------------------------------------------------------------------------------------
def frame_rms(pcm: bytes) -> float:
    """RMS of 16-bit PCM as a fraction of full scale."""
    if len(pcm) < 2:
        return 0.0
    a = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype="<i2").astype(np.float32)
    return float(np.sqrt(np.mean(a * a))) / 32768.0


def peak_frac(pcm: bytes) -> float:
    if len(pcm) < 2:
        return 0.0
    a = np.frombuffer(pcm[: len(pcm) - len(pcm) % 2], dtype="<i2").astype(np.int32)
    return float(np.max(np.abs(a))) / 32768.0


def _lowpass(cutoff_hz: float, rate: int, taps: int) -> "np.ndarray":
    n = np.arange(taps) - (taps - 1) / 2.0
    h = np.sinc(2.0 * cutoff_hz / rate * n) * np.blackman(taps)
    return h / h.sum()


_LP_DOWN = None
_LP_UP = None


def to_16k_mono(pcm48_stereo: bytes) -> "np.ndarray":
    """48 kHz stereo 16-bit -> 16 kHz mono int16: average the channels, low-pass at 7 kHz
    (windowed sinc, 95 taps), keep every third sample."""
    global _LP_DOWN
    if _LP_DOWN is None:
        _LP_DOWN = _lowpass(7000.0, RATE, 95)
    usable = len(pcm48_stereo) - len(pcm48_stereo) % (CHANNELS * SAMPLE_BYTES)
    if usable <= 0:
        return np.zeros(0, dtype="<i2")
    a = np.frombuffer(pcm48_stereo[:usable], dtype="<i2").reshape(-1, CHANNELS).astype(np.float64).mean(axis=1)
    y = np.convolve(a, _LP_DOWN, mode="same")[::3]
    return np.clip(np.round(y), -32768, 32767).astype("<i2")


def to_48k_stereo(mono: "np.ndarray", rate: int) -> bytes:
    """Mono int16 at `rate` -> 48 kHz stereo 16-bit, padded to whole 20 ms frames. 24 kHz (Kokoro):
    2x with a 63-tap low-pass at 11 kHz; any other rate: linear interpolation."""
    global _LP_UP
    x = np.asarray(mono, dtype=np.float64)
    if x.size == 0:
        return b""
    if rate == 24000:
        if _LP_UP is None:
            _LP_UP = _lowpass(11000.0, RATE, 63) * 2.0
        up = np.zeros(x.size * 2)
        up[::2] = x
        y = np.convolve(up, _LP_UP, mode="same")
    elif rate == RATE:
        y = x
    else:
        n_out = int(round(x.size * RATE / rate))
        y = np.interp(np.arange(n_out) * (rate / RATE), np.arange(x.size), x)
    y = np.clip(np.round(y), -32768, 32767).astype("<i2")
    return pad_to_frame(np.repeat(y, 2).tobytes())


def wav_to_48k_stereo(wav_bytes: bytes) -> tuple[bytes, float]:
    with wave.open(io.BytesIO(wav_bytes)) as w:
        ch, sw, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(n)
    if sw != 2:
        raise ValueError(f"voice gave {8 * sw}-bit audio; 16-bit expected")
    a = np.frombuffer(raw, dtype="<i2")
    if ch > 1:
        a = a[: a.size - a.size % ch].reshape(-1, ch).astype(np.float64).mean(axis=1)
    return to_48k_stereo(a, rate), (n / float(rate or 1))


def pad_to_frame(pcm: bytes) -> bytes:
    """PCMAudio drops a last partial 20 ms frame; pad with zeros instead (and keep whole samples)."""
    pcm = pcm[: len(pcm) - len(pcm) % (CHANNELS * SAMPLE_BYTES)]
    rem = len(pcm) % FRAME_BYTES
    return pcm + bytes(FRAME_BYTES - rem) if rem else pcm


def write_wav_16k(path: Path, mono16: "np.ndarray") -> Path:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(CLIP_RATE)
        w.writeframes(np.asarray(mono16, dtype="<i2").tobytes())
    return path


def think_pattern(level_db: float = -30.0, period_s: float = 2.5, freqs=(392.0, 330.0),
                  pip_s: float = 0.08, pip_gap_s: float = 0.08) -> bytes:
    """One period of the quiet sound while the friend thinks: two soft sine pips (G4 then E4), each ~80 ms
    under a Hann window (starts and ends at exactly zero: no clicks), peak `level_db` dBFS, then
    silence to the end of the period. 48 kHz stereo 16-bit, whole frames."""
    n = max(int(round(period_s * RATE)), int((2 * pip_s + pip_gap_s) * RATE) + FRAME_SAMPLES)
    n += (-n) % FRAME_SAMPLES
    out = np.zeros(n)
    m = int(round(pip_s * RATE))
    env = np.hanning(m)
    amp = 32767.0 * (10.0 ** (level_db / 20.0))
    t = np.arange(m) / RATE
    starts = (0, m + int(round(pip_gap_s * RATE)))
    for f, s in zip(freqs, starts):
        out[s:s + m] += amp * env * np.sin(2 * np.pi * f * t)
    y = np.clip(np.round(out), -32768, 32767).astype("<i2")
    return np.repeat(y, 2).tobytes()


def fade_out(frame: bytes) -> bytes:
    a = np.frombuffer(frame, dtype="<i2").reshape(-1, CHANNELS).astype(np.float64)
    a *= np.linspace(1.0, 0.0, a.shape[0])[:, None]
    return np.round(a).astype("<i2").tobytes()


# ----------------------------------------------------------------------------------------
# hearing: frames -> utterances (pure; fed by the sink, timed by the room's tick)
# ----------------------------------------------------------------------------------------
@dataclass
class Utterance:
    pcm: bytes  # 48 kHz stereo 16-bit
    voiced_s: float
    start_at: float  # time of the first voiced frame
    speech_end_at: float  # time of the last voiced frame
    closed_at: float
    why: str  # "silence" | "max" | "flush"
    frames: int = 0
    voiced_frames: int = 0
    dave_silence_frames: int = 0
    gap_filled_s: float = 0.0
    peak: float = 0.0
    voiced_rms: float = 0.0

    @property
    def seconds(self) -> float:
        return len(self.pcm) / (RATE * CHANNELS * SAMPLE_BYTES)


class Segmenter:
    """An utterance begins at the first voiced frame (RMS >= voice_floor, not a DAVE-failed
    stand-in) and ends when end_silence_s has passed without a voiced frame - by tick(now), a
    timer, because after the keeper stops the keeper's client may send no packet at all. Gaps in the RTP timestamps
    (the keeper's client sends only while the keeper speaks) are filled with silence inside an utterance, so a pause
    stays a pause. Under min_speech_s of voiced sound -> dropped. Over max_utterance_s -> closed
    there and the next begins at once. Keeps pre_roll_s of contiguous sound before the start."""

    def __init__(self, cfg: dict, on_speech=None, on_utterance=None, on_drop=None, on_start=None):
        self.cfg = cfg
        self.on_start = on_start or (lambda now: None)
        self.on_speech = on_speech or (lambda at: None)
        self.on_utterance = on_utterance or (lambda u: None)
        self.on_drop = on_drop or (lambda u: None)
        self._pre: collections.deque = collections.deque()
        self._last_ts: int | None = None
        self._last_len = FRAME_SAMPLES
        self._new()
        self.active = False

    def _new(self) -> None:
        self.active = True
        self.buf = bytearray()
        self.voiced_s = 0.0
        self.start_at: float | None = None
        self.last_voiced_at = 0.0
        self.voiced_end_len = 0
        self.confirmed = False
        self.frames = self.voiced_frames = self.dave_frames = 0
        self.gap_filled = 0
        self.peak = 0.0
        self._sumsq = 0.0
        self.meta: list = []  # per piece in buf: [offset, now, kind ("pre"|"gap"|"frame"), voiced, dave, rms, peak, samples]

    @property
    def current_voiced_s(self) -> float:
        return self.voiced_s if self.active else 0.0

    def reset(self) -> None:
        """Forget the utterance in progress and the pre-roll (not alone, left the channel)."""
        self.active = False
        self.buf = bytearray()
        self._pre.clear()
        self._last_ts = None

    def tick(self, now: float) -> None:
        if self.active and now - self.last_voiced_at >= self.cfg["end_silence_s"]:
            self._close("silence", now)

    def flush(self, now: float) -> None:
        if self.active:
            self._close("flush", now)

    def feed(self, pcm: bytes, dave_silence: bool, ts: int | None, now: float) -> None:
        if not pcm:
            return
        self.tick(now)
        n_samples = len(pcm) // (CHANNELS * SAMPLE_BYTES)
        gap = 0
        jump = False
        if ts is not None and self._last_ts is not None:
            d = (ts - self._last_ts) & 0xFFFFFFFF
            if d < 2 ** 31:  # forward (a reordered/old packet is not a gap)
                missing = d - self._last_len
                if 0 < missing <= RATE * 5:
                    gap = missing
                elif missing > RATE * 5:
                    jump = True
        if ts is not None:
            self._last_ts = ts
            self._last_len = n_samples
        rms = 0.0 if dave_silence else frame_rms(pcm)
        voiced = (not dave_silence) and rms >= self.cfg["voice_floor"]
        if not self.active:
            if gap or jump:
                self._pre.clear()
            if not voiced:
                self._pre.append(pcm)
                keep = max(0, int(round(self.cfg["pre_roll_s"] / FRAME_S)))
                while len(self._pre) > keep:
                    self._pre.popleft()
                return
            self._new()
            self.on_start(now)
            for p in self._pre:
                self.meta.append([len(self.buf), None, "pre", False, False, 0.0, 0.0, len(p) // 4])
                self.buf += p
            self.frames += len(self._pre)
            self._pre.clear()
        else:
            if jump:
                gap = int(self.cfg["end_silence_s"] * RATE)
            if gap:
                fill = min(gap, int(self.cfg["end_silence_s"] * RATE))
                self.meta.append([len(self.buf), None, "gap", False, False, 0.0, 0.0, fill])
                self.buf += bytes(fill * CHANNELS * SAMPLE_BYTES)
                self.gap_filled += fill
        pk = peak_frac(pcm) if voiced else 0.0
        self.meta.append([len(self.buf), now, "frame", voiced, dave_silence, rms, pk, n_samples])
        self.buf += pcm
        self.frames += 1
        if dave_silence:
            self.dave_frames += 1
        if voiced:
            if self.start_at is None:
                self.start_at = now
            self.voiced_s += n_samples / RATE
            self.voiced_frames += 1
            self.last_voiced_at = now
            self.voiced_end_len = len(self.buf)
            self._sumsq += rms * rms
            self.peak = max(self.peak, pk)
        if not self.confirmed and self.start_at is not None and self.voiced_s >= self.cfg["min_speech_s"] - 1e-9:
            self.confirmed = True
            self.on_speech(self.start_at)
        if len(self.buf) / (RATE * CHANNELS * SAMPLE_BYTES) >= self.cfg["max_utterance_s"] - 1e-9:
            self._close("max", now)
            self._new()  # the next utterance begins at once
            self.last_voiced_at = now
            self.on_start(now)

    def restart_from(self, t: float) -> bool:
        """Keep the utterance in progress only from its first frame that arrived at or after t (and the
        usual pre-roll before it, as long as it is contiguous sound); everything earlier - the friend's echo - is
        dropped and the counts are made again. False when there is no such frame."""
        if not self.active:
            return False
        idx = next((i for i, m in enumerate(self.meta) if m[2] == "frame" and m[1] >= t - 1e-9), None)
        if idx is None:
            return False
        j, keep = idx, max(0, int(round(self.cfg["pre_roll_s"] / FRAME_S)))
        while keep > 0 and j > 0 and self.meta[j - 1][2] in ("frame", "pre"):
            j -= 1
            keep -= 1
        off = self.meta[j][0]
        self.buf = self.buf[off:]
        self.meta = [[m[0] - off] + m[1:] for m in self.meta[j:]]
        self.voiced_s, self.start_at, self.voiced_end_len = 0.0, None, 0
        self.frames = self.voiced_frames = self.dave_frames = self.gap_filled = 0
        self.peak, self._sumsq = 0.0, 0.0
        for k, m in enumerate(self.meta):
            off_k, now_k, kind, voiced, dave, rms, pk, n = m
            if kind == "gap":
                self.gap_filled += n
                continue
            self.frames += 1
            self.dave_frames += int(bool(dave))
            if voiced and k >= idx - j:
                if self.start_at is None:
                    self.start_at = now_k
                self.voiced_s += n / RATE
                self.voiced_frames += 1
                self.last_voiced_at = now_k
                self.voiced_end_len = off_k + n * CHANNELS * SAMPLE_BYTES
                self._sumsq += rms * rms
                self.peak = max(self.peak, pk)
        self.confirmed = self.start_at is not None and self.voiced_s >= self.cfg["min_speech_s"] - 1e-9
        return True

    def _close(self, why: str, now: float) -> None:
        if why == "max":
            pcm = bytes(self.buf)
        else:
            tail = int(self.cfg["tail_s"] * RATE) * CHANNELS * SAMPLE_BYTES
            pcm = bytes(self.buf[: min(len(self.buf), self.voiced_end_len + tail)])
        u = Utterance(pcm=pcm, voiced_s=self.voiced_s, start_at=self.start_at if self.start_at is not None else now,
                      speech_end_at=self.last_voiced_at if self.voiced_frames else now, closed_at=now, why=why,
                      frames=self.frames, voiced_frames=self.voiced_frames, dave_silence_frames=self.dave_frames,
                      gap_filled_s=self.gap_filled / RATE, peak=self.peak,
                      voiced_rms=(self._sumsq / self.voiced_frames) ** 0.5 if self.voiced_frames else 0.0)
        self.active = False
        self.buf = bytearray()
        self._pre.clear()
        if u.voiced_s + 1e-9 < self.cfg["min_speech_s"] or not u.voiced_frames:
            self.on_drop(u)
        else:
            self.on_utterance(u)


# ----------------------------------------------------------------------------------------
# the echo guard: is the sound from the keeper the friend's own voice coming back through the keeper's loudspeaker?
# ----------------------------------------------------------------------------------------
ECHO_BIN_S = 0.02                 # one 20 ms frame per bin
ECHO_LAG_MIN_S = 0.08             # the round trip to the keeper's phone and back: from 80 ms to echo_lag_max_s (config, 2.0 s)
ECHO_EDGES = (300.0, 500.0, 800.0, 1200.0, 1800.0, 2600.0, 3400.0)  # 6 bands inside what a phone speaker gives back
ECHO_BANDS = tuple(zip(ECHO_EDGES[:-1], ECHO_EDGES[1:]))
ECHO_RANGE_DB = 30.0              # each envelope is looked at over its top 30 dB
ECHO_OVER_DB = 6.0                # the keeper's band louder than the friend's echo could make it by this much = not the friend's echo
# The per-frame rule (tuned in simulation: calls with jitter and drift, not on a real loudspeaker):
ECHO_SLACK_BINS = 3               # the friend's echo is expected at the learned delay +-60 ms ...
ECHO_REVERB_BINS = 10             # ... or from the friend's sound up to 200 ms earlier, fading
ECHO_REVERB_DB_PER_BIN = 2.0      # ... by 2 dB per 20 ms (a room's reverb)
ECHO_KEEPER_BANDS = 0.3              # "the keeper's" (weak) when more than 30 % of the bands (2 of 6) are 6 dB louder than that,
ECHO_KEEPER_STRONG_BANDS = 0.5       # "the keeper's" (strong) when more than half (4 of 6) are: the friend's echo almost never does that
ECHO_NONE_SPAN_BINS = 6           # the friend played nothing within +-120 ms of the delay: whatever comes is the keeper's
ECHO_KEEPER_MIN_FRAMES = 25          # the window says "the keeper" only on 0.5 s of the keeper's frames (a barge needs that anyway)
ECHO_KEEP_MIN_FLAGS = 3           # a window judged echo keeps its last moments as the keeper's start only on 3+ "the keeper's" frames
_EB_N = 320                       # a 20 ms frame at 16 kHz
_EB_WIN = None
_EB_MASKS = None


def echo_features(pcm48_stereo: bytes):
    """A 20 ms frame -> its log energy (dB) in the six ECHO_BANDS."""
    global _EB_WIN, _EB_MASKS
    if _EB_WIN is None:
        _EB_WIN = np.hanning(_EB_N)
        f = np.fft.rfftfreq(_EB_N, 1.0 / 16000)
        _EB_MASKS = [(f >= lo) & (f < hi) for lo, hi in ECHO_BANDS]
    usable = len(pcm48_stereo) - len(pcm48_stereo) % 4
    a = np.frombuffer(pcm48_stereo[:usable], dtype="<i2").reshape(-1, 2).astype(np.float64).mean(axis=1)[::3]
    if a.size < _EB_N:
        a = np.pad(a, (0, _EB_N - a.size))
    spec = np.abs(np.fft.rfft(a[:_EB_N] * _EB_WIN)) ** 2 / (_EB_N * 32768.0 ** 2)
    return np.array([10.0 * np.log10(spec[m].mean() + 1e-12) for m in _EB_MASKS])


@dataclass
class EchoResult:
    corr: float | None      # best normalised correlation over the lags searched (None: not measured)
    lag_ms: int | None
    measured: bool
    why: str                # "measured" | "too little of the keeper" | "nothing of the friend's to compare"
    excess: float | None = None     # share of the keeper's frames louder than the friend's echo could make them (double talk)
    pref_corr: float | None = None  # best at the learned lag (+-40 ms), when there is one
    pref_lag_ms: int | None = None
    pref_excess: float | None = None
    frames: int = 0
    seconds: float = 0.0
    level_db: float | None = None   # how loud the keeper's frames in the window arrive (dBFS, median)
    gain: object = None             # per-band echo gain (dB) at the lag used
    pref_gain: object = None


class EchoGuard:
    """Two short histories of 20 ms band envelopes: what the room PLAYED (with the time each frame was
    handed to Discord; nothing played = silence) and what arrived from the keeper (placed on the keeper's own RTP
    clock, so network jitter does not smear it; frames the keeper's client did not send are left out).

    compare() (the WINDOW method: how the delay and the echo's level are LEARNED, and the judge while
    nothing is learned): over the frames the keeper sent in a window, the best normalised correlation with what
    was played, over round-trip delays 80 ms .. lag_max (coarse 40 ms steps, then refined), on
    mean-removed log band energies (spectral shape + loudness envelope, top 30 dB of each); at that
    delay, the echo's gain per band (from the friend's loud frames) and the share of the keeper's frames louder than the friend's
    echo could make them (double talk).

    frame_is_keepers() (the PER-FRAME rule, once a delay and gains are learned): one frame of the keeper's against
    what the friend's echo could be at that moment - the friend's bands at the learned delay +-60 ms, or up to 300 ms
    earlier fading 2 dB per 20 ms (reverb), plus the learned gain - "the keeper's" when more than half its
    bands are louder than that by 6 dB, or when the friend played nothing that could come back now."""

    def __init__(self, lag_max_s: float = 2.0, window_s: float = 1.0, min_frames: int = 10):
        self.min_frames = min_frames
        self.lag_min = int(round(ECHO_LAG_MIN_S / ECHO_BIN_S))
        self.configure(lag_max_s, window_s)
        self.learned_lag: int | None = None
        self.gain = None
        self.lag_history: list[int] = []   # ms, each time a delay was learned
        self._lock = threading.Lock()
        self.played: dict = {}
        self.heard: dict = {}
        self.heard_rms: dict = {}
        self._offsets: collections.deque = collections.deque()  # (arrival, arrival - rtp seconds)
        self._ts_last: int | None = None
        self._ts_base = 0

    def configure(self, lag_max_s: float, window_s: float) -> None:
        # (+3 bins: a delay drifting around the configured limit is still found)
        self.lag_max = max(self.lag_min + 2, int(round(lag_max_s / ECHO_BIN_S)) + 3)
        self.window_bins = int(round(window_s / ECHO_BIN_S))
        # enough for a whole-utterance comparison at the largest delay, never unbounded
        self.history_bins = max(250, self.lag_max + 2 * self.window_bins + ECHO_REVERB_BINS + 60)

    @property
    def lag_max_s(self) -> float:
        return self.lag_max * ECHO_BIN_S

    @staticmethod
    def bin_of(t: float) -> int:
        return int(round(t / ECHO_BIN_S))

    def _prune(self, d: dict, newest: int) -> None:
        if len(d) > self.history_bins + 50:
            cut = newest - self.history_bins
            for k in [k for k in d if k < cut]:
                del d[k]

    def note_played(self, t: float, pcm: bytes) -> None:
        """A frame handed to Discord at time t (called from the audio player's thread)."""
        try:
            f = echo_features(pcm)
        except Exception:
            return
        b = self.bin_of(t)
        with self._lock:
            self.played[b] = f
            self._prune(self.played, b)

    def keeper_time(self, arrival: float, ts: int | None) -> float:
        """Where a frame of the keeper's belongs in time: the keeper's RTP clock, anchored at the least-delayed arrival
        of the last 10 s. Without a timestamp: its arrival."""
        if ts is None:
            return arrival
        if self._ts_last is not None and ts < self._ts_last and self._ts_last - ts > 2 ** 31:
            self._ts_base += 2 ** 32
        self._ts_last = ts
        rtp_s = (self._ts_base + ts) / RATE
        self._offsets.append((arrival, arrival - rtp_s))
        while self._offsets and arrival - self._offsets[0][0] > 10.0:
            self._offsets.popleft()
        return rtp_s + min(o for _a, o in self._offsets)

    def note_heard(self, arrival: float, ts: int | None, pcm: bytes, dave_silence: bool):
        """-> (the keeper's time, band features or None)"""
        t = self.keeper_time(arrival, ts)
        if dave_silence or not pcm:
            return t, None
        f = echo_features(pcm)
        b = self.bin_of(t)
        with self._lock:
            self.heard[b] = f
            self.heard_rms[b] = frame_rms(pcm)
            self._prune(self.heard, b)
            self._prune(self.heard_rms, b)
        return t, f

    def reset(self) -> None:
        with self._lock:
            self.played.clear()
            self.heard.clear()
            self.heard_rms.clear()
        self._offsets.clear()
        self._ts_last, self._ts_base = None, 0
        self.learned_lag, self.gain = None, None
        self.lag_history = []

    @staticmethod
    def _prep_rows(x):
        """x (lags, n, bands) with NaN = nothing -> (lags, n*bands+n): per-frame spectral shape and loudness
        envelope, mean-removed, over the top ECHO_RANGE_DB of each band."""
        top = np.nanmax(np.where(np.isnan(x), -np.inf, x), axis=1, keepdims=True)
        top = np.where(np.isfinite(top), top, 0.0)
        floor = top - ECHO_RANGE_DB
        y = np.where(np.isnan(x), floor, np.maximum(x, floor))
        tot = y.mean(axis=2, keepdims=True)
        shape = y - tot
        shape = shape - shape.mean(axis=1, keepdims=True)
        env = tot - tot.mean(axis=1, keepdims=True)
        return np.concatenate([shape, env], axis=2).reshape(x.shape[0], -1)

    def _dense_played(self, lo: int, hi: int):
        nb = len(ECHO_BANDS)
        out = np.full((hi - lo + 1, nb), np.nan)
        for k, v in self.played.items():
            if lo <= k <= hi:
                out[k - lo] = v
        return out

    def _corr_at(self, H_prep, hn, rows, dense, base, lags):
        """Correlation for each lag in lags (array) -> (corr array, played-present counts)."""
        idx = rows[None, :] - lags[:, None] - base               # (L, n)
        P = dense[idx]                                           # (L, n, bands)
        present = np.sum(~np.isnan(P[:, :, 0]), axis=1)
        p = self._prep_rows(P)
        p = np.where(np.isfinite(p), p, 0.0)
        pn = np.linalg.norm(p, axis=1)
        c = (p @ H_prep) / np.maximum(pn * hn, 1e-12)
        c[(present < self.min_frames) | (pn < 1e-9)] = np.nan
        return c, present

    def _gain_excess(self, H, rows, dense, base, lag):
        P = np.stack([dense[rows - lag - base + j] for j in range(-2, 3)])
        P = np.nanmax(np.where(np.isnan(P), -200.0, P), axis=0)
        P = np.maximum(P, P.max(axis=0) - ECHO_RANGE_DB)
        loud = P > P.max(axis=0) - 15.0
        gain = np.array([np.median((H[:, b] - P[:, b])[loud[:, b]]) for b in range(H.shape[1])])
        over = (H - (P + gain)) > ECHO_OVER_DB
        return gain, float(np.mean(np.mean(over, axis=1) > 0.5))

    def compare(self, start_t: float, end_t: float, whole: bool = False) -> EchoResult:
        """The keeper's sound from start_t to end_t (the keeper's time base) against what was played: the last window_s
        of it, or with whole=True all of it (as far as the history goes)."""
        hi = self.bin_of(end_t)
        span = self.history_bins - self.lag_max - ECHO_REVERB_BINS - 5 if whole else self.window_bins
        lo = max(self.bin_of(start_t), hi - span + 1)
        with self._lock:
            rows = np.array([k for k in range(lo, hi + 1) if k in self.heard], dtype=np.int64)
            secs = (hi - lo + 1) * ECHO_BIN_S
            if rows.size < self.min_frames:
                return EchoResult(None, None, False, "too little of the keeper", frames=int(rows.size), seconds=secs)
            H = np.array([self.heard[k] for k in rows])
            level = float(20 * np.log10(np.median([self.heard_rms.get(k, 1e-6) for k in rows]) + 1e-9))
            base = lo - self.lag_max - 3
            dense = self._dense_played(base, hi - self.lag_min + 3)
        h = self._prep_rows(H[None])[0]
        hn = float(np.linalg.norm(h))
        if hn < 1e-9:
            return EchoResult(None, None, False, "too little of the keeper", frames=int(rows.size), seconds=secs)
        coarse = np.arange(self.lag_min, self.lag_max + 1, 2)
        c, _ = self._corr_at(h, hn, rows, dense, base, coarse)
        if np.all(np.isnan(c)):
            return EchoResult(None, None, False, "nothing of the friend's to compare", frames=int(rows.size), seconds=secs,
                              level_db=level)
        cand = set()
        for i in np.argsort(np.where(np.isnan(c), -9, c))[-3:]:
            cand.update(range(int(coarse[i]) - 1, int(coarse[i]) + 2))
        if self.learned_lag is not None:
            cand.update(range(self.learned_lag - 2, self.learned_lag + 3))
        fine = np.array(sorted(x for x in cand if self.lag_min <= x <= self.lag_max))
        cf, _ = self._corr_at(h, hn, rows, dense, base, fine)
        per_lag = {int(l): float(v) for l, v in zip(fine, cf) if not np.isnan(v)}
        per_lag.update({int(l): float(v) for l, v in zip(coarse, c) if not np.isnan(v) and int(l) not in per_lag})
        best_lag = max(per_lag, key=per_lag.get)
        gain, excess = self._gain_excess(H, rows, dense, base, best_lag)
        r = EchoResult(max(0.0, per_lag[best_lag]), int(round(best_lag * ECHO_BIN_S * 1000)), True, "measured",
                       excess=excess, frames=int(rows.size), seconds=secs, level_db=level, gain=gain)
        if self.learned_lag is not None:
            near = {lag: v for lag, v in per_lag.items() if abs(lag - self.learned_lag) <= 2}
            if near:
                pl = max(near, key=near.get)
                r.pref_corr, r.pref_lag_ms = max(0.0, near[pl]), int(round(pl * ECHO_BIN_S * 1000))
                if pl == best_lag:
                    r.pref_gain, r.pref_excess = gain, excess
                else:
                    r.pref_gain, r.pref_excess = self._gain_excess(H, rows, dense, base, pl)
        return r

    def is_echo(self, r: EchoResult, corr_min: float, excess_max: float, strict: bool = True) -> bool:
        """Echo = the friend's envelope at some lag (corr >= corr_min) AND no double talk (excess <= excess_max).
        Once a lag is learned: at that lag corr_min; at any other lag corr_min + 0.1 (strict; a whole
        utterance judged at its end - more frames, less chance likeness - is not strict)."""
        if not r.measured:
            return False
        if self.learned_lag is None or not strict:
            return r.corr >= corr_min and r.excess <= excess_max
        if r.pref_corr is not None and r.pref_corr >= corr_min and r.pref_excess <= excess_max:
            return True
        return r.corr >= corr_min + 0.1 and r.excess <= excess_max

    def learn(self, r: EchoResult) -> None:
        """From a window judged echo: the delay, and the echo's gain per band (averaged with what was known)."""
        use_pref = r.pref_corr is not None and r.pref_corr >= (r.corr or 0) - 0.05
        lag_ms, gain = (r.pref_lag_ms, r.pref_gain) if use_pref else (r.lag_ms, r.gain)
        if lag_ms is None:
            return
        self.learned_lag = int(round(lag_ms / 1000 / ECHO_BIN_S))
        self.lag_history.append(int(lag_ms))
        if gain is not None:
            g = np.asarray(gain, dtype=float)
            self.gain = g if self.gain is None else 0.5 * self.gain + 0.5 * g

    @property
    def slack_bins(self) -> int:
        """The per-frame allowance around the learned delay: +-60 ms, widened by half of how far the
        last five measured delays spread (a delay that wanders - clock drift - needs more room), +80 ms at most."""
        recent = self.lag_history[-5:]
        spread = (max(recent) - min(recent)) / 1000 / ECHO_BIN_S if len(recent) >= 2 else 0
        return ECHO_SLACK_BINS + min(4, int(np.ceil(spread / 2)))

    @property
    def ready(self) -> bool:
        """A delay and gains are learned: the per-frame rule can judge."""
        return self.learned_lag is not None and self.gain is not None

    def frame_is_keepers(self, t_keeper: float, feats) -> int | None:
        """One frame of the keeper's: 2 = clearly louder than the friend's echo could be now (4+ of 6 bands), 1 = louder in
        2-3 bands, 0 = the friend's echo explains it, None = nothing learned yet (or no features)."""
        if not self.ready or feats is None:
            return None
        b = self.bin_of(t_keeper) - self.learned_lag
        slack = self.slack_bins
        best = None
        with self._lock:
            for k in range(b - slack - ECHO_REVERB_BINS, b + slack + 1):
                v = self.played.get(k)
                if v is None:
                    continue
                fade = max(0, (b - slack) - k) * ECHO_REVERB_DB_PER_BIN
                v = v - fade
                best = v if best is None else np.maximum(best, v)
            if best is None:
                span = ECHO_NONE_SPAN_BINS + slack - ECHO_SLACK_BINS
                near = any(self.played.get(k) is not None for k in range(b - span, b + span + 1))
                return 0 if near else 2  # the friend played nothing that could come back now -> the keeper's
        could_be = best + self.gain
        share = float(np.mean((np.asarray(feats) - could_be) > ECHO_OVER_DB))
        return 2 if share > ECHO_KEEPER_STRONG_BANDS else (1 if share > ECHO_KEEPER_BANDS else 0)


# ----------------------------------------------------------------------------------------
# kept sound: the keeper's side of the call, one file per call
# ----------------------------------------------------------------------------------------
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # ffmpeg must not flash a console on Windows


class SoundKeeper:
    """Appends every handed-over clip (16 kHz mono), 0.5 s of silence between, to
    sound_dir/call-YYYYMMDD-HHMMSS.wav. A file never passes PART_BYTES (35 MB: the friend's listen_to refuses
    files over 40 MB): the call goes on in ...-part2.wav, -part3.wav. finish() turns each part into .ogg
    (Opus 24 kb/s) when ffmpeg is on PATH and convert is true, removing a wav ONLY after its ogg exists
    and is not empty; abort (the bridge's bye) stops a running conversion at once: the half ogg is
    removed and the wav kept. No clip -> no file."""

    PART_BYTES = 35_000_000

    def __init__(self, folder: Path | None, enabled: bool, started: float, gap_s: float = 0.5):
        self.folder = Path(folder) if folder else None
        self.enabled = bool(enabled and folder)
        self.started = started
        self.gap = np.zeros(int(CLIP_RATE * gap_s), dtype="<i2") if np is not None else None
        self.paths: list[Path] = []
        self.stem = ""
        self._w = None
        self._bytes = 0
        self.clips = 0
        self.samples = 0
        self.abort = threading.Event()

    @property
    def path(self) -> Path | None:
        return self.paths[0] if self.paths else None

    def _open(self) -> None:
        if not self.paths:
            self.folder.mkdir(parents=True, exist_ok=True)
            base = "call-" + time.strftime("%Y%m%d-%H%M%S", time.localtime(self.started))
            stem, k = base, 2
            while (self.folder / f"{stem}.wav").exists() or (self.folder / f"{stem}.ogg").exists():
                stem = f"{base}-{k}"
                k += 1
            self.stem = stem
            p = self.folder / f"{stem}.wav"
        else:
            p = self.folder / f"{self.stem}-part{len(self.paths) + 1}.wav"
        self._w = wave.open(str(p), "wb")
        self._w.setnchannels(1)
        self._w.setsampwidth(2)
        self._w.setframerate(CLIP_RATE)
        self.paths.append(p)
        self._bytes = 44

    def append(self, mono16) -> None:
        if not self.enabled:
            return
        a = np.asarray(mono16, dtype="<i2")
        if self._w is not None and self._bytes + self.gap.nbytes + a.nbytes > self.PART_BYTES:
            self._w.close()
            self._w = None
        if self._w is None:
            self._open()
        else:
            self._w.writeframes(self.gap.tobytes())
            self._bytes += self.gap.nbytes
            self.samples += self.gap.size
        self._w.writeframes(a.tobytes())
        self._bytes += a.nbytes
        self.samples += a.size
        self.clips += 1

    def finish(self, ffmpeg: str | None = "auto", convert: bool = True) -> tuple[str, int]:
        """-> (the FIRST file's path, number of parts); ("", 0) when nothing was kept."""
        if self._w is not None:
            try:
                self._w.close()
            finally:
                self._w = None
        if not self.paths:
            return "", 0
        ff = (shutil.which("ffmpeg") if ffmpeg == "auto" else ffmpeg) if convert else None
        out = [self._convert(p, ff) if ff else str(p) for p in self.paths]
        return out[0], len(self.paths)

    def _convert(self, wav_path: Path, ff: str) -> str:
        if self.abort.is_set():
            return str(wav_path)
        ogg = wav_path.with_suffix(".ogg")
        try:
            proc = subprocess.Popen([ff, "-nostdin", "-y", "-v", "error", "-i", str(wav_path), "-c:a", "libopus",
                                     "-b:a", "24k", str(ogg)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
        except Exception as e:
            log.warning("kept sound: ffmpeg could not start (%s); the wav is kept", e.__class__.__name__)
            return str(wav_path)
        deadline = time.monotonic() + 600
        while True:
            try:
                rc = proc.wait(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                if self.abort.is_set() or time.monotonic() > deadline:
                    try:
                        proc.kill()
                        proc.wait(timeout=5)
                    except Exception:
                        pass
                    self._drop_half(ogg)
                    log.warning("kept sound: conversion of %s stopped (%s); the wav is kept", wav_path.name,
                                "the bridge is stopping" if self.abort.is_set() else "too slow")
                    return str(wav_path)
        if rc == 0 and ogg.exists() and ogg.stat().st_size > 0:
            try:
                wav_path.unlink()
            except OSError:
                log.warning("kept sound: could not remove %s after converting", wav_path.name)
            return str(ogg)
        self._drop_half(ogg)
        log.warning("kept sound: ffmpeg failed (exit %s); the wav is kept", rc)
        return str(wav_path)

    @staticmethod
    def _drop_half(ogg: Path) -> None:
        try:
            if ogg.exists():
                ogg.unlink()
        except OSError:
            log.warning("kept sound: a half-made %s is left beside its wav", ogg.name)


# ----------------------------------------------------------------------------------------
# speaking: sources, the speaker (one voice connection), the player (turns), the synthesizer
# ----------------------------------------------------------------------------------------
_SourceBase = discord.AudioSource if discord is not None else object


class FrameSource(_SourceBase):
    """48 kHz stereo PCM in 20 ms frames for py-cord's AudioPlayer. cut() ends it within one frame,
    that frame faded to zero (no click). loop=True repeats (the quiet sound). natural_end tells
    whether it was played to its end. Never vc.stop(): in py-cord 2.8.1 that also stops the
    RECEIVER (voice/client.py stop() -> self._reader.stop())."""

    def __init__(self, pcm: bytes, loop: bool = False, on_read=None):
        self.on_read = on_read  # on_read(frame): each frame as it is handed to the player (the echo guard's history)
        self.pcm = pad_to_frame(pcm)
        self.loop = loop
        self.pos = 0
        self._cut = threading.Event()
        self._faded = False
        self.natural_end = False
        self.frames_read = 0

    def cut(self) -> None:
        self._cut.set()

    @property
    def is_cut(self) -> bool:
        return self._cut.is_set()

    @property
    def seconds(self) -> float:
        return len(self.pcm) / (RATE * CHANNELS * SAMPLE_BYTES)

    def _next(self) -> bytes:
        if self.pos >= len(self.pcm):
            if not (self.loop and self.pcm):
                return b""
            self.pos = 0
        fr = self.pcm[self.pos:self.pos + FRAME_BYTES]
        self.pos += FRAME_BYTES
        self.frames_read += 1
        return fr

    def read(self) -> bytes:
        fr = self._read()
        if fr and self.on_read is not None:
            try:
                self.on_read(fr)
            except Exception:
                pass
        return fr

    def _read(self) -> bytes:
        if self._cut.is_set():
            if self._faded:
                return b""
            self._faded = True
            if self.pos >= len(self.pcm) and not self.loop:
                self.natural_end = True
                return b""
            fr = self._next()
            return fade_out(fr) if fr else b""
        fr = self._next()
        if not fr:
            self.natural_end = True
        return fr

    def is_opus(self) -> bool:
        return False

    def cleanup(self) -> None:
        pass


class DiscordOut:
    """The voice connection as the speaker sees it: play(source) and wait for its end."""

    def __init__(self, vc):
        self.vc = vc

    def connected(self) -> bool:
        try:
            return bool(self.vc.is_connected())
        except Exception:
            return False

    async def play(self, src: FrameSource, seconds: float | None) -> bool:
        if not self.connected():
            return False
        try:
            fut = self.vc.play(src, wait_finish=True)
        except Exception as e:
            log.warning("could not start playing (%s: %s)", e.__class__.__name__, e)
            return False
        try:
            err = await asyncio.wait_for(fut, timeout=None if seconds is None else seconds + 15)
        except asyncio.TimeoutError:
            src.cut()
            log.warning("playing took far longer than the sound; cut")
            return False
        if err:
            log.warning("the player reported: %r", err)
        return True


class Speaker:
    """Owns what goes out on the voice connection: a sentence, or the quiet sound, never both."""

    def __init__(self, think_pcm: bytes, clock=time.time, on_played=None):
        self.out = None
        self.think_pcm = think_pcm
        self.clock = clock
        self.on_played = on_played  # on_played(t, frame): what was handed to Discord, when
        self.last_sentence_end: float | None = None
        self.current: FrameSource | None = None
        self.think: FrameSource | None = None
        self.think_task: asyncio.Future | None = None
        self._busy = False

    @property
    def thinking(self) -> bool:
        return self.think_task is not None and not self.think_task.done()

    async def play_sentence(self, pcm: bytes) -> tuple[bool, float, float]:
        """(played to its end, started_at, ended_at)"""
        self._busy = True
        try:
            await self.stop_think()
            src = FrameSource(pcm, on_read=self._played)
            started = self.clock()
            if self.out is None:
                return False, started, started
            self.current = src
            try:
                await self.out.play(src, src.seconds)
            finally:
                self.current = None
                self.last_sentence_end = self.clock()
            return src.natural_end and not src.is_cut, started, self.clock()
        finally:
            self._busy = False

    def _played(self, frame: bytes) -> None:
        if self.on_played is not None:
            self.on_played(self.clock(), frame)

    def cut_sentence(self) -> None:
        if self.current is not None:
            self.current.cut()

    def start_think(self) -> bool:
        if self.out is None or self._busy or self.current is not None or self.thinking or not self.think_pcm:
            return False
        src = FrameSource(self.think_pcm, loop=True, on_read=self._played)
        self.think = src
        self.think_task = asyncio.ensure_future(self.out.play(src, None))
        return True

    def cut_think(self) -> None:
        if self.think is not None:
            self.think.cut()

    async def stop_think(self) -> None:
        t = self.think_task
        if t is None:
            return
        self.cut_think()
        try:
            await asyncio.wait_for(asyncio.shield(t), timeout=2.0)
        except Exception:
            pass
        if self.think_task is t:
            self.think_task = None
            self.think = None

    async def stop_all(self) -> None:
        self.cut_sentence()
        await self.stop_think()


@dataclass
class SynthResult:
    pcm: bytes
    tts_ms: int
    seconds: float
    error: str | None = None


class Synth:
    """Kokoro through the engine's own voice.py: --engine first on sys.path, voice.synthesize_here(text, voice, speed)
    in ONE worker thread (Kokoro's pipeline is cached in voice.py; sentences queue in order and are
    synthesized ahead while the previous one plays)."""

    def __init__(self, engine: Path | None):
        self.engine = Path(engine) if engine else None
        self.exec = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="kokoro")
        self.mod = None
        self.error: str | None = None  # set when the voice cannot be loaded at all
        self.warm_note: str | None = None

    def _load(self) -> None:
        if self.mod is not None or self.error is not None:
            return
        try:
            if self.engine is None:
                raise RuntimeError("no --engine folder was given")
            if not (self.engine / "voice.py").is_file():
                raise FileNotFoundError(f"there is no voice.py in {self.engine}")
            p = str(self.engine)
            if not sys.path or sys.path[0] != p:
                sys.path.insert(0, p)
            mod = importlib.import_module("voice")
            if not callable(getattr(mod, "synthesize_here", None)):
                raise RuntimeError("voice.py has no synthesize_here()")
            self.mod = mod
        except BaseException as e:  # noqa: BLE001 - never crash the room over the voice
            self.error = f"{e.__class__.__name__}: {e}"
            log.error("Kokoro (voice.py) could not be loaded", exc_info=True)

    def _warm(self, voice: str, speed: float = 1.0) -> float:
        t0 = time.perf_counter()
        self._load()
        if self.error:
            return 0.0
        try:
            self.mod.synthesize_here("Hello.", voice, speed)  # thrown away: only loads the pipeline and this voice pack
        except Exception as e:  # noqa: BLE001
            self.warm_note = f"{e.__class__.__name__}: {e}"
            log.warning("Kokoro warm-up failed (%s); each sentence will try again", self.warm_note)
        dt = time.perf_counter() - t0
        log.info("Kokoro warm-up done in %.1f s", dt)
        return dt

    def warm(self, voice: str, speed: float = 1.0) -> concurrent.futures.Future:
        return self.exec.submit(self._warm, voice, speed)

    def _synth(self, text: str, voice: str, speed: float) -> SynthResult:
        self._load()
        if self.error:
            return SynthResult(b"", 0, 0.0, f"the friend's voice could not be loaded here ({self.error})")
        t0 = time.perf_counter()
        try:
            wav, _secs = self.mod.synthesize_here(text, voice, speed)
            tts_ms = int((time.perf_counter() - t0) * 1000)
            pcm, secs = wav_to_48k_stereo(wav)
            return SynthResult(pcm, tts_ms, secs)
        except Exception as e:  # noqa: BLE001
            log.warning("synthesis failed: %s: %s", e.__class__.__name__, e)
            return SynthResult(b"", int((time.perf_counter() - t0) * 1000), 0.0, f"{e.__class__.__name__}: {e}")

    def submit(self, text: str, voice: str, speed: float) -> asyncio.Future:
        return asyncio.get_running_loop().run_in_executor(self.exec, self._synth, text, voice, speed)

    def shutdown(self) -> None:
        try:
            self.exec.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass


@dataclass
class _Item:
    turn: int
    i: int
    chars: int
    fut: asyncio.Future


@dataclass
class _Turn:
    n: int
    ended: bool = False
    cut: bool = False
    started: bool = False
    said: bool = False
    last_done_i: int = -1
    items: list = field(default_factory=list)


class Player:
    """The friend's sentences, turn by turn: in order of i within a turn, a newer turn queued behind an older
    one still playing, never mixed. hush/barge/drop stop the sound at once and drop that turn's
    queue; later `say` lines for a cut turn are ignored. A newer turn ends older turns that have
    nothing queued and nothing playing (turn numbers only grow: the bridge moved on)."""

    def __init__(self, submit, speaker: Speaker, send, *, clock=time.time, sleep=asyncio.sleep,
                 gap_s: float = 0.12, blocked=lambda: None, on_activity=lambda now: None):
        self.submit = submit
        self.speaker = speaker
        self.send = send
        self.clock = clock
        self.sleep = sleep
        self.gap_s = gap_s
        self.blocked = blocked
        self.on_activity = on_activity
        self.turns: dict[int, _Turn] = {}
        self.max_turn = -1
        self.playing: _Item | None = None
        self.last_key: tuple | None = None  # (turn, i) of the sentence playing or played last
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None
        self._last_end = None

    # ---- lifecycle
    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.ensure_future(self._run())

    async def stop(self) -> None:
        t, self._task = self._task, None
        if t is not None:
            t.cancel()
            try:
                await t
            except BaseException:
                pass

    # ---- state
    def _finished(self, t: _Turn) -> bool:
        playing_here = self.playing is not None and self.playing.turn == t.n
        return t.cut or (t.ended and not t.items and not playing_here)

    def turn_open(self) -> bool:
        return any(not self._finished(t) for t in self.turns.values())

    def speaking_turn(self) -> _Turn | None:
        if self.playing is not None:
            t = self.turns.get(self.playing.turn)
            if t is not None and not t.cut:  # a cut sentence still draining its last frame is not "speaking"
                return t
        for n in sorted(self.turns):
            t = self.turns[n]
            if t.started and not self._finished(t):
                return t
        return None

    def is_speaking(self) -> bool:
        return self.speaking_turn() is not None

    def _next_item(self) -> _Item | None:
        for n in sorted(self.turns):
            t = self.turns[n]
            if t.cut:
                continue
            if t.items:
                return t.items[0]
        return None

    def ready_to_play(self) -> bool:
        it = self._next_item()
        return it is not None and it.fut.done()

    def _turn(self, n: int) -> _Turn | None:
        t = self.turns.get(n)
        if t is not None:
            return t
        if n < self.max_turn:
            return None  # an old turn already gone: stale
        t = self.turns[n] = _Turn(n)
        self.max_turn = max(self.max_turn, n)
        for o in self.turns.values():
            if o.n < n and not o.items and not (self.playing is not None and self.playing.turn == o.n):
                o.ended = True
        return t

    def _drop(self, t: _Turn) -> None:
        for it in t.items:
            it.fut.cancel()
        t.items.clear()
        self._wake.set()

    # ---- from the bridge
    def wait(self, n: int) -> None:
        self._turn(n)
        self._wake.set()

    def say(self, n: int, i: int, text: str, voice: str, speed: float) -> bool:
        t = self.turns.get(n)
        if (t is not None and (t.cut or t.ended)) or (t is None and n < self.max_turn):
            log.info("say turn %s i %s ignored (turn %s)", n, i, "cut" if t is not None and t.cut else "over")
            return False
        why = self.blocked()
        if why:  # answered, and NO turn is made for it
            now = self.clock()
            self.send({"t": "spoken", "turn": n, "i": i, "tts_ms": 0, "started_at": now, "ended_at": now, "failed": why})
            return False
        t = self._turn(n)
        t.said = True
        it = _Item(n, i, len(text or ""), self.submit(text, voice, speed))
        t.items.append(it)
        t.items.sort(key=lambda x: x.i)
        self._wake.set()
        return True

    def turn_end(self, n: int) -> None:
        t = self.turns.get(n)
        if t is not None:
            t.ended = True
        self._wake.set()

    def hush(self, n: int) -> None:
        """Stop turn n now and drop its queue. Like a cut, it is final: every later `say` for turn n is
        ignored (the bridge goes on with a NEW turn number after a hush). No `cut` is sent."""
        t = self._turn(n) if n >= self.max_turn else self.turns.get(n)
        if t is None:
            return
        t.cut = True
        self._drop(t)
        if self.playing is not None and self.playing.turn == n:
            self.speaker.cut_sentence()

    def barge(self, now: float, why: str = "barge", extra: dict | None = None) -> bool:
        """The keeper spoke over the friend: stop, drop that turn's queue, report `cut` with the last sentence played to its end."""
        t = self.speaking_turn()
        if t is None:
            return False
        self._cut_turn(t, now, why, extra)
        return True

    def drop_all(self, now: float, why: str) -> None:
        """Stop and drop everything (not alone, call ended, link lost). Each turn that had sentences
        and was not finished gets a `cut`, so the bridge knows what the keeper heard."""
        for n in sorted(self.turns):
            t = self.turns[n]
            if self._finished(t):
                continue
            if t.said or t.started:
                self._cut_turn(t, now, why)
            else:
                t.cut = True
                self._drop(t)

    def _cut_turn(self, t: _Turn, now: float, why: str, extra: dict | None = None) -> None:
        t.cut = True
        self._drop(t)
        if self.playing is not None and self.playing.turn == t.n:
            self.speaker.cut_sentence()
        self.send({"t": "cut", "turn": t.n, "last_i": t.last_done_i, "at": now, "why": why, **(extra or {})})

    # ---- the playing loop
    async def _run(self) -> None:
        while True:
            it = self._next_item()
            if it is None or not it.fut.done():
                self._wake.clear()
                waits = [asyncio.ensure_future(self._wake.wait())]
                if it is not None:
                    waits.append(it.fut)
                await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
                waits[0].cancel()
                continue
            t = self.turns[it.turn]
            t.items.pop(0)
            if it.fut.cancelled():
                continue
            res: SynthResult
            try:
                res = it.fut.result()
            except Exception as e:  # noqa: BLE001
                res = SynthResult(b"", 0, 0.0, f"{e.__class__.__name__}: {e}")
            if res.error or not res.pcm:
                now = self.clock()
                self.send({"t": "spoken", "turn": it.turn, "i": it.i, "tts_ms": res.tts_ms, "started_at": now,
                           "ended_at": now, "failed": res.error or "no sound"})
                continue
            if self._last_end is not None:
                rest = self._last_end + self.gap_s - self.clock()
                if rest > 0:
                    await self.sleep(rest)
            if t.cut:
                continue
            self.playing = it
            self.last_key = (it.turn, it.i)
            t.started = True
            try:
                natural, started, ended = await self.speaker.play_sentence(res.pcm)
            finally:
                self.playing = None
            self._last_end = ended
            self.on_activity(ended)
            if natural and not t.cut:
                t.last_done_i = it.i
                self.send({"t": "spoken", "turn": it.turn, "i": it.i, "tts_ms": res.tts_ms,
                           "started_at": started, "ended_at": ended})
                log.info("spoke turn %s i %s: %d chars, %.2f s, tts %d ms", it.turn, it.i, it.chars, res.seconds, res.tts_ms)
            elif not t.cut:  # not cut, not hushed, yet not played to its end: the voice connection failed under it
                self.send({"t": "spoken", "turn": it.turn, "i": it.i, "tts_ms": res.tts_ms, "started_at": started,
                           "ended_at": ended, "failed": FAIL_NOT_CONNECTED})
            self._wake.set()


class ThinkGate:
    """The quiet sound sounds once it has been wanted continuously for after_s seconds."""

    def __init__(self, after_s: float):
        self.after_s = after_s
        self.since: float | None = None

    def update(self, want: bool, now: float) -> bool:
        if not want:
            self.since = None
            return False
        if self.since is None:
            self.since = now
        return now - self.since >= self.after_s


def think_wanted(enabled: bool, in_call: bool, alone: bool, turn_open: bool, playing: bool,
                 ready: bool, keeper_speaks: bool) -> bool:
    """While the friend's turn is open and nothing is playing or ready to play; never while the keeper speaks or
    while someone else is there."""
    return bool(enabled and in_call and alone and turn_open and not playing and not ready and not keeper_speaks)


# ----------------------------------------------------------------------------------------
# the call: everything between joining and leaving, without Discord (testable with fakes)
# ----------------------------------------------------------------------------------------
@dataclass
class _Cand:
    """An utterance of the keeper's in progress, and what the echo guard made of it."""
    start_now: float
    start_keeper: float
    over_voice: bool          # began while the friend's voice played or inside the echo tail after it
    guarded: bool             # ... and the guard is on: not speech until compared
    decided: str | None       # None (not yet) | "keeper"
    result: EchoResult | None = None
    speech_at: float | None = None
    how: str | None = None    # "frame" (the per-frame rule) | "window" (the correlation window) | "open" (not guarded)
    flags: collections.deque = field(default_factory=collections.deque)  # (arrival, the keeper's time, the keeper's? True/False)


class Call:
    def __init__(self, cfg: dict, send, synth, *, clock=time.time, stats=lambda: {}):
        self.cfg = cfg
        self.send = send
        self.clock = clock
        self.stats = stats
        self.seg = Segmenter(cfg, self._on_speech, self._on_utterance, self._on_drop, self._on_start)
        self.guard = EchoGuard(lag_max_s=cfg["echo_lag_max_s"], window_s=cfg["echo_window_s"])
        self.echo_stats = self._new_stats()
        self.cand: _Cand | None = None
        self._keeper_now = 0.0
        self._echo_sent_for = None
        self.speaker = Speaker(think_pattern(cfg["think_level_db"], cfg["think_period_s"]), clock=clock,
                               on_played=self.guard.note_played)
        self.player = Player(synth.submit, self.speaker, send, clock=clock, gap_s=cfg["sentence_gap_s"],
                             blocked=self._blocked, on_activity=self._touch)
        self.think = ThinkGate(cfg["think_sound_after_s"])
        self.disk = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="clips")
        self.in_call = False
        self.alone = True
        self.joined_at = 0.0
        self.last_activity = 0.0
        self.keeper: SoundKeeper | None = None
        self.utt_id = 0
        self.pending: set = set()
        self.channel = ""

    def configure(self, cfg: dict) -> None:
        self.cfg.update(cfg)
        self.player.gap_s = self.cfg["sentence_gap_s"]
        self.think.after_s = self.cfg["think_sound_after_s"]
        self.speaker.think_pcm = think_pattern(self.cfg["think_level_db"], self.cfg["think_period_s"])
        self.guard.configure(self.cfg["echo_lag_max_s"], self.cfg["echo_window_s"])

    def _blocked(self) -> str | None:
        if not self.in_call:
            return FAIL_NOT_IN_CALL
        if not self.alone:
            return FAIL_NOT_ALONE
        if self.speaker.out is None:
            return FAIL_NOT_CONNECTED
        return None

    def _touch(self, now: float) -> None:
        self.last_activity = max(self.last_activity, now)

    def _reset_seg(self) -> None:
        self.seg.reset()
        self.cand = None

    def in_voice_zone(self, now: float) -> bool:
        """The friend's voice is playing, or it ended less than the largest lag searched + echo_tail_s ago."""
        if self.speaker.current is not None:
            return True
        end = self.speaker.last_sentence_end
        return end is not None and now < end + self.guard.lag_max_s + self.cfg["echo_tail_s"]

    # ---- joining / leaving
    def begin(self, out, *, channel: str, alone: bool, dave: bool) -> None:
        now = self.clock()
        self.in_call = True
        self.alone = alone
        self.channel = channel
        self.joined_at = now
        self.last_activity = now
        self.speaker.out = out
        self._reset_seg()
        self.guard.reset()
        self.echo_stats = self._new_stats()
        self.speaker.last_sentence_end = None
        self._echo_sent_for = None
        self.think.since = None
        tmp = self._tmp_dir()
        sd = self.cfg.get("sound_dir") or ""
        self.keeper = SoundKeeper(Path(sd) if sd else None, bool(self.cfg.get("keep_sound")) and bool(sd), now)
        self.player.start()
        self.send({"t": "joined", "channel": channel, "alone": alone, "dave": bool(dave), "at": now})
        log.info("call begins in %s (alone=%s, e2ee=%s); clips go to %s", channel, alone, dave, tmp)

    def rebind(self, out, *, dave: bool) -> None:
        """Back on the voice connection after Discord dropped it."""
        self.speaker.out = out
        self._reset_seg()
        self.send({"t": "joined", "channel": self.channel, "alone": self.alone, "dave": bool(dave), "at": self.clock(),
                   "again": True})

    def unbind(self, why: str) -> None:
        """The voice connection is gone for now: stop and drop playback, forget the half utterance."""
        now = self.clock()
        self.player.drop_all(now, why)
        self.speaker.cut_think()
        self.speaker.out = None
        self._reset_seg()

    def abort_conversion(self) -> None:
        """The bridge is stopping: a running ogg conversion stops at once (the wav is kept)."""
        if self.keeper is not None:
            self.keeper.abort.set()

    async def end(self, why: str, convert: bool = True) -> None:
        """Hands over what is pending, then `left`. convert=False (bye, link lost): the kept
        recording is reported as its wav, no ffmpeg (the bridge only waits a few seconds)."""
        if not self.in_call:
            return
        now = self.clock()
        if self.alone:
            self.seg.flush(now)  # what the keeper said just before the keeper went still reaches the friend
        else:
            self._reset_seg()
        self.player.drop_all(now, why if why in ("others", "error") else "left")
        await self.speaker.stop_all()
        if self.pending:
            await asyncio.gather(*list(self.pending), return_exceptions=True)
        sound, parts = "", 0
        if self.keeper is not None:
            try:
                sound, parts = await asyncio.get_running_loop().run_in_executor(
                    self.disk, lambda: self.keeper.finish(convert=convert))
            except Exception:
                log.exception("kept sound: finishing failed")
        self.in_call = False
        self.speaker.out = None
        await self.player.stop()
        self.player.turns.clear()
        self.send({"t": "left", "why": why, "seconds": int(round(now - self.joined_at)), "sound": sound, "parts": parts})
        self._log_echo_summary()
        log.info("call ended (%s) after %.0f s; kept sound: %s", why, now - self.joined_at, sound or "none")

    # ---- presence
    def set_alone(self, alone: bool) -> None:
        if alone == self.alone:
            return
        self.alone = alone
        if not self.in_call:
            return
        self.send({"t": "others", "alone": alone})
        if not alone:
            self.player.drop_all(self.clock(), "others")
            self.speaker.cut_think()
            self._reset_seg()

    # ---- frames (on the event loop)
    def on_frame(self, pcm: bytes, dave_silence: bool, ts: int | None, now: float) -> None:
        if not self.in_call or not self.alone:
            return
        self._keeper_now, feats = self.guard.note_heard(now, ts, pcm, dave_silence)
        self.seg.feed(pcm, dave_silence, ts, now)
        if self.seg.active:
            self._touch(now)
            if self.speaker.thinking:
                self.speaker.cut_think()
            c = self.cand
            if c is not None and c.decided is None and c.guarded:
                flag = self.guard.frame_is_keepers(self._keeper_now, feats)
                if flag is not None:
                    c.flags.append((now, self._keeper_now, flag))
                    self._check_run(c, now)
            c = self.cand
            if c is not None and c.decided is None and now - c.start_now >= self.cfg["echo_window_s"] - 1e-9:
                self._decide_now(now)
            self._maybe_barge(now)

    def _maybe_barge(self, now: float) -> None:
        c = self.cand
        if (c is not None and c.decided == "keeper" and self.cfg["barge_in"] and self.seg.active
                and self.seg.current_voiced_s >= self.cfg["barge_min_s"] - 1e-9 and self.player.is_speaking()):
            self._barge(c, now)

    def _barge(self, c: _Cand, now: float) -> None:
        if self.player.barge(now, extra=self._figures(c)):
            self.echo_stats["cuts"] += 1

    @staticmethod
    def _new_stats() -> dict:
        return {"echoes": 0, "cuts": 0, "keeper_frame": 0, "keeper_window": 0, "levels": []}

    def _keeper_flags(self, c: _Cand, now: float) -> list:
        """The frames of the last echo_keeper_within_s judged "the keeper's" (weak or strong) by the per-frame rule."""
        within = self.cfg["echo_keeper_within_s"]
        while c.flags and c.flags[0][0] <= now - within - 1e-9:
            c.flags.popleft()
        return [f for f in c.flags if f[2]]

    def _check_run(self, c: _Cand, now: float) -> None:
        """Per-frame rule: enough frames louder than the friend's echo could be, within a short time (echo_keeper_run_s
        of them, or echo_keeper_strong_s of strong ones) -> it is the keeper NOW, wherever the window started: the
        utterance begins at the first of those frames (with the usual pre-roll); the friend's voice is cut at once."""
        kf = self._keeper_flags(c, now)
        strong = sum(1 for f in kf if f[2] >= 2)
        if (len(kf) * ECHO_BIN_S < self.cfg["echo_keeper_run_s"] - 1e-9
                and strong * ECHO_BIN_S < self.cfg["echo_keeper_strong_s"] - 1e-9):
            return
        first_now, first_keeper, _ = kf[0]
        self.seg.restart_from(first_now)
        c.start_now, c.start_keeper = first_now, first_keeper
        c.decided, c.how = "keeper", "frame"
        self.echo_stats["keeper_frame"] += 1
        log.info("echo guard: the keeper (per-frame rule): %d of the keeper's frames louder than the friend's echo could be (%d clearly) "
                 "within %.1f s, from %.2f s ago; learned delay %d ms", len(kf), strong, self.cfg["echo_keeper_within_s"],
                 now - first_now, self.guard.learned_lag * 20)
        c.speech_at = None
        if self.seg.confirmed:
            self.send({"t": "speech", "at": self.seg.start_at if self.seg.start_at is not None else first_now})
        if self.cfg["barge_in"] and self.player.is_speaking():
            self._barge(c, now)  # at once: the run itself is the evidence

    def _log_echo_summary(self) -> None:
        st, g = self.echo_stats, self.guard
        lags = sorted(g.lag_history)
        lv = st["levels"]
        log.info("echo guard summary for this call: echoes ignored %d, cuts (spoken over) %d, learned delay %s, "
                 "echo level %s, 'keeper' decided by the per-frame rule %d / by the window %d",
                 st["echoes"], st["cuts"],
                 f"min {lags[0]} / median {lags[len(lags) // 2]} / max {lags[-1]} ms ({len(lags)} times)" if lags else "none",
                 f"median {float(np.median(lv)):.1f} dBFS (min {min(lv):.1f}, max {max(lv):.1f})" if lv else "none",
                 st["keeper_frame"], st["keeper_window"])

    # ---- the echo guard
    def _on_start(self, now: float) -> None:
        zone = self.in_voice_zone(now)
        guarded = bool(zone and self.cfg["echo_guard"])
        self.cand = _Cand(now, self._keeper_now, zone, guarded, None if guarded else "keeper", how=None if guarded else "open")

    def _figures(self, c: _Cand | None) -> dict:
        out = {}
        r = c.result if c is not None else None
        if r is not None and r.measured:
            corr, lag = (r.pref_corr, r.pref_lag_ms) if r.pref_corr is not None and r.pref_corr >= r.corr - 0.05 else (r.corr, r.lag_ms)
            out = {"echo_corr": round(corr, 2), "echo_lag_ms": lag}
        if c is not None and c.how == "frame":
            out["by"] = "frame"
            if "echo_lag_ms" not in out and self.guard.learned_lag is not None:
                out["echo_lag_ms"] = self.guard.learned_lag * 20
        return out

    def _judge(self, c: _Cand, now: float, final: bool = False) -> str:
        """Compare the keeper's sound so far with what was played: "echo", "the keeper", or (not final, too few frames of
        the keeper's in the window to tell) "wait" - never a cut without a measurement. Logs one line per decision."""
        r = self.guard.compare(c.start_keeper, self._keeper_now, whole=final)
        if not r.measured and r.why == "too little of the keeper" and not final:
            return "wait"
        echo = self.guard.is_echo(r, self.cfg["echo_corr_min"], self.cfg["echo_excess_max"], strict=not final)
        if not echo and not final and r.frames < ECHO_KEEPER_MIN_FRAMES:
            # sparse in the last window: judge all of it since it began, if that holds enough of the keeper's sound
            r = self.guard.compare(c.start_keeper, self._keeper_now, whole=True)
            echo = self.guard.is_echo(r, self.cfg["echo_corr_min"], self.cfg["echo_excess_max"])
        if not echo and not final:
            if r.frames < ECHO_KEEPER_MIN_FRAMES:
                return "wait"  # "the keeper" only on enough of the keeper's sound; until then, keep listening
            if self.guard.ready and r.measured and r.corr > self.cfg["echo_keeper_corr_max"]:
                # A delay is learned: "the keeper" is the per-frame rule's to say. The window says it only when the friend's
                # envelope is clearly absent; in between it keeps listening (and the close judges the whole).
                return "wait"
        if (not echo and final and self.guard.ready and r.measured and r.corr > self.cfg["echo_keeper_corr_max"]
                and r.excess <= self.cfg["echo_excess_max"]):
            # judged at its end, a delay learned, the friend's envelope still half there and no double talk: the
            # per-frame rule saw no run of the keeper's in it -> the friend's echo (a fragment), not words of the keeper's
            echo = True
        c.result = r
        learned = self.guard.learned_lag
        log.info("echo guard: %.2f s of sound %s the friend's voice (%d frames of the keeper's): %s -> %s",
                 now - c.start_now, "during" if self.speaker.current is not None else "just after", r.frames,
                 (f"corr {r.corr:.2f} at lag {r.lag_ms} ms, double talk {r.excess:.2f}"
                  + (f", at the learned lag {learned * 20} ms: corr {r.pref_corr:.2f}" if r.pref_corr is not None else "")
                  if r.measured else r.why),
                 "ECHO (the friend's own voice: not counted)" if echo else "the keeper")
        if echo:
            self.guard.learn(r)
            self.echo_stats["echoes"] += 1
            if r.level_db is not None:
                self.echo_stats["levels"].append(r.level_db)
            key = self.player.last_key
            first = self.echo_stats["echoes"] == 1  # the first of the call goes out at once, whatever the sentence
            if first or key is None or key != self._echo_sent_for:
                self._echo_sent_for = key
                f = self._figures(c)
                self.send({"t": "echo", "turn": key[0] if key else None, "seconds": round(now - c.start_now, 2),
                           "corr": f.get("echo_corr"), "lag_ms": f.get("echo_lag_ms"),
                           "level_db": round(r.level_db, 1) if r.level_db is not None else None, "at": now})
            return "echo"
        c.decided, c.how = "keeper", "window"
        self.echo_stats["keeper_window"] += 1
        if c.speech_at is not None:
            self.send({"t": "speech", "at": c.speech_at})
            c.speech_at = None
        return "keeper"

    def _decide_now(self, now: float) -> None:
        """The decision window is full: echo -> drop what was gathered (pre-roll too) - except when the
        per-frame rule already sees frames of the keeper's in the last moments: then the utterance goes on from
        the first of them, as a new candidate; the keeper -> go on. ("wait": a later frame, or the close.)"""
        c = self.cand
        if self._judge(c, now) != "echo":
            return
        kf = self._keeper_flags(c, now) if self.guard.ready else []
        if len(kf) >= ECHO_KEEP_MIN_FLAGS and self.seg.restart_from(kf[0][0]):
            n = _Cand(kf[0][0], kf[0][1], c.over_voice, True, None)
            n.flags.extend(f for f in c.flags if f[0] >= kf[0][0])
            if self.seg.confirmed:  # its `speech` is held until the new candidate is decided
                n.speech_at = self.seg.start_at
            self.cand = n
            log.info("echo guard: ... but %d frame(s) of the keeper's began %.2f s ago: kept as the start of a new candidate",
                     len(kf), now - kf[0][0])
        else:
            self._reset_seg()

    def tick(self, now: float) -> str | None:
        """Every ~20 ms. Returns "quiet" when the call should end for quiet."""
        if not self.in_call:
            return None
        self.seg.tick(now)
        c = self.cand
        if (c is not None and c.decided is None and self.seg.active
                and now - c.start_now >= self.cfg["echo_window_s"] - 1e-9):
            self._decide_now(now)
            self._maybe_barge(now)
        want = think_wanted(self.cfg["think_sound"], self.in_call, self.alone, self.player.turn_open(),
                            self.player.playing is not None, self.player.ready_to_play(), self.seg.active)
        if self.think.update(want, now):
            self.speaker.start_think()
        elif self.speaker.thinking:
            self.speaker.cut_think()
        if self.player.playing is not None:
            self._touch(now)
        q = self.cfg["quiet_end_min"]
        if q > 0 and now - self.last_activity >= q * 60.0:
            return "quiet"
        return None

    # ---- the bridge's messages about the friend's turn
    def handle(self, msg: dict) -> None:
        t = msg.get("t")
        try:
            n = int(msg.get("turn"))
        except Exception:
            log.warning("link: %s without a turn number ignored", t)
            return
        if not self.in_call and t != "say":
            log.info("link: %s for turn %s ignored (not in a call)", t, n)
            return
        if t == "wait":
            self.player.wait(n)
        elif t == "say":
            try:
                i = int(msg.get("i"))
            except Exception:
                log.warning("link: say without i ignored")
                return
            self.player.say(n, i, str(msg.get("text") or ""), str(msg.get("voice") or "af_heart"),
                            float(msg.get("speed") or 1.0))
        elif t == "turn_end":
            self.player.turn_end(n)
        elif t == "hush":
            self.player.hush(n)
            if not self.player.turn_open():
                self.speaker.cut_think()

    # ---- utterances
    def _tmp_dir(self) -> Path:
        d = self.cfg.get("tmp_dir") or ""
        p = Path(d) if d else Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp") / "anima-call"
        return p

    def _on_speech(self, at: float) -> None:
        if not (self.in_call and self.alone):
            return
        c = self.cand
        if c is not None and c.decided is None:
            c.speech_at = at  # not speech yet: the guard has not decided
            return
        self.send({"t": "speech", "at": at})

    def _on_drop(self, u: Utterance) -> None:
        c = self.cand
        if c is not None and c.decided == "keeper" and c.how == "frame" and u.voiced_s >= 0.1 - 1e-9:
            # short, but the per-frame rule already judged it the keeper's (and may have cut the friend's voice for it): the keeper's words go on
            log.info("short (%.2f s voiced) but judged the keeper's by the per-frame rule: handed over", u.voiced_s)
            self._on_utterance(u)
            return
        self.cand = None
        log.info("sound dropped: %.2f s voiced (under %.2f s): a click or a cough", u.voiced_s, self.cfg["min_speech_s"])

    def _on_utterance(self, u: Utterance) -> None:
        c, self.cand = self.cand, None
        if not self.in_call or not self.alone:
            return
        if c is not None and c.decided is None and self._judge(c, u.closed_at, final=True) == "echo":
            return  # ended before the window was full, and it is the friend's own voice: no clip
        self.utt_id += 1
        task = asyncio.ensure_future(self._hand_over(self.utt_id, u, c))
        self.pending.add(task)
        task.add_done_callback(self.pending.discard)

    def _write_clip(self, path: Path, u: Utterance):
        clip = to_16k_mono(u.pcm)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_wav_16k(path, clip)
        if self.keeper is not None:
            try:
                self.keeper.append(clip)
            except Exception:
                log.exception("kept sound: append failed")
        return clip.size / CLIP_RATE

    async def _hand_over(self, uid: int, u: Utterance, c: _Cand | None = None) -> None:
        path = self._tmp_dir() / f"heard-{os.getpid()}-{uid}.wav"
        try:
            secs = await asyncio.get_running_loop().run_in_executor(self.disk, self._write_clip, path, u)
        except Exception:
            log.exception("could not write the clip %s", path)
            self.send({"t": "note", "msg": f"The call room could not write a clip of what the keeper said ({path.parent})."})
            return
        self.send({"t": "heard", "id": uid, "wav": str(path.resolve()), "seconds": round(secs, 2),
                   "speech_end_at": u.speech_end_at, "closed_at": u.closed_at, "written_at": self.clock(),
                   "over_voice": bool(c.over_voice) if c is not None else False, **self._figures(c)})
        st = self.stats() or {}
        log.info("utterance %d: %.2f s (%s), voiced %.2f s, frames %d (voiced %d, e2ee-silence %d), pauses filled %.2f s, "
                 "peak %.0f%%, voiced rms %.1f%%; receive since last: %s",
                 uid, u.seconds, u.why, u.voiced_s, u.frames, u.voiced_frames, u.dave_silence_frames, u.gap_filled_s,
                 u.peak * 100, u.voiced_rms * 100, st)


# ----------------------------------------------------------------------------------------
# the link to the bridge
# ----------------------------------------------------------------------------------------
class LinkError(Exception):
    def __init__(self, msg: str, refused: bool = False):
        super().__init__(msg)
        self.refused = refused  # nothing listening on the port (the bridge is gone), not a timeout


def summarize(msg: dict) -> str:
    """A message for the log: never the secret, never the friend's words (only their length)."""
    d = {}
    for k, v in msg.items():
        if k == "secret":
            continue
        if k == "text":
            d["chars"] = len(str(v))
            continue
        d[k] = round(v, 3) if isinstance(v, float) else v
    return json.dumps(d, ensure_ascii=False)[:400]


class Link:
    """JSON lines over TCP to the bridge on 127.0.0.1. hello (with the secret) -> welcome (config)."""

    def __init__(self, port: int, secret: str, on_message, *, host: str = "127.0.0.1", timeout: float = 10.0):
        self.port = port
        self._secret = secret
        self.on_message = on_message
        self.host = host
        self.timeout = timeout
        self.reader = None
        self.writer = None
        self.connected = False
        self.pending_left: dict | None = None
        self._unknown: set = set()

    def hello(self) -> dict:
        return {"t": "hello", "v": 1, "secret": self._secret, "pid": os.getpid(), "versions": versions()}

    async def open(self) -> dict:
        try:
            r, w = await asyncio.wait_for(asyncio.open_connection(self.host, self.port, limit=1 << 20), self.timeout)
        except Exception as e:
            raise LinkError(f"cannot reach the bridge on {self.host}:{self.port} ({e.__class__.__name__})",
                            refused=isinstance(e, ConnectionRefusedError)) from None
        set_nodelay(w)
        try:
            w.write((json.dumps(self.hello(), separators=(",", ":")) + "\n").encode("utf-8"))
            await w.drain()
            line = await asyncio.wait_for(r.readline(), self.timeout)
        except Exception as e:
            w.close()
            raise LinkError(f"the bridge did not answer hello ({e.__class__.__name__})") from None
        msg = parse_line(line)
        if not line or msg is None or msg.get("t") != "welcome":
            w.close()
            raise LinkError("the bridge closed the link after hello (wrong secret?)" if not line
                            else "the bridge's first answer was not welcome")
        self.reader, self.writer, self.connected = r, w, True
        log.info("link: welcome (v %s)", msg.get("v"))
        if self.pending_left is not None:
            m, self.pending_left = self.pending_left, None
            self.send(m)
        cfg = msg.get("config")
        return cfg if isinstance(cfg, dict) else {}

    async def open_within(self, window_s: float, every_s: float, refused_limit: int | None = None) -> dict | None:
        """Tries every every_s for window_s. With refused_limit: that many REFUSED connects in a row
        (nothing listening: the bridge process is gone) end it at once; timeouts keep the window."""
        deadline = time.monotonic() + window_s
        refused = 0
        while True:
            try:
                return await self.open()
            except LinkError as e:
                log.info("link: %s", e)
                refused = refused + 1 if e.refused else 0
                if refused_limit and refused >= refused_limit:
                    log.info("link: refused %d times in a row: the bridge is gone", refused)
                    return None
            if time.monotonic() + every_s > deadline:
                return None
            await asyncio.sleep(every_s)

    async def serve(self) -> str:
        """Reads lines until the link is lost; returns why."""
        why = "closed by the bridge"
        try:
            while True:
                line = await self.reader.readline()
                if not line:
                    break
                msg = parse_line(line)
                if msg is None:
                    if "?bad" not in self._unknown:
                        self._unknown.add("?bad")
                        log.warning("link: a line that is not a JSON message was ignored")
                    continue
                log.info("link <- %s", summarize(msg))
                try:
                    self.on_message(msg)
                except Exception:
                    log.exception("handling %s", msg.get("t"))
        except (ConnectionError, OSError, asyncio.IncompleteReadError, ValueError) as e:
            why = f"{e.__class__.__name__}"
        finally:
            self.connected = False
            try:
                self.writer.close()
            except Exception:
                pass
        return why

    def unknown(self, t) -> None:
        if t not in self._unknown:
            self._unknown.add(t)
            log.info("link: unknown message %r ignored (logged once)", t)

    def send(self, msg: dict) -> bool:
        if not self.connected or self.writer is None:
            if msg.get("t") == "left":
                self.pending_left = msg
            return False
        try:
            self.writer.write((json.dumps(msg, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8"))
        except Exception as e:
            log.warning("link: send failed (%s)", e.__class__.__name__)
            self.connected = False
            if msg.get("t") == "left":
                self.pending_left = msg
            return False
        log.info("link -> %s", summarize(msg))
        return True

    async def close(self) -> None:
        self.connected = False
        if self.writer is not None:
            try:
                await asyncio.wait_for(self.writer.drain(), 2)
            except Exception:
                pass
            try:
                self.writer.close()
            except Exception:
                pass


def set_nodelay(writer) -> bool:
    """TCP_NODELAY on the link: its lines are small and must not wait for Nagle (the bridge saw them over a second late)."""
    try:
        sock = writer.get_extra_info("socket")
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return bool(sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY))
    except Exception:
        log.warning("link: could not set TCP_NODELAY", exc_info=True)
        return False


def parse_line(line: bytes) -> dict | None:
    try:
        msg = json.loads(line.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(msg, dict) or not isinstance(msg.get("t"), str):
        return None
    return msg


class StandIn:
    """--standalone: a built-in stand-in for the bridge. Each utterance: wait, 2 s (silent; the quiet
    sound only with --think-sound), then two fixed sentences in a stock male voice, turn_end. Prints the seconds of
    each stage. Keeps no sound."""

    connected = True

    def __init__(self, deliver, *, pause_s: float = 2.0, voice: str = STANDALONE_VOICE, think_sound: bool = False):
        self.deliver = deliver  # room.on_link_message
        self.think_sound = think_sound
        self.pause_s = pause_s
        self.voice = voice
        self.turn = 0
        self.turns: dict[int, dict] = {}
        self.pending_left = None
        self._done = asyncio.Event()
        self.sent: list[dict] = []

    async def serve(self) -> str:
        await self._done.wait()
        return "stopped"

    def unknown(self, t) -> None:
        log.info("stand-in: unknown message %r", t)

    async def close(self) -> None:
        self._done.set()

    def _later(self, delay: float, msg: dict) -> None:
        asyncio.get_running_loop().call_later(delay, self.deliver, msg)

    def _deliver_all(self, msgs: list) -> None:
        for m in msgs:
            self.deliver(m)

    def send(self, msg: dict) -> bool:
        self.sent.append(msg)
        log.info("stand-in <- %s", summarize(msg))
        t = msg.get("t")
        now = time.time()
        if t == "ready":
            say(f"Logged in to Discord as {msg.get('bot')}. Join the voice channel; I will follow you.")
        elif t == "may_join":
            say(f"You are in '{msg.get('channel')}'. Joining (test mode joins without asking).")
            self._later(0, {"t": "join", "ok": True})
        elif t == "joined":
            say(f"In the voice channel '{msg.get('channel')}'. End-to-end encrypted: {'yes' if msg.get('dave') else 'NO'}."
                " Say something, then stay quiet for a second.")
        elif t == "others":
            say("Someone else is in the channel: I stay silent and do not listen." if not msg.get("alone")
                else "You are alone with me again: listening.")
        elif t == "speech":
            say("  (you are speaking)")
        elif t == "heard":
            self.turn += 1
            n = self.turn
            secs = float(msg.get("seconds") or 0)
            self.turns[n] = {"speech_end_at": msg.get("speech_end_at"), "written_at": now, "tts_ms": None}
            tone = " (you should hear the quiet tone)" if self.think_sound else " (silently)"
            say(f"Turn {n}: heard you for {secs:.1f} s. Thinking for {self.pause_s:g} s{tone}...")
            try:
                Path(msg.get("wav") or "").unlink()
            except OSError:
                pass
            self._later(0, {"t": "wait", "turn": n})
            texts = [f"I heard you for {secs:.0f} seconds." if secs >= 1.5 else f"I heard you for {secs:.1f} seconds.",
                     "This is a test of the call room, not your friend."]
            # ONE timer for the say lines and the turn_end, delivered in order: on Windows the
            # loop's clock ticks every ~15 ms, so three timers set in a row got the same moment and fired in any order
            # (turn_end before the sentences -> "say ... ignored (turn over)", and the keeper heard nothing for that turn)
            msgs = [{"t": "say", "turn": n, "i": i, "text": text, "voice": self.voice, "speed": 1.0}
                    for i, text in enumerate(texts)] + [{"t": "turn_end", "turn": n}]
            asyncio.get_running_loop().call_later(self.pause_s, self._deliver_all, msgs)
        elif t == "spoken":
            n = msg.get("turn")
            st = self.turns.get(n, {})
            if msg.get("failed"):
                say(f"Turn {n}: sentence {msg.get('i')} could NOT be spoken: {msg.get('failed')}")
            elif msg.get("i") == 0 and st.get("speech_end_at"):
                end = st["speech_end_at"]
                say(f"Turn {n} stages: end of your speech -> clip written {st['written_at'] - end:.2f} s; "
                    f"-> first sound {msg['started_at'] - end:.2f} s (of which {self.pause_s:g} s is the test's own pause; "
                    f"synthesis {msg.get('tts_ms')} ms).")
        elif t == "cut":
            say(f"Turn {msg.get('turn')}: you spoke over me ({msg.get('why')}) - I stopped. Last sentence finished: {msg.get('last_i')}.")
        elif t == "left":
            say(f"Left the voice channel ({msg.get('why')}) after {msg.get('seconds')} s.")
        elif t == "note":
            say(f"Note: {msg.get('msg')}")
        return True


# ----------------------------------------------------------------------------------------
# the Discord shell: the sink, the packet gate, following the keeper, joining, leaving
# ----------------------------------------------------------------------------------------
_ROOM_SINK_CLASS = None


def room_sink_class():
    """A sink the 2.8.1 receiver accepts, with one rule in write(): only the keeper's frames are passed on (to
    the event loop); anyone else's are counted and dropped unread. Interface the 2.8.1 receiver
    calls: __sink_listeners__ + walk_children() (router.py:166-186), is_opus() (opus.py:581), .client
    (opus.py:666,673; router.py:77), write(VoiceData, source) (router.py:135)."""
    global _ROOM_SINK_CLASS
    if _ROOM_SINK_CLASS is not None:
        return _ROOM_SINK_CLASS

    class RoomSink(discord.sinks.Sink):
        __sink_listeners__: list = []

        def __init__(self, vc, user_id: int, deliver):
            super().__init__()
            self.vc = vc
            self.user_id = user_id
            self.deliver = deliver  # deliver(pcm, dave_silence, ts, now) - thread-safe
            self.encoding = "pcm"
            self._lock = threading.Lock()
            self.frames = 0
            self.silence_frames = 0
            self.empty_frames = 0
            self.others = 0

        def is_opus(self) -> bool:
            return False

        def walk_children(self, *args, **kwargs):
            return iter(())

        def write(self, data, user):  # called from the receiver's packet-router thread
            uid = getattr(user, "id", None)
            if uid != self.user_id:
                with self._lock:
                    self.others += 1
                return
            pcm = getattr(data, "pcm", None)
            packet = getattr(data, "packet", None)
            dave_sil = getattr(packet, "decrypted_data", None) == OPUS_SILENCE
            with self._lock:
                self.frames += 1
                if dave_sil:
                    self.silence_frames += 1
                if not pcm:
                    self.empty_frames += 1
                    return
            self.deliver(bytes(pcm), dave_sil, getattr(packet, "timestamp", None), time.time())

        def cleanup(self):
            self.finished = True

        def take(self) -> dict:
            with self._lock:
                d = {"frames": self.frames, "e2ee_silence": self.silence_frames, "empty": self.empty_frames,
                     "others_dropped": self.others}
                self.frames = self.silence_frames = self.empty_frames = self.others = 0
            return d

    _ROOM_SINK_CLASS = RoomSink
    return RoomSink


class PacketGate:
    """Sits in front of the receiver on the voice socket: RTP packets from the keeper's SSRC go on to the
    receiver (transport decrypt -> DAVE decrypt -> opus decode); RTP from anyone else, or from an
    SSRC not yet known, is dropped before it is decrypted or decoded. RTCP and the rest pass as
    stock. Only counts; never changes a packet."""

    def __init__(self, vc, user_id: int, inner):
        self.vc = vc
        self.user_id = user_id
        self.inner = inner
        self.heard = self.others = self.unknown = self.rtcp = self.other = 0
        self.ext: collections.Counter = collections.Counter()

    def __call__(self, data: bytes):
        try:
            if len(data) >= 12 and data[0] >> 6 == 2 and not (200 <= data[1] <= 204):
                ssrc = struct.unpack_from(">I", data, 8)[0]
                uid = self.vc._ssrc_to_id.get(ssrc)
                if uid != self.user_id:
                    if uid is None:
                        self.unknown += 1
                    else:
                        self.others += 1
                    return None
                self.heard += 1
                if data[0] & 0x10:
                    off = 12 + 4 * (data[0] & 0x0F)
                    if len(data) >= off + 4:
                        profile, length = struct.unpack_from(">HH", data, off)
                        self.ext[f"{profile:04X} len={length}"] += 1
                else:
                    self.ext["no ext"] += 1
            elif len(data) >= 2 and 200 <= data[1] <= 204:
                self.rtcp += 1
            else:
                self.other += 1
        except Exception:
            self.other += 1
        return self.inner(data)

    def take(self) -> dict:
        d = {"keeper_packets": self.heard, "others_dropped": self.others, "unknown_dropped": self.unknown,
             "rtcp": self.rtcp, "ext": dict(self.ext)}
        self.heard = self.others = self.unknown = self.rtcp = self.other = 0
        self.ext = collections.Counter()
        return d


class RecordingCallback:
    """vc.start_recording's after-callback: any signature, any thread."""

    def __init__(self, loop, on_stop):
        self.loop = loop
        self.on_stop = on_stop

    def __call__(self, *args, **kwargs):
        exc = next((a for a in list(args) + list(kwargs.values()) if isinstance(a, BaseException)), None)
        try:
            self.loop.call_soon_threadsafe(self.on_stop, exc)
        except RuntimeError:
            pass


def humans_besides(channel, me_id, user_id, guild) -> list[int]:
    """Other humans in the voice channel. A member the cache does not know counts as human (safe side)."""
    out = []
    try:
        ids = list(channel.voice_states.keys())
    except Exception:
        ids = [m.id for m in getattr(channel, "members", []) or []]
    for uid in ids:
        if uid in (me_id, user_id):
            continue
        m = guild.get_member(uid) if guild is not None else None
        if m is not None and getattr(m, "bot", False):
            continue
        out.append(uid)
    return out


def decide(keeper_channel, phase: str, room_channel, asking_channel, refused_channel) -> str:
    """What to do about where the keeper is. -> idle | ask | wait | stay | leave | move | cancel"""
    if keeper_channel is None:
        if phase in ("in", "connecting"):
            return "leave"
        if phase == "asking":
            return "cancel"
        return "idle"
    if phase in ("in", "connecting"):
        return "stay" if keeper_channel == room_channel else "move"
    if phase == "asking":
        return "wait" if keeper_channel == asking_channel else "ask"
    if phase == "leaving":
        return "idle"
    return "idle" if keeper_channel == refused_channel else "ask"


@dataclass
class Options:
    engine: Path | None
    key: Path
    log: Path
    standalone: bool = False
    think_sound: bool = False
    user_id: int | None = None
    guild_id: int | None = None
    port: int | None = None
    secret: str | None = None


class Room:
    """The Discord shell around Call: follows the keeper, asks the bridge, joins, records, leaves."""

    def __init__(self, opts: Options, logs: LogSetup | None):
        # (py-cord missing is NOT an error here: run() says so plainly over the link and exits 6)
        try:
            self.loop = asyncio.get_running_loop()
        except RuntimeError:
            raise RuntimeError("Room must be created inside the running event loop") from None
        self.opts = opts
        self.logs = logs
        self.cfg = make_config({"user_id": opts.user_id, "guild_id": opts.guild_id})
        if opts.standalone:
            tmp = Path(opts.log).resolve().parent / "call-tmp"
            self.cfg = make_config({"tmp_dir": str(tmp), "keep_sound": False, "sound_dir": "",
                                    "think_sound": bool(opts.think_sound)}, self.cfg)
            self.link = StandIn(self.on_link_message, think_sound=bool(opts.think_sound))
        else:
            self.link = Link(opts.port, opts.secret, self.on_link_message)
        self.synth = Synth(opts.engine)
        self.call = Call(self.cfg, self.send, self.synth, stats=self._stats)
        self.client = None
        self.phase = "out"
        self.room_channel_id = None
        self.asking_channel_id = None
        self.asking_channel_name = None
        self.refused_channel_id = None
        self.vc = None
        self.gate: PacketGate | None = None
        self.sink = None
        self.rec_key: bytes | None = None
        self.lock = asyncio.Lock()
        self.connect_task: asyncio.Task | None = None
        self.exit_code: int | None = None
        self.exit_event = asyncio.Event()
        self._leaving = False
        self._last_rec_restart = 0.0
        self._disconnected_since: float | None = None
        self.cleanup_timeout = 8.0

    # ---------------- plumbing
    def send(self, msg: dict) -> bool:
        return self.link.send(msg)

    def note(self, text: str) -> None:
        log.warning("NOTE: %s", text)
        self.send({"t": "note", "msg": text})

    def exit(self, code: int) -> None:
        if self.exit_code is None:
            self.exit_code = code
        self.exit_event.set()

    def _stats(self) -> dict:
        d = {}
        if self.gate is not None:
            d.update(self.gate.take())
        if self.sink is not None:
            d.update({"sink_" + k: v for k, v in self.sink.take().items()})
        if self.logs is not None:
            d["mends"] = self.logs.patch_counter.take()
        return d

    def apply_config(self, given: dict) -> None:
        keep_ids = {"user_id": self.cfg["user_id"], "guild_id": self.cfg["guild_id"]}
        new = make_config(given, self.cfg)
        if self.opts.standalone:
            new.update(keep_ids)
        self.cfg.update(new)
        self.call.configure(self.cfg)
        log.info("config: %s", {k: self.cfg[k] for k in DEFAULTS})

    # ---------------- link messages
    def on_link_message(self, msg: dict) -> None:
        t = msg.get("t")
        if t in ("wait", "say", "turn_end", "hush"):
            self.call.handle(msg)
        elif t == "join":
            self.on_join(bool(msg.get("ok")), msg.get("why"), msg.get("channel"))
        elif t == "hangup":
            asyncio.ensure_future(self.leave("asked"))
        elif t == "bye":
            asyncio.ensure_future(self.bye())
        elif t == "welcome":
            self.apply_config(msg.get("config") or {})
        else:
            self.link.unknown(t)

    async def bye(self) -> None:
        """The bridge is stopping (it waits ~3 s): hand over what is pending, `left` with the kept
        recording as its wav (no conversion; a running one is stopped), exit 0."""
        self.call.abort_conversion()
        await self.leave("asked", convert=False)
        self.exit(EXIT_OK)

    async def link_loop(self) -> None:
        while self.exit_code is None:
            why = await self.link.serve()
            if self.exit_code is not None:
                return
            log.warning("link to the bridge lost (%s): leaving the voice channel, trying again (60 s at most)", why)
            await self.leave("error", convert=False)
            cfg = await self.link.open_within(60.0, 3.0, refused_limit=3)
            if cfg is None:
                log.error("the bridge did not come back (gone, or not within 60 s); exiting")
                self.exit(EXIT_LINK)
                return
            self.apply_config(cfg)
            self.refused_channel_id = None
            await self.evaluate()

    # ---------------- Discord client
    def build_client(self):
        intents = discord.Intents.none()
        intents.guilds = True
        intents.voice_states = True
        client = discord.Client(intents=intents, loop=self.loop)
        self.client = client

        @client.event
        async def on_ready():
            try:
                asyncio.get_running_loop().set_exception_handler(loop_exception_handler)
                self.send({"t": "ready", "bot": str(client.user)})
                if client.get_guild(self.cfg["guild_id"]) is None:
                    self.note(f"The bot is not in the server with id {self.cfg['guild_id']}. Add it with the invite link, then restart the call room.")
                await self.evaluate()
            except Exception:
                log.exception("on_ready")

        @client.event
        async def on_voice_state_update(member, before, after):
            try:
                await self.on_voice_change(member, before, after)
            except Exception:
                log.exception("on_voice_state_update")

        return client

    def check_loop(self) -> bool:
        running = asyncio.get_running_loop()
        c = self.client
        ok = c.loop is running and c.http.loop is running and c._connection.loop is running
        log.info("event loop check -> %s", "same" if ok else "DIFFERENT")
        return ok

    def me_id(self):
        u = getattr(self.client, "user", None) if self.client else None
        return getattr(u, "id", None)

    def guild(self):
        return self.client.get_guild(self.cfg["guild_id"]) if self.client else None

    def keeper_channel(self, guild):
        uid = self.cfg["user_id"]
        vs = None
        try:
            vs = guild._voice_state_for(uid)
        except Exception:
            vs = None
        ch = getattr(vs, "channel", None)
        if ch is None:
            for c in getattr(guild, "voice_channels", []) or []:
                try:
                    if uid in c.voice_states:
                        return c
                except Exception:
                    continue
            return None
        if discord is not None and isinstance(ch, discord.StageChannel):
            return None  # a stage channel: not followed
        return ch

    def alone_in(self, channel, guild) -> bool:
        return not humans_besides(channel, self.me_id(), self.cfg["user_id"], guild)

    async def on_voice_change(self, member, before, after) -> None:
        guild = getattr(member, "guild", None)
        if getattr(guild, "id", None) != self.cfg["guild_id"]:
            return
        b, a = getattr(before.channel, "id", None), getattr(after.channel, "id", None)
        if member.id == self.me_id():
            log.info("bot voice state: %s -> %s", b, a)
            if a is None and self.phase == "in" and not self._leaving:
                asyncio.ensure_future(self.recover("Discord dropped the voice connection"))
            elif a is not None and self.phase == "in" and a != self.room_channel_id:
                self.room_channel_id = a  # moved by someone: re-check where the keeper is
                await self.evaluate()
            return
        if member.id == self.cfg["user_id"]:
            if a != b:
                log.info("the keeper moved: %s -> %s", b, a)
                await self.evaluate()
            return
        cid = self.room_channel_id if self.phase in ("in", "connecting") else self.asking_channel_id
        if cid is not None and cid in (a, b):
            self.update_alone()

    def update_alone(self) -> None:
        guild = self.guild()
        if guild is None:
            return
        cid = self.room_channel_id if self.phase in ("in", "connecting") else self.asking_channel_id
        ch = guild.get_channel(cid) if cid else None
        if ch is None:
            return
        alone = self.alone_in(ch, guild)
        if self.phase == "in":
            self.call.set_alone(alone)
        else:
            self.call.alone = alone

    async def evaluate(self) -> None:
        async with self.lock:
            guild = self.guild()
            if guild is None or self._leaving:
                return
            ks = self.keeper_channel(guild)
            keeper_id = getattr(ks, "id", None)
            if keeper_id is None:
                self.refused_channel_id = None
            act = decide(keeper_id, self.phase, self.room_channel_id, self.asking_channel_id, self.refused_channel_id)
            log.info("following: the keeper is in %s, room is %s -> %s", getattr(ks, "name", None), self.phase, act)
            if act == "leave":
                await self._leave_locked("keeper left")
                return
            if act == "move":
                await self._leave_locked("keeper left")
                self.refused_channel_id = None
                act = "ask"
            if act == "cancel":
                self.phase, self.asking_channel_id = "out", None
                return
            if act == "ask":
                self.phase = "asking"
                self.asking_channel_id = keeper_id
                self.asking_channel_name = ks.name
                alone = self.alone_in(ks, guild)
                self.call.alone = alone
                self.send({"t": "may_join", "channel": ks.name, "alone": alone})  # (the stand-in answers ok at once)
                return
            if act == "stay":
                self.update_alone()

    def on_join(self, ok: bool, why=None, channel=None) -> None:
        if self.phase != "asking":
            log.info("join answer ignored (not asking)")
            return
        cid = self.asking_channel_id
        if channel is not None and channel != self.asking_channel_name:
            log.info("join answer for another channel ignored (asked about the latest one)")
            return
        if not ok:
            log.info("the bridge said not to join (%s)", why)
            self.refused_channel_id = cid
            self.phase, self.asking_channel_id = "out", None
            return
        self.phase = "connecting"
        self.room_channel_id = cid
        self.asking_channel_id = None
        self.connect_task = asyncio.ensure_future(self.connect(cid))

    async def connect(self, cid, *, rejoin: bool = False) -> None:
        delays = [0, 2, 5, 10, 20, 30, 30, 30]
        last_err = None
        for k, d in enumerate(delays):
            if d:
                await asyncio.sleep(d)
            guild = self.guild()
            ch = guild.get_channel(cid) if guild else None
            ks = self.keeper_channel(guild) if guild else None
            if ch is None or getattr(ks, "id", None) != cid:
                log.info("the keeper is no longer in that channel; not joining")
                await self.leave("keeper left")
                return
            try:
                vc = await ch.connect(timeout=30.0, reconnect=True)  # self_deaf=False
            except asyncio.CancelledError:
                await self.drop_voice_client(guild, "connect cancelled")
                raise
            except Exception as e:
                last_err = e
                log.warning("joining the voice channel failed (attempt %d): %s: %s", k + 1, e.__class__.__name__, e)
                await self.drop_voice_client(guild, "connect failed")
                if k == 0:
                    self.note(f"Could not join the voice channel ({e.__class__.__name__}); trying again.")
                continue
            self.vc = vc
            dave = await self.wait_dave(vc)
            try:
                self.start_recording(vc)
            except Exception as e:
                log.exception("start_recording")
                self.note(f"The call room joined but cannot listen ({e.__class__.__name__}: {e}).")
            self.phase = "in"
            self._disconnected_since = None
            alone = self.alone_in(ch, guild)
            if rejoin and self.call.in_call:
                self.call.set_alone(alone)
                self.call.rebind(DiscordOut(vc), dave=dave)
                self.note("Back in the voice channel after Discord dropped the connection.")
            else:
                self.call.begin(DiscordOut(vc), channel=ch.name, alone=alone, dave=dave)
            return
        self.note(f"Could not join the voice channel after {len(delays)} tries ({last_err.__class__.__name__ if last_err else '?'}). "
                  "Leave the channel and join again to retry.")
        await self.leave("error")

    async def wait_dave(self, vc) -> bool:
        t0 = time.monotonic()
        conn = vc._connection
        while conn.dave_session is not None and not conn.dave_session.ready and time.monotonic() - t0 < 10:
            await asyncio.sleep(0.25)
        s = conn.dave_session
        if s is None:
            log.info("joined: not an end-to-end encrypted call (no DAVE session)")
            return False
        if not s.ready:
            self.note("Joined, but Discord's end-to-end encryption was not ready after 10 s: the keeper may not be heard.")
            return False
        log.info("joined: DAVE ready after %.1f s (mode %s)", time.monotonic() - t0, getattr(conn, "mode", None))
        return True

    # ---------------- recording
    def deliver_frame(self, pcm, dave_sil, ts, now) -> None:  # any thread
        try:
            self.loop.call_soon_threadsafe(self.call.on_frame, pcm, dave_sil, ts, now)
        except RuntimeError:
            pass

    def start_recording(self, vc) -> None:
        sink = room_sink_class()(vc, self.cfg["user_id"], self.deliver_frame)
        cb = RecordingCallback(self.loop, self.on_recording_stopped)
        vc.start_recording(sink, cb)
        reader = vc._reader
        gate = PacketGate(vc, self.cfg["user_id"], reader.callback)
        conn = vc._connection
        conn.add_socket_listener(gate)  # first add (an empty listener list pauses the socket reader)
        conn.remove_socket_listener(reader.callback)
        self.sink, self.gate = sink, gate
        try:
            self.rec_key = bytes(vc.secret_key)
        except Exception:
            self.rec_key = None
        log.info("listening (only to user %s)", self.cfg["user_id"])

    def stop_recording(self, vc) -> None:
        if vc is None:
            return
        try:
            if self.gate is not None:
                vc._connection.remove_socket_listener(self.gate)
        except Exception:
            log.debug("remove gate", exc_info=True)
        try:
            if vc.is_recording():
                vc.stop_recording()
        except Exception:
            log.debug("stop_recording", exc_info=True)
        self.gate = None

    def on_recording_stopped(self, exc) -> None:
        if exc is not None:
            log.warning("the receiver stopped with an error: %r", exc)
        vc = self.vc
        if self.phase == "in" and vc is not None and not self._leaving and exc is not None:
            if time.monotonic() - self._last_rec_restart < 5:
                self.note("The call room's listening keeps failing; the keeper may not be heard (see the call room's log).")
                return
            self._last_rec_restart = time.monotonic()
            self.stop_recording(vc)
            try:
                self.start_recording(vc)
            except Exception:
                log.exception("restarting the receiver")

    def check_voice(self) -> None:
        """Once a second: a new voice key after the library reconnected -> restart the receiver
        (its decryptor holds the old key); long disconnected -> recover."""
        vc = self.vc
        if self.phase != "in" or vc is None or self._leaving:
            return
        try:
            connected = vc.is_connected()
        except Exception:
            connected = False
        if not connected:
            if self._disconnected_since is None:
                self._disconnected_since = time.monotonic()
            elif time.monotonic() - self._disconnected_since > 20:
                self._disconnected_since = None
                asyncio.ensure_future(self.recover("the voice connection did not come back"))
            return
        self._disconnected_since = None
        try:
            key = bytes(vc.secret_key)
        except Exception:
            return
        if self.rec_key is not None and key != self.rec_key:
            log.info("the voice key changed (the library reconnected): restarting the receiver")
            self.stop_recording(vc)
            try:
                self.start_recording(vc)
            except Exception:
                log.exception("restarting the receiver")

    # ---------------- leaving
    async def drop_voice_client(self, guild, why: str) -> None:
        """Tear down a half-open or left-over voice client, bounded."""
        vc = getattr(guild, "voice_client", None) if guild is not None else None
        if vc is None:
            return
        log.info("dropping voice client (%s)", why)
        try:
            await asyncio.wait_for(vc.disconnect(force=True), timeout=self.cleanup_timeout)
        except asyncio.CancelledError:
            raise
        except BaseException:
            log.warning("voice disconnect during cleanup failed or timed out", exc_info=True)
        conn = getattr(vc, "_connection", None)
        for attr in ("_connector", "_runner"):
            t = getattr(conn, attr, None)
            try:
                if t is not None and not t.done():
                    t.cancel()
            except Exception:
                pass
        try:
            vc.cleanup()
        except Exception:
            pass

    async def recover(self, what: str) -> None:
        if self.phase != "in" or self._leaving:
            return
        cid = self.room_channel_id
        self.note(f"{what}; trying to rejoin.")
        self.call.unbind("error")
        self.stop_recording(self.vc)
        await self.drop_voice_client(self.guild(), "recover")
        self.vc = None
        self.phase = "connecting"
        self.connect_task = asyncio.ensure_future(self.connect(cid, rejoin=True))

    async def leave(self, why: str, convert: bool = True) -> None:
        async with self.lock:
            await self._leave_locked(why, convert)

    async def _leave_locked(self, why: str, convert: bool = True) -> None:
        if self.phase == "asking":
            self.phase, self.asking_channel_id = "out", None
            return
        if self.phase not in ("in", "connecting") or self._leaving:
            return
        self._leaving = True
        cid = self.room_channel_id
        try:
            t = self.connect_task
            if t is not None and not t.done() and t is not asyncio.current_task():
                t.cancel()
                try:
                    await t
                except BaseException:
                    pass
            if self.call.in_call:
                await self.call.end(why, convert=convert)
            else:
                self.send({"t": "left", "why": why, "seconds": 0, "sound": "", "parts": 0})
            self.stop_recording(self.vc)
            await self.drop_voice_client(self.guild(), f"left ({why})")
        finally:
            self.vc = None
            self.sink = None
            self.phase = "out"
            self.room_channel_id = None
            self._leaving = False
        if why in ("quiet", "asked", "error"):
            self.refused_channel_id = cid  # not again until the keeper leaves and joins again
        log.info("left (%s)", why)

    # ---------------- the tick
    async def ticker(self) -> None:
        # Also keeps the loop awake every 20 ms: py-cord's socket thread schedules packet work with
        # loop.create_task from a non-loop thread (voice/state.py:192-196), which does not wake a
        # sleeping loop.
        n = 0
        quiet = None
        while True:
            await asyncio.sleep(0.02)
            n += 1
            try:
                if (self.call.tick(time.time()) == "quiet" and self.phase == "in" and not self._leaving
                        and (quiet is None or quiet.done())):
                    quiet = asyncio.ensure_future(self.leave("quiet"))
                if n % 50 == 0:
                    self.check_voice()
            except Exception:
                log.exception("tick")

    # ---------------- run
    async def run(self, key_path: Path) -> int:
        if not self.opts.standalone:
            cfg = await self.link.open_within(20.0, 1.0)
            if cfg is None:
                log.error("could not reach the bridge on 127.0.0.1:%s", self.opts.port)
                return EXIT_LINK
            self.apply_config(cfg)
        else:
            self.apply_config({})
        if not self.cfg["user_id"] or not self.cfg["guild_id"]:
            self.note("The call room was not told whose voice to follow (user_id/guild_id missing).")
            return EXIT_START
        try:
            key = read_key(key_path)
        except KeyFileError as e:
            self.note(str(e))
            await self.link.close()
            return EXIT_KEY
        add_secret(key)
        problems = check_library()
        if problems:
            for p in problems:
                self.note("Voice library: " + p)
            await self.link.close()
            return EXIT_LIBRARY
        try:
            for line in apply_mends():
                log.info(line)
        except Exception as e:
            log.error("applying the mends failed", exc_info=True)
            self.note(f"Voice library: the receive mends could not be applied ({e.__class__.__name__}).")
            await self.link.close()
            return EXIT_LIBRARY
        if not mends_in_place():
            self.note("The receive mends did not take hold; the keeper would not be heard.")
            await self.link.close()
            return EXIT_LIBRARY
        ok, how = ensure_opus()
        log.info("opus: %s", how)
        if not ok:
            self.note(f"The opus sound library could not be loaded ({how}); the call room can neither hear nor speak.")
            await self.link.close()
            return EXIT_LIBRARY
        warm = self.synth.warm(*self.warm_voice())
        def warmed(_f):
            try:
                self.loop.call_soon_threadsafe(self._after_warm)
            except RuntimeError:
                pass  # the room already stopped

        warm.add_done_callback(warmed)
        try:
            self.build_client()
            room_sink_class()
        except Exception as e:
            log.error("building the Discord client failed", exc_info=True)
            self.note(f"Voice library: the Discord client could not be built ({e.__class__.__name__}: {e}).")
            await self.link.close()
            self.synth.shutdown()
            return EXIT_LIBRARY
        if not self.check_loop():
            self.note("The Discord client is bound to a different event loop (a programming error).")
            return EXIT_CRASH
        tasks = [asyncio.ensure_future(self.discord_task(key)), asyncio.ensure_future(self.link_loop()),
                 asyncio.ensure_future(self.ticker())]
        del key
        try:
            await self.exit_event.wait()
        finally:
            await self.shutdown(tasks)
        return self.exit_code if self.exit_code is not None else EXIT_OK

    def warm_voice(self) -> tuple[str, float]:
        """The voice to load at start: the stand-in's in --standalone; else the friend's voice from welcome (af_heart if absent)."""
        if self.opts.standalone:
            return STANDALONE_VOICE, 1.0
        return (self.cfg.get("voice") or "af_heart"), float(self.cfg.get("speed") or 1.0)

    def _after_warm(self) -> None:
        if self.synth.error:
            self.note(f"The friend's voice (Kokoro) could not be loaded in the call room ({self.synth.error}). "
                      "The friend's sentences will not be spoken; the friend's words still reach Telegram.")
        elif self.opts.standalone:  # the warm-up's own word: a voice that failed to load is never called loaded
            say("Voice loaded." if not self.synth.warm_note else
                f"The voice did not load ({self.synth.warm_note}); the test's sentences will not be heard.")

    async def discord_task(self, key: str) -> None:
        try:
            await self.client.start(key)
            if self.exit_code is None:
                self.exit(EXIT_DISCORD)
        except discord.LoginFailure:
            self.note("Discord refused the bot key. Make a new one (developer page, 'Reset Token') and save it in the key file.")
            self.exit(EXIT_KEY_REFUSED)
        except discord.PrivilegedIntentsRequired:
            self.note("Discord asks for a privileged intent; the call room needs none. Check the bot's settings.")
            self.exit(EXIT_KEY_REFUSED)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.error("Discord connection failed", exc_info=True)
            self.note(f"Could not reach Discord ({e.__class__.__name__}).")
            self.exit(EXIT_DISCORD)

    async def shutdown(self, tasks) -> None:
        try:
            await asyncio.wait_for(self.leave("asked"), 20)
        except BaseException:
            log.warning("leaving at shutdown failed", exc_info=True)
        for t in tasks:
            t.cancel()
        try:
            if self.client is not None and not self.client.is_closed():
                await asyncio.wait_for(self.client.close(), 10)
        except BaseException:
            log.warning("client.close failed", exc_info=True)
        await self.link.close()
        self.synth.shutdown()


# ----------------------------------------------------------------------------------------
# start
# ----------------------------------------------------------------------------------------
def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="The call room (Discord voice) of the friend's Telegram bridge.")
    p.add_argument("--engine", default=None, help="the engine folder (where voice.py is)")
    p.add_argument("--key", default=None, help="text file holding the bot key (--standalone: CALL_KEY_FILE if not given)")
    p.add_argument("--log", default=str(HERE / "callroom.log"), help="log file (appended, rotated at 2 MB)")
    p.add_argument("--standalone", action="store_true", help="test without the bridge: a stand-in answers each utterance")
    p.add_argument("--user-id", type=int, default=None, help="(standalone) the Discord user to follow (CALL_USER_ID if not given)")
    p.add_argument("--guild-id", type=int, default=None, help="(standalone) the Discord server (CALL_GUILD_ID if not given)")
    p.add_argument("--think-sound", action="store_true", help="(standalone) play the quiet sound while the stand-in 'thinks' (off by default)")
    return p.parse_args(argv)


def config_ids(engine: Path) -> dict:
    """CALL_USER_ID, CALL_GUILD_ID and CALL_KEY_FILE from the engine's config.py ({} where it can't be read). The key
    file's path only — never its contents."""
    try:
        p = str(Path(engine).resolve())
        if p not in sys.path:
            sys.path.insert(0, p)
        cfg = importlib.import_module("config")
        out = {"user_id": int(getattr(cfg, "CALL_USER_ID", 0) or 0) or None,
               "guild_id": int(getattr(cfg, "CALL_GUILD_ID", 0) or 0) or None,
               "key": str(getattr(cfg, "CALL_KEY_FILE", "") or "").strip() or None}
        return out
    except Exception as e:  # noqa: BLE001
        log.warning("config.py could not be read for the test's ids (%s)", e.__class__.__name__)
        return {}


async def amain(opts: Options, logs: LogSetup | None) -> int:
    """The Discord client must be built inside the running loop (py-cord 2.8.1 binds a client to
    the loop it is constructed on; building it before asyncio.run fails)."""
    try:
        room = Room(opts, logs)
    except Exception as e:
        log.error("building the room failed", exc_info=True)
        say(f"!! The call room could not start: {e.__class__.__name__}: {e}")
        return EXIT_CRASH
    return await room.run(opts.key)


def main(argv=None) -> int:
    global _CONSOLE
    try:
        sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]
    except Exception:
        pass
    install_redaction()
    a = parse_args(argv)
    _CONSOLE = bool(a.standalone)
    try:
        logs = setup_logging(Path(a.log))
    except Exception as e:
        try:
            print(f"!! Cannot write the log file {a.log}: {e!r}", flush=True)
        except Exception:
            pass
        return EXIT_START
    install_thread_and_loop_hooks()
    secret = os.environ.pop("ANIMA_CALL_SECRET", None)  # not inherited by ffmpeg or anything else
    add_secret(secret)
    log.info("================ call room start (%s) pid %s, python %s, versions %s ================",
             "standalone" if a.standalone else "bridge", os.getpid(), platform.python_version(), versions())
    if np is None:
        log.error("numpy is missing: %r", _NUMPY_IMPORT_ERROR)
        say("!! numpy is missing in the call room's Python. Run the call room's set-up again (engine/setup_call.py).")
        return EXIT_START
    if a.standalone and a.engine and (a.user_id is None or a.guild_id is None or not a.key):
        cfg_ids = config_ids(Path(a.engine))  # the test from the set-up: the ids and the key file from config.py
        a.user_id = a.user_id if a.user_id is not None else cfg_ids.get("user_id")
        a.guild_id = a.guild_id if a.guild_id is not None else cfg_ids.get("guild_id")
        a.key = a.key or cfg_ids.get("key")
    if not a.key:
        say("!! No key file: give --key, or set CALL_KEY_FILE in engine/config.py.")
        return EXIT_KEY
    opts = Options(engine=Path(a.engine) if a.engine else None, key=Path(a.key), log=Path(a.log), standalone=a.standalone,
                   think_sound=bool(a.think_sound))
    if a.standalone:
        if not a.user_id or not a.guild_id:
            say("!! --standalone needs --user-id and --guild-id (or CALL_USER_ID and CALL_GUILD_ID in engine/config.py).")
            return EXIT_START
        opts.user_id, opts.guild_id = a.user_id, a.guild_id
        say(f"Call room TEST (not your friend). Log: {a.log}")
    else:
        port = os.environ.get("ANIMA_CALL_PORT", "")
        if not port.isdigit() or not secret:
            log.error("ANIMA_CALL_PORT / ANIMA_CALL_SECRET missing from the environment; the bridge starts the call room")
            return EXIT_START
        opts.port, opts.secret = int(port), secret
    try:
        return asyncio.run(amain(opts, logs))
    except KeyboardInterrupt:
        say("Stopped (Ctrl+C).")
        return EXIT_OK
    except Exception as e:
        log.error("the call room crashed", exc_info=True)
        say(f"!! The call room crashed: {e.__class__.__name__}: {e}")
        return EXIT_CRASH
    finally:
        log.info("================ call room end ================")
        logging.shutdown()


if __name__ == "__main__":
    sys.exit(main())
