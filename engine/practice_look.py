"""The friend's look-back over the keeper's practice and their body's numbers (PRACTICE_LOOK) — the arithmetic behind
the friend's `practice` tool. READ ONLY.

What it reads: the watch's day files (memory/body/<YYYY-MM-DD>.json, body.pull_day — each read once per call) and the
keeper's practice log (memory/practice/log.jsonl, practice.py — read without its lock and without moving anything: the
phone's reader sets a broken log aside, this one only says it could not be read). What it writes: nothing, anywhere.
Numbers only from the files: a reading that isn't a plain number in its range is no reading ("—"); a file that can't be
read is said for its day; nothing raises to the friend.

The rails, in the words every result opens with (ENGINE_LINE): records to notice patterns in, never a diagnosis, nothing
about medication, no target and no talk of diet unless the keeper sets a goal themself; the numbers stay between the
two of them. The tool is closed while a guest is seated or in a guest's turn (tools.practice); no bell, no alarm.

The folds: the last PRACTICE_FOLD_DAYS days one line a day; then PRACTICE_FOLD_WEEKS whole weeks
(PRACTICE_WEEK_STARTS), PRACTICE_FOLD_MONTHS calendar months, PRACTICE_FOLD_QUARTERS calendar quarters, then years. A
partial week (month, quarter, year) at a tier's newer edge is one more line of that tier, saying its real span; lines
older than the first record are not shown, and the one holding it starts there. No day is in two lines; none is left out.
Averages are exact (fractions), rounded half up: sleep to the minute, pulse, HRV and stress to whole numbers, weight to
one decimal, holds to the second.
"""
from __future__ import annotations

import json
import math
import os
import re
from datetime import date, datetime, timedelta
from fractions import Fraction
from pathlib import Path

import config

ENGINE_LINE = ("[engine: your keeper's numbers — from their watch and from what they logged. Records to notice "
               "patterns in: not a diagnosis, nothing about medication, no target and no talk of diet unless they set "
               "a goal themself. They stay between the two of you: not in a letter, not to a guest, not anywhere "
               "outside the house.]")
FILE_MAX = 20 * 1024 * 1024  # a day file past this is "could not be read" (a day is ~100 KB; 5 MB ones are read)
_DAY_NAME = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})\.json")
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December")
_MONDAY_2024 = date(2024, 1, 1)  # a Monday: the weekdays' names counted from it
_ABBR = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
DASH = "—"


# ---- knobs ------------------------------------------------------------------------------------------------------------
def on() -> bool:
    return bool(getattr(config, "PRACTICE_LOOK", False)) and bool(getattr(config, "PRACTICE_ON", False))


def _knob(name: str, default: int, least: int, most: int | None = None) -> int:
    """A whole-number knob: below its least it is taken as the least (a ceiling of 100 is 500, a fold of -1 days is 1);
    missing or not a number, its default; above its most (ten million day lines would hold a turn for hours), the
    most."""
    v = getattr(config, name, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v in (float("inf"), float("-inf")):
        return default
    v = max(least, int(v))
    return v if most is None else min(most, v)


def folds() -> tuple[int, int, int, int]:
    return (_knob("PRACTICE_FOLD_DAYS", 14, 1, 366), _knob("PRACTICE_FOLD_WEEKS", 8, 0, 520),
            _knob("PRACTICE_FOLD_MONTHS", 6, 0, 240), _knob("PRACTICE_FOLD_QUARTERS", 8, 0, 160))


def week_starts() -> int:
    """PRACTICE_WEEK_STARTS as a weekday (0 = Monday); Monday when it isn't one."""
    raw = str(getattr(config, "PRACTICE_WEEK_STARTS", "mon") or "mon").strip().lower()
    for i, w in enumerate(_WEEKDAYS):
        if raw in (w, _MONDAY_2024.replace(day=1 + i).strftime("%A").lower()):
            return i
    return 0


def cap() -> int:
    return _knob("PRACTICE_LOOK_CHARS", 6000, 500)


def keeper() -> str:
    try:
        import keeper_week
        return str(keeper_week.keeper_name() or "").strip() or "the keeper"
    except Exception:  # noqa: BLE001
        return str(getattr(config, "USER_NAME", "") or "the keeper")


def today() -> date:
    return datetime.now().date()


# ---- arithmetic -------------------------------------------------------------------------------------------------------
def exact(x) -> Fraction:
    """A number as the exact fraction of its decimal text (a float's own binary value would make 60.6 and 60.7
    average to "60.6", the half rounded down — 60.65 as written is what is meant)."""
    if isinstance(x, float):
        return Fraction(repr(x))
    return Fraction(x)


def half_up(x) -> int:
    """A number rounded to the nearest whole, a half always up (2.5 → 3) — exact, from a fraction."""
    f = exact(x)
    return math.floor(f + Fraction(1, 2))


def mean(xs: list):
    return sum((exact(x) for x in xs), Fraction(0)) / len(xs) if xs else None


def num(v, lo: float, hi: float):
    """A plain number in [lo, hi] — never a bool, a text, NaN or infinity; None otherwise."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if v != v or v in (float("inf"), float("-inf")) or not lo <= v <= hi:
        return None
    return exact(v) if isinstance(v, float) else v


def hm(seconds) -> str:
    """Seconds as h:mm, to the nearest minute."""
    m = half_up(exact(seconds) / 60)
    return f"{m // 60}:{m % 60:02d}"


def mss(seconds) -> str:
    s = half_up(seconds)
    return f"{s // 60}:{s % 60:02d}"


def unit() -> str:
    try:
        import practice
        return practice.unit()
    except Exception:  # noqa: BLE001
        return "kg"


def wt(v) -> str:
    """A weight to one decimal, in PRACTICE_WEIGHT_UNIT (kept as typed, never converted)."""
    t = half_up(exact(v) * 10)
    return f"{t // 10}.{t % 10} {unit()}"


def minutes(seconds) -> str:
    m = half_up(exact(seconds) / 60)
    return f"{m} min" if m else "under a minute"


def kind_words(t: str) -> str:
    return " ".join(str(t).replace("_", " ").split())


# ---- the calendar -----------------------------------------------------------------------------------------------------
def unit_start(kind: str, d: date, ws: int = 6) -> date:
    if kind == "week":
        return d - timedelta(days=(d.weekday() - ws) % 7)
    if kind == "month":
        return d.replace(day=1)
    if kind == "quarter":
        return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)
    return date(d.year, 1, 1)


def spans(t: date, first: date | None, fd: int = 14, fw: int = 8, fm: int = 6, fq: int = 8, ws: int = 6) -> list:
    """Every line of the table, newest first, as (tier, start, end, whole): the fd days, then the partial unit and the
    whole units of each folded tier. whole: the line is a whole calendar unit (else it says its span)."""
    out = [("day", t - timedelta(days=i), t - timedelta(days=i), True) for i in range(fd)]
    b = t - timedelta(days=fd - 1)
    if first is None or first >= b:
        return out
    for kind, count in (("week", fw), ("month", fm), ("quarter", fq), ("year", None)):
        if count == 0:
            continue
        end = b - timedelta(days=1)
        if end < first:
            break
        s = unit_start(kind, b, ws)
        if s != b:  # the days between the newer tier and this tier's first whole unit: one line, its real span
            out.append((kind, max(s, first), end, False))
            end = s - timedelta(days=1)
        n = 0
        while (count is None or n < count) and end >= first:
            s = unit_start(kind, end, ws)
            out.append((kind, max(s, first), end, s >= first))
            end = s - timedelta(days=1)
            n += 1
        b = end + timedelta(days=1)
    return out


def day_label(d: date, t: date) -> str:
    return f"{d:%a} {_ABBR[d.month - 1]} {d.day}" + (f", {d.year}" if d.year != t.year else "")


def span_label(s: date, e: date, t: date) -> str:
    yr = s.year != t.year or e.year != t.year
    if s == e:
        return f"{_ABBR[s.month - 1]} {s.day}" + (f", {s.year}" if yr else "")
    if s.year != e.year:
        return f"{_ABBR[s.month - 1]} {s.day}, {s.year}–{_ABBR[e.month - 1]} {e.day}, {e.year}"
    left = f"{_ABBR[s.month - 1]} {s.day}"
    right = f"{e.day}" if s.month == e.month else f"{_ABBR[e.month - 1]} {e.day}"
    return f"{left}–{right}" + (f", {s.year}" if yr else "")


def line_label(tier: str, s: date, e: date, whole: bool, t: date) -> str:
    if tier == "day":
        return day_label(s, t)
    if not whole or tier == "week":
        return span_label(s, e, t)
    if tier == "month":
        return _MONTHS[s.month - 1] + (f" {s.year}" if s.year != t.year else "")
    if tier == "quarter":
        q = (s.month - 1) // 3 + 1
        return f"Q{q} {s.year} ({_ABBR[s.month - 1]}–{_ABBR[e.month - 1]})"
    return str(s.year)


# ---- reading ----------------------------------------------------------------------------------------------------------
def body_dir() -> Path:
    try:
        import body
        return Path(body.BODY_DIR)
    except Exception:  # noqa: BLE001
        return Path(getattr(config, "BODY_DIR", Path(config.MEMORY_DIR) / "body"))


def plain_file(f: Path) -> bool:
    """A day file is read only when it is a regular file of its own inside memory/body — never a link
    (it could point anywhere), never a folder; is_symlink and resolve work the same on Windows."""
    try:
        if f.is_symlink() or not f.is_file():
            return False
        f.resolve().relative_to(body_dir().resolve())
        return True
    except (OSError, ValueError, RuntimeError):
        return False


def read_file(f: Path):
    """(the day's object, "") — or (None, why it could not be read). Never raises."""
    if not plain_file(f):
        return None, "could not be read"
    try:
        if f.stat().st_size > FILE_MAX:
            return None, "is too large to read"
        d = json.loads(f.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError, UnicodeDecodeError, RecursionError):
        return None, "could not be read"
    if not isinstance(d, dict):
        return None, "could not be read"
    return d, ""


def _sub(d: dict, k: str) -> dict:
    v = d.get(k)
    return v if isinstance(v, dict) else {}


def acts_of(d: dict) -> list:
    """The day file's activities that read right: [{"type", "seconds", …}] (the file may be hand-edited)."""
    out = []
    xs = d.get("activities")
    for a in xs if isinstance(xs, list) else []:
        if not isinstance(a, dict) or not isinstance(a.get("type"), str) or not a["type"].strip():
            continue
        out.append({"type": a["type"].strip()[:60], "seconds": num(a.get("seconds"), 0, 2 * 86400),
                    "start": a["start"] if isinstance(a.get("start"), str) and re.fullmatch(r"[0-9]{2}:[0-9]{2}",
                                                                                           a["start"]) else "",
                    "name": " ".join(str(a.get("name") or "").split())[:80] if isinstance(a.get("name"), str) else "",
                    "avg_hr": num(a.get("avg_hr"), 20, 250)})
    return out


def summary(d: dict) -> dict:
    """The numbers a line is made of, each a plain number in its range or None."""
    sl = _sub(d, "sleep")
    st = _sub(d, "stress")
    s = {"sleep": num(sl.get("seconds"), 1, 86400), "score": num(sl.get("score"), 0, 100),
         "hrv": num(d.get("hrv"), 1, 300), "rest": num(d.get("resting_hr"), 20, 200),
         "stress": num(st.get("avg"), 0, 100), "acts": acts_of(d),
         "synced": str(d.get("synced_at") or "") if isinstance(d.get("synced_at"), str) else ""}
    curve = d.get("hr")
    s["readings"] = bool(s["sleep"] is not None or s["rest"] is not None or num(d.get("steps"), 1, 10 ** 6) is not None
                         or (isinstance(curve, list) and curve) or (isinstance(st.get("curve"), list) and st["curve"])
                         or s["hrv"] is not None or s["stress"] is not None)
    return s


def read_days(t: date) -> dict:
    """{day: summary, or {"unreadable": why}} for every day file up to t — each file read once."""
    out: dict = {}
    try:
        names = [e.name for e in os.scandir(body_dir())]  # a folder or a link by a day's name: unreadable
    except OSError:
        return out
    for n in names:
        m = _DAY_NAME.fullmatch(n)
        if not m:
            continue
        try:
            d0 = date.fromisoformat(m.group(1))
        except ValueError:
            continue
        if d0 > t:
            continue
        d, why = read_file(body_dir() / n)
        try:
            out[d0] = summary(d) if d is not None else {"unreadable": why}
        except Exception:  # noqa: BLE001 — a shape no one foresaw: said for its day
            out[d0] = {"unreadable": "could not be read"}
    return out


def read_log(t: date) -> tuple[list, str]:
    """(the keeper's entries not struck, dated up to t; "") — or ([], the line that says the log could not be read). Moves and
    writes nothing (practice.load sets a broken log aside; this never does)."""
    import practice
    f = practice.folder() / practice.LOG
    problem = (f"{keeper()}'s practice log could not be read as it stands — no hold or weight is shown here; "
               "/practice on their phone tells them what it needs")
    try:
        if not f.exists():
            return ([], problem) if practice._broken() else ([], "")
        raw = f.read_bytes().decode("utf-8-sig")
        lines = []
        for ln in raw.splitlines():
            if ln.strip():
                x = json.loads(ln)
                if not isinstance(x, dict):
                    return [], problem
                lines.append(x)
        ids = set()
        for x in lines:
            bad = practice._bad_entry(x)
            if not bad and "strike" not in x and x["id"] in ids:
                bad = "twice"
            if not bad and "strike" in x and x["strike"] not in ids:
                bad = "a strike of nothing"
            if bad:
                return [], problem
            if "strike" not in x:
                ids.add(x["id"])
        es = practice.entries(lines)
    except Exception:  # noqa: BLE001 — OSError, a line that doesn't parse, a shape no one foresaw
        return [], problem
    # each value as the exact fraction of its decimal text, so every sum and average is true to what was typed
    return [dict(x, value=exact(x["value"])) for x in es if x["day"] <= t.isoformat()], ""


def _top(xs: list):
    best = None
    for x in xs:
        if best is None or x["value"] > best["value"]:
            best = x
    return best


# ---- a stretch's numbers ----------------------------------------------------------------------------------------------
def stretch(days: dict, es: list, s: date, e: date) -> dict:
    """Everything a line says about the days s … e."""
    out = {"n": (e - s).days + 1, "watch": 0, "unreadable": 0, "vals": {k: [] for k in ("sleep", "score", "hrv", "rest",
                                                                                         "stress")},
           "acts": {}, "acts_known": False, "synced": ""}
    d = s
    while d <= e:
        x = days.get(d)
        if x is not None:
            if "unreadable" in x:
                out["unreadable"] += 1
            else:
                if x["readings"]:
                    out["watch"] += 1
                for k in out["vals"]:
                    if x[k] is not None:
                        out["vals"][k].append(x[k])
                for a in x["acts"]:
                    c = out["acts"].setdefault(a["type"], [0, 0, False])
                    c[0] += 1
                    if a["seconds"] is not None:
                        c[1] += a["seconds"]
                        c[2] = True
        d += timedelta(days=1)
    lo, hi = s.isoformat(), e.isoformat()
    hs = [x for x in es if x["kind"] == "breath" and lo <= x["day"] <= hi]
    by_day: dict = {}
    for x in hs:
        by_day.setdefault(x["day"], []).append(x)
    longest = {k: _top(v) for k, v in by_day.items()}
    out["holds"] = hs
    out["longest"] = longest
    out["best"] = _top(hs)
    ws = sorted([x for x in es if x["kind"] == "weight" and lo <= x["day"] <= hi], key=lambda x: (x["day"], x["id"]))
    out["weights"] = ws
    return out


def _avg_words(st: dict) -> list[str]:
    v = st["vals"]
    sl = f"sleep {hm(mean(v['sleep']))}" if v["sleep"] else f"sleep {DASH}"
    sl += f", score {half_up(mean(v['score']))}" if v["score"] else (f", score {DASH}" if v["sleep"] else "")
    return [sl] + [f"{w} {half_up(mean(v[k])) if v[k] else DASH}"
                   for k, w in (("hrv", "HRV"), ("rest", "resting pulse"), ("stress", "stress"))]


def _acts_words(acts: dict) -> str:
    out = []
    for k in sorted(acts):
        c, sec, known = acts[k]
        out.append(f"{kind_words(k)} {c}×" + (f" {minutes(sec)}" if known else ""))
    return ", ".join(out)


def _weight_value(tier: str, st: dict):
    ws = st["weights"]
    if not ws:
        return None
    if tier in ("day", "week"):
        return Fraction(ws[-1]["value"])
    return mean([x["value"] for x in ws])


def _before_words(older) -> str:
    """The adjacent older line of the table, named as what it is: "the month before" — or "the
    stretch before" when that line is a partial one ("than the line before" read two ways in a newest-first table)."""
    if older is None or not older[3]:
        return "the stretch before"
    return f"the {older[0]} before"


def _change(v, before, older=None) -> str:
    """The change between two weights as they are shown (each to one decimal), so the words match the numbers."""
    dv = half_up(exact(v) * 10) - half_up(exact(before) * 10)
    if dv == 0:
        return f"the same as {_before_words(older)}"
    return f"{abs(dv) // 10}.{abs(dv) % 10} {unit()} {'more' if dv > 0 else 'less'} than {_before_words(older)}"


def _nothing(st: dict) -> bool:
    return not st["watch"] and not st["holds"] and not st["weights"] and not st["acts"] \
        and not any(st["vals"].values())


def _unreadable_words(n: int, one: bool = False) -> str:
    if one:
        return "the watch's file for this day could not be read"
    return f"{n} day's file could not be read" if n == 1 else f"{n} days' files could not be read"


# ---- the views --------------------------------------------------------------------------------------------------------
def _today_sync(days_raw_synced: str, t: date, now: datetime) -> str:
    if not days_raw_synced:
        return "the watch hasn't synced today"
    try:
        import body
        h = body._stale_hours({"synced_at": days_raw_synced, "day": t.isoformat()}, now)
        if h is not None:
            return f"the watch last synced {body._ago(h)}"
    except Exception:  # noqa: BLE001
        pass
    return f"the watch last synced at {days_raw_synced}"


def _sync_moment(x: dict | None, d: date) -> str:
    s = (x or {}).get("synced") or ""
    if re.fullmatch(r"[0-9]{2}:[0-9]{2}", s):
        return f"{d.isoformat()} {s}"
    return s[:16] if re.match(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}", s) else ""


def day_line(days: dict, es: list, d: date, t: date, now: datetime) -> str:
    st = stretch(days, es, d, d)
    label = day_label(d, t)
    if d == t:
        y = t - timedelta(days=1)
        moments = [m for m in (_sync_moment(days.get(t), t), _sync_moment(days.get(y), y)) if m]
        label += f" (today; {_today_sync(max(moments) if moments else '', t, now)})"
    x = days.get(d) or {}
    if _nothing(st) and "unreadable" not in x:
        return f"{label} — nothing"
    parts = [_unreadable_words(1, True)] if "unreadable" in x else _avg_words(st)
    top = st["best"]
    if top:
        n = len(st["holds"])
        parts.append(f"hold {mss(top['value'])}" + (f" (the longest of {n})" if n > 1 else ""))
    else:
        parts.append(f"hold {DASH}")
    if st["weights"]:
        parts.append(f"weight {wt(st['weights'][-1]['value'])}")
    acts = [a for a in x.get("acts") or []]
    if acts:
        parts.append(", ".join(kind_words(a["type"]) + (f" {minutes(a['seconds'])}" if a["seconds"] is not None else "")
                               for a in acts))
    return f"{label} — " + " · ".join(parts)


def fold_line(tier: str, st: dict, label: str, weight_before, older=None) -> str:
    if _nothing(st):
        tail = f" ({_unreadable_words(st['unreadable'])})" if st["unreadable"] else ""
        return f"{label} — no watch reading, nothing logged{tail}"
    parts = _avg_words(st)
    if st["holds"]:
        lg = list(st["longest"].values())
        parts.append(f"holds: best {mss(st['best']['value'])}, the daily longest {mss(mean([x['value'] for x in lg]))} "
                     f"on average, on {len(lg)} " + ("day" if len(lg) == 1 else "days"))
    else:
        parts.append(f"holds {DASH}")
    w = _weight_value(tier, st)
    if w is None:
        parts.append(f"weight {DASH}")
    elif tier == "week":
        parts.append(f"weight {wt(w)}")
    else:
        n = len(st["weights"])
        parts.append(f"weight {wt(w)}" + (f" (the average of {n})" if n > 1 else "")
                     + (f", {_change(w, weight_before, older)}" if weight_before is not None else ""))
    if st["acts"]:
        parts.append(_acts_words(st["acts"]))
    parts.append(f"watch: {st['watch']} of {st['n']} " + ("day" if st["n"] == 1 else "days")
                 + (f" ({_unreadable_words(st['unreadable'])})" if st["unreadable"] else ""))
    return f"{label} — " + " · ".join(parts)


# a folded tier's heading states no count: a partial line at its edge, or the house's first day, makes
# the lines under it more or fewer than the knob
_HEADS = {"day": "the last {n} days, one line a day:", "week": "then week by week ({w}):",
          "month": "then month by month:", "quarter": "then quarter by quarter:", "year": "then year by year:"}


def _head(tier: str, n: int, ws: int, day_words: str = "") -> str:
    wn = _MONDAY_2024.replace(day=1 + ws).strftime("%A")
    end = _MONDAY_2024.replace(day=1 + (ws + 6) % 7).strftime("%A")
    if tier == "day" and n == 1:
        return "today:"
    if tier == "day" and day_words:
        return day_words.format(n=n)
    return _HEADS[tier].format(n=n, w=f"{wn} to {end}")


def _more(left: int, short: bool = False) -> list:
    if not left:
        return []
    if short:
        return [f"({left} older " + ("line" if left == 1 else "lines") + " left out — `day`, `breath` and `weight` "
                "reach them)"]
    return [f"({left} older " + ("line is" if left == 1 else "lines are") + " left out to keep this short — "
            "`day`, `breath` and `weight` reach them)"]


def _fit(rows: list, top: list, bottom: list, limit: int, shorter: list | None = None) -> str:
    """rows: [(tier, text)] newest first, a tier's heading given as (tier, None). The oldest lines go first until it
    fits; a heading goes with its tier's last line; one line says how many were left out. The ceiling
    is hard, that line counted: when even the bare frame doesn't fit, the frame's shorter words are tried in turn
    (shorter: [(top, bottom), …]), and past those the text is cut at a line's end."""
    out = _fit_one(rows, top, bottom, limit, False)
    for st, sb in shorter or []:
        if len(out) <= limit:
            break
        out = _fit_one(rows, st, sb, limit, True)
    if len(out) > limit:
        cut = out[:limit]
        out = cut.rsplit("\n", 1)[0] if "\n" in cut[len(ENGINE_LINE):] else cut
    return out


def _fit_one(rows: list, top: list, bottom: list, limit: int, short_more: bool) -> str:
    rows = list(rows)
    left = 0

    def text() -> str:
        body = [r[1] if r[1] is not None else r[2] for r in rows]
        return "\n".join(top + body + _more(left, short_more) + bottom)

    out = text()
    while len(out) > limit:
        i = max((k for k, r in enumerate(rows) if r[1] is not None), default=None)
        if i is None:
            break
        tier = rows[i][0]
        del rows[i]
        left += 1
        if not any(r[0] == tier and r[1] is not None for r in rows):
            rows = [r for r in rows if r[0] != tier]
        out = text()
    return out


def _rows(t: date, first, ws: int, make, day_words: str = "") -> list:
    """The table's rows: headings and lines, newest first. make(tier, s, e, whole, older_row_span) → text or None."""
    fd, fw, fm, fq = folds()
    sp = spans(t, first, fd, fw, fm, fq, ws)
    counts = {"day": fd, "week": fw, "month": fm, "quarter": fq, "year": 0}
    rows: list = []
    seen = set()
    for i, (tier, s, e, whole) in enumerate(sp):
        older = sp[i + 1] if i + 1 < len(sp) else None
        txt = make(tier, s, e, whole, older)
        if txt is None:
            continue
        if tier not in seen:
            seen.add(tier)
            rows.append((tier, None, _head(tier, counts[tier], ws, day_words)))
        rows.append((tier, txt, None))
    return rows


def look(now: datetime | None = None) -> str:
    now = now or datetime.now()
    t = now.date()
    ws = week_starts()
    days = read_days(t)
    es, problem = read_log(t)
    firsts = [min(days)] if days else []
    firsts += [date.fromisoformat(min(x["day"] for x in es))] if es else []
    first = min(firsts) if firsts else None

    def make(tier, s, e, whole, older):
        if tier == "day":
            return day_line(days, es, s, t, now)
        before = None
        if older is not None and older[0] != "day":
            before = _weight_value(older[0], stretch(days, es, older[1], older[2]))
        return fold_line(tier, stretch(days, es, s, e), line_label(tier, s, e, whole, t), before, older)

    rows = _rows(t, first, ws, make)
    top = [ENGINE_LINE, f"{keeper()}'s numbers, newest first — what their watch recorded and what they logged "
                        f"(today is {day_label(t, date(1, 1, 1))}):"]
    if problem:
        top.append(f"({problem})")
    best = _top([x for x in es if x["kind"] == "breath"])
    bottom = [(f"their best hold ever: {mss(best['value'])}, on {day_label(date.fromisoformat(best['day']), t)}. "
               if best else "no hold is logged yet. ")
              + (f"The records begin on {day_label(first, date(1, 1, 1))}. " if first else "")
              + "Every single day stays whole — `day` opens any one by its date."]
    short_top = [ENGINE_LINE, f"{keeper()}'s numbers, newest first (today is {day_label(t, date(1, 1, 1))}):"]
    if problem:
        short_top.append("(their practice log could not be read — no hold or weight is shown)")
    mid_bottom = [(f"their best hold ever: {mss(best['value'])}, on {day_label(date.fromisoformat(best['day']), t)}. "
                   if best else "no hold is logged yet. ") + "Every single day stays whole — `day` opens any one by its date."]
    short_bottom = ["every single day stays whole — `day` opens any one by its date."]
    return _fit(rows, top, bottom, cap(), [(short_top, mid_bottom), (short_top, short_bottom)])


def _refuse(why: str) -> str:
    return f"{ENGINE_LINE}\n(refused: {why}; nothing was read)"


def check_date(raw, t: date) -> tuple[date | None, str]:
    if raw is not None and not isinstance(raw, str):  # a list, a number: said plainly, never echoed
        return None, "that isn't a date — give it as YYYY-MM-DD"
    s = str(raw or "").strip()
    if not s:
        return None, "day needs a date — give it as YYYY-MM-DD"
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", s):
        return None, f"“{s[:40]}” isn't a date — give it as YYYY-MM-DD"
    try:
        d = date.fromisoformat(s)
    except ValueError:
        return None, f"“{s}” isn't a date on the calendar — give it as YYYY-MM-DD"
    if d > t:
        return None, f"{s} is after today ({t.isoformat()}) — there are no numbers from a day still to come"
    return d, ""


def _clock(v) -> str:
    return v if isinstance(v, str) and re.fullmatch(r"[0-9]{2}:[0-9]{2}", v) else ""


def day_view(raw_date, now: datetime | None = None) -> str:
    now = now or datetime.now()
    t = now.date()
    d, why = check_date(raw_date, t)
    if d is None:
        return _refuse(why)
    es, problem = read_log(t)
    f = body_dir() / f"{d.isoformat()}.json"
    lines = [ENGINE_LINE, f"{day_label(d, date(1, 1, 1))} — {keeper()}'s day in full:"]
    if problem:
        lines.append(f"({problem})")
    if not f.exists() and not f.is_symlink():
        lines.append("the watch has no file for this day — it was not pulled then, or the watch was not worn")
        x = None
    else:
        x, bad = read_file(f)
        if x is None:
            lines.append(f"the watch's file for this day {bad} — nothing of it is shown")
        else:
            try:
                s = summary(x)
            except Exception:  # noqa: BLE001
                s = None
            if s is None:
                lines.append("the watch's file for this day could not be read — nothing of it is shown")
                x = None
            elif not s["readings"] and not s["acts"]:
                lines.append("the watch's file for this day holds no reading — the watch was off, or hadn't synced")
                lines += _note_words(x)
            else:
                lines += _day_watch(x, s)
    dl = d.isoformat()
    hs = [e for e in es if e["kind"] == "breath" and e["day"] == dl]
    if hs:
        top = _top(hs)
        lines.append(f"holds ({len(hs)}" + (f", the longest {mss(top['value'])}" if len(hs) > 1 else "") + "): "
                     + " · ".join(_entry(e, mss(e["value"])) for e in hs))
    else:
        lines.append(f"holds: {DASH}")
    wts = [e for e in es if e["kind"] == "weight" and e["day"] == dl]
    lines.append("weight: " + (" · ".join(_entry(e, wt(e["value"])) for e in wts) if wts else DASH))
    text = "\n".join(lines)
    if len(text) > cap():  # a hard ceiling: the closing words are counted in it
        more = "\n(the rest of the day is left out to keep this short)"
        text = text[:cap() - len(more)].rsplit("\n", 1)[0] + more
    return text


def _entry(e: dict, what: str) -> str:
    at = str(e.get("at") or "")[11:16]
    return (f"{at} " if re.fullmatch(r"[0-9]{2}:[0-9]{2}", at) else "") + what \
        + (f" “{' '.join(str(e['note']).split())}”" if e.get("note") else "")


def _day_watch(x: dict, s: dict) -> list[str]:
    out = []
    sl = _sub(x, "sleep")
    if s["sleep"] is not None:
        span = f"{_clock(sl.get('start'))}–{_clock(sl.get('end'))}, " if _clock(sl.get("start")) and _clock(sl.get("end")) else ""
        stages = [f"{w} {hm(sl[k])}" for k, w in (("deep", "deep"), ("light", "light"), ("rem", "REM"), ("awake", "awake"))
                  if num(sl.get(k), 0, 86400) is not None]
        line = f"the night: {span}{hm(s['sleep'])} asleep" + (f" ({', '.join(stages)})" if stages else "")
        line += f", score {half_up(s['score'])}" if s["score"] is not None else f", score {DASH}"
        r = num(sl.get("respiration"), 1, 80)
        if r is not None:
            line += f"; breathing {float(r):g}/min asleep"
        out.append(line)
    else:
        out.append(f"the night: {DASH}")
    status = x.get("hrv_status")
    status = " ".join(status.replace("_", " ").split()).lower() if isinstance(status, str) and len(status) < 40 else ""
    out.append(f"HRV {half_up(s['hrv']) if s['hrv'] is not None else DASH}" + (f" ({status})" if status else ""))
    lo, hi = num(x.get("hr_min"), 20, 250), num(x.get("hr_max"), 20, 250)
    out.append(f"resting pulse {half_up(s['rest']) if s['rest'] is not None else DASH} · low "
               f"{half_up(lo) if lo is not None else DASH} · high {half_up(hi) if hi is not None else DASH}")
    stx = _sub(x, "stress")
    smax = num(stx.get("max"), 0, 100)
    high = [p for p in (stx.get("high") if isinstance(stx.get("high"), list) else [])
            if isinstance(p, list) and len(p) == 2 and _clock(p[0]) and _clock(p[1])]
    out.append(f"stress: average {half_up(s['stress']) if s['stress'] is not None else DASH}, highest "
               f"{half_up(smax) if smax is not None else DASH}"
               + ("; high stretches " + ", ".join(f"{a}–{b}" for a, b in high[:12])
                  + (f" and {len(high) - 12} more" if len(high) > 12 else "") if high else "; no high stretch"))
    bb = _sub(x, "body_battery")
    vals = {k: num(bb.get(k), 0, 100) for k in ("now", "high", "low", "charged", "drained")}
    if any(v is not None for v in vals.values()):
        sh = {k: (half_up(v) if v is not None else DASH) for k, v in vals.items()}
        out.append(f"body battery: {sh['now']} at the last reading — high {sh['high']}, low {sh['low']}; charged "
                   f"{sh['charged']}, drained {sh['drained']}")
    else:
        out.append(f"body battery: {DASH}")
    steps = num(x.get("steps"), 0, 10 ** 6)
    resp = num(x.get("respiration"), 1, 80)
    spo2 = num(x.get("spo2"), 50, 100)
    out.append(f"steps {f'{half_up(steps):,}' if steps is not None else DASH} · breathing "
               f"{f'{float(resp):g}/min' if resp is not None else DASH} · SpO₂ "
               f"{f'{float(spo2):g}%' if spo2 is not None else DASH}")
    errs = x.get("errors") if isinstance(x.get("errors"), dict) else {}
    if s["acts"]:
        out.append("activities: " + " · ".join(
            (f"{a['start']} " if a["start"] else "") + kind_words(a["type"])
            + (f" “{a['name']}”" if a["name"] and a["name"].lower() != kind_words(a["type"]).lower() else "")
            + (f", {minutes(a['seconds'])}" if a["seconds"] is not None else "")
            + (f", average pulse {half_up(a['avg_hr'])}" if a["avg_hr"] is not None else "") for a in s["acts"]))
    elif isinstance(x.get("activities"), list) and not _kept_out(x):
        out.append("activities: none recorded on the watch")
    out += _note_words(x)
    synced = _sync_moment(s, date.fromisoformat(str(x.get("day"))[:10])) if _real(x.get("day")) else ""
    pulled = str(x.get("pulled_at") or "") if isinstance(x.get("pulled_at"), str) else ""
    pulled = pulled[:16] if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}", pulled[:16]) else ""
    if synced or pulled:
        out.append("(" + ", ".join(([f"the watch had last synced at {synced}"] if synced else [])
                                   + ([f"the house pulled this at {pulled}"] if pulled else [])) + ")")
    names = sorted(" ".join(str(k).replace("_", " ").split()) for k in errs if isinstance(k, str))[:12]
    if names:
        out.append(f"(not fetched when it was pulled: {', '.join(names)})")
    return out


def _note_words(x: dict) -> list[str]:
    """What the day file's "activities_note" says, in plain words — [] when all was well."""
    note = x.get("activities_note") if isinstance(x.get("activities_note"), dict) else {}
    if note.get("failed") is True:
        return ["(the watch's activities could not be fetched when this day was pulled)"]
    ko = _kept_out(x)
    if ko:
        n, why = ko
        return [f"({n} " + ("record from the watch was" if n == 1 else "records from the watch were")
                + " left out" + (f": {why}" if why else "") + ")"]
    return []


def _kept_out(x: dict):
    """The day file's note of activities kept out ("activities_note", body.activities): (how many, the
    reasons in plain words) — None when none was. The file may be hand-edited: a reason that isn't plain words is left
    out of the words, never shown."""
    note = x.get("activities_note")
    if not isinstance(note, dict):
        return None
    n = note.get("kept_out")
    if isinstance(n, bool) or not isinstance(n, int) or n < 1:
        return None
    why = note.get("why") if isinstance(note.get("why"), dict) else {}
    rs = [(k, c) for k, c in why.items() if isinstance(k, str) and re.fullmatch(r"[a-z0-9 ']{1,60}", k)
          and isinstance(c, int) and not isinstance(c, bool) and c > 0][:8]
    if len(rs) == 1:
        words = rs[0][0]
    else:
        words = ", ".join(f"{k} ({c})" for k, c in rs)
    return n, words


def _real(v) -> bool:
    try:
        date.fromisoformat(str(v)[:10])
        return isinstance(v, str)
    except ValueError:
        return False


# ---- breath and weight ------------------------------------------------------------------------------------------------
def breath(now: datetime | None = None) -> str:
    import practice
    now = now or datetime.now()
    t = now.date()
    es, problem = read_log(t)
    hs = [x for x in es if x["kind"] == "breath"]
    top = [ENGINE_LINE]
    if problem:
        return "\n".join(top + [f"({problem})"])
    if not hs:
        return "\n".join(top + [f"no hold is logged yet — {keeper()} keeps them from their phone."])
    best, best7 = practice.best_ever(es), practice.best_days(es, t.isoformat())
    top.append(f"{keeper()}'s breath holds, newest first — their best ever {mss(best['value'])} "
               f"({day_label(date.fromisoformat(best['day']), t)}); "
               + (f"the best of the last 7 days {mss(best7['value'])} "
                  f"({day_label(date.fromisoformat(best7['day']), t)})" if best7 else "none in the last 7 days") + ":")
    bottom = ["every hold stays in their log — `day` opens any day in full."]
    by_day: dict = {}
    for x in hs:
        by_day.setdefault(x["day"], []).append(x)

    def one(day: str) -> str:
        xs = by_day[day]
        n = len(xs)
        return (f"{day_label(date.fromisoformat(day), t)} — the longest {mss(_top(xs)['value'])}"
                + (f", of {n}" if n > 1 else ""))

    flat = [(None, one(k), None) for k in sorted(by_day, reverse=True)]
    plain = "\n".join(top + [r[1] for r in flat] + bottom)
    if len(plain) <= cap():
        return plain
    first = date.fromisoformat(min(by_day))

    def make(tier, s, e, whole, older):
        if tier == "day":
            return one(s.isoformat()) if s.isoformat() in by_day else None
        st = stretch({}, hs, s, e)
        label = line_label(tier, s, e, whole, t)
        if not st["holds"]:
            return f"{label} — no hold logged"
        lg = list(st["longest"].values())
        return (f"{label} — best {mss(st['best']['value'])}, the daily longest {mss(mean([x['value'] for x in lg]))} "
                f"on average, on {len(lg)} " + ("day" if len(lg) == 1 else "days"))

    return _fit(_rows(t, first, week_starts(), make, "the last {n} days:"), top, bottom, cap(),
                [([ENGINE_LINE, f"{keeper()}'s breath holds, newest first:"], bottom)])


def weight(now: datetime | None = None) -> str:
    import practice
    now = now or datetime.now()
    t = now.date()
    es, problem = read_log(t)
    ws = sorted([x for x in es if x["kind"] == "weight"], key=lambda x: (x["day"], x["id"]))
    top = [ENGINE_LINE]
    if problem:
        return "\n".join(top + [f"({problem})"])
    if not ws:
        return "\n".join(top + [f"no weight is kept yet — {keeper()} keeps it from their phone."])
    top.append(f"{keeper()}'s weights, newest first, as they kept them:")
    bottom = ["every weigh-in stays in their log — `day` opens any day in full."]

    def one(e: dict) -> str:
        prev = practice.weight_before(ws, e)
        at = str(e.get("at") or "")[11:16]
        head = f"{day_label(date.fromisoformat(e['day']), t)}" + (f" at {at}" if re.fullmatch(r"[0-9]{2}:[0-9]{2}", at)
                                                                     else "") + f" — {wt(e['value'])}"
        if prev is None:
            return head + ", the first in the log"
        when = "earlier that day" if prev["day"] == e["day"] else f"on {day_label(date.fromisoformat(prev['day']), t)}"
        dv = half_up((exact(e["value"]) - exact(prev["value"])) * 10)
        if dv == 0:
            return head + f", the same as {when}"
        return head + f", {abs(dv) // 10}.{abs(dv) % 10} {unit()} {'more' if dv > 0 else 'less'} than {when}"

    flat = [one(e) for e in reversed(ws)]
    plain = "\n".join(top + flat + bottom)
    if len(plain) <= cap():
        return plain
    first = date.fromisoformat(ws[0]["day"])

    def make(tier, s, e, whole, older):
        if tier == "day":
            xs = [x for x in ws if x["day"] == s.isoformat()]
            return "\n".join(one(x) for x in reversed(xs)) if xs else None
        st = stretch({}, ws, s, e)
        label = line_label(tier, s, e, whole, t)
        v = _weight_value(tier, st)
        if v is None:
            return f"{label} — no weight kept"
        before = None
        if older is not None and older[0] != "day":
            before = _weight_value(older[0], stretch({}, ws, older[1], older[2]))
        n = len(st["weights"])
        what = (f"{wt(v)}" + (" (the last of the week)" if tier == "week" and n > 1 else "")
                + (f" (the average of {n})" if tier != "week" and n > 1 else ""))
        return f"{label} — {what}" + (f", {_change(v, before, older)}" if before is not None else "")

    return _fit(_rows(t, first, week_starts(), make, "the last {n} days:"), top, bottom, cap(),
                [([ENGINE_LINE, f"{keeper()}'s weights, newest first:"], bottom)])


# ---- the friend's tool's door --------------------------------------------------------------------------------------------------
ACTIONS = ("look", "day", "breath", "weight")


def answer(action: str = "look", date_: str = "", now: datetime | None = None) -> str:
    """One call of the friend's tool: the view, or a refusal in plain words. Never raises; writes nothing."""
    a = str(action or "").strip().lower()
    try:
        if a in ("look", ""):
            return look(now)
        if a == "day":
            return day_view(date_, now)
        if a == "breath":
            return breath(now)
        if a == "weight":
            return weight(now)
    except Exception as e:  # noqa: BLE001 — a shape no one foresaw: said, never the turn's end
        try:
            print(f"  (practice look: {type(e).__name__}: {e})", flush=True)
        except Exception:  # noqa: BLE001
            pass
        return f"{ENGINE_LINE}\n(the look-back stumbled just now — nothing was read; it can be asked again)"
    return f"{ENGINE_LINE}\n(bad arguments: action is one of look, day, breath, weight — nothing was read)"
