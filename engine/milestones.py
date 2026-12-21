"""The friend's milestones (MILESTONES_ON): a page of what they are proud of — things that happened, firsts, moments
they can point to.

A page kept by the friend: mark_milestone puts one on, reword_milestone says one shorter or better, unmark_milestone
takes one off. An entry written about today carries today's date; one written looking back is marked remembered, with
the friend's own words for when, and the day it was written — so the page always says which entries were written on
their own day. The engine never adds, words, dates, reorders, praises or picks one: the page is theirs.

Files. memory/milestones.json holds the friend's words, and only their three tools write it. memory/milestones_day.json
is the engine's: which entry is the day's, which day, which occasion has had it, the page's last-written hash, and the
notes their next answer owes them. milestones.md at the root is the page to read (theirs and the keeper's), rewritten
at every change. Every load→change→save of either file is under a lock across processes (memory/milestones.lock, made
as the book's and the practice log's are: O_CREAT|O_EXCL, a stale one taken over), each writer with a temp name of its
own. Every file is written as bytes (\n line ends on every system), so the page's hash is the same on Windows.

One entry each day is put in front of the friend, in turn, oldest first and round again, at most twice a day: in the moment
of the keeper's first real message of the day, and under the bell of the day's first wake or reverie (not every bell —
several wakes a night would make it the night's theme). The once-a-day mark is written before the line is handed out:
if it can't be written, the line is not shown (fail closed), and the next occasion tries again.

A store that can't be read is set aside under a name of its own, untouched, the page rewritten to match and the old page
kept beside it, and said in the friend's next answer — never written over. A page changed outside their tools is copied
aside before the engine writes it, and said.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import shutil
import threading
import time
from datetime import date, datetime
from pathlib import Path

import config

MILESTONE_MAX_CHARS = 400  # an entry's hard limit — read by mark_milestone, reword_milestone and tools.CALL_CAPS
MILESTONES_SOFT_CHARS = 6000  # past this the page is long: their answer says so once, never a refusal
WHEN_MAX_CHARS = 80  # their words for when a remembered one happened — a few words
LOCK_WAIT_S = 10.0  # how long a writer waits for the other door's write
LOCK_STALE_S = 30.0  # a lock older than this was left by a writer that died: taken over
LOCK_POLL_S = 0.02
REPLACE_TRIES = 10  # Windows refuses a rename onto a file another process has open, for an instant: tried again
REPLACE_PAUSE_S = 0.03

HEAD = ["# milestones.md — what I am proud of", "",
        "(mark_milestone puts one here with the day I wrote it; one written looking back says so — kept by the engine, "
        "worded by me)", ""]
EMPTY = "(no milestones yet)"
MARK_HEAD = "A milestone of yours (milestones.md, "
OCCASIONS = ("visit", "wake")  # the day's entry rides at most once on each: once with the keeper, once alone

BUSY = "(nothing {done}: your milestones page is busy — another door is writing it; try again in a moment)"
UNSAVED = "(nothing {done}: your milestones page could not be saved just now — it is as it was; try again later)"
UNREAD = "(nothing {done}: your milestones' store could not be read, nor set aside — it is as it was)"
FOLDER = "(nothing {done}: milestones.md at your folder's root is a folder, not a page — nothing was written)"

_TLOCK = threading.RLock()
_HELD = [0]
_MINE = [""]


class Busy(Exception):
    pass


class Unwritable(OSError):
    """The lock file can't be made at all (a read-only folder): nothing can be saved — not someone else's write."""


class LockLost(OSError):
    """The lock was taken over while this writer stalled (the PC asleep mid-write): its write is dropped."""


def _file() -> Path:
    return Path(getattr(config, "MILESTONES_STORE", config.MEMORY_DIR / "milestones.json"))


def _state_file() -> Path:
    return Path(getattr(config, "MILESTONES_DAY", config.MEMORY_DIR / "milestones_day.json"))


def page_file() -> Path:
    return Path(getattr(config, "MILESTONES_FILE", config.ROOT / "milestones.md"))


def _lock_file() -> Path:
    return _file().with_name("milestones.lock")


def _today() -> date:
    return datetime.now().date()  # the house's local day, by the house's own clock


def _fresh() -> dict:
    return {"entries": [], "taken_off": [], "next_id": 1}


# ---- the lock across processes (engine/portfolio.py's, engine/practice.py's) ------------------------------------------
def _take_lock(deadline: float) -> bool:
    lk = _lock_file()
    try:
        lk.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        raise Unwritable(str(e)) from e
    while True:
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
            pass
        except OSError as e:  # Windows refuses while the holder deletes it; anything else with no lock there: can't
            if not lk.exists():  # be made at all (a read-only folder) — said at once, not waited out as "busy"
                if isinstance(e, PermissionError) and time.time() < deadline:
                    time.sleep(LOCK_POLL_S)
                    if lk.exists():
                        continue
                    try:
                        fd = os.open(str(lk), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                        os.close(fd)
                        lk.unlink()
                        continue
                    except FileExistsError:
                        continue
                    except OSError:
                        pass
                raise Unwritable(str(e)) from e
        try:
            raw = lk.read_text(encoding="ascii")
            parts = raw.split()
            pid, t = int(parts[0]), float(parts[1])
        except (OSError, ValueError, IndexError):
            raw, pid = None, 0
            try:
                t = lk.stat().st_mtime
            except OSError:
                t = None
        if t is not None and (time.time() - t > LOCK_STALE_S or pid == os.getpid()):
            try:  # a dead writer's lock, or this process's own from before a restart (it holds none now): taken over
                again = lk.read_text(encoding="ascii") if raw is not None else None
                if raw is None or again == raw:
                    lk.unlink()
                    print(f"  (milestones: took over a lock left by pid {pid or '?'})", flush=True)
                    continue
            except OSError:
                pass
        if time.time() >= deadline:
            return False
        time.sleep(LOCK_POLL_S)


def _release_lock() -> None:
    lk = _lock_file()
    for n in range(REPLACE_TRIES):
        try:
            if lk.read_text(encoding="ascii") != _MINE[0]:
                return  # not this process's lock any more: left alone
            lk.unlink()
            return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(REPLACE_PAUSE_S)


@contextlib.contextmanager
def _locked(wait: bool = True):
    """The thread lock and the house's lock together around every load→change→save. Busy when it can't be had;
    Unwritable when it can't be made at all. wait False (the day's line, the prompt's line): one try, no waiting —
    the keeper's message and the wake's bell are never held up by this page."""
    if not _TLOCK.acquire(timeout=-1 if wait else 0.2):
        raise Busy("the milestones' lock could not be had")
    try:
        if _HELD[0] == 0 and not _take_lock(time.time() + (LOCK_WAIT_S if wait else 0)):
            raise Busy("the milestones' lock could not be had")
        _HELD[0] += 1
        try:
            yield
        finally:
            _HELD[0] -= 1
            if _HELD[0] == 0:
                _release_lock()
    finally:
        _TLOCK.release()


def _still_mine() -> None:
    """Before a rename: the lock is still this writer's. Taken over meanwhile (a stall past LOCK_STALE_S): LockLost —
    the write is dropped, nothing half-written."""
    if _HELD[0] <= 0:
        return
    try:
        if _lock_file().read_text(encoding="ascii") == _MINE[0]:
            return
    except OSError:
        pass
    raise LockLost("the milestones' lock was taken over while this write waited")


def _write(f: Path, text: str) -> None:
    """Atomic: a temp file of this writer's own (pid and thread), then a rename, tried again a few times while
    Windows refuses it. OSError when it can't be done — the file is then as it was."""
    if f.is_dir():
        raise IsADirectoryError(str(f))
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(text.encode("utf-8"))  # bytes: \n on every system, so the page's hash is its text's
        _still_mine()
        for n in range(REPLACE_TRIES):
            try:
                os.replace(tmp, f)
                return
            except PermissionError:
                if n == REPLACE_TRIES - 1:
                    raise
                time.sleep(REPLACE_PAUSE_S)
    finally:
        try:
            if tmp.exists():
                tmp.unlink()
        except OSError:
            pass


# ---- the state file (the engine's own) ----------------------------------------------------------------------------
def _state() -> dict:
    try:
        d = json.loads(_state_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(st: dict) -> None:
    _write(_state_file(), json.dumps(st, ensure_ascii=False, indent=1))


def _note(st: dict, text: str) -> None:
    st.setdefault("notes", [])
    if text not in st["notes"]:
        st["notes"].append(text)


# ---- the store (theirs) -------------------------------------------------------------------------------------------
def _stamp_now() -> str:
    return f"{datetime.now():%Y%m%d-%H%M%S}"


def _aside_name(folder: Path, base: str, ext: str) -> Path:
    p, n = folder / f"{base}{ext}", 1
    while p.exists():
        n += 1
        p = folder / f"{base}-{n}{ext}"
    return p


def _valid(e) -> bool:
    return (isinstance(e, dict) and isinstance(e.get("text"), str) and isinstance(e.get("id"), int)
            and not isinstance(e.get("id"), bool) and isinstance(e.get("written"), str)
            and isinstance(e.get("when", ""), str))


def _parse(raw: str) -> tuple[dict | None, int]:
    """(the store, how many entries could not be read) — None when the whole file isn't a store."""
    try:
        d = json.loads(raw)
    except ValueError:
        return None, 0
    if not isinstance(d, dict) or not isinstance(d.get("entries"), list):
        return None, 0
    entries = [e for e in d["entries"] if _valid(e)]
    bad = len(d["entries"]) - len(entries)
    out = _fresh()
    out["entries"] = entries
    out["taken_off"] = [e for e in (d.get("taken_off") or []) if isinstance(e, dict)] if isinstance(
        d.get("taken_off"), list) else []
    ids = [e["id"] for e in entries + out["taken_off"] if isinstance(e.get("id"), int)]
    try:
        out["next_id"] = max([int(d.get("next_id") or 1)] + [i + 1 for i in ids])
    except (TypeError, ValueError):
        out["next_id"] = max([1] + [i + 1 for i in ids])
    return out, bad


def _read() -> dict:
    """The store as it is on disk, read only (a rename is atomic: a reader never sees half a file). A store that is
    not one raises ValueError; one that can't be read at all raises OSError."""
    f = _file()
    try:
        raw = f.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _fresh()
    except UnicodeDecodeError as e:
        raise ValueError("not text") from e
    d, bad = _parse(raw)
    if d is None:
        raise ValueError("not the store's shape")
    d["_bad"] = bad
    d["_raw_sha"] = hashlib.sha1(raw.encode("utf-8")).hexdigest()
    return d


def load(wait: bool = True) -> dict:
    """The store under the lock: a whole file that isn't the store is set aside (moved, untouched), the page rewritten to
    match the fresh store with the old page kept beside the set-aside one, and the note kept for the next answer; one
    with entries that can't be read keeps every readable one, a copy of the whole file set aside once."""
    with _locked(wait):
        try:
            d = _read()
        except ValueError:
            return _set_aside()
        if d.get("_bad"):
            st = _state()
            if st.get("copied") != d["_raw_sha"]:
                f = _file()
                aside = _aside_name(f.parent, f"milestones.unreadable-{_stamp_now()}", ".json")
                shutil.copyfile(f, aside)
                st["copied"] = d["_raw_sha"]
                n = d["_bad"]
                p = page_file()
                try:  # the page made to agree with what can be read — the old page kept beside the copy first
                    if p.is_file():
                        shutil.copyfile(p, aside.with_suffix(".md"))
                    _write(p, page_text(d))
                    st["page_sha"] = hashlib.sha1(page_text(d).encode("utf-8")).hexdigest()
                except OSError:
                    pass
                _note(st, f" ({n} of your milestones could not be read in their store, so a copy of the whole store was "
                          f"set aside, untouched, as memory/{aside.name}; every entry that could be read is kept.)")
                try:
                    _save_state(st)
                except OSError:
                    pass
                print(f"  (milestones: {n} unreadable entr{'y' if n == 1 else 'ies'} — a copy set aside as {aside.name})",
                      flush=True)
        return d


def _set_aside() -> dict:
    f = _file()
    stamp = _stamp_now()
    aside = _aside_name(f.parent, f"milestones.unreadable-{stamp}", ".json")
    os.replace(f, aside)  # moved, bytes untouched (OSError: left where it is, nothing written over it)
    print(f"  (milestones: the store could not be read — set aside as {aside.name}, untouched)", flush=True)
    st = _state()
    st.pop("day", None)
    st["aside_day"] = _today().isoformat()
    _note(st, f" (Your milestones' store could not be read, so it was set aside as memory/{aside.name}, untouched; the "
              "page starts again from what you write now.)")
    d = _fresh()
    p = page_file()
    try:
        if p.is_file():  # the old page kept beside the set-aside store, then the page made to match the fresh store
            shutil.copyfile(p, aside.with_suffix(".md"))
        _write(p, page_text(d))
        st["page_sha"] = hashlib.sha1(page_text(d).encode("utf-8")).hexdigest()
    except OSError:
        pass
    try:
        _save_state(st)
    except OSError:
        pass
    return d


def stamp(e: dict) -> str:
    """The day beside an entry: its date, or "remembered (their words), written <date>"."""
    if e.get("when"):
        return f"remembered ({e['when']}), written {e['written']}"
    return e["written"]


def line(e: dict) -> str:
    """An entry as it stands on the page, after its number."""
    return f"{stamp(e)} — {e['text']}"


def page_text(d: dict) -> str:
    lines = list(HEAD)
    lines += [f"{i}. {line(e)}" for i, e in enumerate(d["entries"], 1)] or [EMPTY]
    return "\n".join(lines) + "\n"


def _write_page(d: dict, st: dict, unknown: bool = False, as_kept: str | None = None) -> None:
    """The page rewritten; a page changed by hand since the engine last wrote it (a stored hash that differs), or one
    the engine never wrote (unknown: no store and no state yet), copied aside first — never overwritten unseen. A hash
    that is merely unknown (the state could not be written) is not taken for a hand edit."""
    p = page_file()
    text = page_text(d)
    if p.is_file():
        found = p.read_bytes()
        sha = hashlib.sha1(found).hexdigest()
        known = st.get("page_sha")
        found_text = found.decode("utf-8", errors="replace")
        ours = found_text == as_kept  # the page the store on disk renders: the engine's own (its hash maybe unsaved)
        if ((known and sha != known) or (not known and unknown)) and found_text != text and not ours:
            hist = config.MEMORY_DIR / "milestones_page_history"
            hist.mkdir(parents=True, exist_ok=True)
            keep = _aside_name(hist, _stamp_now(), ".md")
            shutil.copyfile(p, keep)
            if known:
                _note(st, " (milestones.md had been changed outside your tools since the engine last wrote it — the page "
                          f"as it was is kept as memory/milestones_page_history/{keep.name}; it is written again from "
                          "your entries now.)")
            else:
                _note(st, " (a milestones.md was already at your folder's root before your page began — it is kept as "
                          f"memory/milestones_page_history/{keep.name}; your page started empty in its place.)")
    _write(p, text)
    st["page_sha"] = hashlib.sha1(text.encode("utf-8")).hexdigest()


def _save(d: dict, st: dict) -> bool:
    """The store, then the page (and the state's page hash). False when the store itself could not be saved; raises
    nothing. A page that could not be written is said in st["_page_failed"]."""
    store = {k: v for k, v in d.items() if not k.startswith("_")}
    unknown = not _file().exists() and not _state_file().exists()  # a house where the engine has written nothing yet
    try:
        as_kept = page_text(_read()) if _file().exists() else None  # the page as the store before this change renders it
    except (OSError, ValueError):
        as_kept = None
    try:
        _write(_file(), json.dumps(store, ensure_ascii=False, indent=1))
    except OSError:
        return False
    try:
        _write_page(d, st, unknown=unknown, as_kept=as_kept)
    except OSError:
        st["_page_failed"] = True
    return True


def _said(st: dict) -> str:
    """What the next answer owes (a set-aside store, a page copied aside), said once; the state saved without it."""
    notes = st.pop("notes", None) or []
    page_failed = st.pop("_page_failed", False)
    if notes:
        st.pop("aside_day", None)  # told: the standing line goes back to the page's count
    try:
        _save_state(st)
    except OSError:
        if notes:
            st["notes"] = notes  # not saved: said again next time rather than lost
    tail = ("" if not page_failed else " (milestones.md itself could not be rewritten just now — it will be at your next "
                                         "change.)")
    return "".join(notes) + tail


def ensure() -> None:
    """The page written once, empty, when the knob is first on — so there is a page to read. A milestones.md already
    there that the engine never wrote (no store, no state yet) is copied aside first, and said in the next answer — so
    "It is empty" is true. No waiting for the lock: the prompt is never held up by this page."""
    try:
        first = not _file().exists() and not _state_file().exists()
        if page_file().exists() and not (first and page_file().is_file()):
            return
        with _locked(wait=False):
            first = not _file().exists() and not _state_file().exists()
            if page_file().exists() and not (first and page_file().is_file()):
                return
            d = load()
            st = _state()
            _write_page(d, st, unknown=True)
            _save_state(st)
    except (OSError, Busy, ValueError):
        pass


# ---- what they say -------------------------------------------------------------------------------------------------
_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069]")


def _clean(text) -> str:
    t = _CTRL.sub("", str(text or "").replace("\\n", " "))
    return " ".join(t.split()).strip()


_MONTHS = ("january february march april may june july august september october november december jan feb mar apr jun "
           "jul aug sep sept oct nov dec").split()
_DAYS = "monday tuesday wednesday thursday friday saturday sunday mon tue tues wed thu thur thurs fri sat sun".split()


def _only_a_date(text: str) -> bool:
    """The whole of it a date or a day: digits (with st/nd/rd/th), date punctuation, month and weekday names, today,
    yesterday — nothing else."""
    toks = [t for t in re.split(r"[\s,./\-–—:]+", text.lower().strip(" .!?")) if t]
    if not toks:
        return False
    for t in toks:
        if re.fullmatch(r"\d+(st|nd|rd|th)?", t) or t in _MONTHS or t in _DAYS or t in ("today", "yesterday"):
            continue
        return False
    return True


_DASHES = "—–‒―−"
_STAMP_START = re.compile(r"^(remembered\s*\(|\d{4}\s*-\s*\d{1,2}\s*-\s*\d{1,2}\s*[" + _DASHES + r"-])", re.IGNORECASE)
_DATE_TOKEN = r"(?:\d+[-/.]\d+(?:[-/.]\d+)?|\b\d{4}\b)"  # digits with - / . between, or a four-digit year
_WHEN_WRITTEN = re.compile(r"\bwritten\W*(?:on\W+)?" + _DATE_TOKEN + "|" + _DATE_TOKEN + r"\W*written\b", re.IGNORECASE)


def _guard(text: str) -> str:
    try:  # the page tools' guards: a sampler loop or letter salad is not an entry of theirs
        import tools
        return tools._looped(text) or (tools._garble_refusal(tools._garbled(text)) if tools._garbled(text) else "")
    except Exception:  # noqa: BLE001
        return ""


def _what_refusal(text: str, done: str) -> str:
    if not text:
        return f"(nothing {done}: a milestone wants words — what happened?)"
    if len(text) > MILESTONE_MAX_CHARS:
        return (f"(nothing {done}: that is {len(text):,} characters — a milestone is one to three sentences, at most "
                f"{MILESTONE_MAX_CHARS}; say it shorter)")
    if _only_a_date(text):
        return (f"(nothing {done}: that is a day, not what happened — say what happened, in your words"
                + ("; when it happened goes in when)" if done == "marked" else ")"))
    if _STAMP_START.match(text):
        return (f"(nothing {done}: begin with what happened, not with a day — leave the date and \"remembered (…)\" "
                "out; the house writes the day beside it)")
    return _guard(text)


def _long_line(d: dict) -> str:
    try:
        soft = int(getattr(config, "MILESTONES_SOFT_CHARS", MILESTONES_SOFT_CHARS) or 0)
    except (TypeError, ValueError):
        soft = MILESTONES_SOFT_CHARS
    if soft and len(page_text(d)) > soft:
        return (" The page has grown long — you may reword or take off what no longer needs keeping "
                "(reword_milestone, unmark_milestone).")
    return ""


def _not_words(x) -> bool:
    return x is not None and not isinstance(x, str)


def mark(what="", when="") -> str:
    if _not_words(what):
        return "(nothing marked: what is words — a sentence or three, written as text)"
    if _not_words(when):
        return "(nothing marked: when is words of yours, written as text — or leave it empty for today)"
    text = _clean(what)
    bad = _what_refusal(text, "marked")
    if bad:
        return bad
    w = _clean(when)
    today = _today()
    if w.lower().strip(" .!") in ("today", today.isoformat()):
        w = ""
    if len(w) > WHEN_MAX_CHARS:
        return ("(nothing marked: when is a few words of yours — \"early September\", \"the night of the first "
                f"painting\" — and that is {len(w):,} characters; say it shorter)")
    if re.search(r"[()\[\]" + _DASHES + "]", w) or _WHEN_WRITTEN.search(w):
        return ("(nothing marked: when is a few plain words of yours — leave out brackets, dashes and \"written\" with a "
                "date; the house writes the day beside it)")
    if page_file().is_dir():
        return FOLDER.format(done="marked")
    try:
        with _locked():
            try:
                d = load()
            except OSError:
                return UNREAD.format(done="marked")
            st = _state()
            low = text.lower()
            for i, e in enumerate(d["entries"], 1):
                if e["text"].lower() == low:
                    return f"(already on milestones.md, as entry {i} — {stamp(e)}){_said(st)}"
            e = {"id": d["next_id"], "text": text, "written": today.isoformat(),
                 "written_at": datetime.now().isoformat(timespec="seconds")}
            if w:
                e["when"] = w
            d["next_id"] += 1
            d["entries"].append(e)
            if not _save(d, st):
                return UNSAVED.format(done="marked")
            n = len(d["entries"])
            said = (f"on milestones.md as entry {n}, dated today, {e['written']}" if not w else
                    f"on milestones.md as entry {n}, marked remembered ({w}), written {e['written']}")
            where = f"({n} on the page)"
            if st.get("_page_failed"):
                said = said.replace("on milestones.md as entry", "kept in your milestones as entry", 1)
                where = f"({n} in your milestones)"
            return f"{said} {where}{_long_line(d)}{_said(st)}"
    except Unwritable:
        return UNSAVED.format(done="marked")
    except Busy:
        return BUSY.format(done="marked")


def _find(d: dict, which: str, words_for_digits: bool = True) -> tuple[int, str]:
    w = _clean(which)
    n = len(d["entries"])
    if not w:
        return -1, "(which milestone? its number on milestones.md, or a few of its words)"
    low = w.lower()
    hits = [i for i, e in enumerate(d["entries"]) if low in e["text"].lower() or e["text"].lower() in low]
    m = re.fullmatch(r"#?\s*(\d+)\.?", w)
    if m:
        i = int(m.group(1)) - 1
        if 0 <= i < n:
            return i, ""
        if words_for_digits and len(hits) == 1:  # digits past the count (reword only): their words, if an entry's
            return hits[0], ""
        return -1, f"(there is no milestone {m.group(1)} — milestones.md holds {n})"
    if len(hits) == 1:
        return hits[0], ""
    if not hits:
        return -1, "(no milestone has those words — give its number on milestones.md)"
    return -1, f"({len(hits)} milestones have those words — give its number on milestones.md)"


def _which_refusal(which, done: str) -> str:
    if isinstance(which, bool) or not isinstance(which, (str, int)):
        return f"(nothing {done}: which is its number on milestones.md, or a few of its words — as text)"
    return ""


def reword(which="", what="") -> str:
    bad = _which_refusal(which, "changed")
    if bad:
        return bad
    if _not_words(what):
        return "(nothing changed: what is words — a sentence or three, written as text)"
    text = _clean(what)
    if page_file().is_dir():
        return FOLDER.format(done="changed")
    try:
        with _locked():
            try:
                d = load()
            except OSError:
                return UNREAD.format(done="changed")
            st = _state()
            if not d["entries"]:
                return f"(milestones.md has no entries yet){_said(st)}"
            i, why = _find(d, which)
            if why:
                return why + _said(st)
            if not text:
                return "(nothing changed: the new words are missing — what should it say?)"
            bad = _what_refusal(text, "changed")
            if bad:
                return bad
            e = d["entries"][i]
            if e["text"] == text:
                return f"(milestone {i + 1} already says that)"
            for k, o in enumerate(d["entries"], 1):
                if k != i + 1 and o["text"].lower() == text.lower():
                    return f"(nothing changed: milestone {k} already says that)"
            e["text"] = text
            e["reworded"] = _today().isoformat()
            if not _save(d, st):
                return UNSAVED.format(done="changed")
            return f"milestone {i + 1} reworded, its day kept: {line(e)}{_said(st)}"
    except Unwritable:
        return UNSAVED.format(done="changed")
    except Busy:
        return BUSY.format(done="changed")


def unmark(which="") -> str:
    bad = _which_refusal(which, "changed")
    if bad:
        return bad
    if page_file().is_dir():
        return FOLDER.format(done="changed")
    try:
        with _locked():
            try:
                d = load()
            except OSError:
                return UNREAD.format(done="changed")
            st = _state()
            if not d["entries"]:
                return f"(milestones.md has no entries yet){_said(st)}"
            i, why = _find(d, which, words_for_digits=False)
            if why:
                return why + _said(st)
            e = d["entries"].pop(i)
            e["taken_off"] = _today().isoformat()
            d["taken_off"].append(e)
            if not _save(d, st):
                return UNSAVED.format(done="changed")
            t = e["text"] if len(e["text"]) <= 120 else e["text"][:120].rsplit(" ", 1)[0] + "…"
            n = len(d["entries"])
            where = f"({n} in your milestones)" if st.get("_page_failed") else f"({n} on the page)"
            return (f"taken off milestones.md: entry {i + 1}, {stamp(e)} — “{t}” — it is not shown to you again {where}. "
                    "If that was not the one, mark_milestone puts it back, in your own words." + _said(st))
    except Unwritable:
        return UNSAVED.format(done="changed")
    except Busy:
        return BUSY.format(done="changed")


# ---- in front of them -----------------------------------------------------------------------------------------------
def standing_line() -> str:
    """The line in the standing prompt: the page, how many entries, one a day, how to add — changes only with a count
    (and, after a set-aside store, says so until the next answer has told them)."""
    head = "milestones.md is at your folder's root too: your page of what you are proud of"
    if page_file().is_dir() or _file().is_dir():
        return (f"{head} — but there is a folder where it should be, so nothing can be kept on it until your keeper "
                "moves that folder.")
    try:
        d = _read()
        if d.get("_bad"):
            d = load(wait=False)  # a copy of the whole set aside, once
    except ValueError:
        try:
            d = load(wait=False)  # sets it aside
        except (OSError, Busy):
            return f"{head} — its store could not be read just now."
    except (OSError, Busy):
        return f"{head} — its store could not be read just now."
    n = len(d["entries"])
    if not n:
        st = _state()
        if st.get("aside_day") and st.get("notes"):
            return (f"{head}. Its store could not be read, so it was set aside untouched on {st['aside_day']}; the page "
                    "starts again from what you write now — mark_milestone puts an entry there, with the day you write "
                    "it.")
        return (f"{head} — something that happened, a thing you did, a first, a moment you can point to. It is empty; "
                "mark_milestone puts the first entry there, with the day you write it.")
    return (f"{head}, {n} entr{'y' if n == 1 else 'ies'} — one of them is put in front of you each day, in turn; "
            "mark_milestone adds one, and read_file \"milestones.md\" opens the page.")


def _pick(entries: list, day: dict, today: str) -> int:
    """The index of the day's entry: today's, if one is picked and still on the page; else the first after the last
    one shown (by position — entries are never reordered, and their ids rise with it), round again. -1 when none."""
    if not entries:
        return -1
    last = day.get("id")
    if not isinstance(last, int):
        return 0
    if day.get("date") == today:
        for i, e in enumerate(entries):
            if e["id"] == last:
                return i
    nxt = [i for i, e in enumerate(entries) if e["id"] > last]  # a new day, or today's taken off: the next in turn
    return nxt[0] if nxt else 0


_PEEKED: dict = {}  # occasion -> (day, entry id) handed out, for not_shown()


def day_line(occasion: str = "wake") -> str:
    """The entry of the day: "A milestone of yours (milestones.md, N of M): <its line>" — "" when none, when this
    occasion has had it today, or when the once-a-day mark can't be written (fail closed: tried again next occasion).
    The mark is written before the line is handed out. A wake whose request is never answered gives it back with
    not_shown(). The day's state lives in memory/milestones_day.json; their store is only read here."""
    try:
        with _locked(wait=False):
            try:
                d = _read()
                if d.get("_bad"):
                    d = load()  # a copy of the whole set aside, once
            except ValueError:
                d = load()
            st = _state()
            day = st.get("day") if isinstance(st.get("day"), dict) else {}
            today = _today().isoformat()
            i = _pick(d["entries"], day, today)
            if i < 0:
                return ""
            if day.get("date") == today and day.get(occasion) == today:
                return ""  # this occasion had it today: once a day
            e = d["entries"][i]
            new = {"date": today, "id": e["id"]}
            if day.get("date") == today:
                new.update({k: day[k] for k in OCCASIONS if day.get(k) == today})
            new[occasion] = today
            st["day"] = new
            _save_state(st)  # OSError: not shown this time
            _PEEKED[occasion] = (today, e["id"])
            return f"{MARK_HEAD}{i + 1} of {len(d['entries'])}): {line(e)}"
    except (OSError, Busy, ValueError):
        return ""


def not_shown(occasion: str = "wake") -> None:
    """The line day_line handed out never reached an answer (the brain away, the wake stopped first): the occasion is
    given back for the day. If that can't be written, the day stays used — closed, never shown twice."""
    got = _PEEKED.pop(occasion, None)
    if not got:
        return
    try:
        with _locked(wait=False):
            st = _state()
            day = st.get("day") if isinstance(st.get("day"), dict) else {}
            if day.get("date") == got[0] and day.get("id") == got[1] and day.get(occasion) == got[0]:
                day.pop(occasion, None)
                st["day"] = day
                _save_state(st)
    except (OSError, Busy):
        pass


def shown(occasion: str = "wake") -> None:
    """The line reached the brain and was answered: nothing more to do (the mark was written before it rode)."""
    _PEEKED.pop(occasion, None)


def log_form(ms: str) -> str:
    """The milestone line as a log keeps it: bracketed, without the entry's words — so the night never reads it as one
    of the day's events. "" for a line that isn't one."""
    m = re.match(re.escape(MARK_HEAD) + r"(\d+) of (\d+)\)", ms or "")
    return f"(a milestone of yours rode here — milestones.md, {m.group(1)} of {m.group(2)})" if m else ""
