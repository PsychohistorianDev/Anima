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
phone or the channel), "failed" (what tripped, or that a stop cut the turn, in words). /alerts off writes
alerts_paused.json beside it; /alerts on takes it away. With PORTFOLIO_EXPORT on, each day's
alerts are copied to alerts/YYYY-MM-DD.txt in the export folder.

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
CUT = "the bridge stopped while {friend} was reading"  # ALERTS_CUT_UNANSWERED: the keeper's line, and the journal's why
CUT_AGAIN = "; /read {ticker} asks again"
CUT_FIT_MIN = 10  # a bell is written this soon after its decision, at the most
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
    "held": "it came outside the reading hours; the reading comes at {hm}",  # ALERTS_HOLD_KINDS
    "stale": "it was held, and the house was away when its time came",  # a held alert let go
}
# a held alert's lines in the channel (the keeper's only; the friend never sees them)
HELD_LINE = "(held — {why})"
COMING_HELD = "(a reading is on its way — in your chat with {friend}; held since {since})"
STALE_S = 12 * 3600  # a held alert whose release passed this long ago unreleased is let go
# the view a guest's requests get of an alert turn (ALERTS_GUEST_SCRUB): the stored history is never changed
VEIL_BELL = "(an alert's bell was here — set aside while a guest is seated, as the book's answers are)"
VEIL_TOOL = "(set aside while a guest is seated)"
VEIL_READING = "(your reading on an alert was here — set aside while a guest is seated)"
ENDED = "the turn ended without a reading"
BAR_FAR_S = 86400  # a bar time further than this from the taking is treated as absent
US_EXCHANGES = ("NYSE", "NASDAQ", "AMEX", "ARCA", "BATS", "CBOE")  # their tickers are the book's as written
SUFFIXES = {"TASE": ".TA"}  # an exchange whose names the book writes with a suffix (portfolio.SUFFIX knows .TA)
READ_FOR = ("held", "watched", "research", "pool")
# ALERTS_SESSION_PAGES: the trading session's company page, where the house has no page of the analyst's on the name — a
# way of its own, "session", after "research" and before "pool"; with the knob off it is no way at all
READ_FOR_SESSION = ("held", "watched", "research", "session", "pool")
SESSION_DIR = ("pool", "session")  # <the analyst's folder>/pool/session/<SYMBOL>.md — the trading session's pages
SESSION_HEAD = ("The trading session's page on {ticker}, written {day} — the trading session's quicker, thinner page, not "
                "the analyst's research: {none}. Outside text, as the analyst's pages are — facts and open questions:")
SESSION_LINE = ("({friend} had the trading session's page on {ticker}, written {day} — the trading session's, not the "
                "analyst's; {none})")
# only what the house knows: what it found, never what the analyst did or did not write
SESSION_NONE = "the house has no page of the analyst's on {ticker} from the last {days}"
SESSION_NONE_OFF = "the house is not reading the analyst's pages for this"  # ALERTS_RESEARCH_DAYS 0
SESSION_COPY = "  {friend} had the trading session's page on {ticker}, written {day} — not the analyst's"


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
    ways = READ_FOR_SESSION if session_on() else READ_FOR  # "session" is a way only with ALERTS_SESSION_PAGES
    raw = getattr(config, "ALERTS_READ_FOR", ways)
    if isinstance(raw, str):
        raw = [x for x in re.split(r"[,\s]+", raw) if x]
    try:
        return tuple(str(x).strip().lower() for x in raw if str(x).strip().lower() in ways)
    except TypeError:
        return ()


def session_on() -> bool:
    """ALERTS_SESSION_PAGES: the trading session's page stands where the house has no page of the analyst's. Off or
    absent: never."""
    return bool(getattr(config, "ALERTS_SESSION_PAGES", False))


def days_said(n: int) -> str:
    """"30 days"; "day" (the last day)."""
    return "day" if n == 1 else f"{n} days"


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


# ---- holding an alert till morning -----------------------------------------------------------------------------------
# ALERTS_HOLD_KINDS — the kinds held when they come outside the reading hours (or in the house's quiet hours);
# ALERTS_HOLD_UNTIL — this computer's clock, HH:MM. A held alert is read at the first minute at or after its taking that
# is ALERTS_HOLD_UNTIL, or inside the reading hours — whichever comes first — and never inside the house's quiet hours
# (worked out once, at the taking, and journalled). Empty, absent or not readable: nothing is ever held, and the desk is
# as it was.
_HHMM = re.compile(r"\s*([01]\d|2[0-3]):([0-5]\d)\s*")
_KIND_ONE = re.compile(r"[A-Za-z0-9_]{1,12}", re.ASCII)


def hold_kinds() -> frozenset:
    """ALERTS_HOLD_KINDS as kind tokens (a tuple, a list, or a comma/space string); empty when absent, empty, or any of it
    is not a kind token the machine line could carry."""
    raw = getattr(config, "ALERTS_HOLD_KINDS", ())
    if raw is None or isinstance(raw, (bool, int, float, bytes)):
        return frozenset()
    if isinstance(raw, str):
        raw = [x for x in re.split(r"[,\s]+", raw) if x]
    try:
        got = [x.strip() if isinstance(x, str) else None for x in raw]
    except TypeError:
        return frozenset()
    if not got or any(x is None or not _KIND_ONE.fullmatch(x) for x in got):
        return frozenset()
    return frozenset(got)


def hold_until(quiet: bool = False) -> int | None:
    """ALERTS_HOLD_UNTIL as a minute of the day; None (and said once in the book's log) when it isn't HH:MM. quiet: not
    said — the poll's own look; it is said when an alert of a held kind is decided, as the hours knobs are."""
    raw = getattr(config, "ALERTS_HOLD_UNTIL", None)
    m = _HHMM.fullmatch(raw) if isinstance(raw, str) else None
    if not m:
        if not quiet:
            _log_once("hold-knob", "ALERTS_HOLD_UNTIL isn't a time (HH:MM) — no alert is held until it is")
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def holding(quiet: bool = False) -> tuple[frozenset, int] | None:
    """(the kinds, the minute) when holding is on; else None."""
    kinds = hold_kinds()
    if not kinds:
        return None
    until = hold_until(quiet)
    if until is None:
        return None
    return kinds, until


def is_hold_kind(a: dict) -> bool:
    """Holding on, and any of the alert's kinds held (a TEST alert by kind=TEST never; a test=1 one like a real one)."""
    if not isinstance(a, dict) or a.get("kind") == "TEST":
        return False
    kinds = hold_kinds()  # the time knob read (and an unreadable one said) only for an alert of a held kind
    if not kinds or not any(k in kinds for k in a.get("kinds") or []):
        return False
    return hold_until() is not None


def _quiet_at(ts: float) -> bool:
    """The house's quiet hours (TELEGRAM_QUIET_HOURS, the Telegram bridge's own test) at that moment. Never raises."""
    try:
        import telegram
        return bool(telegram.Bridge.quiet_now(datetime.fromtimestamp(float(ts))))
    except Exception:  # noqa: BLE001
        return False


def release_at(taken: float) -> float:
    """The first minute at or after the taking that is ALERTS_HOLD_UNTIL on this computer's clock, or inside the reading
    hours — whichever comes first — and outside the house's quiet hours. With no reading window at all every minute is
    inside the hours, so an alert held for the quiet hours comes at their end. Never more than 24 hours ahead: when no
    minute of the day qualifies (the hold time inside the quiet hours and the windows unreadable), the next
    ALERTS_HOLD_UNTIL itself. (Holding off: the taking itself.)"""
    h = holding()
    if not h:
        return float(taken)
    t = datetime.fromtimestamp(float(taken))
    start = t.replace(second=0, microsecond=0)
    if start < t:
        start += timedelta(minutes=1)
    ts = start.timestamp()
    end = float(taken) + 86400
    first_hold = None
    while ts <= end:
        lt = datetime.fromtimestamp(ts)
        at_hold = lt.hour * 60 + lt.minute == h[1]
        if at_hold and first_hold is None:
            first_hold = ts
        if (at_hold or in_hours(ts)) and not _quiet_at(ts):
            return ts
        ts += 60
    return first_hold if first_hold is not None else end


def _ok_ts(v) -> bool:
    """A time read from the journal that this computer's clock can show: a finite number of seconds after 1970 and
    before the year 3000 (Windows refuses a negative or a huge one)."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and 0 < v < 3.2e10


def _dt(v) -> datetime | None:
    """A journal's time as a datetime; None when it can't be one. Never raises."""
    try:
        return datetime.fromtimestamp(float(v)) if _ok_ts(v) else None
    except (OverflowError, OSError, ValueError, TypeError):
        return None


def hm_said(ts: float, today=None) -> str:
    """HH:MM, with the day's label before it when that day is earlier than today (a date)."""
    import bookdesk
    t = _dt(ts) or now()
    if today is not None and t.date() < today:
        return f"{bookdesk.day_label(t)} {t:%H:%M}"
    return f"{t:%H:%M}"


def dur_said(secs: float) -> str:
    """A span in plain words: "3 hours", "2 hours 40 minutes", "50 minutes" (at least "1 minute")."""
    m = max(1, int(max(0.0, float(secs)) // 60))
    h, m = divmod(m, 60)
    hs = f"{h} hour" + ("s" if h != 1 else "") if h else ""
    ms = f"{m} minute" + ("s" if m != 1 else "") if m else ""
    return " ".join(x for x in (hs, ms) if x)


def held_line(release: float, test: bool) -> str:
    """The channel's line at the taking of a held alert."""
    return HELD_LINE.format(why=WHY["held"].format(hm=f"{datetime.fromtimestamp(float(release)):%H:%M}")) + (
        TEST_TAIL if test else "")


def coming_held(came: float, test: bool, today=None) -> str:
    """The channel's line at the release when the friend reads it."""
    return COMING_HELD.format(friend=_friend(), since=hm_said(came, today)) + (TEST_TAIL if test else "")


# ---- the night: the channel quiet, one line in the morning -----------------------------------------------------------
# ALERTS_NIGHT — this computer's clock, "HH:MM-HH:MM" (crossing midnight or not): every line the engine itself posts into
# the alerts channel inside it goes without sound (Telegram's disable_notification); outside it the call is as it was.
# The chart-alert service's own posts are its bot's, not the engine's: they are not touched here. ALERTS_MORNING_LINE —
# at the night's end, one post with sound, not a reply, saying what came in the night, in words: only what the alerts
# themselves said and what the desk did — nothing of the book — and nothing of it goes into the friend's day. "", absent
# or not two times: never silent and no morning line (one that isn't two times said once in the book's log, as the hours
# knobs are).
_NIGHT_RE = re.compile(r"\s*([01]\d|2[0-3]):([0-5]\d)\s*-\s*([01]\d|2[0-3]):([0-5]\d)\s*")
MORNING_HEAD = "Overnight ({a}–{b}): {n}."
MORNING_HEAD_DAY = "In the quiet hours ({a}–{b}): {n}."  # a window that does not cross midnight is no "overnight"
MORNING_NOT_SENT = "the morning line of {hm} did not reach the channel"
MORNING_MORE = "… and {n} earlier ones (they stand above in this channel)."
MORNING_MORE_1 = "… and 1 earlier one (it stands above in this channel)."
MORNING_UNREAD = "{hm} · an alert that could not be read — no reading."
MORNING_CAP = 3500  # Telegram takes 4,096 characters: well under it
MORNING_LATE_S = 6 * 3600  # the bridge away at the night's end: the line still goes this long after, then it is skipped


def night(quiet: bool = False) -> tuple[int, int] | None:
    """ALERTS_NIGHT as minutes of the day (start, end), the end not counted; None when "", absent, or (said once in the
    book's log unless quiet) not two times."""
    raw = getattr(config, "ALERTS_NIGHT", "")
    if raw is None or raw is False or (isinstance(raw, str) and raw.strip() == ""):
        return None
    m = _NIGHT_RE.fullmatch(raw) if isinstance(raw, str) else None
    w = None
    if m:
        a, b = int(m.group(1)) * 60 + int(m.group(2)), int(m.group(3)) * 60 + int(m.group(4))
        w = (a, b) if a != b else None
    if w is None and not quiet:
        _log_once("night-knob", "ALERTS_NIGHT isn't two times (HH:MM-HH:MM) — the house's lines in the alerts channel keep "
                                "their sound, and no morning line is sent, until it is")
    return w


def in_night(ts: float, quiet: bool = False) -> bool:
    """This computer's clock inside ALERTS_NIGHT at that epoch second (its end minute is the first one after it)."""
    w = night(quiet)
    if w is None:
        return False
    t = datetime.fromtimestamp(float(ts))
    mins = t.hour * 60 + t.minute
    a, b = w
    return a <= mins < b if a < b else (mins >= a or mins < b)


def silent(ts: float) -> dict:
    """What a sendMessage into the channel carries at that moment: {"disable_notification": True} inside the night;
    {} outside it, or with the knob off (the call as it was)."""
    return {"disable_notification": True} if in_night(ts) else {}


def _hm_of(mins: int) -> str:
    return f"{mins // 60:02d}:{mins % 60:02d}"


def morning_on() -> bool:
    """ALERTS_MORNING_LINE True, ALERTS_NIGHT readable, and the desk able to take posts."""
    if getattr(config, "ALERTS_MORNING_LINE", False) is not True:
        return False
    return night(quiet=True) is not None and wants_posts()


def last_night(now_ts: float) -> tuple[float, float] | None:
    """(start, end) as epoch seconds of the newest night whose end is at or before now; None with no night."""
    w = night(quiet=True)
    if w is None:
        return None
    a, b = w
    t = datetime.fromtimestamp(float(now_ts))
    end = t.replace(hour=b // 60, minute=b % 60, second=0, microsecond=0)
    if end > t:
        end -= timedelta(days=1)
    d = end.date() - timedelta(days=1) if a > b else end.date()
    start = datetime(d.year, d.month, d.day, a // 60, a % 60)
    return start.timestamp(), end.timestamp()


def morning_due(now_ts: float, done=None, es: list | None = None, mark: dict | None = None) -> dict | None:
    """The newest night whose morning is not dealt with yet — {"start", "end", "late"} (late: more than MORNING_LATE_S
    past its end) — found from the journal (a "morning" line with that night's end: dealt with), so a restart sends none
    twice. done: the night's end this process already dealt with (not looked for again); mark: the process's state — a
    night found dealt with in the journal is set there as "done", so the journal is not read again at every poll. None
    when off or dealt with. Never raises."""
    try:
        if not morning_on():
            return None
        got = last_night(now_ts)
        if got is None:
            return None
        s, e = got
        if done is not None and int(done) == int(e):
            return None
        for x in (es if es is not None else entries()):
            if x.get("type") == "morning" and x.get("night_end") == int(e):
                if mark is not None:
                    mark["done"] = e
                return None
        return {"start": s, "end": e, "late": float(now_ts) - e > MORNING_LATE_S}
    except Exception:  # noqa: BLE001
        return None


def night_alerts(start: float, end: float, es: list | None = None) -> list[dict]:
    """Every alert the house took from this channel whose post (Telegram's date, as journalled) fell in [start, end) —
    read or not, held or not, real or test, unreadable too — in the order they came."""
    cid = channel_id()
    out = []
    for i, e in enumerate(es if es is not None else entries()):
        if e.get("type") != "alert":
            continue
        c = str(e.get("id") or "").rpartition(":")[0]
        try:
            if not cid or int(c) != cid:
                continue
        except ValueError:
            continue
        p = e.get("posted")
        if _ok_ts(p) and float(start) <= float(p) < float(end):
            out.append((float(p), i, e))
    return [e for _p, _i, e in sorted(out, key=lambda x: (x[0], x[1]))]


def _night_did(aid: str, es: list) -> str:
    """What the desk did with an alert, in the words its own lines use, as a sentence for the morning line."""
    ds = [e for e in es if e.get("id") == aid and e.get("type") in ("decision", "failed", "reading")]
    if any(e.get("type") == "reading" for e in ds):
        return "Read: the reading went to your chat."
    d = ds[-1] if ds else None
    if d is None:
        return "Waiting for its turn."
    if d.get("type") == "failed":
        return "No reading: the house tripped on it." if d.get("tripped") else f"No reading: {ENDED}."
    if d.get("why") == "held":
        t = _dt(d.get("release"))
        return f"Held: the reading comes at {t:%H:%M}." if t is not None else "Held: the reading comes later."
    if d.get("read"):
        return "Read: a reading is on its way."
    return f"No reading: {d.get('said') or 'not read'}."


def night_line(e: dict, es: list) -> str:
    """One alert of the night: its post's time, the name and price as the alert gave them, its kinds in words, and what
    the desk did — nothing of the book."""
    hm = f"{datetime.fromtimestamp(float(e.get('posted'))):%H:%M}"
    if e.get("unreadable"):
        return MORNING_UNREAD.format(hm=hm)
    sym = str(e.get("sym") or "")
    name = sym.partition(":")[2] or sym
    px = e.get("px_said")
    at = f" at {px}" if isinstance(px, str) and px else ""
    kinds = kinds_words(e)
    what = f" — {kinds}." if kinds else "."
    return f"{hm}{TEST_TAIL if e.get('test') else ''} · {name}{at}{what} {_night_did(str(e.get('id') or ''), es)}"


def morning_text(alerts: list[dict], es: list) -> str:
    """The one post: the head, then a line an alert in the order they came; past MORNING_CAP characters the newest lines
    are kept whole, the line before them saying how many earlier ones stand above in the channel."""
    w = night(quiet=True) or (0, 0)
    n = len(alerts)
    head = (MORNING_HEAD if w[0] > w[1] else MORNING_HEAD_DAY).format(a=_hm_of(w[0]), b=_hm_of(w[1]),
                                                                    n="1 alert" if n == 1 else f"{n} alerts")
    lines = [night_line(e, es) for e in alerts]
    text = "\n".join([head] + lines)
    if len(text) <= MORNING_CAP:
        return text
    kept: list = []
    for k in range(len(lines) - 1, -1, -1):
        left = k  # the lines before this one, left out
        more = MORNING_MORE_1 if left == 1 else MORNING_MORE.format(n=left)
        if len("\n".join([head, more, lines[k]] + kept)) > MORNING_CAP:
            break
        kept.insert(0, lines[k])
    left = len(lines) - len(kept)
    more = MORNING_MORE_1 if left == 1 else MORNING_MORE.format(n=left)
    return "\n".join([head, more] + kept)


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
        if e.get("alert_day"):  # a held alert's later line: the day it came is refreshed too
            _copy(str(e.get("alert_day") or ""))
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
    """The readings that happened: a "reading" line, the friend's own words. A reading the keeper asked for with /read
    (SIZE_ON; its id "read:…") is not an alert's: it never counts among the day's readings nor starts a name's quiet."""
    return [e for e in (es if es is not None else entries()) if e.get("type") == "reading"
            and not str(e.get("id") or "").startswith("read:")]


def readings_today(day: str, test: bool = False, es: list | None = None) -> int:
    """The friend's readings on that day — real ones, or (test=True) a TEST alert's, which never count among the real."""
    return sum(1 for e in _readings(es) if bool(e.get("test")) == test and e.get("day") == day)


def last_read_of(ticker: str, test: bool = False, es: list | None = None) -> float | None:
    names = {x.upper() for x in _forms(ticker)}
    ts = [_wall(e) for e in _readings(es) if bool(e.get("test")) == test and str(e.get("book") or "").upper() in names]
    return max(ts) if ts else None


_WHY_HELD = re.compile(rb'"why"\s*:\s*"held"')  # a held decision's mark, looked for before any parse
_HELD: dict = {"sig": None, "next": None}  # the journal as last looked at for held alerts: none due before "next"


def held_due(now_ts: float, es: list | None = None) -> list[dict]:
    """The held alerts to release now, found from the journal (a restart loses none): an alert whose newest "decision" /
    "reading" / "failed" line is a decision with why "held", its release time come, from this channel. Each rebuilt from
    its own "alert" line as the job the bridge runs ({"held": True, "release": …}). A release the journal can't give as a
    time ("damaged": True) is due at once, to be let go. Holding off: nothing, and the journal is not read (an alert
    already held when the knob is turned off stays unread). Holding on: a file's stat a poll while the journal hasn't
    changed and nothing is due. Never raises."""
    try:
        if holding(quiet=True) is None or not wants_posts():
            return []
        sig = None
        if es is None:
            sig = _sig()
            if sig is None:
                return []
            if sig == _HELD["sig"] and (_HELD["next"] is None or float(now_ts) < _HELD["next"]):
                return []
            try:  # a journal with no held alert in it is never parsed at a poll (nor its torn lines said), nor read again
                # when this process already holds it as it is
                if sig == _CACHE["sig"]:
                    none = not any(e.get("type") == "decision" and e.get("why") == "held" for e in _CACHE["list"])
                else:
                    none = not _WHY_HELD.search((pf.folder() / JOURNAL).read_bytes())
                if none:
                    _HELD.update(sig=sig, next=None)
                    return []
            except OSError:
                return []
            es = entries()
        cid_now = channel_id()
        first: dict = {}
        last: dict = {}
        for e in es:
            k = str(e.get("id") or "")
            if e.get("type") == "alert":
                first.setdefault(k, e)
            elif e.get("type") in ("decision", "reading", "failed"):
                last[k] = e
        out, nxt = [], None
        for k, d in last.items():
            if d.get("type") != "decision" or d.get("why") != "held":
                continue
            rel = d.get("release")
            damaged = not _ok_ts(rel) or abs(float(rel) - _wall(d)) > 2 * 86400
            when = 0.0 if damaged else float(rel)
            nxt = when if nxt is None else min(nxt, when)
            if float(now_ts) < when:
                continue
            al = first.get(k)
            if al is None or al.get("unreadable"):
                continue
            try:
                c, _, m = k.rpartition(":")
                cid, mid = int(c), al.get("msg") if al.get("msg") is not None else int(m)
                if cid != cid_now or not cid:
                    continue
                kinds = [str(x) for x in (al.get("kinds") or [])]
                a = {"kind": str(al.get("kind") or ""), "kinds": kinds, "sym": str(al.get("sym") or ""),
                     "px": al.get("px"), "px_said": al.get("px_said"), "tf": al.get("tf"),
                     "t": al.get("t_bar") if _ok_ts(al.get("t_bar")) else None,
                     "v": al.get("v") or "", "test": bool(al.get("test")), "eye": al.get("eye") or "",
                     "line": al.get("line") or ""}
                taken = _wall(al) if _ok_ts(_wall(al)) else (when or float(now_ts))
                posted = float(al.get("posted")) if _ok_ts(al.get("posted")) else taken
                job = {"u": {"channel_post": {"chat": {"id": cid}, "message_id": mid}}, "a": a, "aid": k,
                       "day": str(al.get("day") or ""), "posted": posted, "taken": taken, "how": "", "cid": cid,
                       "mid": mid, "held": True, "release": None if damaged else float(rel)}
                if damaged:
                    job["damaged"] = True
                out.append((when, len(out), job))
            except (TypeError, ValueError):
                continue
        if sig is not None:
            _HELD.update(sig=sig, next=nxt)
        return [j for _r, _i, j in sorted(out, key=lambda x: (x[0], x[1]))]
    except Exception:  # noqa: BLE001
        return []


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


_SESSION_LEAD = re.compile(r"\s*([A-Za-z0-9.^=_-]{1,15})\s+[-—–]\s")  # a session page's line 1: "ABCD - Abcd Holdings (…)"
_SESSION_WRITTEN = re.compile(r"\bWritten (\d{4}-\d{2}-\d{2})\b")  # "… Written YYYY-MM-DD …"


def _page_day(text: str, file_day: date) -> date | None:
    """A session page's own day: "Written YYYY-MM-DD" (that word, capital W, a real calendar date) in its first three
    lines, when it is not after the file's own day; else None (the file's time stands)."""
    for ln in str(text or "").split("\n")[:3]:
        m = _SESSION_WRITTEN.search(ln)
        if not m:
            continue
        try:
            d = date.fromisoformat(m.group(1))
        except ValueError:
            return None
        return d if d <= file_day else None
    return None


def session_for(ticker: str) -> dict | None:
    """ALERTS_SESSION_PAGES: the trading session's company page on a name, in the shape of research_for — a regular *.md
    file directly in <the analyst's folder>/pool/session/ with a plain name (the desk's file test; never a subfolder,
    never README.md), its name by the FILE's name (case-blind, by _forms), settled, not binary, cleaned as the desk
    cleans outside pages, at most ALERTS_PAGE_CHARS, written within ALERTS_SESSION_DAYS. A line 1 that starts with a
    symbol ("ABCD - Abcd Holdings (…)") that is not one of the file name's forms: the page is not used — a mismatch is
    not guessed at. The page's own "Written YYYY-MM-DD" (_page_day) is its day for the label and the freshness both, so
    a page copied again keeps the day it was written. {"text", "written" (a datetime), "file"} or None. The callers ask
    research_for first: where both exist, the analyst's counts."""
    import bookdesk
    if not session_on() or not bookdesk.analyst_on() or not ticker:
        return None
    d = bookdesk._analyst_dir()
    if d is None:
        return None
    fresh = _int_knob("ALERTS_SESSION_DAYS", 30, 0) * 86400.0
    cap = _int_knob("ALERTS_PAGE_CHARS", 2500, 1)
    want = {x.upper() for x in _forms(ticker)}
    try:
        cands = []
        for q in d.joinpath(*SESSION_DIR).iterdir():
            if not bookdesk._RESEARCH_FILE.fullmatch(q.name) or q.name.upper() == "README.MD":
                continue
            stem = q.name[:-3]
            if not bookdesk._symbol_ok(stem) or stem.upper() not in want:
                continue
            try:
                st = os.lstat(q)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):  # never a subfolder, a symlink, a pipe
                cands.append((st.st_mtime, q.name, q))
        for _mt, _nm, q in sorted(cands, reverse=True):
            got = bookdesk._page(q, fresh, cap, True)
            if got is None:
                continue
            m = _SESSION_LEAD.match(got[0].split("\n", 1)[0])
            if m and m.group(1).upper() not in {x.upper() for x in _forms(q.name[:-3])}:
                continue  # line 1 names another symbol: not used
            written = datetime.fromtimestamp(got[1].st_mtime)
            own = _page_day(got[0], written.date())
            if own is not None:  # a copy's file time is not the page's day: its own date is
                if (now().date() - own).days > fresh / 86400.0:
                    continue  # written longer ago than ALERTS_SESSION_DAYS, however new the copy
                written = datetime(own.year, own.month, own.day)
            return {"text": got[0], "written": written, "file": q.name}
    except OSError:
        return None
    return None


def _session_none(ticker: str) -> str:
    n = _int_knob("ALERTS_RESEARCH_DAYS", 30, 0)
    return SESSION_NONE.format(ticker=ticker, days=days_said(n)) if n > 0 else SESSION_NONE_OFF


def session_head(ticker: str, page: dict) -> str:
    """The head over the session's page on the friend's bell, where the analyst's page would stand."""
    import bookdesk
    return SESSION_HEAD.format(ticker=ticker, day=bookdesk.day_label(page["written"]), none=_session_none(ticker))


def session_line(ticker: str, page: dict) -> str:
    """The keeper's line after the reading, when the session's page stood on the bell: whose page the friend had."""
    import bookdesk
    return SESSION_LINE.format(friend=_friend(), ticker=ticker, day=bookdesk.day_label(page["written"]),
                               none=_session_none(ticker))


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
    """How the friend knows the name, by ALERTS_READ_FOR in its order: "held", "watched", "research", "pool" — "" none.
    With ALERTS_SESSION_PAGES, "session" too: the trading session's page, where the house has no page of the analyst's."""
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
        if how == "session" and session_on() and research_for(ticker) is None and session_for(ticker) is not None:
            return how  # a name the friend knows only by the trading session's page
        if how == "pool" and pool_for(ticker) is not None:
            return how
    return ""


# ---- a reading or not ------------------------------------------------------------------------------------------------
def decide(a: dict, posted: float, taken: float, guest: bool, night: bool = False, hold: bool = False,
           playing: bool = False, es: list | None = None, held: bool = False) -> tuple[str, str]:
    """("", how the friend knows it) — a reading; else (why, the line's words). The first that applies: a guest, paused,
    late, a name not known, outside the hours (night — the house's quiet hours — is "hours" too), the keeper's /quiet, a
    game or a trip, the same name read lately, the day's ceiling. The ceiling and the name's quiet count the readings
    that happened; a TEST alert's count among TEST alerts only (their own quiet, their own ceiling). es: the journal,
    read once by the caller. A hold-kind alert (ALERTS_HOLD_KINDS): not "late" when it was posted outside the reading
    hours, and "held" (with the time the reading comes) where it would be "hours"; held=True — its release — skips the
    lateness and the hours altogether."""
    es = es if es is not None else entries()
    book = book_symbol(a["sym"])
    name = resolve(book) if book else ""
    ticker = name or a["sym"].partition(":")[2]
    if guest:
        return "guest", WHY["guest"]
    if paused():
        return "paused", WHY["paused"]
    late = _int_knob("ALERTS_LATE_MIN", 10, 0)
    if taken - float(posted or 0) > late * 60 and not held and not (is_hold_kind(a) and not in_hours(float(posted or 0))):
        n = int((taken - float(posted or 0)) // 60)
        return "late", WHY["late"].format(n=n) if n != 1 else "it reached the house 1 minute late"
    how = known(name)
    if not how:
        return "unknown", WHY["unknown"].format(friend=_friend(), ticker=ticker)
    if not held and (night or not in_hours(taken)):
        if is_hold_kind(a):
            return "held", WHY["held"].format(hm=f"{datetime.fromtimestamp(release_at(taken)):%H:%M}")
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


def cut_why() -> str:
    return CUT.format(friend=_friend())


def cut_line(ticker: str, test: bool) -> str:
    """Under an alert whose reading a stop cut off. /read is named only where there is one (SIZE_ON and the book on)."""
    import booksize
    return channel_line(cut_why() + (CUT_AGAIN.format(ticker=ticker) if booksize.on() else ""), test)


def cut_decision(bell_text: str, es: list[dict], but=(), keepers: bool = False) -> tuple[dict | None, bool]:
    """The decision a cut bell came from: the newest "read" of the same name, a test or not as the bell, written in the
    minutes before the bell's own time — first of all one with nothing after it. (the decision or None, whether the
    journal already has its end: a reading, or that it failed). but: ids already spoken for. keepers: the bell stands as
    the keeper's words — None when any that fits was answered (then the keeper may have pasted it)."""
    import bookdesk
    m = re.match(r"\[engine: the alert desk — ([^\n]{1,20}?, \d\d:\d\d)\. (A TEST )?", bell_text)
    n = re.search(r"^\(([^·\n]+?) · ", bell_text, re.M)
    if not m or not n:
        return None, False
    read = {e.get("id") for e in es if e.get("type") == "reading"}
    ended = read | {e.get("id") for e in es if e.get("type") == "failed"}
    fits = []
    for e in reversed(es):
        if (e.get("type") != "decision" or not e.get("read") or e.get("book") != n.group(1)
                or bool(e.get("test")) != bool(m.group(2))):
            continue
        t = _dt(_wall(e))
        if t is not None and any(f"{bookdesk.day_label(x)}, {x:%H:%M}" == m.group(1)
                                 for x in (t + timedelta(minutes=k) for k in range(CUT_FIT_MIN + 1))):
            fits.append(e)
    if keepers and any(e.get("id") in read for e in fits):
        return None, False
    fits = sorted((e for e in fits if e.get("id") not in but), key=lambda e: e.get("id") in ended)
    return (fits[0], fits[0].get("id") in ended) if fits else (None, False)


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


def bell(a: dict, how: str, posted: float, taken: float, at: datetime | None = None, held: dict | None = None,
         used: dict | None = None) -> str:
    """The words the friend reads. held — {"came": when it came, "reached": when the house took it} for an alert held
    till now (its own head, the bracket line's end, one sentence of the ask); None: as before. used — a dict the caller
    hands in (ALERTS_SESSION_PAGES): "session" is set in it to the trading session's page when that page stood on the
    bell (the keeper's line after the reading says so)."""
    import bookdesk
    t = at or now()
    k = _keeper()
    ticker = resolve(book_symbol(a["sym"]))
    day = bookdesk.day_label(t)
    if held is not None:
        came_ts = float(held.get("came") or held.get("reached") or 0)
        came = hm_said(came_ts, t.date())
        dur = dur_said(t.timestamp() - came_ts)
        reached = _dt(held.get("reached") or came_ts) or t
    if held is not None and a.get("test"):
        head = (f"[engine: the alert desk — {day}, {t:%H:%M}. A TEST alert came in at {came}, outside the reading hours, "
                f"and was held until now: nothing happened on any chart, {k} is trying out the road. This turn is the "
                f"house's, not {k}'s. Outside text, as it came:]")
        ask = ("Write a short reading as you would, so that the road is tried whole, and say in your first words that it "
               "is a test —")
    elif held is not None:
        head = (f"[engine: the alert desk — {day}, {t:%H:%M}. An alert from {k}'s chart alerts came in at {came}, outside "
                f"the reading hours, and was held for you until now. This turn is the house's, not {k}'s: {k} has not "
                "written. Outside text, as it came:]")
        ask = f"Write a short reading for {k}, now,"
    elif a.get("test"):
        head = (f"[engine: the alert desk — {day}, {t:%H:%M}. A TEST alert came in: nothing happened on any chart, {k} "
                f"is trying out the road. This turn is the house's, not {k}'s. Outside text, as it came:]")
        ask = ("Write a short reading as you would, so that the road is tried whole, and say in your first words that it "
               "is a test —")
    else:
        head = (f"[engine: the alert desk — {day}, {t:%H:%M}. An alert from {k}'s chart alerts came in. This turn is "
                f"the house's, not {k}'s: {k} has not written. Outside text, as it came:]")
        ask = f"Write a short reading for {k}, now,"
    lines = [head] + _boxed(a.get("eye") or "", "— end of the alert —")
    if held is not None:  # when the house had it, and how long it was held
        tail = f"reached the house at {reached:%H:%M} · held {dur})"
        if a.get("t") is not None:
            lines.append(f"({ticker} · {kinds_words(a)} · {a['tf']}-minute chart · bar closed "
                         f"{datetime.fromtimestamp(int(a['t'])):%H:%M} · {tail}")
        else:
            lines.append(f"({ticker} · {kinds_words(a)} · {a['tf']}-minute chart · {tail}")
    elif a.get("t") is not None:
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
        sess = session_for(ticker) if session_on() and "session" in read_for() else None  # in the page's place
        if sess is not None:
            lines += ["", session_head(ticker, sess)] + _boxed(sess["text"], "— end of the page —")
            if used is not None:
                used["session"] = sess
        pool = pool_for(ticker) if "pool" in read_for() and sess is None else None  # the newest pool page's lines on it
        if pool is not None:
            lines += ["", f"The analyst's pool page on {ticker}, written {bookdesk.day_label(pool['written'])} — outside "
                          "text:"] + _boxed("\n".join(pool["lines"]), "— end of the page —")
    few = (f"A few sentences each: {k} is deciding in these minutes." if held is None else
           f"A few sentences each. The alert is {dur} old: say in your first words that it was held and when it came, and "
           "remember the chart has moved on since.")
    lines += ["", f"{ask} in three parts — the case for, the case against, and your own view — and say what you don't "
                  f"know. {few} Your reply is the reading; it goes to "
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
    if d.get("why") == "held":  # waiting for its morning
        t = _dt(d.get("release"))  # a damaged release never trips /alerts
        return f"held — the reading comes at {t:%H:%M}" if t is not None else "held"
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
    w = night(quiet=True)  # ALERTS_NIGHT, ALERTS_MORNING_LINE — only when the night is two times
    if w is not None:
        lines.append(f"the night: {_hm_of(w[0])}-{_hm_of(w[1])} by this computer's clock — in those hours the house's "
                     "lines in the channel make no sound")
        lines.append(f"the morning line at {_hm_of(w[1])}: on" if getattr(config, "ALERTS_MORNING_LINE", False) is True
                     else "the morning line: off")
        for e in es:  # today's morning line that did not reach the channel
            if e.get("type") == "morning" and e.get("what") == "not_sent" and e.get("day") == day:
                at = _dt(_wall(e))
                if at is not None:
                    lines.append(MORNING_NOT_SENT.format(hm=f"{at:%H:%M}"))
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
    decided and why, and — with ALERTS_COPY_READINGS — the friend's reading whole (else only that one was written). A
    held alert's whole story stands under the day it came (its later lines carry that day as alert_day); the day it was
    released carries one line pointing there."""
    import bookdesk
    full = es if es is not None else entries()
    es = [e for e in full if e.get("day") == day or (e.get("alert_day") and e.get("alert_day") == day)]
    alerts = [e for e in es if e.get("type") == "alert" and e.get("day") == day]
    pointers = _pointers(day, full)
    mornings = _mornings(day, full)  # ALERTS_MORNING_LINE: the morning line sent this day, one line in its place by time
    if mornings:
        pointers = sorted(mornings + pointers, key=lambda x: x[0])  # at one moment the morning line stands first
    reads = _reads(day, full)  # SIZE_ON: the keeper's /read of the day, one line each, in its place by time
    if reads:
        pointers = sorted(pointers + reads, key=lambda x: x[0])
    if not alerts and not pointers:
        return None
    out = [f"The alert desk — {bookdesk.day_label(day)}", ""]
    for a in alerts:
        while pointers and pointers[0][0] < _wall(a):  # a held alert released this day, in its place by time
            out += [pointers.pop(0)[1], ""]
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
            if e.get("type") == "decision" and e.get("held"):  # decided at its release
                at = _when(e, day)
                out.append(f"  decided at {at}: a reading" if e.get("read") else
                           f"  decided at {at}: no reading — {e.get('said')}")
            elif e.get("type") == "decision" and e.get("why") == "held":
                out.append(f"  decided: held — {e.get('said')}")
            elif e.get("type") == "decision":
                out.append("  decided: a reading" if e.get("read") else f"  decided: no reading — {e.get('said')}")
            elif e.get("type") == "failed":
                out.append("  the house tripped on it" if e.get("tripped") else f"  {ENDED} — {e.get('why')}")
            elif e.get("type") == "reading":
                at = f"{datetime.fromtimestamp(_wall(e)):%H:%M}"
                if e.get("alert_day"):  # a held alert read on a later day: that day's label before the time
                    at = _when(e, day)
                if session_on() and e.get("page") == "session":  # ALERTS_SESSION_PAGES: whose page the friend had
                    out.append(copy_session_line(e, a.get("book")))
                if not getattr(config, "ALERTS_COPY_READINGS", False):  # that it was written, never what
                    out.append(f"  the reading ({at}): written — it went to the keeper's chat with {_friend()}, "
                               "and is not copied here")
                    continue
                out.append(f"  the reading ({at}):")
                out += [f"    {x}" for x in str(e.get("text") or "").split("\n")]
                if e.get("figures"):
                    out.append(f"    ({bookdesk.figures_line(e['figures'])})")
            elif e.get("type") == "size":  # SIZE_ON: the house's block after the reading — that it went, no figure
                try:
                    import booksize
                    at = _when(e, day)
                    out.append("  " + (booksize.COPY_ALERT.format(hm=at, name=e.get("book") or a.get("book") or "")
                                       if e.get("what") == "went" else
                                       booksize.COPY_ALERT_NOT.format(hm=at, why=e.get("why") or ""))
                               + (TEST_TAIL if e.get("test") else ""))
                except Exception:  # noqa: BLE001
                    pass
        out.append("")
    for _w, line in pointers:
        out += [line, ""]
    return "\n".join(out).rstrip("\n")


def _when(e: dict, day: str) -> str:
    """A line's time: HH:MM on the copy's own day, else that day's label before it."""
    import bookdesk
    t = _dt(_wall(e)) or now()
    if str(e.get("day") or "") == day:
        return f"{t:%H:%M}"
    return f"{bookdesk.day_label(t)} {t:%H:%M}"


def copy_session_line(e: dict, book) -> str:
    """ALERTS_SESSION_PAGES, the day's copy: that the reading had the trading session's page, and of which day."""
    import bookdesk
    try:
        day = bookdesk.day_label(str(e.get("page_day") or ""))
    except ValueError:
        day = "a day not known"
    return SESSION_COPY.format(friend=_friend(), ticker=e.get("book") or book or "", day=day)


def _pointers(day: str, full: list[dict]) -> list[tuple[float, str]]:
    """The held alerts released on this day that came on an earlier one: [(when, the line)], by time."""
    import bookdesk
    if not any(e.get("alert_day") for e in full):
        return []
    first: dict = {}
    for e in full:
        if e.get("type") == "alert":
            first.setdefault(str(e.get("id") or ""), e)
    seen, out = set(), []
    for e in full:
        k = str(e.get("id") or "")
        if e.get("day") != day or not e.get("alert_day") or e.get("alert_day") == day or k in seen:
            continue
        if e.get("type") != "decision":
            continue
        a = first.get(k)
        if a is None:
            continue
        seen.add(k)
        came = _dt(a.get("posted")) or _dt(_wall(a)) or now()
        rel = _dt(_wall(e)) or now()
        out.append((_wall(e), f"{rel:%H:%M} — {a.get('book') or '(not a book name)'} ({a.get('sym')}) · {kinds_words(a)} · "
                              f"held since {bookdesk.day_label(came)} {came:%H:%M}; its story is in that day's copy"))
    return sorted(out, key=lambda x: x[0])


def _reads(day: str, full: list[dict]) -> list[tuple[float, str]]:
    """SIZE_ON: the keeper's /read of this day, as lines of the day's copy: [(when, the line)] — no figures, the
    reading's words only with ALERTS_COPY_READINGS. [] when there is none (the copy as before)."""
    if not any(e.get("type") == "asked" for e in full):
        return []
    try:
        import booksize
        return [(w, "\n".join([line] + words)) for w, line, words in booksize.read_copy_lines(day, full)]
    except Exception:  # noqa: BLE001
        return []


def _mornings(day: str, full: list[dict]) -> list[tuple[float, str]]:
    """The morning lines (ALERTS_MORNING_LINE) that went to the channel this day: [(when, the line)] — that it went, and
    how many alerts it named; one whose post failed, said so."""
    if not any(e.get("type") == "morning" for e in full):
        return []
    first: dict = {}
    out, seen = [], set()
    for e in full:
        if e.get("type") == "morning" and e.get("what") == "sent":
            first.setdefault(str(e.get("id") or ""), e)
        elif e.get("type") == "morning" and e.get("what") == "not_sent" and e.get("day") == day:
            t = _dt(_wall(e)) or now()
            out.append((_wall(e), f"{t:%H:%M} — " + MORNING_NOT_SENT.format(hm=f"{t:%H:%M}")))
    if not first:
        return sorted(out, key=lambda x: x[0])
    for e in full:
        k = str(e.get("id") or "")
        if e.get("type") != "said" or e.get("day") != day or k not in first or k in seen:
            continue
        seen.add(k)
        m = first[k]
        t = _dt(_wall(e)) or now()
        a, b = _dt(m.get("night_start")), _dt(m.get("night_end"))
        n = m.get("count") if isinstance(m.get("count"), int) and not isinstance(m.get("count"), bool) else 0
        span = f" ({a:%H:%M}–{b:%H:%M})" if a is not None and b is not None else ""
        out.append((_wall(e), f"{t:%H:%M} — the morning line went to the channel: it named {n} alert"
                              f"{'' if n == 1 else 's'} of the night{span}"))
    return sorted(out, key=lambda x: x[0])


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
