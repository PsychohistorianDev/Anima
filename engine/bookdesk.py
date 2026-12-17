"""The book's desk (PORTFOLIO_DESK_WAKE; bookdesk.py — desk.py is the PC's desk presence): a morning brief with the
friend's reading.

Once a day, at or just after PORTFOLIO_DESK_WAKE, when the feed has a completed close newer than the last desk
morning's (no holiday calendar — the feed decides) and the book holds something: the engine fetches the numbers (the
Brief's block), keeps them in the desk's journal, and wakes the friend with them on the bell. They file their reading
with portfolio(action="brief", text=…). The bridge sends one message as soon as the reading is filed — the numbers,
the reading under them — and at PORTFOLIO_DESK_SEND at the latest: the numbers alone if no reading came. A reading
filed later goes once, with a pointer to the numbers above.

The desk's journal: memory/portfolio/desk.jsonl, append-only, under the book's lock — per morning the numbers block as
fetched (text + the closes it was made from), the readings with their times, what was sent. A restart reads it again,
so nothing is sent twice.

(PORTFOLIO_DESK_WATCH) The book holding no share and at least one name watched: the desk morning still comes, for the
watched names — every rule above as for a held book; see _names().

Figures in a reading that are not in that morning's block are LISTED under it ("check them") — never removed, never
blocked; the friend's words go out exactly as written.

(PORTFOLIO_DESK_RESEARCH / PORTFOLIO_DESK_POOL) The outside source's research page and pool page ride on the friend's
bell after the note, kept with the morning — the bell only: not the keeper's phone, not the copies (bookexport), never
a reason for a desk morning.
"""
from __future__ import annotations

import json
import math
import os
import re
import stat
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import config
import portfolio as pf

DESK = "desk.jsonl"


def now() -> datetime:
    """The clock (a test sets its own)."""
    return datetime.now()


_HHMM = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


def _clock(knob: str) -> tuple[int, int] | None:
    """A knob's clock time — exactly "HH:MM", 00:00–23:59 — or None. Never a default time no one chose."""
    raw = getattr(config, knob, None)
    m = _HHMM.fullmatch(raw) if isinstance(raw, str) else None
    return (int(m.group(1)), int(m.group(2))) if m else None


def set_knob() -> bool:
    """PORTFOLIO_DESK_WAKE set at all (anything but ""/absent)."""
    raw = getattr(config, "PORTFOLIO_DESK_WAKE", "")
    return True if raw is None else str(raw).strip() != ""  # None is set — to something that isn't a time


def bad_knob() -> str:
    """The sentence when the desk is asked for with a time that isn't one ("" when all is well): the desk is off then."""
    if not set_knob():
        return ""
    for k in ("PORTFOLIO_DESK_WAKE", "PORTFOLIO_DESK_SEND"):
        if _clock(k) is None:
            return f"{k} isn't a time — the desk wake is off"
    if _clock("PORTFOLIO_DESK_SEND") <= _clock("PORTFOLIO_DESK_WAKE"):
        return "PORTFOLIO_DESK_SEND isn't after PORTFOLIO_DESK_WAKE — the desk wake is off"
    if _days()[1]:
        return _days()[1]
    if hasattr(config, "PORTFOLIO_DESK_UNTIL"):
        if _clock("PORTFOLIO_DESK_UNTIL") is None:
            return "PORTFOLIO_DESK_UNTIL isn't a time — the desk wake is off"
        if _clock("PORTFOLIO_DESK_UNTIL") <= _clock("PORTFOLIO_DESK_SEND"):
            return "PORTFOLIO_DESK_UNTIL isn't after PORTFOLIO_DESK_SEND — the desk wake is off"
    return ""


def on() -> bool:
    return set_knob() and not bad_knob() and bool(getattr(config, "PORTFOLIO_ON", False))


# ---- the desk's days (PORTFOLIO_DESK_DAYS) -----------------------------------------------------------------------
def _days() -> tuple[str, str]:
    """PORTFOLIO_DESK_DAYS as the wake asks keep every= ("" every day, "workdays", or weekday numbers "6,0,1"), and the
    sentence when it isn't days ("" when it is). ""/"all"/absent: every day, as before."""
    raw = getattr(config, "PORTFOLIO_DESK_DAYS", "")
    if isinstance(raw, (list, tuple)):
        raw = ", ".join(str(x) for x in raw)
    w = str(raw if raw is not None else "?").strip().lower()
    if w in ("", "all"):
        return "", ""
    try:
        import wakeask
        e = wakeask._every(w)
    except Exception:  # noqa: BLE001
        e = ""
    if e == "day":
        return "", ""
    if not e:
        return "", "PORTFOLIO_DESK_DAYS isn't days — the desk wake is off"
    return e, ""


def desk_day(d) -> bool:
    """A day the desk works: the keeper's work week exactly as the wake asks' every="workdays" (days off respected), or the
    weekdays named; every day without the knob."""
    every, bad = _days()
    if bad:
        return False
    if not every:
        return True
    try:
        import wakeask
        return bool(wakeask._matches(every, d if isinstance(d, date) else date.fromisoformat(str(d))))
    except Exception:  # noqa: BLE001
        return False


def hold_on() -> bool:
    """PORTFOLIO_DESK_HOLD: the message waits for the send time even when the reading is filed earlier."""
    return bool(getattr(config, "PORTFOLIO_DESK_HOLD", False))


# ---- the analyst's note — an outside source's facts and open questions, read as data -----------------------------
_NAMES_LAST = [None, 0.0]  # what names.json last said (without its time), when it was last looked at
_NAMES_ERR = [""]          # the last failure said, so a lasting one is said once


def analyst_on() -> bool:
    return bool(getattr(config, "PORTFOLIO_ANALYST", False)) and bool(getattr(config, "PORTFOLIO_ON", False))


def _analyst_dir() -> Path | None:
    raw = str(getattr(config, "PORTFOLIO_ANALYST_DIR", "") or "").strip()
    return Path(raw) if raw else None


def names_payload() -> dict:
    """What the analyst may know: the symbols held and watched, with their names and currencies — nothing else (no
    quantities, prices paid, cash, records, notes or ledgers); with PORTFOLIO_ANALYST_AMOUNTS, each holding's quantity
    and what was paid too (_amounts), and "amounts": true."""
    cache = pf._read("prices.json", {})
    cache = cache if isinstance(cache, dict) else {}

    def one(sym, name, cur) -> dict:
        nm = name or (cache.get(str(sym).upper()) or {}).get("name") if isinstance(cache.get(str(sym).upper()), dict) else name
        return {"symbol": str(sym), "name": str(nm or ""), "currency": str(cur or "")}
    # a book or a watch list that can't be read raises: the names.json there stays as it was
    rp = pf.replay(pf.load(pf.open_book())["records"])
    amounts = bool(getattr(config, "PORTFOLIO_ANALYST_AMOUNTS", False))
    held = [dict(one(s, "", h.get("currency")), **(_amounts(h) if amounts else {}))
            for s, h in sorted(rp["positions"].items()) if h["qty"] > 0]
    watching = []
    if getattr(config, "PORTFOLIO_WATCH", False):
        import bookwatch
        watching = [one(x.get("symbol"), x.get("name"), x.get("currency")) for x in bookwatch.watching(bookwatch.load())]
    out = {"written": datetime.now().isoformat(timespec="seconds"), "holdings": held, "watching": watching}
    if amounts:
        out["amounts"] = True
    if getattr(config, "SIZE_ON", False):  # a name the keeper asked about with /read: the night's research first
        try:
            import booksize
            nxt = booksize.research_next()
            if nxt:
                out["research_next"] = nxt
        except Exception:  # noqa: BLE001
            pass
    return out


def _amounts(h: dict) -> dict:
    """PORTFOLIO_ANALYST_AMOUNTS: the shares held and what was paid — the replay's own numbers, in the holding's
    currency as the book keeps it (its main unit: pounds, not pence — minor-unit quotes are converted on the way in),
    fees included, splits counted."""
    q = round(float(h["qty"]), 6)
    qty = int(q) if q == int(q) else q
    cost = float(h["cost"])
    return {"quantity": qty, "paid_per_share": round(cost / float(h["qty"]), 4), "paid_total": round(cost, 2)}


def write_names(force: bool = False, every_s: float = 60.0) -> bool:
    """names.json in the analyst's folder (temp + rename), when what it says changed (looked at once a minute at most)
    or when forced (the bridge's start). The folder made if missing; a failure said in the book's log, never raised."""
    if not analyst_on():
        return False
    if not force and time.time() - _NAMES_LAST[1] < every_s:
        return False
    _NAMES_LAST[1] = time.time()
    try:
        d = _analyst_dir()
        if d is None:
            return False
        data = names_payload()
        same = {k: v for k, v in data.items() if k != "written"}
        if not force and same == _NAMES_LAST[0] and (d / "names.json").exists():
            return False
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f".names.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(d / "names.json")
        _NAMES_LAST[0] = same
        _NAMES_ERR[0] = ""
        return True
    except Exception as e:  # noqa: BLE001
        said = f"the analyst's names.json was not written: {type(e).__name__}: {e}"
        if said != _NAMES_ERR[0]:  # said when the error changes, not every minute
            _NAMES_ERR[0] = said
            try:
                pf._log(said)
            except Exception:  # noqa: BLE001
                pass
        return False


_NOTE_NAME = re.compile(r"\d{4}-\d{2}-\d{2}\.md")
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]")


def _cut(text: str, cap: int, tail: str) -> str:
    """Cut at a paragraph (else a line, else a word) under cap, with the tail said."""
    if len(text) <= cap:
        return text
    for sep in ("\n\n", "\n", " "):
        k = text.rfind(sep, 0, cap)
        if k >= cap // 3:
            return text[:k].rstrip() + "\n" + tail
    return text[:cap].rstrip() + "\n" + tail


def clean_note(raw: str, cap: int | None = None) -> str:
    """An outside model's words as data: reserved tokens made plain (the engine's defang), a line that imitates an engine
    line made plain ("[engine" → "[ engine"), control characters taken out, capped at PORTFOLIO_ANALYST_CHARS at a
    paragraph with "(shortened)". Never executed, never read for instructions. cap: a page's own cap (the research
    page's, the pool page's) — the same steps."""
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n")
    text = _CTRL.sub("", text)
    try:
        import ollama_client
        text = ollama_client.defang(text)[0]
    except Exception:  # noqa: BLE001
        text = text.replace("<", "⟨").replace(">", "⟩")
    # the leading space of both stays on its own line: "\s*" would run across blank lines (quadratic on a page of them);
    # the output is the same
    text = re.sub(r"(?im)^([^\S\n]*)([\[(［⟦])(\s*)(engine)", lambda m_: f"{m_.group(1)}{m_.group(2)} {m_.group(4)}", text)
    text = re.sub(r"(?m)^([^\S\n]*)\*(\*?\()", lambda m_: f"{m_.group(1)}* {m_.group(2)}", text)  # "*(" / "**(" — the engine's italic asides
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if cap is None:
        cap = int(getattr(config, "PORTFOLIO_ANALYST_CHARS", 6000) or 6000)
    return _cut(text, cap, "(shortened)")


def analyst_note(day: str | None = None, at: datetime | None = None) -> dict | None:
    """The analyst's note for a desk morning: the file named for that morning's date (YYYY-MM-DD.md) in the analyst's
    folder, written within PORTFOLIO_ANALYST_FRESH_H hours — or, with no day (a test), the newest dated file that fresh
    and not after today. {"text", "written" (HH:MM), "file"}, or None."""
    if not analyst_on():
        return None
    d = _analyst_dir()
    if d is None:
        return None
    return _dated_page(d, day, at, None)


def _fresh_s() -> float:
    return float(getattr(config, "PORTFOLIO_ANALYST_FRESH_H", 12) or 12) * 3600


def _dated_page(d: Path, day: str | None, at: datetime | None, cap: int | None, plain: bool = False) -> dict | None:
    """The note's way of finding a dated page in folder d — the note's own (cap None), or the pool page's."""
    t = at or now()
    fresh = _fresh_s()
    try:
        if day:
            cands = [d / f"{day}.md"]
        else:
            cands = sorted((q for q in d.iterdir() if _NOTE_NAME.fullmatch(q.name) and q.name[:10] <= t.date().isoformat()),
                           key=lambda q: q.name, reverse=True)
        for q in cands:
            got = _page(q, fresh, cap, plain)
            if got is None:
                continue
            return {"text": got[0], "written": datetime.fromtimestamp(got[1].st_mtime).strftime("%H:%M"), "file": q.name}
    except OSError:
        return None
    return None


def _page(q: Path, fresh: float, cap: int | None, plain: bool = False) -> tuple[str, os.stat_result] | None:
    """One outside page by the note's tests: (its cleaned text, its stat), or None. A failure to read it once it is found
    raises OSError (the caller's, as for the note). plain: a page (research, pool) — _plain() too."""
    try:
        st = os.lstat(q)
    except OSError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None  # a symlink, a folder, a pipe: not a note
    age = time.time() - st.st_mtime
    if not NOTE_SETTLE_S <= age <= fresh:
        return None  # still being written (under a minute old: the next tick), or not fresh
    with open(q, "rb") as fh:
        data = fh.read(2 * 1024 * 1024)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):  # UTF-16 with its BOM (some shells write it by default)
        raw = data.decode("utf-16", "replace")
    elif b"\x00" in data:
        return None  # binary, not a note
    else:
        raw = data.decode("utf-8-sig", "replace")
    text = _plain(clean_note(_plain(raw), cap)) if plain else clean_note(raw, cap)
    if len(re.sub(r"\W", "", text)) < 20:
        return None
    return text, st


# ---- the outside source's research page and pool page on the friend's bell (PORTFOLIO_DESK_RESEARCH, _POOL) -------
# Outside text, as the note is: found by the note's tests, cleaned by its steps, kept with the morning, shown on the
# friend's bell only. Never sent to the keeper's phone, never copied (bookexport); never a reason for a desk morning.
# research/history/ and pool/pool.json are not read. A page still being written (under NOTE_SETTLE_S) is not taken: it
# is not on that morning's bell.
_RESEARCH_HEAD = re.compile(r"Research\s+[—–-]\s+(\S+)\s+\(")
_SYMBOL = re.compile(r"[A-Za-z0-9.^=_-]{1,15}")  # the only name the engine says from a page: anything else, no name
_RESEARCH_FILE = re.compile(r"[A-Za-z0-9._^=-]{1,40}\.[mM][dD]")  # the only file names taken: any other, not there
# a page's own extra cleaning (the note's path is not touched): the chat markers of newer models ("<|…", "…|>") made
# plain, and the invisible characters the note's cleaning leaves (U+061C, U+2060–U+2064, U+FFF9–U+FFFB, the tag block
# U+E0000–U+E007F) taken out
_INVISIBLE = re.compile("[؜⁠-⁤￹-￻\U000e0000-\U000e007f]")


def _plain(text: str) -> str:
    """Applied before the note's cleaning (so its line-start checks see the plain line) and after it."""
    return _INVISIBLE.sub("", text).replace("<|", "⟨|").replace("|>", "|⟩")


def _page_cap(knob: str) -> int:
    """A page's cap: a whole number above 0, else 4500."""
    v = getattr(config, knob, 4500)
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 4500


def research_on() -> bool:
    return bool(getattr(config, "PORTFOLIO_DESK_RESEARCH", False)) and analyst_on()


def pool_on() -> bool:
    return bool(getattr(config, "PORTFOLIO_DESK_POOL", False)) and analyst_on()


def _symbol_ok(s) -> str:
    """A plain symbol, with at least one letter or digit ("..", "-", "^" are not names), as written; else ""."""
    return s if isinstance(s, str) and _SYMBOL.fullmatch(s) and re.search(r"[A-Za-z0-9]", s) else ""


def _research_symbol(text: str, fname: str) -> str:
    """The name a page is about: line 1's "Research — <SYMBOL> (" when line 1 has that form, else the file's name —
    either only if it is a plain symbol ("" when not: the page rides without a name)."""
    m = _RESEARCH_HEAD.match(text.split("\n", 1)[0])
    return _symbol_ok(m.group(1) if m else fname[:-3])


def research_page() -> dict | None:
    """The research page for a desk morning: a regular *.md file directly in the outside source's research/ folder, by
    the note's tests; of several, the newest by file time. {"symbol" ("" when none usable), "text", "written", "file"}."""
    if not research_on():
        return None
    d = _analyst_dir()
    if d is None:
        return None
    fresh = _fresh_s()
    cap = _page_cap("PORTFOLIO_RESEARCH_CHARS")
    try:
        cands = []
        for q in (d / "research").iterdir():
            if not _RESEARCH_FILE.fullmatch(q.name):
                continue  # a name the journal could not keep whole (a line separator, undecodable bytes): not there
            try:
                st = os.lstat(q)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):  # never history/, a folder or a symlink
                cands.append((st.st_mtime, q.name, q))
        for _mt, _nm, q in sorted(cands, reverse=True):
            got = _page(q, fresh, cap, True)
            if got is None:
                continue
            return {"symbol": _research_symbol(got[0], q.name), "text": got[0],
                    "written": datetime.fromtimestamp(got[1].st_mtime).strftime("%H:%M"), "file": q.name}
    except OSError:
        return None
    return None


def pool_page(day: str | None = None, at: datetime | None = None) -> dict | None:
    """The pool page for a desk morning: pool/<the morning's day>.md in the outside source's folder, by the note's tests
    (no day — a test run: the newest dated one that fresh, as the note). {"text", "written", "file"}."""
    if not pool_on():
        return None
    d = _analyst_dir()
    if d is None:
        return None
    return _dated_page(d / "pool", day, at, _page_cap("PORTFOLIO_POOL_CHARS"), True)


_PAGE_SAID: set = set()  # the mornings whose page failure was said in the book's log: once a morning


def _page_fault(day: str, key: str, e: Exception) -> None:
    if day in _PAGE_SAID:
        return
    _PAGE_SAID.add(day)
    try:
        pf._log(f"the analyst's {key} page was not read for the desk morning of {day}: {type(e).__name__}: {e}")
    except Exception:  # noqa: BLE001
        pass


def _kept_page(m: dict, key: str) -> dict | None:
    """A page kept with a morning as the bell can show it: a dict with its text and its time; anything else, none."""
    page = m.get(key)
    if not isinstance(page, dict) or not isinstance(page.get("text"), str) or not page.get("text"):
        return None
    if not isinstance(page.get("written"), str) or not _HHMM.fullmatch(page["written"]):
        return None
    return page


def _keeps_pages(sym: str) -> bool:
    """A name the friend can keep their own pages on now: held or watched (the note's own test)."""
    try:
        import bookwatch
        if not bookwatch.on():
            return False
        s = str(sym or "").upper()
        return bool(s) and s == bookwatch._sym(s) and (s in bookwatch._held() or bookwatch.entry(s) is not None)
    except Exception:  # noqa: BLE001
        return False


def _boxed(text: str, end: str) -> list[str]:
    """A page on the friend's bell as the note is: every line under "│ ", its end said."""
    return [f"│ {x}" if x else "│" for x in str(text or "").split("\n")] + [end]


NOTE_SETTLE_S = 60  # a note modified in the last minute may be half written: taken at a later tick


def note_pending(day: str) -> bool:
    """The day's note file is there but under NOTE_SETTLE_S old: worth looking again at the next tick."""
    d = _analyst_dir()
    if not analyst_on() or d is None:
        return False
    try:
        st = os.lstat(d / f"{day}.md")
        return stat.S_ISREG(st.st_mode) and time.time() - st.st_mtime < NOTE_SETTLE_S
    except OSError:
        return False


def note_block(note: dict) -> list[str]:
    """The note on the friend's bell: outside text, and it looks it — every line under "│ ", its end said."""
    return [f"│ {x}" if x else "│" for x in str(note.get("text") or "").split("\n")] + ["— end of the analyst's note —"]


def note_short(note: dict) -> tuple[str, bool]:
    """The note for the 06:00 message: PORTFOLIO_ANALYST_SHORT characters at a paragraph; (text, shortened)."""
    text = str((note or {}).get("text") or "")
    cap = int(getattr(config, "PORTFOLIO_ANALYST_SHORT", 1200) or 1200)
    if len(text) <= cap:
        return text, False
    return _cut(text, cap, "(shortened — 📄 the whole note)"), True


def note_of(day: str) -> dict | None:
    """The note kept with that day's desk morning (the real one first, then a test's)."""
    for kind in ("morning", "late_note", "test_morning"):
        ms = [e for e in _of_day(day, kind) if e.get("note")]
        if ms:
            return ms[-1]["note"]
    return None


# ---- since the last desk morning, after skipped days ---------------------------------------------------------
def _gap_lines(day: str) -> list[str]:
    """The first desk morning after one or more days the desk doesn't work: each holding's move from the close that
    morning showed to the latest, and their sum — the day's own move covers only the last session."""
    if not _days()[0]:
        return []
    ms = [e for e in entries() if e.get("type") == "morning" and not e.get("adhoc") and str(e.get("day")) < day
          and (e.get("held") or e.get("watch"))]  # a watch-only morning is a desk morning too: what it held, nothing
    if not ms:
        return []
    lm = ms[-1]
    try:
        a, b = date.fromisoformat(str(lm["day"])), date.fromisoformat(day)
    except ValueError:
        return []
    if not any(not desk_day(a + timedelta(days=k)) for k in range(1, (b - a).days)):
        return []
    try:
        rp = pf.replay(pf.load(pf.open_book())["records"])
    except Exception:  # noqa: BLE001
        return []
    out, sums = [f"since the last desk morning ({day_label(lm['day'])})"], {}
    then = lm.get("held") or {}
    for s_, h in sorted(rp["positions"].items()):
        if h["qty"] <= 0:
            continue
        q = pf.quote(s_, until=time.time() + pf.BRIEF_PRICE_S)
        P = pf._move(q)["price"] if q.get("ok") else None
        cur = h["currency"]
        was = then.get(s_)
        if P is None:
            out.append(f"  {s_}: no price now")
            continue
        if not was:
            out.append(f"  {s_} ×{h['qty']:g}: bought since — not in the sum")
            continue
        if was[0] is None:
            out.append(f"  {s_} ×{h['qty']:g}: not in the sum (not priced that morning)")
            continue
        p0, q0 = float(was[0]), float(was[1])
        n = min(q0, h["qty"])
        amt = n * (P - p0)
        sums[cur] = sums.get(cur, 0.0) + amt
        out.append(f"  {s_} ×{h['qty']:g}  {pf.money(p0, cur)} → {pf.money(P, cur)}: {pf._pct(P / p0 - 1)} · {pf._signed(amt, cur)}"
                   + (f" ({n:g} of them held through)" if abs(n - h["qty"]) > 1e-9 else ""))
    if sums:
        out.append("  together " + " · ".join(pf._signed(v, c) for c, v in sorted(sums.items())) + " (prices only)")
    return out if len(out) > 1 else []


def _held_now() -> dict:
    """{symbol: [price shown, qty, currency]} — kept with a desk morning, for the next one after skipped days."""
    out = {}
    try:
        rp = pf.replay(pf.load(pf.open_book())["records"])
        for s_, h in rp["positions"].items():
            if h["qty"] > 0:
                q = pf.quote(s_, until=time.time() + pf.BRIEF_PRICE_S)
                P = pf._move(q)["price"] if q.get("ok") else None
                out[s_] = [P, h["qty"], h["currency"]]  # P None: held, not priced that morning
    except Exception:  # noqa: BLE001
        pass
    return out


def _no_session(block: str, watch: bool = False) -> str:
    """A morning that came for the analyst's note alone: no new session since the last desk morning — said, and
    the day's sum not repeated as if new. watch: a watch-only morning (PORTFOLIO_DESK_WATCH), judged on the watched
    names alone — a yardstick may have had a session the watched names did not, so the sentence speaks of them."""
    out = []
    for line in block.splitlines():
        if line.startswith("the day "):
            out.append("the day: no new session since the last desk morning")
            continue
        out.append(line)
        if line == "the book":
            out.append("(no new session for the watched names since the last desk morning — their moves below are the last "
                       "session's, already shown)" if watch else
                       "(no new session since the last desk morning — the moves below are the last session's, already shown)")
    return "\n".join(out)


def _with_gap(block: str, gap: list[str]) -> str:
    if not gap:
        return block
    lines = block.splitlines()
    k = lines.index("yardsticks") if "yardsticks" in lines else len(lines)
    return "\n".join(lines[:k] + gap + lines[k:])


def _at(day: date, knob: str) -> datetime:
    h, m = _clock(knob) or (23, 59)  # (only reached when on(): both are real times)
    return datetime(day.year, day.month, day.day, h, m)


def wake_at(day: date) -> datetime:
    return _at(day, "PORTFOLIO_DESK_WAKE")


def send_at(day: date) -> datetime:
    return _at(day, "PORTFOLIO_DESK_SEND")


def until_at(day: date) -> datetime:
    """The end of the desk's morning (PORTFOLIO_DESK_UNTIL; 10:00 when the knob isn't there)."""
    h, m = _clock("PORTFOLIO_DESK_UNTIL") or (10, 0)
    return max(datetime(day.year, day.month, day.day, h, m), send_at(day) + timedelta(minutes=1))


FEED_TRIES = 3          # a dead feed: tried at the wake time and RETRY_MIN after each try, three in all
FEED_RETRY_MIN = 10


def day_label(d) -> str:
    d = d if isinstance(d, (date, datetime)) else date.fromisoformat(str(d))
    return f"{d:%a} {d:%b} {d.day}"


# ---- the journal -------------------------------------------------------------------------------------------------
def entries() -> list[dict]:
    f = pf.folder() / DESK
    out = []
    try:
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                e = json.loads(line)
                if isinstance(e, dict):
                    out.append(e)
            except ValueError:
                continue
    except OSError:
        pass
    return out


_STEP_PAST = ("reading", "test_reading")  # entries later known by their t (a sent message's reading_t)


def _append(e: dict) -> bool:
    """One line added, under the book's lock (an append — nothing before it is rewritten). A reading's t — how
    its message is later known as sent — is made later than every reading of its day and every desk message sent that
    day (a test reading: later than every test reading). Two readings filed in one tick of a coarse clock (Windows'
    is 15.6 ms on older Pythons) stay two, and one filed in the tick its morning's message went is still after it.
    Where the clock has moved on, nothing changes."""
    try:
        with pf._locked():
            if e.get("type") in _STEP_PAST and isinstance(e.get("t"), (int, float)):
                kin = (lambda x: x.get("type") == "test_reading") if e["type"] == "test_reading" else (
                    lambda x: x.get("type") == "reading" or (x.get("type") == "sent" and x.get("what") in ("morning", "reading")))
                last = max((float(x["t"]) for x in _of_day(str(e.get("day"))) if kin(x)
                            and isinstance(x.get("t"), (int, float)) and not isinstance(x.get("t"), bool)), default=0.0)
                if e["t"] <= last:
                    e["t"] = last + 0.001
            pf.folder().mkdir(parents=True, exist_ok=True)
            with open(pf.folder() / DESK, "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
            return True
    except (pf.BookBusy, OSError):
        return False


def _of_day(day: str, kind: str | None = None) -> list[dict]:
    return [e for e in entries() if e.get("day") == day and (kind is None or e.get("type") == kind)]


def morning(day: str) -> dict | None:
    m = _of_day(day, "morning")
    return m[-1] if m else None


def reading(day: str) -> dict | None:
    """The day's reading for delivery: the latest one filed."""
    r = _of_day(day, "reading")
    return r[-1] if r else None


def last_readings(n: int = 3, before: str | None = None) -> list[dict]:
    """The friend's last n readings, one per day (each day's latest), newest last."""
    by_day: dict[str, dict] = {}
    for e in entries():
        if e.get("type") in ("reading", "test_reading") and (before is None or str(e.get("day")) < before):
            by_day[str(e.get("day"))] = e
    return [by_day[d] for d in sorted(by_day)][-n:]


def paused() -> bool:
    return bool(pf.state().get("desk_paused"))


def set_paused(yes: bool) -> bool:
    try:
        with pf._locked():
            s = pf.state()
            if yes:
                s["desk_paused"] = True
            else:
                s.pop("desk_paused", None)
            return pf._write("state.json", s)
    except pf.BookBusy:
        return False


# ---- the morning -------------------------------------------------------------------------------------------------
def _symbols() -> list[str]:
    return _names()[0]


def watch_on() -> bool:
    """PORTFOLIO_DESK_WATCH: a book that holds no share has a desk morning for its watched names."""
    return bool(getattr(config, "PORTFOLIO_DESK_WATCH", False)) and bool(getattr(config, "PORTFOLIO_WATCH", False))


def _watched() -> list[str]:
    """The watched names, in the list's order ([] when the list is off, empty or can't be read)."""
    try:
        import bookwatch
        if not bookwatch.on():
            return []
        return list(dict.fromkeys(str(e.get("symbol")) for e in bookwatch.watching() if e.get("symbol")))
    except Exception:  # noqa: BLE001
        return []


def _names() -> tuple[list[str], list[str]]:
    """The morning's names, and the watched names when the morning is a watch-only one ([] when not). Held: the holdings,
    then the yardsticks not among them. (PORTFOLIO_DESK_WATCH) Nothing held: the watched names, then the yardsticks not
    among them. Nothing held and nothing watched (or the knob off): none — no desk morning."""
    try:
        rp = pf.replay(pf.load(pf.open_book())["records"])
    except pf.BookUnreadable:
        return [], []
    held = [s for s, h in sorted(rp["positions"].items()) if h["qty"] > 0]
    idx = [s for s in (getattr(config, "PORTFOLIO_INDICES", None) or []) if s not in held]
    if held:
        return held + idx, []
    watch = _watched() if watch_on() else []
    if not watch:
        return [], []
    return watch + [s for s in idx if s not in watch], watch


def _last_morning() -> dict:
    ms = [e for e in entries() if e.get("type") == "morning"
          and not (_days()[0] and e.get("adhoc"))]  # with desk days: the last DESK morning's, not a reading's "From the desk"
    return ms[-1] if ms else {}


def _last_closes() -> dict:
    return dict(_last_morning().get("closes") or {})


def _new_session(closes: dict, watch: list[str], fresh: list[str] | None = None) -> bool:
    """A close newer than the last desk morning's. A held morning after a held one: as before. A watch-only morning
    judges only closes fetched fresh this morning: the watched names' when any has one, else the yardsticks' (a stale
    close never makes a morning quiet; nothing fresh at all is the dead feed, decided before this). Where a watch-only
    morning is involved (this one or the last), a name the last morning had no close for is new when its close is dated
    on or after that morning's own day — a name added, or bought, is not a session by itself."""
    lm = _last_morning()
    last = dict(lm.get("closes") or {})
    if not (watch or lm.get("watch")):
        return any(str(c) > str(last.get(s, "")) for s, c in closes.items())
    judged = closes
    if watch:
        fresh_ = set(closes if fresh is None else fresh)
        judged = ({s: c for s, c in closes.items() if s in watch and s in fresh_}
                  or {s: c for s, c in closes.items() if s in fresh_})
    lday = str(lm.get("day") or "")
    return any((str(c) > str(last[s])) if s in last else (str(c) >= lday) for s, c in judged.items())


def due(at: datetime | None = None) -> bool:
    """A desk wake to have now: inside the window (the wake time until PORTFOLIO_DESK_UNTIL — the PC may have been off at
    night), no desk wake yet today, nothing-new not decided, not paused, no guest seated, the book holding something
    (PORTFOLIO_DESK_WATCH: or, holding no share, a name watched). The numbers may have gone alone already (the bridge):
    the wake still comes, once."""
    if not on():
        return False
    t = at or now()
    d = t.date()
    if not (wake_at(d) <= t < until_at(d)):
        return False
    if not desk_day(d):  # not a desk day: no desk wake
        return False
    if paused() or pf.guest_here():
        return False
    day = d.isoformat()
    if woke(day) or _of_day(day, "quiet"):
        return False
    tries = len(_of_day(day, "nofeed"))  # a dead feed: tried again after FEED_RETRY_MIN, FEED_TRIES in all
    if tries >= FEED_TRIES or t < wake_at(d) + timedelta(minutes=FEED_RETRY_MIN * tries):
        return False
    return bool(_symbols())


def woke(day: str) -> bool:
    """A desk wake this day already (a "woke" mark, or a morning the heartbeat made before the marks existed)."""
    return any(e.get("type") == "woke" or (e.get("type") == "morning" and e.get("by") == "heartbeat") for e in _of_day(day))


def for_wake(at: datetime | None = None, test: bool = False) -> dict | None:
    """The morning the desk wake reads: one the bridge already sent, if under 60 minutes old; else fresh numbers,
    kept as that morning's (the journal keeps both); else — no morning yet — the usual check for something new. The
    wake is marked, once a day. test: a test run the keeper asked for — fresh numbers, kept as the test's, never the
    day's."""
    t = at or now()
    if test:
        return prepare(t, test=True)
    day = t.date().isoformat()
    m = morning(day)
    if m is not None:
        try:
            made = (datetime.fromisoformat(str(m["made"])) if m.get("made")
                    else datetime.fromtimestamp(float(m.get("t"))))  # a morning from before "made" existed: its own time
            age = (t - made).total_seconds()
        except (ValueError, TypeError):
            age = 1e9
        if age >= 60 * 60 or m.get("adhoc"):
            m = prepare(t, force=True)
    else:
        m = prepare(t)
    if m is not None:
        _append({"type": "woke", "day": day, "t": time.time(), "at": t.strftime("%H:%M")})
    return m


def numbers_sent_at(day: str) -> str:
    """When the morning's numbers went to the keeper's phone ("" if not yet)."""
    ms = [x for x in _of_day(day, "sent") if x.get("what") == "morning"]
    return str(ms[0].get("at") or "") if ms else ""


def prepare(at: datetime | None = None, by: str = "heartbeat", force: bool = False, adhoc: bool = False,
            test: bool = False) -> dict | None:
    """The morning's numbers fetched and kept: the morning entry, or None (and the day marked "quiet" — nothing new — or
    "nofeed" — prices could not be fetched). force: made even with nothing new (a reading waits for its numbers).
    test: a test run's numbers — a "test_morning", never the day's morning, its closes or its tries; the friend's adds
    not marked as told; a failure kept as the test's ("test_fail")."""
    t = at or now()
    day = t.date().isoformat()
    syms, watch = _names()
    if not syms:
        if test:
            _test_clear()
            _append({"type": "test_fail", "day": day, "t": time.time(), "why": "the book holds nothing to read"})
        return None
    closes, fetched, ok = {}, 0, []
    for s in syms:
        q = pf.quote(s, until=time.time() + pf.BRIEF_PRICE_S)
        if q.get("ok") and not q.get("stale"):
            fetched += 1
            ok.append(s)
        if q.get("ok") and q.get("close_date"):
            closes[s] = q["close_date"]
    if not fetched:
        if test:  # the request kept: tried again each minute until it lapses; said on the phone at once
            _test_mark("prices could not be fetched")
        else:
            _append({"type": "nofeed", "day": day, "t": time.time(), "by": by})
        return None
    if test:
        force = True
    new = _new_session(closes, watch, ok)
    note_only = False
    if not new and not force and not adhoc and analyst_on() and analyst_note(day, t):
        new = note_only = True  # a fresh analyst's note is something new: the desk comes, the session already shown is said
    if not new and not force and not adhoc and note_pending(day):
        return None  # a note still being written: the next tick looks again (nothing marked)
    if not new and not force:
        _append(dict({"type": "quiet", "day": day, "t": time.time(), "by": by}, **({"watch": True} if watch else {})))
        return None
    text = pf.brief(pf.open_book(), t, watch_all=True) if watch else pf.brief(pf.open_book(), t)
    extra = {"watch": True} if watch else {}  # a watch-only morning, so marked
    gap = [] if adhoc else _gap_lines(day)
    if _days()[0] and not adhoc:
        extra["held"] = _held_now()
    if analyst_on() and not adhoc:
        extra["note"] = analyst_note(None if test else day, t)
    if not adhoc:  # the research page and the pool page, kept with the morning as the note is (none: no key)
        for key, on_, get in (("research", research_on, lambda: research_page()),
                              ("pool", pool_on, lambda: pool_page(None if test else day, t))):
            if not on_():
                continue
            try:
                page = get()
            except Exception as e:  # noqa: BLE001 — a page that can't be read never touches the morning
                page = None
                _page_fault(day, key, e)
            if page:
                extra[key] = page
    if test:
        block = _with_gap("\n".join(text.splitlines()[1:]).strip("\n"), gap)
        idx = {str(x) for x in (getattr(config, "PORTFOLIO_INDICES", None) or [])}
        m = {"type": "test_morning", "day": day, "t": time.time(), "at": t.strftime("%H:%M"), "made": t.isoformat(timespec="seconds"),
             "by": by, "block": block, "closes": closes,
             "counts": dict({"holdings": 0 if watch else len([s for s in ok if s not in idx]),  # watched names aren't holdings
                             "yardsticks": len([s for s in ok if s in idx]),
                             "movers": _watch_movers(block)}, **({"watched": len([s for s in ok if s in watch])} if watch else {})),
             **{k: v for k, v in extra.items() if k not in ("held", "watch")}}
        return m if _append(m) else None
    if getattr(config, "PORTFOLIO_WATCH", False):  # the friend's adds were in this morning's numbers: not said again
        try:
            import bookwatch
            bookwatch.mark_briefed()
        except Exception:  # noqa: BLE001
            pass
    block = "\n".join(text.splitlines()[1:]).strip("\n")  # the Brief, its header line left to the bell and the message
    block = _with_gap(block, gap)
    if note_only:
        block = _no_session(block, watch=True) if watch else _no_session(block)
    m = {"type": "morning", "day": day, "t": time.time(), "at": t.strftime("%H:%M"), "made": t.isoformat(timespec="seconds"),
         "by": by, "adhoc": bool(adhoc), "block": block,
         "closes": closes, **extra}
    if not _append(m):
        return None
    return m


# ---- the bell ----------------------------------------------------------------------------------------------------
def bell(m: dict, at: datetime | None = None) -> str:
    """The words the friend reads at the desk wake — the block is the one kept for the morning: what they read is what
    the keeper gets."""
    t = at or now()
    if m.get("type") == "test_morning":  # a test run: said so, first
        first = (f"The desk — {day_label(t)}, {t:%H:%M} — a test run your keeper asked for, outside the morning. This "
                 "wake is the house's, for the morning brief your keeper set up.")
    else:
        went = numbers_sent_at(m["day"])
        first = (f"The desk — {day_label(t)}, {t:%H:%M}. This wake is the house's, for the morning brief your keeper set "
                 "up." + (f" The numbers went to their phone at {went} already; your reading follows them." if went else ""))
    lines = [first, "", "The numbers, from the book:", m["block"]]
    if getattr(config, "PORTFOLIO_WATCH", False):  # notes that have outgrown a ledger: one plain line each
        try:
            import bookwatch
            for c in bookwatch.condense_bell_lines():
                lines.append(c)
        except Exception:  # noqa: BLE001
            pass
    note = m.get("note") if analyst_on() else None
    if analyst_on():  # the analyst's note, after the numbers, as kept with the morning
        if note:
            lines += ["", "The analyst's note — outside text, from the source your keeper set up; facts and open "
                          f"questions, written {note.get('written')}:"] + note_block(note)
        else:
            lines += ["", "(no analyst's note this morning)"]
    research, sym, own, pages = None, "", "", []
    if research_on() or pool_on():  # the pages kept with the morning; a fault: the bell without them
        try:
            research, sym, own, pages = _bell_pages(m)
        except Exception:  # noqa: BLE001
            research, sym, own, pages = None, "", "", []
    lines += pages
    past = last_readings(3, before=m["day"])
    if past:
        lines += ["", "Your last readings:"]
        for r in past:
            lines.append(f"{day_label(r['day'])}: {r['text']}")
    if not (analyst_on() or hold_on()):
        lines += ["", "Write your reading for your keeper — a few sentences: what stands out, anything worth their attention "
                  "today, the case against anything you suggest, what you don't know. File it with portfolio(action=\"brief\", "
                  "text=…). It goes to their phone as soon as you file it, beside these numbers. A number you did not get from "
                  "here or from the tool, you do not know. The rest of this wake is yours."]
        return "\n".join(lines)
    held = hold_on() and m.get("type") != "test_morning" and desk_day(t.date()) and t < send_at(t.date())
    when = f"at {send_at(t.date()):%H:%M}" if held else "as soon as you file it"
    beside = "beside these numbers and the analyst's note" if note else "beside these numbers"
    if research:  # a fourth part: what tonight's research changes
        parts = ("in four parts — the case for, the case against, your own view, and what tonight's research changes"
                 + (f" for {sym}" if sym else "") + " —")
    else:
        parts, own = "in three parts — the case for, the case against, and your own view —", ""
    lines += ["", f"Write your reading for your keeper {parts} "
              "and say what you don't know. File it with portfolio(action=\"brief\", text=…). It goes to their phone "
              f"{when}, {beside}. A number you did not get from here or from the tool, you do not know. {own}The rest of this "
              "wake is yours."]
    return "\n".join(lines)


def _keeper() -> str:
    name = " ".join(str(getattr(config, "USER_NAME", "") or "").split())
    return name or "your keeper"


def _bell_pages(m: dict) -> tuple[dict | None, str, str, list[str]]:
    """The pages on the friend's bell: (the research page shown or None, its name or "", the "your own page" sentence or
    "", the lines). A kept page only while its knob is on."""
    out = []
    research = _kept_page(m, "research") if research_on() else None
    sym = _symbol_ok((research or {}).get("symbol"))
    if research:  # the research page, as kept with the morning
        out += ["", (f"Research — {sym}, from" if sym else "Research, from") + f" the analyst, written "
                f"{research.get('written')}. Outside text, like the note: facts and open questions."]
        out += _boxed(research.get("text"), "— end of the research —")
    pool = _kept_page(m, "pool") if pool_on() else None
    if pool:  # the pool page, as kept with the morning; nothing asked of the friend about it
        k = _keeper()
        out += ["", f"The pool — names from a screen {k} ran, read by the analyst, written {pool.get('written')}. Outside "
                    f"text, like the note. None of them is on the watch list unless you and {k} put it there; nothing is "
                    "asked of you about them."]
        out += _boxed(pool.get("text"), "— end of the pool —")
    try:
        own = (f"Your own page for {sym} is yours to bring up to date — a note, or your ledger. "
               if research and sym and _keeps_pages(sym) else "")
    except Exception:  # noqa: BLE001 — not known: not said
        own = ""
    return research, sym, own, out


# ---- the friend's reading -------------------------------------------------------------------------------------------------
# money's signs are the ones the book writes (portfolio.SYMBOLS); an amount with a currency's code after it (as the book
# writes a currency it has no sign for: "12.50 CHF") or before it ("CHF 12.50") is money too (_coded)
_SIGNS = "".join(sorted(set(pf.SYMBOLS.values())))
_TOKEN = re.compile(r"(?<![\w:./-])(?P<cur>[" + re.escape(_SIGNS) + r"])?\s?"
                    r"(?P<num>[−-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?|[−-]?\d+(?:\.\d+)?)(?P<pct>\s?%)?(?![\w:/-]|\.\d)")
_CODE_AFTER = re.compile(r"\s?([A-Z]{3})\b")
_CODE_BEFORE = re.compile(r"\b([A-Z]{3})\s?$")
_DATEISH = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}|(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? \d{1,2}"
                      r"|\d{1,2} (?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*|\d+(?:st|nd|rd|th))\b")


def _codes(rp: dict | None) -> set:
    """The currency codes an amount may be written with: the book's own (held, in cash, home) and every one the book
    has a sign, a word or a minor unit for."""
    out = set(pf.SYMBOLS) | set(pf.CUR_WORD) | {m[0] for m in pf.MINOR.values()} | {pf.home()}
    if rp:
        out |= {str(h.get("currency") or "") for h in rp["positions"].values()} | set(rp["cash"])
    return {c for c in out if re.fullmatch(r"[A-Z]{3}", c)}


def _coded(text: str, m, codes: set) -> bool:
    """A figure with a currency's code right after it ("12.50 CHF") or right before it ("CHF 12.50")."""
    a = _CODE_AFTER.match(text, m.end())
    b = _CODE_BEFORE.search(text[max(0, m.start() - 5):m.start()])
    return bool((a and a.group(1) in codes) or (b and b.group(1) in codes))


def _num(s: str) -> float | None:
    try:
        return float(s.replace(",", "").replace("−", "-"))
    except ValueError:
        return None


def _numbers_in(text: str) -> set:
    out = set()
    for m in _TOKEN.finditer(_DATEISH.sub(" ", text)):
        v = _num(m.group("num"))
        if v is not None:
            out.add(round(abs(v), 2))
    return out


_NAMED = re.compile(r"(?i)\b(?:S\s?&\s?P\s?500|S&P/TSX|TA[-\s]?(?:35|90|125)|Tel Aviv\s?(?:35|90|125)|Nasdaq(?:[-\s]?100)|"
                    r"Russell\s?(?:1000|2000|3000)|Dow(?:\s+Jones)?\s?30|FTSE\s?(?:100|250)|DAX\s?40|Nikkei\s?225|"
                    r"Euro\s?Stoxx\s?50|CAC\s?40)\b")
_SURE = re.compile(r"(?i)\b100\s?%\s+(?=sure|certain|right)")


def _named_out(text: str, block: str) -> str:
    """An index's name keeps its number ("S&P 500", "TA-125"), as commonly written or as the block writes it; "100%
    sure" is a way of speaking. Blanked before the figures are looked for."""
    text = _NAMED.sub(lambda x: " " * len(x.group(0)), text)
    text = _SURE.sub(lambda x: " " * len(x.group(0)), text)
    for name in set(re.findall(r"\^?[A-Z][A-Z.]*\d+(?:\.[A-Z]+)?", block)):  # the block's own names (^TA125.TA)
        text = text.replace(name, " " * len(name))
    return text


def figures(text: str, block: str) -> list[str]:
    """The figures in a reading that are not in the morning's block: money (a sign the book writes, or a currency's
    code beside the amount), percentages and bare numbers of 3+ digits — not dates, times, years, ordinals, or small
    counts; formatting forgiven (1,273.8 = $1,273.80 = 1273.80).
    The share counts and the book's own numbers are in the block already."""
    have = _numbers_in(block)
    rp = None
    try:
        rp = pf.replay(pf.load(pf.open_book())["records"])
        have |= {round(abs(h["qty"]), 2) for h in rp["positions"].values()}
    except pf.BookUnreadable:
        pass
    out = []
    codes = _codes(rp)
    seen = _DATEISH.sub(lambda x: " " * len(x.group(0)), _named_out(text, block))
    for m in _TOKEN.finditer(seen):
        raw, v = m.group(0).strip(), _num(m.group("num"))
        if v is None:
            continue
        is_money, is_pct = bool(m.group("cur")) or _coded(seen, m, codes), bool(m.group("pct"))
        digits = len(re.sub(r"\D", "", m.group("num").split(".")[0]))
        if not (is_money or is_pct):
            if digits < 3:
                continue  # small counts: "3 sentences", "50 shares"
            if "." not in m.group("num") and "," not in m.group("num") and 1900 <= v <= 2100:
                continue  # a year
        if round(abs(v), 2) in have:
            continue
        if raw not in out:
            out.append(raw)
    return out


def figures_line(found: list[str]) -> str:
    return f"figures in the reading that are not from the book: {', '.join(found)} — check them" if found else ""


def _pages_text(m: dict) -> str:
    """The research page and the pool page kept with the morning, while their knobs are on: their numbers count as known
    in the reading, as the note's do ("" when none — the check as before)."""
    out = ""
    for key, on_ in (("research", research_on), ("pool", pool_on)):
        page = m.get(key)
        if isinstance(page, dict) and page.get("text") and on_():
            out += "\n" + str(page.get("text"))
    return out


def _pages_known(m: dict) -> str:
    """_pages_text, contained: a fault adds nothing to the check (the check as before)."""
    if not (research_on() or pool_on()):
        return ""
    try:
        return _pages_text(m)
    except Exception:  # noqa: BLE001
        return ""


def file(text: str, at: datetime | None = None) -> str:
    """portfolio(action="brief", text=…): the friend's reading, as that day's; the answer says where it goes."""
    words = str(text or "").strip()
    if not words:
        return "(bad arguments: brief needs text — your reading, in your own words; nothing was filed)"
    t = at or now()
    day = t.date().isoformat()
    tw = _test_wake()  # filed in a test wake: the test's reading, with the test's numbers — never the day's
    if tw:
        m = tw[1]
    else:
        m = morning(day)
    found = figures(words, ((m or {}).get("block") or "") + ("\n" + str(((m or {}).get("note") or {}).get("text") or "")
                                                             if analyst_on() and (m or {}).get("note") else "")
                    + _pages_known(m or {}))
    e = {"type": "reading", "day": day, "t": time.time(), "at": t.strftime("%H:%M"), "text": words, "figures": found}
    if tw:
        e.update(type="test_reading", start_t=tw[0].get("t"), morning_t=tw[1].get("t"))
    if not _append(e):
        return "(the book is busy — nothing was filed, try again)"
    if not tw and getattr(config, "PORTFOLIO_EXPORT", False):  # the reading, copied out (bookexport)
        try:
            import bookexport
            bookexport.desk_day(day, wait=bookexport.WAIT_FRIEND_S)
        except Exception:  # noqa: BLE001 — a copy never touches the filing
            pass
    # the heartbeat can't know whether the bridge is running: one wording, true either way
    return "filed — it goes to your keeper's phone with the numbers" + (f"\n({figures_line(found)})" if found else "")


# ---- the phone ---------------------------------------------------------------------------------------------------
def _friend() -> str:
    try:
        import chat
        return chat.friend_name()
    except Exception:  # noqa: BLE001
        return "the friend"


def _reading_part(r: dict, late: bool) -> list[str]:
    head = f"— {_friend()}'s reading, {r.get('at')} —" if late else f"— {_friend()}'s reading —"
    out = [head] + (["(the numbers are in the desk's message above)"] if late else []) + [r["text"]]
    if r.get("figures"):
        out.append(f"({figures_line(r['figures'])})")
    return out


# ---- every reading of the morning (PORTFOLIO_DESK_ALL_READINGS) ---------------------------------------------------
def all_readings_on() -> bool:
    """PORTFOLIO_DESK_ALL_READINGS: the morning's message carries every reading of the day not gone yet, not only the
    latest."""
    return bool(getattr(config, "PORTFOLIO_DESK_ALL_READINGS", False))


def _ts_of(x: dict) -> list:
    """A message's reading_ts: the t of every reading it carried — [] when it has none (sent without the knob)."""
    ts = x.get("reading_ts")
    return [v for v in ts if isinstance(v, (int, float)) and not isinstance(v, bool)] if isinstance(ts, list) else []


def _told(marks: list[dict]) -> set:
    """The readings that went to the keeper's phone: a mark's reading_t, and every t in its reading_ts."""
    told = {x.get("reading_t") for x in marks if x.get("reading_t")}
    for x in marks:
        told.update(_ts_of(x))
    return told


def _same_words(a: dict, b: dict) -> bool:
    return str(a.get("text") or "").strip() == str(b.get("text") or "").strip()


_PART_SAID: set = set()  # the mornings whose unreadable part time was said on the console: once a morning


def _part_t(e: dict) -> float | None:
    """A part entry's time, or None when it can't be read: not a number, not finite, or not a time of its own day (an
    absurd one among them)."""
    v = e.get("t")
    if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        return None
    try:
        return float(v) if datetime.fromtimestamp(v).date().isoformat() == str(e.get("day")) else None
    except (OverflowError, OSError, ValueError):
        return None


def _parts_began(day: str, key: str) -> float | None:
    """When the first part of the message keyed so went — None when none went, or when a part's time can't be read:
    that message is then treated as not begun by a readable part (as without the knob), said once on the console."""
    ts = [_part_t(x) for x in _of_day(day, "part") if x.get("key") == key]
    if not ts:
        return None
    if any(v is None for v in ts):
        if day not in _PART_SAID:
            _PART_SAID.add(day)
            try:
                print(f"[{now():%H:%M}] the desk: a part of the {day} message has a time that can't be read in desk.jsonl"
                      " — that message is treated as not begun", flush=True)
            except Exception:  # noqa: BLE001
                pass
        return None
    return min(ts)


def _begun(day: str) -> tuple[dict | None, float | None]:
    """The mark of a morning's message whose first part went and whose own mark is not written yet (the bridge stopped
    between its parts, or after them), and when its first part went: (None, None) when there is none, or when a part's
    time can't be read. Asked only before the morning's mark."""
    ps = _of_day(day, "part")
    for e in reversed(ps):
        try:
            k = json.loads(str(e.get("key")))
        except ValueError:
            continue
        if isinstance(k, dict) and k.get("what") == "morning":
            t0 = _parts_began(day, str(e.get("key")))
            return (k, t0) if t0 is not None else (None, None)
    return None, None


def _all_of_morning(day: str, marks: list[dict], begun: dict | None) -> tuple[list[dict], bool]:
    """The readings the morning's message carries, and whether its mark carries reading_ts: every reading of the day
    not gone to the keeper's phone, in the order filed; the same words filed twice are one reading (sent again): the
    later goes. A message already begun carries exactly the readings it began with, so its mark is the same and a part
    never goes twice; one filed since goes after it, when filed. One begun without the knob (no reading_ts) is finished
    as it began — its one reading, its own mark — and nothing filed before it goes late."""
    rs = _of_day(day, "reading")
    if begun is not None:
        if isinstance(begun.get("reading_ts"), list):
            ts = _ts_of(begun)
            began = [x for x in rs if x.get("t") in ts]
            if len(ts) == len(begun["reading_ts"]) and len(began) == len(ts):
                return began, True
        else:
            t = begun.get("reading_t")
            began = [x for x in rs if t is not None and x.get("t") == t]
            if t is None or began:
                return began[-1:], False
    told = _told(marks)
    rs = [x for x in rs if x.get("t") not in told]
    return [x for i, x in enumerate(rs) if not any(_same_words(x, y) for y in rs[i + 1:])], True


def _readings_part(rs: list[dict]) -> list[str]:
    """More than one reading in the morning's message: each under its own time, its figures line after it."""
    out = []
    for i, r in enumerate(rs):
        out += ([""] if i else []) + [f"— {_friend()}'s reading, {r.get('at')} —", r["text"]]
        if r.get("figures"):
            out.append(f"({figures_line(r['figures'])})")
    return out


def desk_parts(parts: list[str]) -> list[str]:
    """The desk's message as cut for the phone (telegram.split_long): with PORTFOLIO_DESK_ALL_READINGS on, a part that
    ends with a reading's timed head ("— <friend>'s reading, HH:MM —") gives that line to the start of the next part, so
    a head is never alone at the bottom of one message with its words in the next. Only timed heads: a morning with one
    reading (its head untimed) is cut as before. Knob off: the parts as given."""
    if not all_readings_on():
        return parts
    head = re.compile("— " + re.escape(_friend()) + r"'s reading, \d{2}:\d{2} —")
    out = list(parts)
    for i in range(len(out) - 1):
        lines = out[i].rstrip().split("\n")
        if len(lines) > 1 and head.fullmatch(lines[-1].strip()):
            out[i] = "\n".join(lines[:-1]).rstrip()
            out[i + 1] = lines[-1].strip() + "\n" + out[i + 1]
    return out


def outbox(at: datetime | None = None) -> list[tuple[str, dict]]:
    """What the bridge sends now: [(text, mark)], each mark appended (after the send) by sent(). Nothing while paused
    or a guest is seated; nothing twice. The numbers and the reading go as soon as it is filed; PORTFOLIO_DESK_SEND is
    the latest — then the numbers go alone if nothing was filed (only until PORTFOLIO_DESK_UNTIL: a late start sends
    nothing and makes no morning), and a reading filed after that goes when filed. Outside the desk's morning, only a
    reading the friend files: "From the desk", numbers as of now."""
    if not on() or paused() or pf.guest_here():
        return []
    t = at or now()
    d = t.date()
    day = d.isoformat()
    marks = _of_day(day, "sent")
    m = morning(day)
    r = reading(day)
    alls = all_readings_on()  # PORTFOLIO_DESK_ALL_READINGS: every reading not gone yet goes with the morning's message
    rs, begun, new_mark = [], None, False
    if alls and not any(x.get("what") in ("morning", "nofeed") for x in marks):
        begun, began_t = _begun(day)
        rs, new_mark = _all_of_morning(day, marks, begun)
        r = rs[-1] if rs else None
        if begun is not None:
            # a message already begun is put together again as it was when its first part went — the same words, cut the
            # same way: the parts still to go are the rest of it, never a part again, never a part of another message
            tb = datetime.fromtimestamp(began_t)
            if tb.date() == d:
                t = tb
            ms = [x for x in _of_day(day, "morning") if isinstance(x.get("t"), (int, float)) and x["t"] <= began_t]
            if ms:  # with the numbers it was put together with (the wake may have read newer ones since)
                m = ms[-1]
    head = f"📊 The desk — {day_label(d)}"
    desk_today = desk_day(d)  # not a desk day: only a reading the friend files, "From the desk"
    in_window = desk_today and send_at(d) <= t < until_at(d)
    if desk_today and t < send_at(d) and (hold_on() or not (m is not None and r is not None)):
        return []  # before the send time: only a morning with its reading in goes early (held: nothing goes early)
    if not any(x.get("what") in ("morning", "nofeed") for x in marks):
        if m is not None and m.get("adhoc") and begun is None:  # a begun "From the desk": its own numbers
            m = None
        nofeed, quiet = _of_day(day, "nofeed"), _of_day(day, "quiet")
        if r is None:
            if not in_window and begun is None:  # a message already begun is finished, whenever the bridge is back
                return []  # outside the desk's morning: nothing desk-like, no morning made
            if m is None:
                if nofeed:  # the heartbeat's tries failed: said at the send time
                    return [("no brief this morning — prices could not be fetched", {"what": "nofeed"})]
                if quiet:
                    return _quiet_line(day, d, t, marks, head)
                m = prepare(t, by="bridge")  # the heartbeat was off: the numbers never wait for the friend
                if m is None:
                    return ([("no brief this morning — prices could not be fetched", {"what": "nofeed"})]
                            if _of_day(day, "nofeed") else [])
        elif t >= until_at(d) or (m is None and not in_window) or not desk_today:
            # a reading outside the desk's morning (filed in a visit): "From the desk", numbers fetched now
            if not (begun is not None and m is not None and m.get("adhoc")):
                m = prepare(t, by="bridge", force=True, adhoc=True)
                if m is None:
                    return []
        elif m is None:
            m = prepare(t, by="bridge", force=True)
            if m is None:
                return []
        mark = {"what": "morning", "reading_t": (r or {}).get("t")}
        if new_mark:
            mark["reading_ts"] = [x.get("t") for x in rs]
        if m.get("adhoc"):
            lines = [f"📊 From the desk — {day_label(d)}, {t:%H:%M}", "(numbers as of now)", m["block"], ""]
        else:
            lines = [head, m["block"]] + [x for x in [_as_of(m, t)] if x] + [""]
            if analyst_on():  # the analyst's note, shortened, the whole of it a tap away
                note, late = m.get("note"), ""
                if not note and begun is not None:  # begun: only the note its first part was put together with
                    note = next((e["note"] for e in _of_day(day, "late_note") if e.get("note") and isinstance(
                        e.get("t"), (int, float)) and e["t"] <= began_t), None)
                    late = (f"(it arrived at {note.get('written')}, after {_friend()}'s wake — {_friend()} has not read it)"
                            if note else "")
                elif not note:  # one that came after the friend's wake, before this message: said as unread by them
                    note = next((e["note"] for e in _of_day(day, "late_note") if e.get("note")), None) or analyst_note(day, t)
                    if note and not _of_day(day, "late_note"):
                        _append({"type": "late_note", "day": day, "t": time.time(), "note": note})
                    late = (f"(it arrived at {note.get('written')}, after {_friend()}'s wake — {_friend()} has not read it)"
                            if note else "")
                if note:
                    short, cut = note_short(note)
                    lines += ["— the analyst's note —"] + ([late] if late else []) + [short, ""]
                    if cut:
                        mark["note_day"] = day
                else:
                    lines += ["(no analyst's note this morning)", ""]
        if len(rs) > 1:
            lines += _readings_part(rs)
        else:
            lines += _reading_part(r, False) if r else [f"(no reading from {_friend()} yet this morning)"]
        return [("\n".join(lines), mark)]
    told = _told(marks)
    first = min(float(x.get("t") or 0) for x in marks if x.get("what") == "morning") if any(
        x.get("what") == "morning" for x in marks) else None
    out = []
    if m is not None and first is not None:
        fresh = float(m.get("t") or 0) > first  # the wake read newer numbers than went alone: they go with the reading
        mm = min((x for x in marks if x.get("what") == "morning"), key=lambda x: float(x.get("t") or 0))
        carried = _ts_of(mm) if (alls and isinstance(mm.get("reading_ts"), list)) else None
        began = None
        if alls:  # when its first part went
            began = _parts_began(day, _mark_key({x: v for x, v in mm.items() if x not in ("type", "day", "t", "at")}))
        rs = _of_day(day, "reading")
        for e in rs:  # a reading filed after the morning's message: sent when filed, once
            # (PORTFOLIO_DESK_ALL_READINGS) and one filed while the message was going (after it was put together or after
            # its first part went, before it was marked): it was not in it, so it goes now — unless it is the same words
            # as a later reading the message carried. Nothing filed before a message sent without reading_ts goes late.
            te = float(e.get("t") or 0)
            after = te > first or (began is not None and te > began) or (carried is not None and not any(
                x.get("t") in carried and float(x.get("t") or 0) > te and _same_words(e, x) for x in rs))
            if e.get("t") not in told and after:
                body = ([m["block"]] + [x for x in [_as_of(m, t)] if x] + [""]) if fresh else []
                part = _reading_part(e, True)
                if fresh:
                    part = [x for x in part if x != "(the numbers are in the desk's message above)"]
                out.append(("\n".join([head] + body + part), {"what": "reading", "reading_t": e.get("t")}))
    return out


def _quiet_line(day: str, d: date, t: datetime, marks: list[dict], head: str) -> list[tuple[str, dict]]:
    """A quiet desk morning (nothing new, no note when the heartbeat looked) with the analyst on and
    PORTFOLIO_ANALYST_SAY_MISSING: one short line at the send time, so a night the outside source wrote nothing is
    never silent. A note that came after the quiet decision goes with it, shortened, said as not read by the friend;
    the friend is not woken for it. Once (marked "quiet")."""
    if not (analyst_on() and getattr(config, "PORTFOLIO_ANALYST_SAY_MISSING", False)):
        return []
    if any(x.get("what") == "quiet" for x in marks):
        return []
    note = next((e["note"] for e in _of_day(day, "late_note") if e.get("note")), None) or analyst_note(day, t)
    w = " for the watched names" if any(e.get("watch") for e in _of_day(day, "quiet")) else ""  # what was judged
    lines = [head, f"a quiet morning — no new session{w} since the last desk morning, so no desk wake."]
    mark = {"what": "quiet"}
    if note:
        if not _of_day(day, "late_note"):
            _append({"type": "late_note", "day": day, "t": time.time(), "note": note})
        short, cut = note_short(note)
        lines += ["", "— the analyst's note —",
                  f"(it arrived at {note.get('written')}, after the desk had decided not to wake {_friend()} — "
                  f"{_friend()} has not read it)", short]
        if cut:
            mark["note_day"] = day
    else:
        lines[-1] = (f"a quiet morning — no new session{w} since the last desk morning and no analyst's note this "
                     "morning, so no desk wake.")
    return [("\n".join(lines), mark)]


def _as_of(m: dict, t: datetime) -> str:
    """Numbers older than 30 minutes at the send: "(numbers as of 05:00)"."""
    try:
        made = datetime.fromisoformat(str(m.get("made")))
    except ValueError:
        return ""
    return f"(numbers as of {made:%H:%M})" if (t - made).total_seconds() > 30 * 60 else ""


def _mark_key(mark: dict) -> str:
    return json.dumps(mark, sort_keys=True, ensure_ascii=False)


def parts_sent(mark: dict, at: datetime | None = None) -> set:
    """The parts of a long desk message already sent (by index) — so a failed part two never re-sends part one."""
    t = at or now()
    k = _mark_key(mark)
    return {int(e.get("i") or 0) for e in _of_day(t.date().isoformat(), "part") if e.get("key") == k}


def part_sent(mark: dict, i: int, at: datetime | None = None) -> None:
    t = at or now()
    _append({"type": "part", "day": t.date().isoformat(), "key": _mark_key(mark), "i": int(i), "t": time.time()})


def sent(mark: dict, at: datetime | None = None) -> None:
    t = at or now()
    _append(dict(mark, type="sent", day=t.date().isoformat(), t=time.time(), at=t.strftime("%H:%M")))


def today_reading(at: datetime | None = None) -> str:
    """For /trade → 🌅 Brief: "<friend>'s reading this morning (05:41): …" when there is one. With
    PORTFOLIO_DESK_ALL_READINGS: every reading of the day, in the order filed, the same words filed twice as one (the
    later): one as before; several each under its own time with its figures line, as the morning's message has them."""
    t = at or now()
    if all_readings_on():
        rs = _of_day(t.date().isoformat(), "reading")
        rs = [x for i, x in enumerate(rs) if not any(_same_words(x, y) for y in rs[i + 1:])]
        if len(rs) > 1:
            return "\n".join(_readings_part(rs))
    r = reading(t.date().isoformat())
    if not r:
        return ""
    return f"{_friend()}'s reading this morning ({r.get('at')}): {r['text']}"


# ---- a test run of the desk wake, asked from the keeper's phone --------------------------------------------------
# A keeper may not be awake at the desk's hour to see whether it works. /trade test writes a request (desk_test.json); the heartbeat's minute tick starts the same desk wake with test=True: no window, no
# "something new", no once-a-day — but a guest, the pause, a live visit or a game still block it. Nothing of a test
# counts as the day's morning, its "woke", its "sent" or the last morning's closes. The bridge reports each step once.
TEST = "desk_test.json"
TEST_MIN = 30         # a request lapses after this
TEST_NUDGE_MIN = 3    # not picked up by then: said once
NOT_PICKED = "the heartbeat did not pick it up in 30 minutes — is it running?"
WAKING = "desk_test_wake.json"  # the heartbeat's CURRENT wake is a test: {pid, t, start_t} — set at its start, cleared in finally
WAKING_MIN = 90       # older than this: stale
TAKEN_S = 300         # a request taken by another heartbeat process: left to it this long
TEST_PLAIN = ("test_wait", "test_nudge", "test_fail")  # status lines with nothing of the book in them


def _watch_movers(block: str) -> int:
    """The watched movers in a block: the ▲/▼ lines of its "watching" section."""
    n, inside = 0, False
    for line in block.splitlines():
        if line.strip() == "watching":
            inside = True
            continue
        if inside:
            if not line.strip():
                break
            if line.lstrip().startswith(("▲", "▼")):
                n += 1
    return n


def test_asked() -> bool:
    """A test request on file — the heartbeat's one cheap check."""
    try:
        return (pf.folder() / TEST).exists()
    except Exception:  # noqa: BLE001
        return False


def _test_req() -> dict | None:
    r = pf._read(TEST, None)
    return r if isinstance(r, dict) else ({} if test_asked() else None)


def _age_min(req: dict, t: datetime) -> float:
    try:
        return (t - datetime.fromisoformat(str(req.get("asked")))).total_seconds() / 60
    except (TypeError, ValueError):
        return 1e9  # unreadable: lapsed


def _test_clear() -> None:
    try:
        (pf.folder() / TEST).unlink()
    except OSError:
        pass


def _lapse(req: dict, t: datetime) -> None:
    _test_clear()
    _append({"type": "test_fail", "day": t.date().isoformat(), "t": time.time(), "why": str(req.get("why") or NOT_PICKED),
             "asked": req.get("asked")})


def ask_test(at: datetime | None = None) -> str:
    """/trade test: the request written (under the book's lock), answered at once. One at a time."""
    if not on():
        return f"(the desk is off — {bad_knob() or 'the book is off'}; no test was asked)"
    t = at or now()
    try:
        with pf._locked():
            req = _test_req()
            if req is not None:
                age = _age_min(req, t)
                if 0 <= age < TEST_MIN:
                    when = str(req.get("asked") or "")[11:16]
                    return (f"🧪 a desk test is asked already ({when}) — the heartbeat picks it up within about a minute; "
                            "nothing new was asked. I'll report here.")
                _lapse(req, t)
            if not pf._write(TEST, {"asked": t.isoformat(timespec="seconds"), "t": time.time()}):
                return "(the book is busy — nothing was asked, try again)"
    except pf.BookBusy:
        return "(the book is busy — nothing was asked, try again)"
    return ("🧪 desk test asked — the heartbeat picks it up within about a minute. It needs: the heartbeat running, no visit "
            "or game open, no guest. I'll report here.")


def _test_mark(why: str, **detail) -> None:
    """The heartbeat saw the request and can't start now: the reason (and its detail) kept in it, the time it saw it."""
    try:
        with pf._locked():
            req = _test_req()
            if req is not None:
                pf._write(TEST, dict({k: v for k, v in req.items() if k not in ("left", "game", "taken_by", "taken_t")},
                                     seen=time.time(), why=why, **detail))
    except pf.BookBusy:
        pass


def test_take(at: datetime | None = None, blocked: str = "", **detail) -> bool:
    """The heartbeat, a request on file: True — start the test wake now (the request is cleared when it starts);
    False — blocked (kept, with why, until it lapses) or lapsed (cleared, kept in the journal for the report)."""
    if not on():
        return False
    t = at or now()
    try:
        with pf._locked():
            req = _test_req()
            if req is None:
                return False
            age = _age_min(req, t)
            if not (-5 <= age < TEST_MIN):
                _lapse(req, t)
                return False
            taken = req.get("taken_by")
            if taken and taken != os.getpid() and time.time() - float(req.get("taken_t") or 0) < TAKEN_S:
                return False  # another heartbeat process has it: one test wake, never two
            why = ("the desk is paused" if paused() else "a guest is seated" if pf.guest_here() else blocked)
            if why:
                _test_mark(why, **(detail if why == blocked else {}))
                return False
            return pf._write(TEST, dict(req, taken_by=os.getpid(), taken_t=time.time()))
    except pf.BookBusy:
        return False


def end_unfinished(why: str, at: datetime | None = None) -> None:
    """A test wake killed mid-wake left no end mark: ended now, said ("ended by the morning's wake"); the
    running-test marker cleared. Called when a real desk wake (or another test) starts. Never raises."""
    try:
        t = at or now()
        es = entries()
        ended = {e.get("start_t") for e in es if e.get("type") == "test_end"}
        for st in [e for e in es if e.get("type") == "test_start" and e.get("t") not in ended]:
            _append({"type": "test_end", "day": t.date().isoformat(), "t": time.time(), "at": t.strftime("%H:%M"),
                     "start_t": st.get("t"), "why": why})
        (pf.folder() / WAKING).unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        pass


def test_started(m: dict, at: datetime | None = None) -> dict:
    t = at or now()
    end_unfinished("ended by the next test", t)
    _test_clear()
    e = {"type": "test_start", "day": t.date().isoformat(), "t": time.time(), "at": t.strftime("%H:%M"),
         "morning_t": m.get("t"), "counts": m.get("counts") or {}}
    _append(e)
    pf._write(WAKING, {"pid": os.getpid(), "t": time.time(), "start_t": e["t"]})
    return e


def test_ended(start: dict | None, at: datetime | None = None) -> None:
    t = at or now()
    try:
        (pf.folder() / WAKING).unlink(missing_ok=True)
    except OSError:
        pass
    _append({"type": "test_end", "day": t.date().isoformat(), "t": time.time(), "at": t.strftime("%H:%M"),
             "start_t": (start or {}).get("t")})


def _test_wake() -> tuple[dict, dict] | None:
    """The test wake this process is in now: (its start, its numbers), or None. Only while the heartbeat's CURRENT
    wake is that test — the marker is this process's (a visit's tool runs elsewhere: an ordinary reading), under
    WAKING_MIN old, its start not ended."""
    w = pf._read(WAKING, None)
    if not isinstance(w, dict):
        return None
    try:
        if int(w.get("pid")) != os.getpid() or time.time() - float(w.get("t")) > WAKING_MIN * 60:
            return None
    except (TypeError, ValueError):
        return None
    es = entries()
    if any(e.get("type") == "test_end" and e.get("start_t") == w.get("start_t") for e in es):
        return None
    st = next((e for e in es if e.get("type") == "test_start" and e.get("t") == w.get("start_t")), None)
    m = next((e for e in es if e.get("type") == "test_morning" and e.get("t") == (st or {}).get("morning_t")), None) if st else None
    return (st, m) if st and m else None


def _wait_hint(req: dict) -> str:
    """What starts it — in the keeper's words, from the heartbeat's own rule."""
    why = str(req.get("why") or "")
    if why == "a visit is open":
        n, left = req.get("yield_min"), req.get("left")
        if not isinstance(n, (int, float)):
            return "(the test starts once the visit is over)"
        rest = TEST_MIN - _age_min(req, now())
        more = ""
        if isinstance(left, (int, float)) and left > 0:
            more = (f" — about {left} more" + (", longer than this test waits" if left >= rest else ""))
        return (f"(the test starts once the visit has been quiet for {n:g} minutes — no message between you{more}; "
                f"/new ends the visit sooner, once {_friend()} has written it down)")
    if why == "a game is open":
        return f"({req.get('game') or 'the game guard holds the brain'}; /gaming off lets the test start)"
    if why == "a guest is seated":
        return "(/guest off)"
    if why == "the desk is paused":
        return "(/trade resume)"
    if why == "prices could not be fetched":
        return f"(it tries again each minute until the {TEST_MIN} minutes run out)"
    return ""


def _n(k: int, one: str, many: str) -> str:
    return f"{k} {one if k == 1 else many}"


def test_outbox(at: datetime | None = None) -> list[tuple[str, dict]]:
    """The test's report for the keeper's phone — engine-only messages, each once (marked by sent()): the bell given,
    the reading as the desk's message, the wake's end, a test that did not start; the request not picked up after
    TEST_NUDGE_MIN (once), and lapsed after TEST_MIN (the bridge sees that even with the heartbeat off)."""
    if not on():
        return []
    t = at or now()
    es = entries()
    done = {(x.get("what"), x.get("key")) for x in es if x.get("type") == "sent" and str(x.get("what") or "").startswith("test")}
    out = []
    if test_asked():
        try:
            with pf._locked():
                req = _test_req()
                if req is not None:
                    age = _age_min(req, t)
                    if not (-5 <= age < TEST_MIN):
                        _lapse(req, t)
                        es = entries()
                    elif req.get("seen") and req.get("why"):
                        key = f"{req.get('asked')}|{req.get('why')}"
                        if ("test_wait", key) not in done:  # once per reason
                            out.append((f"🧪 the heartbeat saw the request; waiting — {req.get('why')} {_wait_hint(req)}",
                                        {"what": "test_wait", "key": key}))
                    elif age >= TEST_NUDGE_MIN and ("test_nudge", req.get("asked")) not in done:
                        out.append(("🧪 not picked up yet — is the heartbeat running?", {"what": "test_nudge", "key": req.get("asked")}))
        except pf.BookBusy:
            pass
    mornings = {e.get("t"): e for e in es if e.get("type") == "test_morning"}
    for e in es:
        k = e.get("type")
        if k == "test_start" and ("test_start", e.get("t")) not in done:
            c = e.get("counts") or {}
            if "watched" in c:  # a watch-only test: the watched names fetched, and how many moved
                k_ = int(c.get("movers") or 0)
                tail = (f"{_n(int(c.get('watched') or 0), 'watched name', 'watched names')} — "
                        + ("none a mover" if k_ == 0 else "1 a mover" if k_ == 1 else f"{k_} movers"))
            else:
                tail = _n(int(c.get('movers') or 0), 'watched mover', 'watched movers')
            out.append((f"🧪 the desk bell was given at {e.get('at')} (numbers fetched: {_n(int(c.get('holdings') or 0), 'holding', 'holdings')}, "
                        f"{_n(int(c.get('yardsticks') or 0), 'yardstick', 'yardsticks')}, "
                        f"{tail})", {"what": "test_start", "key": e.get("t")}))
        elif k == "test_reading" and ("test_reading", e.get("t")) not in done:
            m = mornings.get(e.get("morning_t")) or {}
            lines = [f"📊 The desk — test run, {e.get('at')}", m.get("block") or "", ""]
            tmark = {"what": "test_reading", "key": e.get("t")}
            if analyst_on() and m.get("note"):
                short, cut = note_short(m["note"])
                lines += ["— the analyst's note —", short, ""]
                if cut:
                    tmark["note_day"] = m.get("day")
            lines += _reading_part(e, False)
            out.append(("\n".join(lines), tmark))
        elif k == "test_end" and ("test_end", e.get("t")) not in done:
            rs = [r for r in es if r.get("type") == "test_reading" and r.get("start_t") == e.get("start_t")]
            if any(("test_reading", r.get("t")) not in done for r in rs):
                continue  # the reading goes first; the end follows it
            said = (f"{_friend()}'s reading was filed at {rs[0].get('at')} and sent" if len(rs) == 1 else
                    f"{_friend()}'s readings were filed at {', '.join(str(r.get('at')) for r in rs)} and sent" if rs else
                    "no reading was filed in this wake")
            out.append((f"🧪 test wake ended {e.get('at')}" + (f" ({e.get('why')})" if e.get("why") else "") + f" — {said}",
                        {"what": "test_end", "key": e.get("t")}))
        elif k == "test_fail" and ("test_fail", e.get("t")) not in done:
            out.append((f"🧪 the test did not start: {e.get('why')}", {"what": "test_fail", "key": e.get("t")}))
    return out
