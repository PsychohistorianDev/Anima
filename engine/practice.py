"""The keeper's practice log (PRACTICE_ON) — the day's longest breath hold and a weight now and then, kept by the house
from the keeper's phone (/practice on the Telegram bridge).

This is the keeper's phone and the house's file only: nothing here reaches the friend — no tool, no line in the
friend's prompt, no bell. (The friend's read-only look-back over it is practice_look.py, behind PRACTICE_LOOK.)

Files, all in memory/practice/ (PRACTICE_DIR):
  log.jsonl    one JSON object a line, append-only. An entry: id (never reused), at (when it was logged, local time to
               the second), day (the day it is for, YYYY-MM-DD), kind ("breath" | "weight"), value (whole seconds for a
               hold; a weight with at most one decimal, in PRACTICE_WEIGHT_UNIT), note (the keeper's line, at most 200
               characters; "" when none). A strike: {"strike": <id>, "at": …} — the entry stays in the file, struck;
               nothing is erased.
  state.json   the next id, and the day the weigh-in line last went (so a restart of the bridge never sends it twice)
  .lock        the folder's lock while a write is under way (O_CREAT|O_EXCL — the same on Windows and Linux)
Every write is the whole file to a temp file of its own, then a rename, under the lock. A log that doesn't parse is set
aside (log.broken-<stamp>.jsonl), never written over, and said; while it stands aside and no log is in its place,
nothing more is kept (the keeper needs to look). A line that parses but holds a wrong field is named, not moved.
The day is the machine's local day, as everywhere in the engine. Weights are kept as typed, in the unit the knob names,
never converted. Nothing here raises to the caller but LogUnreadable, LogBusy and LogUnwritable, which carry a line for
the keeper's phone.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import config

KINDS = ("breath", "weight")
HOLD_MIN_S, HOLD_MAX_S = 5, 15 * 60
# a weight as typed, by unit: (least, most, the words for the unit, an example of each form)
UNITS = {"kg": (30, 300, ("kilograms", "kilogram", "kilos", "kilo", "kgs", "kg"), ("70.5", "70,5", "70"), "kilograms"),
         "lb": (66, 660, ("pounds", "pound", "lbs", "lb"), ("155.5", "155,5", "155"), "pounds")}
WEIGHT_MIN_ANY, WEIGHT_MAX_ANY = 30, 660  # a line of the log reads right in either unit (the knob may have changed)
NOTE_MAX = 200
LOG = "log.jsonl"
STATE = "state.json"
LOCK_WAIT_S = 10.0
LOCK_STALE_S = 30.0
LOCK_POLL_S = 0.05
BUSY = "the practice log is busy — nothing was kept, try again"
NO_FOLDER = "the practice folder could not be made or written — nothing was kept"
NO_WRITE = "the practice log could not be written — nothing was kept"
PERM_PATIENCE_S = 0.5  # Windows refuses a lock file being deleted for an instant; longer is a folder that refuses
HOLD_FORMS = "1:30, 1m30s or 90 (seconds), from 0:05 to 15:00"
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

_LOCK = threading.RLock()
_HELD = [0]
_MINE = [""]
_COUNTER = [0]


class LogUnreadable(Exception):
    """The log can't be read as it stands; str(e) is the line for the phone. fresh: it was set aside just now."""

    def __init__(self, line: str, fresh: bool = False):
        super().__init__(line)
        self.fresh = fresh


class LogBusy(Exception):
    pass


class LogUnwritable(Exception):
    """The practice folder can't be made or written (a lock that is a folder, a folder that refuses, a disk that
    refuses): said at once and plainly — the detail only in the bridge's window."""


def on() -> bool:
    return bool(getattr(config, "PRACTICE_ON", False))


def folder() -> Path:
    d = getattr(config, "PRACTICE_DIR", None)
    return Path(d) if d else Path(config.MEMORY_DIR) / "practice"


def unit() -> str:
    """PRACTICE_WEIGHT_UNIT: "kg" (the default, and anything not read as pounds) or "lb"."""
    raw = str(getattr(config, "PRACTICE_WEIGHT_UNIT", "kg") or "kg").strip().lower()
    return "lb" if raw in ("lb", "lbs", "pound", "pounds") else "kg"


def weight_forms() -> str:
    lo, hi, _w, ex, words = UNITS[unit()]
    return f"{ex[0]}, {ex[1]} or {ex[2]} ({words}), from {lo} to {hi}"


def weight_example() -> str:
    return UNITS[unit()][3][0]


def _say(line: str) -> None:
    try:
        print(f"  (practice: {line})", flush=True)
    except Exception:  # noqa: BLE001
        pass


# ---- the folder's lock ------------------------------------------------------------------------------------------------
def _take_lock(deadline: float) -> bool:
    """memory/practice/.lock: pid and time inside. One older than LOCK_STALE_S, or one with this process's pid that this
    process doesn't hold (a crash before a restart that got the same pid), is taken over — and said."""
    d = folder()
    try:
        d.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        _say(f"the practice folder could not be made: {type(e).__name__}: {e}")
        raise LogUnwritable(NO_FOLDER) from None
    lk = d / ".lock"
    refused = None  # since when the lock's making has been refused
    while True:
        if lk.is_dir():  # a folder where the lock goes: never ours to wait for
            _say(f"the lock {lk} is a folder — the practice folder can't be written")
            raise LogUnwritable(NO_FOLDER)
        try:
            fd = os.open(str(lk), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            mine = f"{os.getpid()} {time.time():.3f}"
            try:
                os.write(fd, mine.encode("ascii"))
            finally:
                os.close(fd)
            _MINE[0] = mine
            return True
        except FileExistsError:
            refused = None
        except PermissionError as e:  # Windows: the lock file is being deleted by its holder at this moment — briefly
            refused = refused or time.monotonic()
            if time.monotonic() - refused > PERM_PATIENCE_S:
                _say(f"the lock could not be made: {type(e).__name__}: {e}")
                raise LogUnwritable(NO_FOLDER) from None
            time.sleep(LOCK_POLL_S)
            continue
        except OSError as e:  # anything but "someone holds it": said at once, never waited for
            _say(f"the lock could not be made: {type(e).__name__}: {e}")
            raise LogUnwritable(NO_FOLDER) from None
        try:
            raw = lk.read_text(encoding="ascii")
            parts = raw.split()
            pid, t = int(parts[0]), float(parts[1])
        except (OSError, ValueError, IndexError):
            raw, pid, t = None, 0, None
            try:
                t = lk.stat().st_mtime
            except OSError:
                t = None
        if t is not None and (time.time() - t > LOCK_STALE_S or pid == os.getpid()):
            try:
                again = lk.read_text(encoding="ascii") if raw is not None else None
                if raw is None or again == raw:
                    lk.unlink()
                    _say(f"took over a lock left by pid {pid or '?'}")
                    continue
            except OSError:
                pass
        if time.time() >= deadline:
            return False
        time.sleep(LOCK_POLL_S)


def _release_lock() -> None:
    lk = folder() / ".lock"
    for n in range(10):
        try:
            if n and lk.read_text(encoding="ascii") != _MINE[0]:
                return
            lk.unlink()
            return
        except FileNotFoundError:
            return
        except PermissionError:  # Windows: a waiter has it open for an instant
            time.sleep(0.03)
        except (ValueError, OSError):
            return
    _say("the lock could not be removed after a write — it is taken over when it is stale; nothing was lost")


@contextlib.contextmanager
def _locked():
    """The thread lock and the folder's lock together, around every read-change-write. LogBusy when the folder's lock
    can't be had within LOCK_WAIT_S — then nothing is written."""
    with _LOCK:
        if _HELD[0] == 0 and not _take_lock(time.time() + LOCK_WAIT_S):
            _say(f"the lock could not be had in {LOCK_WAIT_S:g} s — nothing written")
            raise LogBusy(BUSY)
        _HELD[0] += 1
        try:
            yield
        finally:
            _HELD[0] -= 1
            if _HELD[0] == 0:
                _release_lock()


def _write(name: str, text: str) -> bool:
    """Temp file (a name of its own: pid, thread, counter), then rename. False when it could not be written."""
    tmp = None
    try:
        with _LOCK:
            d = folder()
            d.mkdir(parents=True, exist_ok=True)
            _COUNTER[0] += 1
            tmp = d / f".{name}.{os.getpid()}.{threading.get_ident()}.{_COUNTER[0]}.tmp"
            tmp.write_text(text, encoding="utf-8", newline="\n")
            for n in range(20):  # Windows: a reader holding the file open makes the replace fail for a moment
                try:
                    os.replace(tmp, d / name)
                    break
                except PermissionError:
                    if n == 19:
                        raise
                    time.sleep(0.05)
        return True
    except Exception as e:  # noqa: BLE001
        _say(f"{name} could not be written: {type(e).__name__}: {e}")
        try:
            if tmp is not None and tmp.exists():
                tmp.unlink()
        except OSError:
            pass
        return False


# ---- reading ----------------------------------------------------------------------------------------------------------
def _broken() -> list[Path]:
    return sorted(folder().glob("log.broken-*.jsonl"))


def _bad_entry(x: dict) -> str:
    """The first field of a line that isn't what it must be — "" when it reads right."""
    if "strike" in x:
        v = x.get("strike")
        if isinstance(v, bool) or not isinstance(v, int) or v < 1:
            return f"strike {v!r}"
        return ""
    v = x.get("id")
    if isinstance(v, bool) or not isinstance(v, int) or v < 1:
        return f"id {v!r}"
    if x.get("kind") not in KINDS:
        return f"kind {x.get('kind')!r}"
    if not isinstance(x.get("at"), str):
        return f"at {x.get('at')!r}"
    if not _real_day(x.get("day")):  # "YYYY-MM-DD", a real date — never 20260321, never a number
        return f"day {x.get('day')!r}"
    v = x.get("value")
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return f"value {v!r}"
    if x["kind"] == "breath" and (not float(v).is_integer() or not HOLD_MIN_S <= v <= HOLD_MAX_S):
        return f"value {v!r}"
    if x["kind"] == "weight" and (round(v, 1) != v or not WEIGHT_MIN_ANY <= v <= WEIGHT_MAX_ANY):
        return f"value {v!r}"
    if not isinstance(x.get("note", ""), str) or len(x.get("note", "")) > NOTE_MAX:
        return "note"
    return ""


def _real_day(v) -> bool:
    if not isinstance(v, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", v):
        return False
    try:
        date.fromisoformat(v)
        return True
    except ValueError:
        return False


def _rel(p: Path) -> str:
    try:
        return p.relative_to(Path(config.MEMORY_DIR).parent).as_posix()
    except ValueError:
        return str(p)


def load() -> list[dict]:
    """Every line of the log, in order (entries and strikes). An empty list when there is no log yet. LogUnreadable when
    it can't be read: set aside first when it doesn't parse (fresh), named when a line holds a wrong field."""
    with _LOCK:
        f = folder() / LOG
        if not f.exists():
            if _broken():
                raise LogUnreadable(f"the practice log could not be read — it was set aside as {_broken()[-1].name} in "
                                    f"{_rel(folder())}; nothing is kept until you look at it (mend it and name it "
                                    f"{LOG} again, or move it out of the folder to start a new log)")
            return []
        try:
            raw = f.read_text(encoding="utf-8-sig")  # a BOM (Notepad's "UTF-8 with BOM") read past
        except OSError:
            raise LogUnreadable("the practice log could not be read just now — nothing was moved; it is tried again "
                                "next time") from None
        lines = []
        try:
            for ln in raw.splitlines():
                if not ln.strip():
                    continue
                x = json.loads(ln)
                if not isinstance(x, dict):
                    raise ValueError("not a line of the log")
                lines.append(x)
        except ValueError:
            aside = f.with_name(f"log.broken-{datetime.now():%Y%m%d-%H%M%S}.jsonl")
            try:
                os.replace(f, aside)
            except OSError:
                pass
            _say(f"the log did not parse — set aside as {aside.name}")
            raise LogUnreadable(f"the practice log could not be read — it was set aside as {aside.name} in "
                                f"{_rel(folder())}; nothing was written in its place, and nothing is kept until you "
                                f"look at it", fresh=True) from None
        ids = set()
        for n, x in enumerate(lines, 1):
            bad = _bad_entry(x)
            if not bad and "strike" not in x and x["id"] in ids:
                bad = f"id {x['id']} a second time"
            if not bad and "strike" in x and x["strike"] not in ids:
                bad = f"a strike of #{x['strike']}, which isn't in the log"
            if bad:
                raise LogUnreadable(f"the practice log is unreadable: line {n} has {bad} — nothing was changed; "
                                    f"{_rel(f)} needs a look")
            if "strike" not in x:
                ids.add(x["id"])
        return lines


def entries(lines: list[dict]) -> list[dict]:
    """The entries not struck, in the order they were kept."""
    struck = {x["strike"] for x in lines if "strike" in x}
    return [x for x in lines if "strike" not in x and x["id"] not in struck]


def _state() -> dict:
    f = folder() / STATE
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        if f.exists():
            aside = f.with_name(f"state.broken-{datetime.now():%Y%m%d-%H%M%S}.json")
            try:
                os.replace(f, aside)
                _say(f"its state file did not parse — set aside as {aside.name}")
            except OSError:
                pass
        return {}


# ---- writing ----------------------------------------------------------------------------------------------------------
def _append(line: dict, lines: list[dict]) -> bool:
    text = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines + [line])
    return _write(LOG, text)


def keep(kind: str, value, note: str = "", now: datetime | None = None) -> dict:
    """One entry kept, for today. Returns it. LogUnreadable / LogBusy / LogUnwritable when nothing could be kept."""
    if kind not in KINDS:
        raise ValueError(kind)
    now = now or datetime.now()
    with _locked():
        lines = load()
        st = _state()
        used = max([x["id"] for x in lines if "id" in x and "strike" not in x] + [0])
        try:
            nxt = max(int(st.get("next_id") or 1), used + 1)
        except (TypeError, ValueError):
            nxt = used + 1
        e = {"id": nxt, "at": now.isoformat(timespec="seconds"), "day": now.date().isoformat(), "kind": kind,
             "value": int(value) if kind == "breath" else round(float(value), 1), "note": (note or "")[:NOTE_MAX]}
        if not _append(e, lines):
            raise LogUnwritable(NO_WRITE)
        st["next_id"] = nxt + 1
        _write(STATE, json.dumps(st, ensure_ascii=False, indent=1))  # the log's own ids guard it if this one fails
        return e


def strike(eid: int, now: datetime | None = None) -> tuple[dict | None, str]:
    """(entry, "") struck — or (None, why). The entry stays in the log; a strike line follows it."""
    now = now or datetime.now()
    with _locked():
        lines = load()
        e = next((x for x in lines if "strike" not in x and x["id"] == eid), None)
        if e is None:
            return None, "that entry isn't in the log"
        if e not in entries(lines):
            return None, "that one is already taken back"
        if not _append({"strike": eid, "at": now.isoformat(timespec="seconds")}, lines):
            raise LogUnwritable("the practice log could not be written — nothing was taken back")
        return e, ""


WEIGH_MARK = "weigh-sent.txt"  # the weigh-in line's day in a file of its own too: a broken state.json never sends it twice


def weigh_sent_day() -> str:
    days = [str(_state().get("weigh_sent") or "")]
    try:
        days.append((folder() / WEIGH_MARK).read_text(encoding="utf-8").strip())
    except OSError:
        pass
    return max([d for d in days if _real_day(d)], default="")


def mark_weigh_sent(day: str) -> bool:
    try:
        with _locked():
            ok = _write(WEIGH_MARK, day + "\n")
            st = _state()
            st["weigh_sent"] = day
            return _write(STATE, json.dumps(st, ensure_ascii=False, indent=1)) and ok
    except (LogBusy, LogUnwritable):
        return False


# ---- the messages the practice log sent: a reply to any of them is the log's, never the friend's ----------------------
SENT = "sent.json"
SENT_KEEP = 200
SENT_KINDS = ("breath", "weight", "weigh", "other")  # a 🫁 or ⚖️ question, the weigh-in line, anything else of the log's
_SENT: list = []  # this process's own, so a folder that can't be written still knows what it sent


def _sent_read() -> list:
    try:
        d = json.loads((folder() / SENT).read_text(encoding="utf-8"))
        return [[int(m), str(k)] for m, k in d if str(k) in SENT_KINDS] if isinstance(d, list) else []
    except (OSError, ValueError, TypeError):
        return []


def remember(msg_id: int, kind: str) -> None:
    """A message of the log's, kept by its id (the newest SENT_KEEP). Never raises."""
    if not msg_id:
        return
    kind = kind if kind in SENT_KINDS else "other"
    _SENT.append([int(msg_id), kind])
    del _SENT[:-SENT_KEEP]
    try:
        with _locked():
            got = [x for x in _sent_read() if x[0] != int(msg_id)] + [[int(msg_id), kind]]
            _write(SENT, json.dumps(got[-SENT_KEEP:]))
    except Exception as e:  # noqa: BLE001
        _say(f"the message {msg_id} could not be noted: {type(e).__name__}")


def sent_kind(msg_id) -> str | None:
    """What a message of the log's was — None when it isn't one (or is older than the newest SENT_KEEP). Never raises."""
    try:
        mid = int(msg_id or 0)
    except (TypeError, ValueError):
        return None
    if not mid:
        return None
    for m, k in reversed(_SENT):
        if m == mid:
            return k
    try:
        for m, k in reversed(_sent_read()):
            if m == mid:
                return k
    except Exception:  # noqa: BLE001
        pass
    return None


# ---- what the keeper types: never a guess ------------------------------------------------------------------------------
# ASCII digits only ([0-9], never \d: Arabic-Indic and full-width digits are refused). After the number a note may
# follow — two words or more, or one after a comma or a dash. A single word of letters alone after it is taken for a
# unit: the right one is read, any other refused (70 stone, 90 ms, 2 hours) — never a guess.
_SEP = r"(?=[\s,;–—-]|$)"
_S_UNIT = r"(?:seconds|second|secs|sec|s)"
_M_UNIT = r"(?:minutes|minute|mins|min|m)"
_HOLD = (("mss", re.compile(r"([0-9]{1,2}):([0-5][0-9])" + _SEP)),                                    # 1:30, 01:30
         ("min", re.compile(r"([0-9]{1,2})\s*" + _M_UNIT + r"(?:([0-9]{1,2})(?:\s*" + _S_UNIT + r")?"   # 1m30, 1m30s
                            r"|\s+([0-9]{1,2})\s*" + _S_UNIT + r"|\s+([0-9]{1,2})(?=\s*$))?" + _SEP, re.I)),  # 1m 30s, 1 min 30 s, 1m 30 (at the end)
         ("sec", re.compile(r"([0-9]{1,4})(?:\s*" + _S_UNIT + r")?" + _SEP, re.I)))                   # 90, 90s, 90 seconds
_LEAD = " \t\n-–—:;,"


def _weight_rx() -> re.Pattern:
    words = "|".join(UNITS[unit()][2])
    return re.compile(r"([0-9]{1,3})(?:[.,]([0-9]))?(?:\s*(?:" + words + r"))?" + _SEP, re.I)


def _rest(t: str, m: re.Match) -> tuple[str, str]:
    """(the note, why it isn't one) — what follows the number."""
    rest = t[m.end():]
    if not rest.strip():
        return "", ""
    if re.match(r"\s+[0-9]|[,;:–—-][0-9]", rest) or not rest[0].isspace() and rest[0] not in _LEAD:
        return "", "a number after the number"
    sep = rest.lstrip(" \t\n")[:1] in tuple(_LEAD.strip(" \t\n"))
    note = " ".join(rest.strip().lstrip(_LEAD).split())
    if not sep and re.fullmatch(r"[^\W\d_]{1,9}[.!]?", note):
        return "", "a unit it doesn't take"
    return note, ""


def mss(sec) -> str:
    sec = int(sec)
    return f"{sec // 60}:{sec % 60:02d}"


def wt(v) -> str:
    """A weight as the keeper reads it, in the knob's unit."""
    return f"{float(v):g} {unit()}"


def _note_ok(note: str) -> str:
    if len(note) > NOTE_MAX:
        return f"the note is {len(note)} characters — {NOTE_MAX} at most"
    return ""


def _shown(text: str) -> str:
    t = " ".join((text or "").split())
    return t[:40] + ("…" if len(t) > 40 else "")


def parse_hold(text: str) -> tuple[int | None, str, str]:
    """(seconds, note, "") — or (None, "", the line that refuses it). A refusal names what was typed."""
    t = (text or "").strip()
    for kind, rx in _HOLD:
        m = rx.match(t)
        if not m:
            continue
        g = m.groups()
        sec = int(g[0]) * 60 + int(g[1]) if kind == "mss" else int(g[0]) if kind == "sec" else \
            int(g[0]) * 60 + int(g[1] or g[2] or g[3] or 0)
        note, bad = _rest(t, m)
        if bad:
            break
        if not HOLD_MIN_S <= sec <= HOLD_MAX_S:
            return None, "", f"“{_shown(m.group(0))}” is outside what a hold can be here — type it as {HOLD_FORMS}"
        bad = _note_ok(note)
        if bad:
            return None, "", bad
        return sec, note, ""
    return None, "", f"“{_shown(t)}” isn't a hold I can read — type it as {HOLD_FORMS}"


def parse_weight(text: str) -> tuple[float | None, str, str]:
    """(the weight in the knob's unit, note, "") — or (None, "", the line that refuses it). A refusal names what was
    typed."""
    t = (text or "").strip()
    m = _weight_rx().match(t)
    note, bad = _rest(t, m) if m else ("", "no number")
    if bad:
        return None, "", f"“{_shown(t)}” isn't a weight I can read — type it as {weight_forms()}"
    v = float(f"{m.group(1)}.{m.group(2) or 0}")
    lo, hi = UNITS[unit()][0], UNITS[unit()][1]
    if not lo <= v <= hi:
        return None, "", f"“{_shown(m.group(0))}” is outside what a weight can be here — type it as {weight_forms()}"
    bad = _note_ok(note)
    if bad:
        return None, "", bad
    return v, note, ""


# ---- look-ups (pure: the entries in, the answer out) -------------------------------------------------------------------
def _holds(es: list[dict]) -> list[dict]:
    return [x for x in es if x["kind"] == "breath"]


def _top(xs: list[dict]) -> dict | None:
    """The largest value; on a tie, the first kept."""
    best = None
    for x in xs:
        if best is None or x["value"] > best["value"]:
            best = x
    return best


def day_longest(es: list[dict], day: str) -> dict | None:
    return _top([x for x in _holds(es) if x["day"] == day])


def best_ever(es: list[dict]) -> dict | None:
    return _top(_holds(es))


def best_days(es: list[dict], today: str, days: int = 7) -> dict | None:
    """The best hold of the last `days` days, today among them."""
    t = date.fromisoformat(today)
    first = (t - timedelta(days=days - 1)).isoformat()
    return _top([x for x in _holds(es) if first <= x["day"] <= today])


def weights(es: list[dict]) -> tuple[dict | None, dict | None]:
    """The newest weight and the one before it (by day, then by when kept)."""
    ws = sorted([x for x in es if x["kind"] == "weight"], key=lambda x: (x["day"], x["id"]))
    return (ws[-1] if ws else None), (ws[-2] if len(ws) > 1 else None)


def weight_before(es: list[dict], e: dict) -> dict | None:
    """The weight before e: the newest one on e's day or earlier (never a later day's, with the clock moved back), kept
    before it on the same day."""
    xs = [x for x in es if x["kind"] == "weight" and x["id"] != e["id"]
          and (x["day"], x["id"]) < (e["day"], e["id"])]
    return max(xs, key=lambda x: (x["day"], x["id"])) if xs else None


def ever_kept(lines: list[dict], kind: str) -> bool:
    """Any entry of this kind in the log at all, struck ones included."""
    return any("strike" not in x and x.get("kind") == kind for x in lines)


def day_label(day: str) -> str:
    try:
        d = date.fromisoformat(str(day)[:10])
    except ValueError:
        return str(day)
    return f"{d:%a} {d:%b} {d.day}"


def last_days(es: list[dict], today: str, n: int = 14) -> list[str]:
    """One plain line a day, newest first, for the phone."""
    t = date.fromisoformat(today)
    out = []
    for i in range(n):
        day = (t - timedelta(days=i)).isoformat()
        hs = [x for x in _holds(es) if x["day"] == day]
        ws = [x for x in es if x["kind"] == "weight" and x["day"] == day]
        parts = []
        if hs:
            parts.append(f"🫁 {mss(_top(hs)['value'])}" + (f" (the longest of {len(hs)})" if len(hs) > 1 else ""))
        if ws:
            parts.append(f"⚖️ {wt(ws[-1]['value'])}")
        out.append(f"{day_label(day)} — " + (" · ".join(parts) if parts else "nothing kept"))
    return out


def entry_line(e: dict) -> str:
    """One entry as the keeper reads it."""
    what = f"🫁 {mss(e['value'])}" if e["kind"] == "breath" else f"⚖️ {wt(e['value'])}"
    at = str(e.get("at") or "")[11:16]
    return f"{what} on {day_label(e['day'])}" + (f" at {at}" if at else "") + (f" — “{e['note']}”" if e.get("note") else "")


def _weekday_index(raw: str) -> int | None:
    for i, w in enumerate(WEEKDAYS):
        full = date(2024, 1, 1 + i).strftime("%A").lower()  # Jan 1, 2024 was a Monday
        if raw in (w, full):
            return i
    return None


def weigh_day() -> int | None:
    """PRACTICE_WEIGH_DAY as a weekday (0 = Monday); None when empty or not a weekday."""
    raw = str(getattr(config, "PRACTICE_WEIGH_DAY", "") or "").strip().lower()
    return _weekday_index(raw) if raw else None


def weigh_at() -> tuple[int, int] | None:
    """PRACTICE_WEIGH_AT as (hour, minute); None when empty or not HH:MM."""
    raw = str(getattr(config, "PRACTICE_WEIGH_AT", "") or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d\d)", raw)
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return int(m.group(1)), int(m.group(2))


def bad_knob() -> str:
    """A weigh-in knob that is set but can't be read, said in the bridge's window; "" when both read (or are empty)."""
    d = str(getattr(config, "PRACTICE_WEIGH_DAY", "") or "").strip()
    t = str(getattr(config, "PRACTICE_WEIGH_AT", "") or "").strip()
    if d and weigh_day() is None:
        return f"PRACTICE_WEIGH_DAY {d!r} isn't a weekday (mon, or monday) — no weigh-in line"
    if t and weigh_at() is None:
        return f"PRACTICE_WEIGH_AT {t!r} isn't a time (08:00) — no weigh-in line"
    return ""
