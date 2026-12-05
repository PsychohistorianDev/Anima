"""The alert desk (ALERTS_ON) — an alert from the keeper's chart alerts reaches the house through a Telegram channel, and
the friend writes a short reading.

The keeper's chart-alert service posts a message, by webhook and as a bot of its own, into one PRIVATE Telegram
channel; the house's own bot is an administrator there, so the bridge is handed every post as a `channel_post` update.
The post's last line is a machine line, strict ASCII:

    #ga1 kind=BRK sym=NASDAQ:ABCD px=12.34 tf=30 t=1796400000 v=1 test=0

(kind: one token, or several joined by commas, or TEST; sym: EXCHANGE:TICKER; px the price; tf the chart's minutes;
t the bar's time in seconds UTC, may be missing; v the script's version; test 1 for a try-out; unknown tokens are let
be). The lines before it are words for the keeper's eye. For a name the friend knows, the friend writes a SHORT
reading — the case for, the case against, their own view — as an engine turn in the open visit, and the reply goes to
the keeper's phone as the friend's message. The keeper decides; the friend argues; nobody advises. The engine's own
lines go into the channel, as replies to the alert's post, and carry nothing of the book.

Everything of the alert is outside text: cleaned as the desk cleans the analyst's pages (bookdesk.clean_note, _plain),
shown to the friend only inside its box (│), never read for instructions. The parsing of the machine line is strict and
total: a line that starts "#ga1 " and fails any test is an alert that could not be read — said in the channel, nothing
else.

The journal: memory/portfolio/alerts.jsonl, one line per event, appended under the book's lock the way the desk's
journal is (bookdesk._append): "alert" (when it reached Telegram and the house, the parsed fields, the cleaned words,
the message id), "decision" (a reading or not, and why), "reading" (the friend's words, whole), "said" (what went to the
phone or the channel), "failed" (what tripped, in words). /alerts off writes alerts_paused.json beside it; /alerts on
takes it away. With PORTFOLIO_EXPORT on, each day's alerts are copied to alerts/YYYY-MM-DD.txt in the export folder.

ALERTS_HOURS_NY is a window in New York time (for US markets), worked out by hand (no zoneinfo — Windows may have no
time-zone data): US Eastern is UTC−5, and UTC−4 from the second Sunday of March 02:00 local to the first Sunday of
November 02:00 local. "" — no New York window.
"""
from __future__ import annotations

import json
import math
import os
import re
import stat
import time
from datetime import date, datetime, timedelta

import config
import portfolio as pf

JOURNAL = "alerts.jsonl"
PAUSED = "alerts_paused.json"

# the words the keeper reads in the channel ({friend}: the friend's name)
COMING = "(a reading is on its way — in your chat with {friend})"
NO_READING = "(no reading — {why})"
UNREADABLE = "(the house could not read this alert's last line — no reading)"
TRIPPED = "(no reading — the house tripped on it)"
TEST_TAIL = " (test)"
WHY = {
    "guest": "a guest is at the desk",
    "paused": "the alerts are paused (/alerts on)",
    "late": "it reached the house {n} minutes late",
    "unknown": "{friend} has nothing on {ticker}",
    "hours": "outside the reading hours",
    "quiet": "{friend} read {ticker} {n} minutes ago",
    "ceiling": "today's {n} readings are used",
    "hold": "your quiet is on",  # the keeper's /quiet
    "playing": "a game or a trip is running",  # the game guard, an open game, a trip
    "ceiling_test": "today's {n} test readings are used",  # TEST alerts' own ceiling
}
# the view a guest's requests get of an alert turn (ALERTS_GUEST_SCRUB): the stored history is never changed
VEIL_BELL = "(an alert's bell was here — set aside while a guest is seated, as the book's answers are)"
VEIL_TOOL = "(set aside while a guest is seated)"
VEIL_READING = "(your reading on an alert was here — set aside while a guest is seated)"
ENDED = "the turn ended without a reading"
BAR_FAR_S = 86400  # a bar time further than this from the taking is treated as absent
US_EXCHANGES = ("NYSE", "NASDAQ", "AMEX", "ARCA", "BATS", "CBOE")  # their tickers are the book's as written
SUFFIXES = {"TASE": ".TA"}  # an exchange whose names the book writes with a suffix (portfolio.SUFFIX knows .TA)
READ_FOR = ("held", "watched", "research", "pool")


def _friend() -> str:
    try:
        import chat
        return chat.friend_name()
    except Exception:  # noqa: BLE001
        return "the friend"


def _keeper() -> str:
    return str(getattr(config, "USER_NAME", "") or "").strip() or "the keeper"


def coming() -> str:
    return COMING.format(friend=_friend())


def now() -> datetime:
    """The clock (a test sets its own)."""
    return datetime.now()


_SAID_ONCE: set = set()


def _log_once(key: str, line: str) -> None:
    if key in _SAID_ONCE:
        return
    _SAID_ONCE.add(key)
    try:
        pf._log(line)
    except Exception:  # noqa: BLE001
        pass


def on() -> bool:
    """The knob on and the book on. (With the book off the alert desk does nothing — said once in the book's log.)"""
    if not getattr(config, "ALERTS_ON", False):
        return False
    if not getattr(config, "PORTFOLIO_ON", False):
        _log_once("book-off", "the alert desk is on but the book is off (PORTFOLIO_ON) — the alert desk does nothing")
        return False
    return True


def channel_id() -> int:
    """ALERTS_CHANNEL_ID as a whole number; 0 (nothing taken) when it isn't one."""
    v = getattr(config, "ALERTS_CHANNEL_ID", 0)
    if isinstance(v, bool):
        return 0
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def wants_posts() -> bool:
    """The bridge asks Telegram for channel posts too: the desk on and a channel set."""
    return on() and channel_id() != 0


def _int_knob(name: str, default: int, lo: int = 0) -> int:
    v = getattr(config, name, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return default
    try:
        v = int(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return v if v >= lo else default


def read_for() -> tuple:
    raw = getattr(config, "ALERTS_READ_FOR", READ_FOR)
    if isinstance(raw, str):
        raw = [x for x in re.split(r"[,\s]+", raw) if x]
    try:
        return tuple(str(x).strip().lower() for x in raw if str(x).strip().lower() in READ_FOR)
    except TypeError:
        return ()


# ---- the machine line ------------------------------------------------------------------------------------------------
_KIND = re.compile(r"[A-Za-z0-9_]{1,12}(?:,[A-Za-z0-9_]{1,12})*", re.ASCII)
_SYM = re.compile(r"[A-Z0-9._]{1,12}:[A-Z0-9._!-]{1,20}", re.ASCII)
_PX = re.compile(r"\d{1,12}(?:\.\d{1,12})?|\.\d{1,12}", re.ASCII)
_TF = re.compile(r"\d{1,4}", re.ASCII)
_T = re.compile(r"\d{1,12}", re.ASCII)
_V = re.compile(r"[0-9A-Za-z._-]{1,20}", re.ASCII)
_LINE_END = re.compile(r"[\r\n  \x85\x0b\x0c]+")


def split_post(text: str) -> tuple[str, str]:
    """(the words before the last line, the last line) — trailing blank lines and spaces left off."""
    t = str(text or "").rstrip()
    lines = _LINE_END.split(t)
    return "\n".join(lines[:-1]), (lines[-1] if lines else "")


def parse(text: str) -> dict | None:
    """The post's machine line read: None — no "#ga1 " last line (not an alert: dropped silently); {"bad": why} — it
    starts "#ga1 " and fails; else the fields {"kind", "kinds", "sym", "px", "px_said", "tf", "t", "v", "test", "line",
    "eye_raw"}. Unknown tokens are let be; a known one given twice, or out of its form, fails the line."""
    eye, last = split_post(text)
    if not last.startswith("#ga1 "):
        return None
    got: dict = {}
    for tok in last[5:].split():
        if "=" not in tok:
            return {"bad": "a word that is not a token", "line": last}  # "sym=NYSE:HA SI" is never read as HA
        k, v = tok.split("=", 1)
        if k not in ("kind", "sym", "px", "tf", "t", "v", "test"):
            continue
        if k in got:
            return {"bad": f"{k} given twice", "line": last}
        got[k] = v
    for k in ("kind", "sym", "px", "tf"):
        if k not in got:
            return {"bad": f"no {k}", "line": last}
    kind = got["kind"]
    if len(kind) > 40 or not _KIND.fullmatch(kind) or ("TEST" in kind.split(",") and kind != "TEST"):
        return {"bad": "kind", "line": last}
    if not _SYM.fullmatch(got["sym"]):
        return {"bad": "sym", "line": last}
    if not _PX.fullmatch(got["px"]):
        return {"bad": "px", "line": last}
    px = float(got["px"])
    if not (math.isfinite(px) and px > 0):
        return {"bad": "px", "line": last}
    if not _TF.fullmatch(got["tf"]) or not 1 <= int(got["tf"]) <= 1440:
        return {"bad": "tf", "line": last}
    t = None
    if "t" in got:
        if not _T.fullmatch(got["t"]):
            return {"bad": "t", "line": last}
        t = int(got["t"])
    if "v" in got and not _V.fullmatch(got["v"]):
        return {"bad": "v", "line": last}
    test = got.get("test", "0")
    if test not in ("0", "1"):
        return {"bad": "test", "line": last}
    kinds = list(dict.fromkeys(kind.split(","))) if kind != "TEST" else ["TEST"]
    return {"kind": kind, "kinds": kinds, "sym": got["sym"], "px": px, "px_said": got["px"], "tf": int(got["tf"]),
            "t": t, "v": got.get("v", ""), "test": test == "1" or kind == "TEST", "line": last, "eye_raw": eye}


def clean_eye(raw: str) -> str:
    """The words for the keeper's eye, cleaned exactly as the desk cleans outside text, at most ALERTS_EYE_CHARS."""
    import bookdesk
    cap = _int_knob("ALERTS_EYE_CHARS", 300, 1)
    return bookdesk._plain(bookdesk.clean_note(bookdesk._plain(str(raw or "")), cap))


def clean_line(raw: str) -> str:
    """A machine line kept in the journal (and shown in the copies): cleaned the same way, on one line."""
    import bookdesk
    return " ".join(bookdesk._plain(bookdesk.clean_note(bookdesk._plain(str(raw or "")), 300)).split())


def _suffixes() -> dict:
    """SUFFIXES and ALERTS_EXCHANGES ({"EXCHANGE": ".SFX"} — "" for an exchange whose tickers the book writes as is)."""
    out = dict(SUFFIXES)
    raw = getattr(config, "ALERTS_EXCHANGES", {}) or {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if isinstance(k, str) and isinstance(v, str) and re.fullmatch(r"[A-Z0-9._]{1,12}", k) \
                    and re.fullmatch(r"(?:\.[A-Z]{1,4})?", v):
                out[k] = v
    return out


def book_symbol(sym: str) -> str:
    """The alert's EXCHANGE:TICKER as the book writes it: a US exchange — the ticker as is; an exchange with a suffix
    (TASE — .TA; more in ALERTS_EXCHANGES) — the ticker and its suffix; anything else (crypto, forex, an index, a
    future) — "" (not a book name)."""
    ex, _, tk = str(sym or "").partition(":")
    if not tk:
        return ""
    if ex in US_EXCHANGES:
        return tk
    sfx = _suffixes()
    if ex in sfx:
        return tk if not sfx[ex] or tk.endswith(sfx[ex]) else tk + sfx[ex]  # ABCD.TA is ABCD.TA, never ABCD.TA.TA
    return ""


def _forms(ticker: str) -> list[str]:
    """A ticker and its other spelling: a chart service may write ABCD.B where the book (Yahoo) writes ABCD-B — and
    back. An exchange's own suffix (.TA) is never changed."""
    t = str(ticker or "")
    out = [t]
    base, ta = (t[:-3], ".TA") if t.upper().endswith(".TA") else (t, "")
    for a, b in ((".", "-"), ("-", ".")):
        if a in base:
            out.append(base.replace(a, b) + ta)
    return list(dict.fromkeys(out))


def kinds_words(a: dict) -> str:
    """The kinds in words: ALERTS_KIND_WORDS ({"BRK": "a breakout", …}); a kind with no words is shown as its token;
    TEST is "a test"."""
    if a.get("kind") == "TEST":
        return "a test"
    words = getattr(config, "ALERTS_KIND_WORDS", {}) or {}
    words = words if isinstance(words, dict) else {}
    out = []
    for k in a.get("kinds") or []:
        w = words.get(k)
        out.append(" ".join(str(w).split()) if isinstance(w, str) and w.strip() else str(k))
    return " + ".join(out)


# ---- New York time, by hand ------------------------------------------------------------------------------------------
def _nth_sunday(y: int, m: int, n: int) -> date:
    d = date(y, m, 1)
    first = d + timedelta(days=(6 - d.weekday()) % 7)
    return first + timedelta(days=7 * (n - 1))


def ny_time(ts: float) -> datetime:
    """New York's wall clock for an epoch second (a naive datetime). UTC−5; UTC−4 from the second Sunday of March 02:00
    local (07:00 UTC) to the first Sunday of November 02:00 local (06:00 UTC)."""
    u = datetime(1970, 1, 1) + timedelta(seconds=float(ts))
    s = _nth_sunday(u.year, 3, 2)
    e = _nth_sunday(u.year, 11, 1)
    start = datetime(s.year, s.month, s.day, 7, 0)
    end = datetime(e.year, e.month, e.day, 6, 0)
    return u + timedelta(hours=-4 if start <= u < end else -5)


_DAYNAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def _days() -> set | None:
    """ALERTS_DAYS as weekday numbers (0 Monday), New York's: "mon-fri", "mon, wed, fri", "sun-thu"; "" or "all" —
    every day; None when it isn't days."""
    raw = str(getattr(config, "ALERTS_DAYS", "") or "").strip().lower()
    if raw in ("", "all", "every day", "daily"):
        return set(range(7))
    out: set = set()
    for part in [p.strip() for p in raw.split(",") if p.strip()]:
        a, dash, b = part.partition("-")
        a, b = a.strip()[:3], b.strip()[:3]
        if a not in _DAYNAMES or (b and b not in _DAYNAMES) or (dash and not b):  # "mon-" is no range
            return None
        i, j = _DAYNAMES.index(a), _DAYNAMES.index(b) if b else _DAYNAMES.index(a)
        k = i
        while True:
            out.add(k)
            if k == j:
                break
            k = (k + 1) % 7
    return out or None


_HOURS = re.compile(r"\s*([01]\d|2[0-3]):([0-5]\d)\s*-\s*([01]\d|2[0-3]|24):([0-5]\d)\s*")


def _hours() -> tuple[int, int] | None | bool:
    """ALERTS_HOURS_NY as minutes of the day (start, end), the end not counted; True — "" or absent: no New York window
    (the whole day); None when it isn't hours."""
    raw = getattr(config, "ALERTS_HOURS_NY", "")
    if raw is None or str(raw).strip() == "":
        return True
    m = _HOURS.fullmatch(str(raw))
    if not m:
        return None
    a, b = int(m.group(1)) * 60 + int(m.group(2)), int(m.group(3)) * 60 + int(m.group(4))
    if b > 24 * 60 or a == b:
        return None
    return a, b


def _local_hours() -> tuple[int, int] | None | bool:
    """ALERTS_HOURS_LOCAL by this computer's clock: (start, end) in minutes; True when there is no local limit ("" or
    absent); None when it isn't hours."""
    raw = getattr(config, "ALERTS_HOURS_LOCAL", "")
    if raw is None or str(raw).strip() == "":
        return True
    m = _HOURS.fullmatch(str(raw))
    if not m:
        return None
    a, b = int(m.group(1)) * 60 + int(m.group(2)), int(m.group(3)) * 60 + int(m.group(4))
    if b > 24 * 60 or a == b:
        return None
    return a, b


def in_local_hours(ts: float) -> bool:
    w = _local_hours()
    if w is True:
        return True
    if w is None:
        _log_once("local-knob", "ALERTS_HOURS_LOCAL isn't hours — no alert is read until it is")
        return False
    t = datetime.fromtimestamp(float(ts))
    mins = t.hour * 60 + t.minute
    a, b = w
    return a <= mins < b if a < b else (mins >= a or mins < b)


def in_hours(ts: float) -> bool:
    """Inside the New York window on its days AND inside the local window (both needed for a reading)."""
    return _in_ny_hours(ts) and in_local_hours(ts)


def _in_ny_hours(ts: float) -> bool:
    days, hrs = _days(), _hours()
    if days is None or hrs is None:
        _log_once("hours-knob", "ALERTS_HOURS_NY or ALERTS_DAYS isn't hours and days — no alert is read until it is")
        return False
    t = ny_time(ts)
    if hrs is True:
        return t.weekday() in days
    mins = t.hour * 60 + t.minute
    a, b = hrs
    if a < b:
        return t.weekday() in days and a <= mins < b
    # past midnight: the evening part on its own day, the morning part on the day before's
    if mins >= a:
        return t.weekday() in days
    return mins < b and (t.weekday() - 1) % 7 in days


# ---- the journal -----------------------------------------------------------------------------------------------------
_CACHE: dict = {"sig": None, "list": [], "last_t": 0.0}  # the journal as last read or written by this process
_TORN = [False]  # a line that did not parse was said once in the console


def _sig():
    try:
        st = os.stat(pf.folder() / JOURNAL)
        return (st.st_size, st.st_mtime_ns, getattr(st, "st_ino", 0))
    except OSError:
        return None


def _t_of(x) -> float:
    v = x.get("t")
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0.0


def entries() -> list[dict]:
    """The journal's lines, read tolerantly (a torn or unreadable line is skipped and said once in the console) and
    again only when the file changed under this process. Never raises."""
    try:
        sig = _sig()
        if sig is not None and sig == _CACHE["sig"]:
            return list(_CACHE["list"])
        out, torn = [], 0
        try:
            raw = (pf.folder() / JOURNAL).read_bytes()
        except OSError:
            raw = b""
        for line in raw.split(b"\n"):
            if not line.strip():
                continue
            try:
                e = json.loads(line.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                torn += 1
                continue
            if isinstance(e, dict):
                out.append(e)
            else:
                torn += 1
        if torn and not _TORN[0]:
            _TORN[0] = True
            try:
                print(f"  (the alert desk: {torn} line(s) of its journal could not be read — skipped)", flush=True)
            except Exception:  # noqa: BLE001
                pass
        _CACHE.update(sig=sig, list=out, last_t=max((_t_of(x) for x in out), default=0.0))
        return list(out)
    except Exception:  # noqa: BLE001
        return []


def _append(e: dict) -> bool:
    """One line added under the book's lock (an append — nothing before it rewritten). As the desk's journal: a line's t
    is made later than every line before it, so two lines in one tick of a coarse clock stay in their order. The file is
    read only when another hand changed it since this process last read or wrote it."""
    try:
        with pf._locked():
            if _sig() != _CACHE["sig"] or _CACHE["sig"] is None:
                entries()
            if isinstance(e.get("t"), (int, float)) and not isinstance(e.get("t"), bool):
                if e["t"] <= _CACHE["last_t"]:
                    e["t"] = _CACHE["last_t"] + 0.001
            pf.folder().mkdir(parents=True, exist_ok=True)
            old = _sig()
            fresh = old == _CACHE["sig"]
            data = (json.dumps(e, ensure_ascii=False) + "\n").encode("utf-8")
            if old is not None and old[0] > 0:  # a torn tail (no newline): the new line never glued to it
                with open(pf.folder() / JOURNAL, "rb") as fh:
                    fh.seek(-1, os.SEEK_END)
                    if fh.read(1) != b"\n":
                        data = b"\n" + data
            with open(pf.folder() / JOURNAL, "ab") as f:
                f.write(data)
            new = _sig()
            if fresh and old is not None and new is not None and new[0] == old[0] + len(data):
                _CACHE["list"].append(e)
                _CACHE["last_t"] = max(_CACHE["last_t"], _t_of(e))
                _CACHE["sig"] = new
            elif fresh and old is None and new is not None and new[0] == len(data):
                _CACHE["list"].append(e)
                _CACHE["last_t"] = max(_CACHE["last_t"], _t_of(e))
                _CACHE["sig"] = new
            else:
                _CACHE["sig"] = None  # another hand wrote too, or it isn't what was meant: read from disk next
        _copy(str(e.get("day") or ""))
        return True
    except (pf.BookBusy, OSError):
        return False


def note(etype: str, aid: str, day: str, **fields) -> bool:
    """One event. "t" orders the lines (made later than every line before it); "wall" is the clock as it was."""
    w = time.time()
    return _append(dict({"type": etype, "id": aid, "day": day, "t": w, "wall": w}, **fields))


def _wall(e: dict) -> float:
    try:
        return float(e.get("wall") if e.get("wall") is not None else e.get("t") or 0)
    except (TypeError, ValueError):
        return 0.0


def alert_id(chat: int, mid) -> str:
    return f"{int(chat)}:{int(mid or 0)}"


def taken_before(aid: str, a: dict, es: list | None = None) -> bool:
    """The same alert again: the same Telegram message, or the same name, kind and bar time."""
    for e in (es if es is not None else entries()):
        if e.get("type") != "alert":
            continue
        if e.get("id") == aid:
            return True
        if (a.get("t") is not None and e.get("t_bar") == a.get("t") and e.get("sym") == a.get("sym")
                and e.get("kind") == a.get("kind")):
            return True
    return False


def paused() -> bool:
    try:
        return os.path.lexists(pf.folder() / PAUSED)
    except OSError:
        return False


def set_paused(yes: bool) -> bool:
    try:
        with pf._locked():
            if yes:
                return pf._write(PAUSED, {"since": datetime.now().isoformat(timespec="seconds")})
            try:
                (pf.folder() / PAUSED).unlink()
            except FileNotFoundError:
                pass
            return True
    except (pf.BookBusy, OSError):
        return False


def _readings(es: list | None = None) -> list[dict]:
    """The readings that happened: a "reading" line, the friend's own words."""
    return [e for e in (es if es is not None else entries()) if e.get("type") == "reading"]


def readings_today(day: str, test: bool = False, es: list | None = None) -> int:
    """The friend's readings on that day — real ones, or (test=True) a TEST alert's, which never count among the real."""
    return sum(1 for e in _readings(es) if bool(e.get("test")) == test and e.get("day") == day)


def last_read_of(ticker: str, test: bool = False, es: list | None = None) -> float | None:
    names = {x.upper() for x in _forms(ticker)}
    ts = [_wall(e) for e in _readings(es) if bool(e.get("test")) == test and str(e.get("book") or "").upper() in names]
    return max(ts) if ts else None


# ---- what the friend knows of a name ------------------------------------------------------------------------------------
def _held() -> set:
    try:
        rp = pf.replay(pf.load(pf.open_book())["records"])
        return {s.upper() for s, h in rp["positions"].items() if h["qty"] > 1e-9}
    except pf.BookUnreadable:
        return set()


def _watched(ticker: str) -> bool:
    try:
        import bookwatch
        return bookwatch.on() and bookwatch.entry(ticker) is not None
    except Exception:  # noqa: BLE001
        return False


def resolve(ticker: str) -> str:
    """The spelling the book uses for a ticker (ABCD.B ↔ ABCD-B): the held or watched one when either is, else the
    ticker as given."""
    if not ticker:
        return ticker
    held = _held()
    for f in _forms(ticker):
        if f.upper() in held or _watched(f):
            return f
    return ticker


def research_for(ticker: str) -> dict | None:
    """The analyst's research page for a name, by the desk's own file tests (a regular *.md file directly in research\\
    with a plain name — never history\\ — settled, not binary) written within ALERTS_RESEARCH_DAYS; its name by line 1
    or the file's name, case-blind. {"text" (cleaned, at most ALERTS_PAGE_CHARS), "written" (a datetime), "file"}."""
    import bookdesk
    if not bookdesk.analyst_on() or not ticker:
        return None
    d = bookdesk._analyst_dir()
    if d is None:
        return None
    fresh = _int_knob("ALERTS_RESEARCH_DAYS", 30, 0) * 86400.0
    cap = _int_knob("ALERTS_PAGE_CHARS", 2500, 1)
    try:
        cands = []
        for q in (d / "research").iterdir():
            if not bookdesk._RESEARCH_FILE.fullmatch(q.name):
                continue
            try:
                st = os.lstat(q)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                cands.append((st.st_mtime, q.name, q))
        for _mt, _nm, q in sorted(cands, reverse=True):
            got = bookdesk._page(q, fresh, cap, True)
            if got is None:
                continue
            if bookdesk._research_symbol(got[0], q.name).upper() not in {x.upper() for x in _forms(ticker)}:
                continue
            return {"text": got[0], "written": datetime.fromtimestamp(got[1].st_mtime), "file": q.name}
    except OSError:
        return None
    return None


def _lead(ticker: str):
    # case-sensitive, and the ticker must stand as a listing's name — followed by ":", "(", a dash or the line's end:
    # the ticker "A" never matches "A quiet day…", nor "ON", "ALL", "NOW", "IT" the English words
    forms = _forms(ticker)
    for sfx in set(_suffixes().values()):  # a suffixed name as the pool may write it, bare: ABCD for ABCD.TA
        if sfx and str(ticker or "").endswith(sfx) and len(ticker) > len(sfx):
            forms = forms + [ticker[:-len(sfx)]]
    return re.compile(rf"\s*(?:[-*•]\s+)?(?:{'|'.join(re.escape(f) for f in forms)})(?=\s*(?:[:(—–|]|-\s|$))")


def pool_for(ticker: str) -> dict | None:
    """The name's own lines in the newest dated pool page (pool\\YYYY-MM-DD.md, by the desk's tests, at most
    ALERTS_POOL_DAYS old, not dated after today; never pool.json): the lines that begin with the ticker.
    {"lines", "written", "file"} or None."""
    import bookdesk
    if not bookdesk.analyst_on() or not ticker:
        return None
    d = bookdesk._analyst_dir()
    if d is None:
        return None
    fresh = _int_knob("ALERTS_POOL_DAYS", 5, 0) * 86400.0
    today = now().date().isoformat()
    try:
        cands = sorted((q for q in (d / "pool").iterdir() if bookdesk._NOTE_NAME.fullmatch(q.name) and q.name[:10] <= today),
                       key=lambda q: q.name, reverse=True)
        for q in cands:
            got = bookdesk._page(q, fresh, bookdesk._page_cap("PORTFOLIO_POOL_CHARS"), True)
            if got is None:
                continue
            lead = _lead(ticker)
            lines = [x for x in got[0].split("\n") if lead.match(x)]
            if not lines:
                return None
            return {"lines": lines, "written": datetime.fromtimestamp(got[1].st_mtime), "file": q.name}
    except OSError:
        return None
    return None


def known(ticker: str) -> str:
    """How the friend knows the name, by ALERTS_READ_FOR in its order: "held", "watched", "research", "pool" — "" none."""
    if not ticker:
        return ""
    ticker = resolve(ticker)
    for how in read_for():
        if how == "held" and ticker.upper() in _held():
            return how
        if how == "watched" and _watched(ticker):
            return how
        if how == "research" and research_for(ticker) is not None:
            return how
        if how == "pool" and pool_for(ticker) is not None:
            return how
    return ""


# ---- a reading or not ------------------------------------------------------------------------------------------------
def decide(a: dict, posted: float, taken: float, guest: bool, night: bool = False, hold: bool = False,
           playing: bool = False, es: list | None = None) -> tuple[str, str]:
    """("", how the friend knows it) — a reading; else (why, the line's words). The first that applies: a guest, paused,
    late, a name not known, outside the hours (night — the house's quiet hours — is "hours" too), the keeper's /quiet, a
    game or a trip, the same name read lately, the day's ceiling. The ceiling and the name's quiet count the readings
    that happened; a TEST alert's count among TEST alerts only (their own quiet, their own ceiling). es: the journal,
    read once by the caller."""
    es = es if es is not None else entries()
    book = book_symbol(a["sym"])
    name = resolve(book) if book else ""
    ticker = name or a["sym"].partition(":")[2]
    if guest:
        return "guest", WHY["guest"]
    if paused():
        return "paused", WHY["paused"]
    late = _int_knob("ALERTS_LATE_MIN", 10, 0)
    if taken - float(posted or 0) > late * 60:
        n = int((taken - float(posted or 0)) // 60)
        return "late", WHY["late"].format(n=n) if n != 1 else "it reached the house 1 minute late"
    how = known(name)
    if not how:
        return "unknown", WHY["unknown"].format(friend=_friend(), ticker=ticker)
    if night or not in_hours(taken):
        return "hours", WHY["hours"]
    if hold:
        return "hold", WHY["hold"]
    if playing:
        return "playing", WHY["playing"]
    test = bool(a.get("test"))
    last = last_read_of(ticker, test, es)
    quiet = _int_knob("ALERTS_NAME_QUIET_MIN", 30, 0)
    if last is not None and 0 <= taken - last < quiet * 60:
        n = max(1, int((taken - last) // 60))
        return "quiet", (WHY["quiet"].format(friend=_friend(), ticker=ticker, n=n) if n != 1
                         else f"{_friend()} read {ticker} 1 minute ago")
    cap = _int_knob("ALERTS_READ_MAX_DAY", 6, 0)
    if readings_today(now().date().isoformat(), test, es) >= cap:
        if test:
            return "ceiling", (WHY["ceiling_test"].format(n=cap) if cap != 1 else "today's 1 test reading is used")
        return "ceiling", (WHY["ceiling"].format(n=cap) if cap != 1 else "today's 1 reading is used")
    return "", how


def channel_line(why_words: str, test: bool) -> str:
    return (coming() if not why_words else NO_READING.format(why=why_words)) + (TEST_TAIL if test else "")


# ---- the bell --------------------------------------------------------------------------------------------------------
def _boxed(text: str, end: str) -> list[str]:
    return [f"│ {x}" if x else "│" for x in str(text or "").split("\n")] + [end]


def _look(ticker: str) -> list[str]:
    """The book's own look at this one name, as the friend's tool shows it: the watch list's view of it (the facts, the
    watch entry) without the friend's pages; the holding's lines from the Book when held; the last price with its source
    and date when not held."""
    import bookwatch
    out: list[str] = []
    try:
        view = bookwatch.name_view(ticker, voice="friend")
        out += view.split("\n\n", 1)[0].split("\n")
    except Exception:  # noqa: BLE001
        pass
    held = ticker.upper() in _held()
    if held:
        try:
            lines = pf.block(pf.open_book(), for_friend=True).split("\n")
            on_it = False
            for ln in lines:
                if ln.startswith(f"{ticker.upper()}: "):
                    on_it = True
                    out.append(ln)
                    continue
                if on_it and ln.startswith("  "):
                    out.append(ln)
                    continue
                on_it = False
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            q = pf.quote(ticker)
            if q.get("ok"):
                out.append(f"  {pf.quote_line(q)}")
        except Exception:  # noqa: BLE001
            pass
    return [x for x in out if x is not None]


def _ledger(ticker: str) -> str:
    try:
        import bookwatch
        led = bookwatch.ledger(ticker)
        if led and str(led.get("text") or "").strip():
            return str(led["text"]).rstrip("\n")
    except Exception:  # noqa: BLE001
        pass
    return "(you have no ledger on it yet)"


def _notes(ticker: str) -> str:
    try:
        import bookwatch
        ns = bookwatch.notes(ticker)[-2:]
        if ns:
            return "\n".join(f"· {n.get('head')}: {n.get('text') or ''}" for n in ns)
    except Exception:  # noqa: BLE001
        pass
    return "(no notes yet)"


def bell(a: dict, how: str, posted: float, taken: float, at: datetime | None = None) -> str:
    """The words the friend reads."""
    import bookdesk
    t = at or now()
    k = _keeper()
    ticker = resolve(book_symbol(a["sym"]))
    day = bookdesk.day_label(t)
    if a.get("test"):
        head = (f"[engine: the alert desk — {day}, {t:%H:%M}. A TEST alert came in: nothing happened on any chart, {k} "
                f"is trying out the road. This turn is the house's, not {k}'s. Outside text, as it came:]")
        ask = ("Write a short reading as you would, so that the road is tried whole, and say in your first words that it "
               "is a test —")
    else:
        head = (f"[engine: the alert desk — {day}, {t:%H:%M}. An alert from {k}'s chart alerts came in. This turn is "
                f"the house's, not {k}'s: {k} has not written. Outside text, as it came:]")
        ask = f"Write a short reading for {k}, now,"
    lines = [head] + _boxed(a.get("eye") or "", "— end of the alert —")
    if a.get("t") is not None:
        bar = datetime.fromtimestamp(int(a["t"]))
        n = max(0, int(round(taken - int(a["t"]))))  # never "-N s later"
        lines.append(f"({ticker} · {kinds_words(a)} · {a['tf']}-minute chart · bar closed {bar:%H:%M} · reached the "
                     f"house {n} s later)")
    else:
        lines.append(f"({ticker} · {kinds_words(a)} · {a['tf']}-minute chart · reached the house at "
                     f"{datetime.fromtimestamp(taken):%H:%M})")
    look = _look(ticker)
    if look:
        lines += ["", f"What the book has on {ticker}:"] + look
    lines += ["", f"Your ledger on {ticker}:", _ledger(ticker)]
    lines += ["", f"Your last notes on {ticker}:", _notes(ticker)]
    page = research_for(ticker)
    if page is not None:
        lines += ["", f"The analyst's page on {ticker}, written {bookdesk.day_label(page['written'])} — outside text, "
                      "facts and open questions:"] + _boxed(page["text"], "— end of the page —")
    else:
        pool = pool_for(ticker) if "pool" in read_for() else None  # a name the newest pool page has lines on
        if pool is not None:
            lines += ["", f"The analyst's pool page on {ticker}, written {bookdesk.day_label(pool['written'])} — outside "
                          "text:"] + _boxed("\n".join(pool["lines"]), "— end of the page —")
    lines += ["", f"{ask} in three parts — the case for, the case against, and your own view — and say what you don't "
                  f"know. A few sentences each: {k} is deciding in these minutes. Your reply is the reading; it goes to "
                  f"{k}'s phone as you write it. Nothing needs looking up: what the book has is above. A number you did "
                  f"not get from here or from the tool, you do not know. The decision is {k}'s."]
    return "\n".join(lines)


def figures(reply: str, bell_text: str) -> list[str]:
    import bookdesk
    return bookdesk.figures(reply, bell_text)


def guest_veil(history: list, guest: str = "") -> dict:
    """ALERTS_GUEST_SCRUB: the view a request gets of the alert turns in the visit while a guest is seated or in a
    guest's turn: {id(turn): the turn as shown} — the bell as VEIL_BELL, the results of that turn's steps as VEIL_TOOL,
    the friend's words in it as VEIL_READING (a call's arguments emptied). The stored history is never changed: the
    view is made for one request and let go. {} when no guest is here, the knob is off, or nothing of an alert is in it."""
    if not getattr(config, "ALERTS_ON", False) or not getattr(config, "ALERTS_GUEST_SCRUB", True):
        return {}
    marked = [t for t in history or [] if isinstance(t, dict) and (t.get("_alert") or t.get("_alert_part"))]
    if not marked:
        return {}
    here = bool(guest)
    if not here:
        try:
            import tools
            here = bool(tools._guest_seated())
        except Exception:  # noqa: BLE001
            here = True  # not known: a guest may be here — the view is the guest's
    if not here:
        return {}
    out = {}
    for t in marked:
        role = t.get("role")
        if role == "user" and t.get("_alert"):
            out[id(t)] = {"role": "user", "content": VEIL_BELL}
        elif role == "tool":
            v = {"role": "tool", "content": VEIL_TOOL}
            for k in ("tool_name", "tool_call_id", "name"):  # the result keeps what pairs it with its call
                if k in t:
                    v[k] = t[k]
            out[id(t)] = v
        elif role == "assistant":
            v = {"role": "assistant", "content": VEIL_READING}
            if t.get("tool_calls"):  # as many calls, their ids and names kept, the arguments emptied
                v["tool_calls"] = [dict({k: x for k, x in c.items() if k != "function"},
                                        function={"name": str(c["function"].get("name") or ""), "arguments": {}})
                                   for c in t["tool_calls"]]
            out[id(t)] = v
        else:
            out[id(t)] = {"role": role or "user", "content": VEIL_TOOL}
    return out


# ---- /alerts ---------------------------------------------------------------------------------------------------------
def _decided_words(aid: str, es: list[dict]) -> str:
    ds = [e for e in es if e.get("id") == aid and e.get("type") in ("decision", "failed", "reading")]
    if any(e.get("type") == "reading" for e in ds):
        return "the reading went to your chat"
    f = next((e for e in reversed(ds) if e.get("type") == "failed"), None)
    if f is not None:
        return "the house tripped on it" if f.get("tripped") else ENDED
    d = next((e for e in reversed(ds) if e.get("type") == "decision"), None)
    if d is None:
        return "waiting for its turn"
    if d.get("read"):
        return "a reading"
    return f"no reading — {d.get('said') or 'not read'}"


def status() -> str:
    """/alerts. Never raises: a fault is one plain line."""
    try:
        return _status()
    except Exception as e:  # noqa: BLE001
        try:
            print(f"  (the alert desk: /alerts — {type(e).__name__}: {e})", flush=True)
        except Exception:  # noqa: BLE001
            pass
        return "(/alerts: the house tripped on it — try again in a moment)"


def _status() -> str:
    t = now()
    day = t.date().isoformat()
    es = entries()
    hrs = str(getattr(config, "ALERTS_HOURS_NY", "") or "").strip()
    days = str(getattr(config, "ALERTS_DAYS", "") or "").strip()
    cap = _int_knob("ALERTS_READ_MAX_DAY", 6, 0)
    local = str(getattr(config, "ALERTS_HOURS_LOCAL", "") or "").strip()
    lines = ["the alert desk is paused — /alerts on to read again" if paused() else "the alert desk is on",
             (f"reading hours: {hrs} New York time, {days or 'every day'}" if hrs
              else f"reading hours: any time, {days} (New York's days)" if days.lower() not in ("", "all") else
              "reading hours: any time")]
    if local:
        lines.append(f"and only {local} by this computer's clock")
    lines.append(f"today: {readings_today(day, es=es)} of {cap} readings used")
    alerts = [e for e in es if e.get("type") == "alert"][-5:]
    if not alerts:
        lines.append("no alerts yet")
        return "\n".join(lines)
    lines.append("the last alerts:" if len(alerts) < 5 else "the last five alerts:")
    import bookdesk
    for e in alerts:
        when = datetime.fromtimestamp(_wall(e))
        at = f"{when:%H:%M}" if when.date() == t.date() else f"{bookdesk.day_label(when)} {when:%H:%M}"
        if e.get("unreadable"):
            lines.append(f"  {at} — an alert that could not be read")
            continue
        what = " · ".join(x for x in [str(e.get("book") or e.get("sym") or ""), kinds_words(e),
                                      f"{e.get('tf')}-minute chart"] if x)
        lines.append(f"  {at} {what}{' (test)' if e.get('test') else ''} — {_decided_words(str(e.get('id')), es)}")
    return "\n".join(lines)


# ---- the copies ------------------------------------------------------------------------------------------------------
def day_text(day: str, es: list[dict] | None = None) -> str | None:
    """The day's alerts as copied out: each alert (when it reached Telegram and the house, its words, its line), what was
    decided and why, and — with ALERTS_COPY_READINGS — the friend's reading whole (else only that one was written)."""
    import bookdesk
    es = [e for e in (es if es is not None else entries()) if e.get("day") == day]
    alerts = [e for e in es if e.get("type") == "alert"]
    if not alerts:
        return None
    out = [f"The alert desk — {bookdesk.day_label(day)}", ""]
    for a in alerts:
        aid = a.get("id")
        took = datetime.fromtimestamp(_wall(a))
        came = datetime.fromtimestamp(float(a.get("posted") or 0)) if a.get("posted") else None
        if a.get("unreadable"):
            out.append(f"{took:%H:%M} — an alert that could not be read")
        else:
            out.append(f"{took:%H:%M} — {a.get('book') or '(not a book name)'} ({a.get('sym')}) · {kinds_words(a)} · "
                       f"{a.get('tf')}-minute chart · price {a.get('px_said')}" + (" · a test" if a.get("test") else ""))
        out.append(f"  reached Telegram {came:%H:%M:%S}, the house {took:%H:%M:%S}" if came else
                   f"  reached the house {took:%H:%M:%S}")
        if a.get("eye"):
            out.append("  its words:")
            out += [f"    {x}" for x in str(a["eye"]).split("\n")]
        out.append(f"  its line: {a.get('line') or ''}")
        for e in es:
            if e.get("id") != aid:
                continue
            if e.get("type") == "decision":
                out.append("  decided: a reading" if e.get("read") else f"  decided: no reading — {e.get('said')}")
            elif e.get("type") == "failed":
                out.append("  the house tripped on it" if e.get("tripped") else f"  {ENDED} — {e.get('why')}")
            elif e.get("type") == "reading":
                at = datetime.fromtimestamp(_wall(e))
                if not getattr(config, "ALERTS_COPY_READINGS", False):  # that it was written, never what
                    out.append(f"  the reading ({at:%H:%M}): written — it went to the keeper's chat with {_friend()}, "
                               "and is not copied here")
                    continue
                out.append(f"  the reading ({at:%H:%M}):")
                out += [f"    {x}" for x in str(e.get("text") or "").split("\n")]
                if e.get("figures"):
                    out.append(f"    ({bookdesk.figures_line(e['figures'])})")
        out.append("")
    return "\n".join(out).rstrip("\n")


def _copy(day: str) -> None:
    """The day's file in the export folder, refreshed now. Never raises; nothing with the export off."""
    if not day or not getattr(config, "PORTFOLIO_EXPORT", False):
        return
    try:
        import bookexport
        text = day_text(day)
        if text is not None:
            bookexport.alerts_day(day, text)
    except Exception:  # noqa: BLE001
        pass
