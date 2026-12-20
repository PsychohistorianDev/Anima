"""Copies of the book, out of the house (PORTFOLIO_EXPORT, PORTFOLIO_EXPORT_DIR).

The house copies out, as plain text, what another program or person the keeper chooses may read about the book, into a
folder of its own outside the house (PORTFOLIO_EXPORT_DIR; a folder inside the house is refused) — that reader never
needs the house itself.

Copies going out, one way: nothing here reads anything back from that folder, fetches a price, or changes the book, the
watch list, the desk's file or any page of the friend's. Every file is written temp + rename under a name of its own,
and only when its text changed (what this process last wrote is remembered; after a restart each file is written once
again). Nothing in the folder is ever deleted. A failure is said once in the book's log and never touches what the
house was doing.

    README.txt                 what the folder is, what each file is, when it was last brought up to date
    records.txt                each account's shares, cash and money put in, the totals, every record — no prices
    book.txt                   the Book as the house last made it — for the keeper's /trade or the friend's look — with
                               when and for whom
    watch.txt                  the watch list as kept, with the last price the house has for each name and its date
    desk/YYYY-MM-DD.txt        a desk morning as it went to the keeper's phone, each part with the time it went
    alerts/YYYY-MM-DD.txt      the alert desk's day (ALERTS_ON): each alert, what was decided, and that a reading was
                               written (its words only with ALERTS_COPY_READINGS) — bookalert makes the text
    names/index.txt            the friend's pages on the names: held, watched or neither now; the files, sizes, when copied
    names/<folder>/ledger.md   the friend's ledger, byte for byte
    names/<folder>/notes.md    the friend's dated notes, their words exactly as written

When: tick() on the bridge's once-a-minute desk poll, beside names.json (cheap checks by file time and size, work only
when something changed); start() at the bridge's start; book_made() where a Book is made; desk_day() when a desk part
goes out or a reading is filed — in whichever process does it (the bridge or the heartbeat).
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import re
import stat
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import config
import portfolio as pf

EVERY_S = 60.0          # the tick looks at most once a minute
DESK_DAYS = 30          # past desk mornings written at the first run: the last 30 days, today among them
RENAME_TRIES = 20       # Windows: a reader holding the file open makes the rename fail for a moment (as portfolio._write)
RENAME_PAUSE_S = 0.05
# one waiting budget for a whole pass — a busy file never stalls the house: at most this much sleeping in a pass (the
# bridge's tick, the start, the keeper's /trade Book, a sent desk message), less in the friend's look and their filing;
# once it is spent every further file of that pass gets one try, no wait, and is left for the next pass.
WAIT_S = 0.3
WAIT_FRIEND_S = 0.1
HELD_PASSES = 10        # a file another program holds across this many passes is said once in the book's log
STALE_TMP_S = 600       # at start: this process's kind of temp file older than this is swept (the one removal there)
_WAIT = [0.0]           # what is left of this pass's waiting budget
_HELD: dict = {}        # a file's place → passes in a row it could not be put because another program held it
_LEFT: set = set()      # temp files of this process that could not be removed (reused, never multiplied)
_DIRS: set = set()      # sub-folders this process has written into — looked up each pass (one gone: written afresh)
_CACHE: dict = {}       # a house file's path or a part → (its time and size, what was read or made from it)
_TMP_NAME = re.compile(r"\.(?:[A-Za-z0-9][A-Za-z0-9_.-]{0,120}\.\d+\.\d+\.\d+|export\.\d+)\.tmp")
_LOCK = threading.RLock()
_SAID: dict = {}        # step → the failure last said (said once; a success clears it)
_FAILING: dict = {}     # a reason a file was not written → {(step, file)}: said when the first file meets it, not again
_WROTE: dict = {}       # the file's place → the digest of what this process last wrote there
_COPIED: dict = {}      # names/<folder>/<file> → (bytes, when copied)
_SEEN: dict = {}        # part → what its sources looked like when it last went through
_LAST = [None, None]    # when the tick last looked: (a monotonic clock, the wall clock)
_FIRST = [True]         # the first run in this process: everything looked at, the book's first line
_DESK_FIRST = [True]    # past desk days not yet looked at in this process (written once, when not there)
_BUSY: set = set()      # steps where a rename gave up quietly this pass: looked at again at the next tick
_SAFE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,120}")
_FOLDER = re.compile(r"n_(?:[A-Z0-9]|_[0-9A-F]{2}){1,80}")
_ONE_LINE = re.compile(r"[\x00-\x1f\x7f-\x9f  ]+")


class _InTheWay(Exception):
    """Something other than what the house would write is at a place in the folder: nothing written there."""


def on() -> bool:
    return bool(getattr(config, "PORTFOLIO_EXPORT", False)) and bool(getattr(config, "PORTFOLIO_ON", False))


# ---- saying it once ----------------------------------------------------------------------------------------------
def _say(step: str, line: str) -> None:
    if _SAID.get(step) == line:
        return
    _SAID[step] = line
    try:
        pf._log("the book's copies: " + line)
    except Exception:  # noqa: BLE001
        pass


def _fine(step: str) -> None:
    _SAID.pop(step, None)


def _why(e: BaseException) -> str:
    """What went wrong, in words."""
    if isinstance(e, _InTheWay):
        return str(e)
    if isinstance(e, IsADirectoryError):
        return "a folder is where the file should be"
    if isinstance(e, (NotADirectoryError, FileExistsError)):
        return "a file is where a folder should be"
    if isinstance(e, FileNotFoundError):
        return "the drive or a folder on the way isn't there"
    if isinstance(e, PermissionError):
        return "not allowed — the folder may be read-only, or another program holds the file"
    if isinstance(e, OSError):
        if e.errno == errno.ENOSPC:
            return "the disk is full"
        return "the disk refused it"
    return "something in the copying went wrong"


# ---- the folder --------------------------------------------------------------------------------------------------
def _norm(p: Path) -> str:
    try:
        q = p.resolve()
    except (OSError, RuntimeError, ValueError):
        q = Path(os.path.abspath(str(p)))
    return os.path.normcase(str(q)).rstrip("\\/")


def _inside(p: str, base: str) -> bool:
    return p == base or p.startswith(base + os.sep) or p.startswith(base + "/")


def folder() -> Path | None:
    """The export folder, or None: the setting empty; not a full path; inside the house (refused, said once)."""
    raw = str(getattr(config, "PORTFOLIO_EXPORT_DIR", "") or "").strip()
    if not raw:
        return None
    p = Path(raw)
    if not p.is_absolute():
        _say("folder", f"PORTFOLIO_EXPORT_DIR ({raw}) isn't a full path with its drive — nothing is copied")
        return None
    q = _norm(p)
    for base in (getattr(config, "ROOT", None), getattr(config, "MEMORY_DIR", None)):
        if base is not None and _inside(q, _norm(Path(base))):
            _say("folder", f"PORTFOLIO_EXPORT_DIR ({raw}) is inside the house — refused, so that the house never gains "
                           "files from this; nothing is copied")
            return None
    return p


def _ready(d: Path) -> bool:
    """The folder there (made when missing). Not makeable — the drive gone: nothing written, said once."""
    try:
        was = os.path.lexists(d)  # a lookup of its name, never a read
        d.mkdir(parents=True, exist_ok=True)
        if not d.is_dir():
            raise _InTheWay("a file is where the folder should be")
        if not was:
            _forget()  # made again (deleted while the house ran): everything written afresh
        _fine("folder")
        return True
    except Exception as e:  # noqa: BLE001
        _say("folder", f"the folder {d} could not be made ({_why(e)}) — nothing was copied; tried again at the next change")
        return False


def _forget(prefix: str = "") -> None:
    """What this process believes it wrote — all of it, or under one sub-folder — forgotten, so the next
    pass writes it afresh."""
    if not prefix:
        _WROTE.clear()
        _COPIED.clear()
        _SEEN.clear()
        _DIRS.clear()
        _FIRST[0] = True
        _DESK_FIRST[0] = True
        return
    for dct in (_WROTE, _COPIED):
        for k in [k for k in dct if k.startswith(prefix + "/")]:
            dct.pop(k, None)
    top = prefix.split("/")[0]
    _SEEN.pop(top, None)
    if top == "desk":
        _DESK_FIRST[0] = True
    for r in [r for r in _DIRS if "/".join(r).startswith(prefix)]:
        _DIRS.discard(r)


def _dirs_there(d: Path) -> None:
    """Each sub-folder this process wrote into, looked up by name: one that is gone is written afresh."""
    for rel in sorted(_DIRS, key=len):
        if rel in _DIRS and not os.path.isdir(d.joinpath(*rel)):
            _forget("/".join(rel))


def _files_there(d: Path) -> None:
    """Each file this process believes it wrote, looked up by name (no read): one that is gone is
    written afresh at this pass — a past desk day by the backfill, book.txt from the last Book this process copied."""
    for key in [k for k in _WROTE if "#" not in k]:
        if os.path.lexists(d.joinpath(*key.split("/"))):
            continue
        _WROTE.pop(key, None)
        _WROTE.pop(key + "#body", None)
        _COPIED.pop(key, None)
        top = key.split("/")[0]
        part = {"records.txt": "records", "watch.txt": "watch", "desk": "desk", "names": "names"}.get(top)
        if part:
            _SEEN.pop(part, None)
        if top == "desk":
            _DESK_FIRST[0] = True
        if top == "book.txt" and _LAST_BOOK:
            try:
                _put(d, ("book.txt",), _LAST_BOOK[0], "book")
            except Exception:  # noqa: BLE001
                pass


def _sweep(d: Path) -> None:
    """At start: this kind of temp file (its own name pattern only), older than STALE_TMP_S, removed —
    in the folder and its desk and names folders, never through a link. The one removal ever made there."""
    now = time.time()
    todo = [d]
    while todo:
        cur = todo.pop()
        try:
            with os.scandir(cur) as it:
                for x in it:
                    try:
                        if x.is_symlink() or _junction(Path(x.path)):
                            continue
                        if x.is_dir(follow_symlinks=False):
                            if cur == d and x.name in ("desk", "names", "alerts") or cur.name == "names" and _FOLDER.fullmatch(x.name):
                                todo.append(Path(x.path))
                        elif _TMP_NAME.fullmatch(x.name) and x.is_file(follow_symlinks=False) and \
                                now - x.stat(follow_symlinks=False).st_mtime > STALE_TMP_S:
                            os.unlink(x.path)
                    except OSError:
                        continue
        except OSError:
            continue


def _dir_in(d: Path, parts: tuple) -> Path:
    """A folder inside the export folder, made one step at a time — a link or a file in the way is never followed."""
    cur = d
    for i, part in enumerate(parts):
        cur = cur / part
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            try:
                os.mkdir(cur)
            except FileExistsError:
                pass
            st = os.lstat(cur)
        if stat.S_ISLNK(st.st_mode) or _junction(cur):
            raise _InTheWay(f"a link is where the folder {part} should be — not followed")
        if not stat.S_ISDIR(st.st_mode):
            raise _InTheWay(f"a file is where the folder {part} should be")
        _DIRS.add(tuple(parts[:i + 1]))
    return cur


def _junction(p: Path) -> bool:
    try:
        return bool(getattr(os.path, "isjunction", lambda _p: False)(p))
    except OSError:
        return False


def _put(d: Path, rel: tuple, data: bytes, step: str) -> bool:
    """One file: temp (a name of its own: pid, thread, counter) then rename, when its bytes differ from what this process
    last wrote there. True when written; False when not needed or not done (said once; tried again next time)."""
    if not rel or not all(_SAFE.fullmatch(x) for x in rel):
        raise _InTheWay("a name the house would not use")
    key = "/".join(rel)
    dig = hashlib.sha1(data).hexdigest()
    if _WROTE.get(key) == dig:
        return False
    tmp = None
    try:
        where = _dir_in(d, rel[:-1])
        target = where / rel[-1]
        try:
            st = os.lstat(target)
            if stat.S_ISLNK(st.st_mode) or _junction(target):
                raise _InTheWay("a link is in its place — not followed")
            if stat.S_ISDIR(st.st_mode):
                raise _InTheWay("a folder is in its place")
        except FileNotFoundError:
            pass
        tmp = d / f".export.{os.getpid()}.tmp"  # one temp name for this process, in the folder itself (puts are under _LOCK)
        try:
            f = open(tmp, "xb")
        except FileExistsError:
            # a file with this process's own temp name — left by this process, or by a crash before a
            # restart that got the same pid: this process's own to overwrite, whatever its age (it is written whole
            # before any rename, so its old content is never published). A folder or a link there is refused.
            st = os.lstat(tmp)
            if not stat.S_ISREG(st.st_mode) or _junction(tmp):
                tmp = None  # never touched
                raise _InTheWay("a folder or a link has the name the house uses for its temporary copy — not followed") \
                    from None
            fd = os.open(tmp, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
            f = os.fdopen(fd, "r+b")
        with f:
            f.truncate(0)
            f.write(data)
        for _n in range(RENAME_TRIES):
            try:
                os.replace(tmp, target)
                _LEFT.discard(str(tmp))
                tmp = None
                break
            except PermissionError:
                if _WAIT[0] < RENAME_PAUSE_S - 1e-9:  # the pass's waiting is spent: one try, no wait
                    raise _Busy() from None
                _WAIT[0] -= RENAME_PAUSE_S
                time.sleep(RENAME_PAUSE_S)
        if tmp is not None:
            raise _Busy()
        _WROTE[key] = dig
        _HELD.pop(key, None)
        for s_ in _FAILING.values():
            s_.discard((step, key))
        return True
    except _Busy:
        _BUSY.add(step)
        n = _HELD[key] = _HELD.get(key, 0) + 1  # left for the next pass; said once when it lasts
        if n >= HELD_PASSES:
            _fail_once("another program holds it", step, key)
        return False
    except Exception as e:  # noqa: BLE001
        _fail_once(_why(e), step, key)
        return False
    finally:
        if tmp is not None:  # its own temp file: removed at once
            try:
                os.unlink(tmp)
                _LEFT.discard(str(tmp))
            except FileNotFoundError:
                _LEFT.discard(str(tmp))
            except OSError:
                _LEFT.add(str(tmp))


def _fail_once(why: str, step: str, key: str) -> None:
    """A file not written: said when the first file meets that reason (one line for a folder that can't be written, not
    one a file); not again until the files that met it have gone through."""
    s_ = _FAILING.setdefault(why, set())
    if not s_:
        try:
            pf._log(f"the book's copies: {key} was not written ({why}) — the house went on; tried again at the next "
                    "change (other files that meet the same are not said again)")
        except Exception:  # noqa: BLE001
            pass
    s_.add((step, key))


class _Busy(Exception):
    pass


def _exists(d: Path, rel: tuple) -> bool:
    """Is something at that place (a look at its name only — nothing in the folder is ever read)."""
    try:
        os.lstat(d.joinpath(*rel))
        return True
    except OSError:
        return False


def _text(s: str) -> bytes:
    return (s if s.endswith("\n") else s + "\n").encode("utf-8")


def _now() -> datetime:
    return datetime.now()


def _when(t: datetime) -> str:
    return f"{t:%b} {t.day} {t:%H:%M}"


def _line(s) -> str:
    """Words from a record or a list, kept on one line."""
    return " ".join(_ONE_LINE.sub(" ", str(s if s is not None else "")).split())


def _st(p: Path):
    try:
        s = os.stat(p)
        return (s.st_mtime_ns, s.st_size, s.st_ino)
    except OSError:
        return None


# ---- the book, read as it is on disk (nothing set aside, nothing settled, nothing written) -------------------------
_WINDOWS = os.name == "nt"


def _house_bytes(p: Path) -> bytes:
    """Every house file the export reads, read through here: on Windows opened with sharing for read, write AND delete,
    read whole and closed at once — so the house's own write or the book's rename is never held up by it; on any
    failure of that way, or elsewhere, a plain read."""
    if _WINDOWS:
        try:
            return _win_read(p)
        except Exception:  # noqa: BLE001
            pass
    with open(p, "rb") as f:
        return f.read()


def _win_read(p: Path) -> bytes:
    import _winapi
    import msvcrt
    h = _winapi.CreateFile(str(p), 0x80000000, 0x1 | 0x2 | 0x4, 0, 3, 0x80, 0)  # GENERIC_READ; share R|W|D; OPEN_EXISTING
    try:
        fd = msvcrt.open_osfhandle(h, os.O_RDONLY | getattr(os, "O_BINARY", 0))
    except Exception:
        _winapi.CloseHandle(h)
        raise
    with os.fdopen(fd, "rb") as f:  # closes the handle with it
        return f.read()


def _house_text(p: Path, enc: str = "utf-8") -> str:
    return _house_bytes(p).decode(enc)


def _house_json(p: Path, missing):
    try:
        return json.loads(_house_text(p))
    except (OSError, ValueError):
        return missing


def _cached(key, sig, make):
    """What was made from a house file, made again only when its time or size changed."""
    c = _CACHE.get(key)
    if c is not None and sig is not None and c[0] == sig:
        return c[1]
    v = make()
    _CACHE[key] = (sig, v)
    return v


def _which() -> str:
    """The open book, read without settling or adopting anything (portfolio._which_now, its state read through here)."""
    if not pf.paper_on():
        return "real"
    s = _house_json(pf.folder() / "state.json", {})
    b = str((s if isinstance(s, dict) else {}).get("open") or "paper")
    return b if b in pf.BOOKS else "paper"


def _book() -> tuple[list | None, str]:
    """(records, "") or (None, why) — the same rules as the book's own reading, without its setting aside. Read again
    only when the book's file changed."""
    which = _which()
    f = pf.folder() / pf.BOOKS[which]
    return _cached("book", (str(f), _st(f), pf.accounts_on(), bool(pf._broken(which))), _book_read)


def _book_read() -> tuple[list | None, str]:
    which = _which()
    f = pf.folder() / pf.BOOKS[which]
    if not f.exists():
        if pf._broken(which):
            return None, "it was set aside as unreadable, and nothing is in its place yet"
        return [], ""
    try:
        d = json.loads(_house_text(f))
    except OSError:
        return None, "it could not be read just now"
    except ValueError:
        return None, "it isn't readable"
    if not isinstance(d, dict) or not isinstance(d.get("records"), list) or not all(isinstance(r, dict) for r in d["records"]):
        return None, "it isn't a book's shape"
    if not pf.money_on() and any(pf._money_rec(r) for r in d["records"]):
        return None, "it holds a bank account's records and the bank accounts are off"
    for r in d["records"]:
        bad = pf._bad_field(r)
        if bad:
            return None, f"record #{r.get('id')} has {bad}"
    for r in d["records"]:
        a = r.get("account")
        if pf.accounts_on():
            if a not in (None, "") and not (isinstance(a, str) and (pf._ACCT_ID.fullmatch(a) or pf._any_id(a))):
                return None, f"record #{r.get('id')} has an account that isn't one"
        elif a not in (None, "", pf.FIRST):
            return None, "it holds records of more than one broker account and the accounts are off"
    return pf.invest(d["records"]), ""  # the investing side only: nothing of a bank is copied out (PORTFOLIO_MONEY)


def _first_name() -> str:
    raw = getattr(config, "PORTFOLIO_ACCOUNT_FIRST", "first")
    nm = pf.clean_name(raw) if isinstance(raw, str) else ""
    return "first" if (not isinstance(raw, str) or pf._name_bad(nm)) else (nm or "first")


def _accounts() -> list | None:
    """The list of accounts as the book keeps it, or None when it can't be read (nothing set aside here)."""
    which = _which()
    f = pf.folder() / pf.ACCOUNTS[which]
    first = {"id": pf.FIRST, "name": _first_name(), "hidden": False}
    if not f.exists():
        return None if sorted(pf.folder().glob(f"{pf.ACCOUNTS[which][:-5]}.broken-*.json")) else [first]
    try:
        raw = _house_text(f, "utf-8-sig")
    except OSError:
        return None
    if pf._reg_problem(raw):
        return None
    out = [{"id": x["id"], "name": " ".join(x["name"].split()), "hidden": bool(x.get("hidden"))} for x in json.loads(raw)
           if not pf.is_money(x["id"])]  # a bank is never named here (PORTFOLIO_MONEY)
    if not any(x["id"] == pf.FIRST for x in out):
        if any(pf.norm_name(x["name"]) == pf.norm_name(first["name"]) for x in out):
            first["name"] = "first"
        out.insert(0, first)
    return out


def _held(records: list) -> dict:
    return {s: h for s, h in pf.replay(records)["positions"].items() if h["qty"] > 1e-9}


def _holding_lines(rp: dict, pad: str) -> list[str]:
    out = []
    for sym, h in sorted(rp["positions"].items()):
        cur = h["currency"]
        if h["qty"] > 1e-9:
            avg = h["cost"] / h["qty"]
            out.append(f"{pad}{_line(sym)}: {h['qty']:g} at an average {pf.money(avg, cur)} (cost {pf.money(h['cost'], cur)})")
        elif h["qty"] < -1e-9:
            out.append(f"{pad}{_line(sym)}: ⚠ more sold than bought ({h['qty']:g}) — the book has an error")
    if not out:
        out.append(f"{pad}no shares")
    cash = [pf.money(v, c) for c, v in rp["cash"].items() if abs(v) > 1e-9]
    out.append(f"{pad}cash  " + (" · ".join(cash) if cash else "none"))
    put = [pf.money(v, c) for c, v in rp["put"].items() if abs(v) > 1e-9]
    out.append(f"{pad}put in  " + (" · ".join(put) if put else "nothing") + ("  (deposits less withdrawals)" if put else ""))
    return out


def records_text(now: datetime | None = None) -> tuple[str, str]:
    """(first line, the rest) of records.txt."""
    t = now or _now()
    head = f"The book's records, as the house keeps them — written {_when(t)}"
    recs, why = _book()
    if recs is None:
        return head, None
    paper = _which() == "paper"
    lines = ["No prices here, and none were fetched for it: what each account holds and paid, its cash, the money put in, "
             "and every record." + (" This is the PAPER book (practice)." if paper else ""), ""]
    reg = _accounts() if pf.accounts_on() else []
    names = {x["id"]: x["name"] for x in (reg or [])}
    per = pf.replay_accounts(recs)
    if pf.accounts_on():
        live = pf._live_accounts(recs)
        if reg is None:
            lines.append("(the list of accounts could not be read just now — the accounts are given by their inner numbers)")
            ids = list(dict.fromkeys(live + list(per)))
            multi_ = True
        else:
            ids = [x["id"] for x in reg] + [a for a in dict.fromkeys(live + list(per)) if a not in names]
            vis = [x["id"] for x in reg if not x["hidden"]]
            multi_ = len(vis + [a for a in live if a not in vis]) >= 2  # the book's own rule (portfolio.counted)
        hidden = {x["id"] for x in (reg or []) if x["hidden"]}
        for aid in ids:
            rp = per.get(aid) or {"positions": {}, "cash": {}, "put": {}}
            nm = names.get(aid)
            title = f"the {_line(nm)} account" if nm else f"account {aid} (named by records, not on the list of accounts)"
            if aid in hidden:
                title += " (hidden on the keeper's phone)"
            lines.append(title + ":")
            lines += _holding_lines(rp, "  ")
            lines.append("")
    else:
        multi_, names, reg = False, {}, []
    tot = pf.replay(recs)
    lines.append("all accounts together:" if pf.accounts_on() else "the book:")
    lines += _holding_lines(tot, "  ")
    if tot["put_home"] or any(abs(v) > 1e-9 for v in tot["put"].values()):
        lines.append(f"  put in, in {pf.home()} at each deposit's own rate  {pf.money(tot['put_home'], pf.home())}"
                     + (" (a deposit's rate unknown)" if tot["put_unknown_fx"] else ""))
    lines.append("")
    allr = sorted(recs, key=lambda r: int(r["id"]), reverse=True)
    lines.append(f"the records, newest first ({len(allr)}):" if allr else "the records: nothing recorded yet")
    for r in allr:
        lines.append(_record(r, multi_, names, reg is None))
    return head, "\n".join(lines).rstrip("\n")


def _record(r: dict, multi_: bool, names: dict, unreadable: bool) -> str:
    """The history's own line (portfolio.history) — its account said as the book says it, from the list read here."""
    mark = " [struck]" if r.get("struck") else ""
    rep_ = f" (replaces #{r['replaces']})" if r.get("replaces") else ""
    line = pf.record_line(dict(r, why=""), acct=False)
    where = ""
    if pf.accounts_on() and r.get("kind") != "split":
        a = pf.acct_of(r)
        if unreadable:
            where = f" · in account {a}" if a != pf.FIRST else ""
        elif multi_:
            where = f" · in the {names.get(a, a)} account"
    why = f" — “{r['why']}”" if r.get("why") else ""
    return _ONE_LINE.sub(" ", f"#{r['id']}{mark} {line}{where}{why} — by {r.get('by', '?')}{rep_}")


# ---- the watch list ----------------------------------------------------------------------------------------------
def watch_text(now: datetime | None = None) -> tuple[str, str]:
    t = now or _now()
    head = f"The watch list, as the house keeps it — written {_when(t)}"
    if not getattr(config, "PORTFOLIO_WATCH", False):
        return head, "The watch list is off."
    import bookwatch
    f = pf.folder() / bookwatch.WATCH
    names: list = []
    if f.exists():
        try:
            d = json.loads(_house_text(f))
            if not isinstance(d, dict) or not isinstance(d.get("names"), list):
                raise ValueError
            names = [x for x in d["names"] if isinstance(x, dict) and x.get("state") == "watching"]
        except (OSError, ValueError):
            return head, "The watch list could not be read just now."
    elif sorted(pf.folder().glob("watch.broken-*.json")):
        return head, "The watch list could not be read — it was set aside; it needs a look by hand."
    cache = _house_json(pf.folder() / "prices.json", {})
    cache = cache if isinstance(cache, dict) else {}
    lines = ["No price was fetched for this: each last price is the one the house already had, with its date.", ""]
    if not names:
        lines.append("Nothing is on the watch list.")
    for e in names:
        try:
            lines += _watch_entry(e, cache, bookwatch)
        except Exception:  # noqa: BLE001
            lines.append(f"{_line(e.get('symbol'))} — this entry could not be read")
        lines.append("")
    return head, "\n".join(lines).rstrip("\n")


def _watch_entry(e: dict, cache: dict, bookwatch) -> list[str]:
    sym, cur = _line(e.get("symbol")), str(e.get("currency") or "")
    out = [sym + (f" — {_line(e['name'])}" if e.get("name") else "")]
    who = "the keeper" if e.get("by") == "keeper" else "the friend"
    added = pf._day(e["added"]) if e.get("added") else "on a day not kept"
    out.append(f"  added {added} by {who}" + (f" — “{_line(e['why'])}”" if e.get("why") else ""))
    if e.get("price") is not None:
        out.append(f"  price when added {pf.money(float(e['price']), cur)}"
                   + (f" ({_line(e['price_said'])})" if e.get("price_said") else ""))
    a = e.get("alert")
    if isinstance(a, dict) and a.get("value") is not None:
        out.append(f"  alert: {_line(a.get('kind'))} {pf.money(float(a['value']), cur)}"
                   + (f", set {pf._day(a['set'])}" if a.get("set") else "")
                   + (f" — fired {pf._day(a['fired'])}" if a.get("fired") else ""))
    c = cache.get(str(e.get("symbol") or "").upper())
    p = pf.price_of(c) if isinstance(c, dict) else None
    if p is None:
        out.append("  last price the house has: none yet")
    else:
        got = f"; fetched {pf._at(c['fetched_at'])}" if c.get("fetched_at") else ""
        out.append(f"  last price the house has: {pf.money(p, c.get('currency') or cur)} ({_line(bookwatch._price_said(c))}{got})")
    return out


# ---- the desk's mornings -----------------------------------------------------------------------------------------
_SENT_KINDS = ("morning", "reading", "quiet", "nofeed")


def desk_text(day: str, es: list[dict], today: date | None = None) -> str | None:
    """A desk morning as it went to the keeper's phone, from the desk's own journal: None when nothing went and no reading
    was filed.
    A test run is not a morning: nothing of it is here."""
    import bookdesk
    sent = sorted((e for e in es if e.get("type") == "sent" and e.get("what") in _SENT_KINDS),
                  key=lambda e: float(e.get("t") or 0))
    reads = [e for e in es if e.get("type") == "reading" and isinstance(e.get("text"), str)]
    if not sent and not reads:
        return None
    ms = sorted((e for e in es if e.get("type") == "morning"), key=lambda e: float(e.get("t") or 0))
    late = next((e["note"] for e in es if e.get("type") == "late_note" and isinstance(e.get("note"), dict)), None)
    told = {}
    for s in sent:
        if s.get("reading_t") is not None:
            told.setdefault(s.get("reading_t"), s)
        for v in bookdesk._ts_of(s):  # (PORTFOLIO_DESK_ALL_READINGS) every reading the morning's message carried
            told.setdefault(v, s)
    out = [f"The desk — {bookdesk.day_label(day)}: the morning as it went to the keeper's phone", ""]
    first_m = None

    def reading_part(r: dict, title: str) -> list[str]:
        part = [title, str(r.get("text") or "")]
        if r.get("figures"):
            part.append(f"({bookdesk.figures_line(r['figures'])})")
        return part + [""]
    for s in sent:
        w, at = s.get("what"), s.get("at") or "?"
        if w == "nofeed":
            out += [f"no brief this morning — prices could not be fetched (went to the keeper's phone at {at})", ""]
        elif w == "quiet":
            note = late
            # (PORTFOLIO_DESK_WATCH) a watch-only quiet morning says what was judged, as the phone had it
            wn = " for the watched names" if any(e.get("type") == "quiet" and e.get("watch") for e in es) else ""
            if note:
                out += [f"a quiet morning — no new session{wn} since the last desk morning, so no desk wake (went to the keeper's "
                        f"phone at {at})", ""]
                out += _note_part(note, bookdesk, f"(it arrived at {note.get('written')}, after the desk had decided not to "
                                                  "wake the friend — the friend had not read it)")
            else:
                out += [f"a quiet morning — no new session{wn} since the last desk morning and no analyst's note this morning, "
                        f"so no desk wake (went to the keeper's phone at {at})", ""]
        elif w == "morning":
            m = ([x for x in ms if float(x.get("t") or 0) <= float(s.get("t") or 0)] or ms or [None])[-1]
            if m is None:
                continue
            if first_m is None:
                first_m = float(s.get("t") or 0)
            if m.get("adhoc"):
                out += [f"from the desk, outside the morning — the numbers as of {m.get('at')}, went to the keeper's "
                        f"phone at {at}", str(m.get("block") or ""), ""]
            else:
                out += [f"the numbers — made {m.get('at')}, went to the keeper's phone at {at}", str(m.get("block") or ""), ""]
                if bookdesk.analyst_on():
                    note, said = m.get("note"), ""
                    if not note and late:
                        note = late
                        said = f"(it arrived at {note.get('written')}, after the friend's wake — the friend had not read it)"
                    if note:
                        out += _note_part(note, bookdesk, said, at)
                    else:
                        out += ["(no analyst's note this morning)", ""]
            r = next((x for x in reads if x.get("t") == s.get("reading_t")), None) if s.get("reading_t") is not None else None
            ts = bookdesk._ts_of(s)  # a message that carried more than one reading: each, in the order filed
            carried = [x for x in reads if x.get("t") in ts] if ts else []
            if carried:
                for x in carried:
                    out += reading_part(x, f"the friend's reading — filed {x.get('at')}, went to the keeper's phone at {at}, "
                                           "with the numbers")
            elif r is not None:
                out += reading_part(r, f"the friend's reading — filed {r.get('at')}, went to the keeper's phone at {at}, with "
                                       "the numbers")
            else:
                out += ["(no reading from the friend yet — the numbers went alone)", ""]
        elif w == "reading":
            r = next((x for x in reads if x.get("t") == s.get("reading_t")), None)
            if r is None:
                continue
            newer = [x for x in ms if first_m is not None and first_m < float(x.get("t") or 0) <= float(s.get("t") or 0)]
            if newer:
                out += [f"newer numbers, made {newer[-1].get('at')}, went with the reading below", str(newer[-1].get("block") or ""), ""]
            out += reading_part(r, f"the friend's reading — filed {r.get('at')}, after the numbers had gone; went to the "
                                   f"keeper's phone at {at}")
    past = today is not None and day < today.isoformat()
    for r in reads:
        if r.get("t") not in told:  # a past day's reading that never went is said so, not "yet"
            out += reading_part(r, f"the friend's reading — filed {r.get('at')}; it did not go to the keeper's phone" if past
                                else f"the friend's reading — filed {r.get('at')}; not gone to the keeper's phone yet")
    return "\n".join(out).rstrip("\n")


def _note_part(note: dict, bookdesk, said: str = "", at: str = "") -> list[str]:
    short, cut = bookdesk.note_short(note)
    where = (f"the whole note is in the analyst's folder, {_line(note.get('file'))}" if note.get("file")
             else "the whole note is in the analyst's folder")
    title = "the analyst's note — " + ("shortened, as it went" if cut else "as it went") + \
            (f" at {at}" if at else "") + f"; {where}"
    return [title] + ([said] if said else []) + [short, ""]


def _entries() -> list[dict]:
    """The desk's journal (bookdesk.entries, read through _house_bytes), read again only when it changed."""
    f = pf.folder() / "desk.jsonl"

    def make():
        out = []
        try:
            raw = _house_bytes(f).decode("utf-8")
        except (OSError, ValueError):
            return out
        for line in raw.splitlines():
            try:
                e = json.loads(line)
                if isinstance(e, dict):
                    out.append(e)
            except ValueError:
                continue
        return out
    return _cached("desk.jsonl", _st(f), make)


def _desk_days(today: date) -> dict:
    lo = (today - timedelta(days=DESK_DAYS - 1)).isoformat()
    by: dict = {}
    for e in _entries():
        dy = e.get("day")
        if isinstance(dy, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", dy) and lo <= dy <= today.isoformat():
            by.setdefault(dy, []).append(e)
    return by


def _desk(d: Path, today: date, first: bool, only: str | None = None) -> bool:
    wrote = False
    for dy, es in sorted(_desk_days(today).items()):
        if only and dy != only:
            continue
        try:
            date.fromisoformat(dy)
        except ValueError:
            continue
        text = desk_text(dy, es, today)
        if text is None:
            continue
        rel = ("desk", f"{dy}.txt")
        if dy < today.isoformat() and "/".join(rel) not in _WROTE:
            if not first or _exists(d, rel):  # a past day: written once, at the first run, when it isn't there
                _WROTE["/".join(rel)] = hashlib.sha1(_text(text)).hexdigest()
                continue
        wrote = _put(d, rel, _text(text), "desk") or wrote
    return wrote


# ---- the friend's pages on the names -------------------------------------------------------------------------------
def _symbol_of(name: str, where: Path) -> str:
    import bookwatch
    try:
        st = os.lstat(where / "meta.json")
        if stat.S_ISREG(st.st_mode) and st.st_size < 4096:
            s = json.loads(_house_text(where / "meta.json")).get("symbol")
            if isinstance(s, str) and bookwatch.folder_name(s) == name:
                return bookwatch._sym(s)
    except (OSError, ValueError, AttributeError):
        pass
    raw, i, s = b"", 0, name[2:]
    while i < len(s):
        if s[i] == "_" and i + 3 <= len(s):
            raw += bytes.fromhex(s[i + 1:i + 3])
            i += 3
        else:
            raw += s[i].encode()
            i += 1
    return raw.decode("utf-8", "replace")


def _sig(st) -> tuple:
    return (st.st_mtime_ns, st.st_size, st.st_ino)


def _regular(p: Path):
    try:
        st = os.lstat(p)
        return st if stat.S_ISREG(st.st_mode) else None
    except OSError:
        return None


def _pages() -> list[tuple[str, Path]]:
    """The friend's names' folders in the house — only the house's own folder names (n_…), never a link."""
    base = pf.folder() / "names"
    out = []
    try:
        with os.scandir(base) as it:
            for x in it:
                if _FOLDER.fullmatch(x.name) and x.is_dir(follow_symlinks=False) and not _junction(Path(x.path)):
                    out.append((x.name, Path(x.path)))
    except OSError:
        return []
    return sorted(out)


def notes_text(sym: str, raw: str) -> str:
    out = [f"The friend's notes on {_line(sym)}, oldest first — copied from the house; their words exactly as written.", ""]
    n = 0
    for ln in raw.split("\n"):  # only the engine's own line ends: a U+2028, U+0085… stays in the words
        if not ln.strip():
            continue
        try:
            x = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(x, dict):
            continue
        try:
            when = _when(datetime.fromisoformat(str(x.get("at"))))
        except ValueError:
            when = _line(x.get("at"))
        out.append(f"· {_line(x.get('head'))} — written {when}")
        out.append(str(x.get("text") or ""))
        out.append("")
        n += 1
    if not n:
        out.append("(no notes)")
    return "\n".join(out).rstrip("\n")


def _names(d: Path, now: datetime) -> bool:
    import bookwatch
    recs, _why_ = _book()
    held = {bookwatch.folder_name(s) for s in _held(recs or [])}
    try:
        watched = {bookwatch.folder_name(x.get("symbol")) for x in bookwatch.watching(_watch_raw())}
    except Exception:  # noqa: BLE001
        watched = set()
    wrote = False
    rows = []
    for name, where in _pages():
        sym = _cached(str(where / "meta.json"), (_st(where / "meta.json"), name), lambda: _symbol_of(name, where))
        files = []
        led = _regular(where / "ledger.md")
        if led is not None:  # each file read again only when ITS time or size changed
            data = _cached(str(where / "ledger.md"), _sig(led), lambda: _house_bytes(where / "ledger.md"))
            files.append(("ledger.md", data))
        nts = _regular(where / "notes.jsonl")
        if nts is not None:
            data = _cached(str(where / "notes.jsonl"), (_sig(nts), sym),
                           lambda: _text(notes_text(sym, _house_bytes(where / "notes.jsonl").decode("utf-8", "replace"))))
            files.append(("notes.md", data))
        if not files:
            continue
        for fn, data in files:
            key = f"names/{name}/{fn}"
            if _put(d, ("names", name, fn), data, "names"):
                _COPIED[key] = (len(data), now)
                wrote = True
        rows.append((name, sym))
    known = {k.split("/")[1] for k in _COPIED}
    lines = ["The friend's pages on the names, as copied here: whether each name is held, watched or neither now, the files, their "
             "sizes and when each was last copied. A name no longer held or watched keeps its copies.", ""]
    seen = set()
    for name, sym in rows + [(n, _symbol_of(n, pf.folder() / "names" / n)) for n in sorted(known) if n not in {r[0] for r in rows}]:
        if name in seen:
            continue
        seen.add(name)
        now_ = "held" if name in held else "watched" if name in watched else "neither held nor watched now"
        if name in held and name in watched:
            now_ = "held and watched"
        if recs is None:  # the book unreadable just now: not said as "neither"
            now_ = "watched" if name in watched else "not known now — the book could not be read"
        lines.append(f"{_line(sym)} (folder {name}) — {now_}")
        mine = [(k.split("/")[-1], v) for k, v in sorted(_COPIED.items()) if k.split("/")[1] == name]
        for fn, (n, t) in mine:
            lines.append(f"  {fn}  {n:,} bytes, copied {_when(t)}")
        if not mine:
            lines.append("  (not copied yet)")
    if not seen:
        lines.append("The friend has no pages on any name yet.")
    if _put(d, ("names", "index.txt"), _text("\n".join(lines)), "names"):
        wrote = True
    return wrote


def _watch_raw() -> dict:
    import bookwatch
    f = pf.folder() / bookwatch.WATCH
    if not f.exists():
        return {"names": []}
    d = json.loads(_house_text(f))
    if not isinstance(d, dict) or not isinstance(d.get("names"), list):
        raise ValueError
    return {"names": [x for x in d["names"] if isinstance(x, dict)]}


def _names_seen() -> tuple:
    out = []
    for name, where in _pages():
        out.append((name, _st(where / "ledger.md"), _st(where / "notes.jsonl"), _st(where / "meta.json")))
    return tuple(out)


# ---- the README and the book -------------------------------------------------------------------------------------
README = """From the house — copies of the book

These are copies made by the house; changing anything here changes nothing in the house. The house only writes here:
it never reads anything back from this folder, and it never deletes anything in it.

What each file is:
  records.txt            the book's records as the house keeps them — what each broker account holds (shares, the
                         average price paid, the cost, in their currency), its cash, the money put in, the totals, and
                         every record, newest first (struck ones marked). No prices; always current.
  book.txt               the Book as the house last showed it, in the form it was made in — the phone's compact form
                         when the keeper opened it on /trade, the full form when the friend looked — with when and for
                         whom it was made. Its prices are as of that moment; no price is fetched for it.
  watch.txt              the watch list: each name, why, who added it and when, the price when added, an alert if set,
                         and the last price the house already had for it, with its date.
  desk/YYYY-MM-DD.txt    a desk morning as it went to the keeper's phone: the numbers, the analyst's note as it went
                         (the whole note is in the analyst's folder), the friend's reading whole, and the time each
                         part went. A day with no desk has no file; a test run of the desk is not a morning and is not
                         here.
  names/index.txt        the friend's pages on the names: whether each is held, watched or neither now, the files,
                         their sizes, and when each was last copied.
  names/<folder>/ledger.md   the friend's ledger on a name, an exact copy.
  names/<folder>/notes.md    the friend's dated notes on a name — their words exactly as written, each under its date
                             and that day's price.
  <folder> is the house's own name for a name's pages: n_ and the symbol, each character outside A–Z and 0–9 written
  as _ and its code (ABCD → n_ABCD, ABCD.L → n_ABCD_2EL).

The friend's readings, notes and ledgers are the friend's own; they are here because the keeper turned the copies on.
Neither the house nor the friend is a financial adviser: the house keeps the records and does the arithmetic.
"""


# ALERTS_ON: the alert desk's days — named in the README only with the knob on
README_ALERTS = ("  alerts/YYYY-MM-DD.txt  the alert desk's day: each alert from the keeper's chart alerts as it came (when\n"
                 "                         it reached Telegram and the house, its words, its machine line), what was\n"
                 "                         decided and why, and the friend's reading whole when there is one.\n")
# the friend's readings on alerts are copied only with ALERTS_COPY_READINGS; else the README says so
README_ALERTS_NO = ("  alerts/YYYY-MM-DD.txt  the alert desk's day: each alert from the keeper's chart alerts as it came (when\n"
                    "                         it reached Telegram and the house, its words, its machine line), what was\n"
                    "                         decided and why, and when the friend wrote a reading (its words are not\n"
                    "                         copied here).\n")

# ALERTS_SESSION_PAGES: the copy's line on whose page the friend had — named in the README only with the knob on
README_ALERTS_SESSION = ("                         When the friend had the trading session's page on the name and not\n"
                         "                         the analyst's, the day's copy says so.\n")


def _readme_text() -> str:
    """README, with the alert desk's folder named when ALERTS_ON is on (as before when it is off or absent)."""
    if not getattr(config, "ALERTS_ON", False):
        return README
    k = README.find("  names/index.txt")
    ra = README_ALERTS if getattr(config, "ALERTS_COPY_READINGS", False) else README_ALERTS_NO
    if getattr(config, "ALERTS_SESSION_PAGES", False):  # the copy's line on whose page the friend had
        ra += README_ALERTS_SESSION
    return README[:k] + ra + README[k:] if k >= 0 else README


def _readme(d: Path, now: datetime, force: bool) -> bool:
    if not force and "README.txt" in _WROTE:
        return False
    return _put(d, ("README.txt",), _text(_readme_text() + f"\nLast brought up to date: {_when(now)}"), "readme")


def _book_placeholder(d: Path) -> bool:
    if _exists(d, ("book.txt",)):
        return False
    return _put(d, ("book.txt",), _text("No Book has been made since the house began copying here — records.txt has "
                                        "the records and what each account holds, without prices."), "book")


def _records(d: Path, now: datetime, sig=None) -> bool:
    """records.txt. When the book can't be read just now, the file says so and is not brought up to
    date: the records as this process last copied them stay under that line (none in its memory: a file already there is
    left as it is). Nothing is said in the house's log — the house says it itself when the book is looked at."""
    head, body = _cached("records-text", sig, lambda: records_text(now))
    if body is not None:
        _GOOD_RECORDS[:] = [head, body]
        return _with_head("records", d, ("records.txt",), head, body)
    why = _book()[1]
    line = (f"The book could not be read just now ({why}), so this file is not brought up to date; the other files go "
            "on.")
    if _GOOD_RECORDS:
        old_head, old_body = _GOOD_RECORDS
        return _with_head("records", d, ("records.txt",), head, line + "\nWhat follows is as it was " +
                          old_head.split(" — ", 1)[-1] + ":\n\n" + old_body)
    if _exists(d, ("records.txt",)):
        return False
    return _with_head("records", d, ("records.txt",), head, line)


_GOOD_RECORDS: list = []


def _with_head(step: str, d: Path, rel: tuple, head: str, body: str) -> bool:
    """A file whose first line is when it was written: rewritten only when the rest changed."""
    key = "/".join(rel) + "#body"
    dig = hashlib.sha1(body.encode("utf-8")).hexdigest()
    if _WROTE.get(key) == dig:
        return False
    if _put(d, rel, _text(head + "\n" + body), step):
        _WROTE[key] = dig
        return True
    return False


# ---- the ways in ---------------------------------------------------------------------------------------------------
_LABEL = {"records": "records.txt", "watch": "watch.txt", "desk": "the desk's file", "names": "the friend's pages on the names",
          "book": "book.txt", "book-first": "book.txt", "readme": "README.txt", "copies": "the copies"}


def _failed(step: str, e: BaseException) -> None:
    """One failure of a step, said once — the same words wherever the step ran (the tick or a hook)."""
    _SEEN.pop(step, None)
    _say(step, f"{_LABEL.get(step, step)} not brought up to date ({_why(e)}) — the house went on; tried again at the "
               "next change")


def _ready_folder() -> Path | None:
    d = folder()
    return d if d is not None and _ready(d) else None


def _readme_safe(d: Path, now: datetime, force: bool) -> None:
    try:
        _readme(d, now, force)
        _fine("readme")
    except Exception as e:  # noqa: BLE001
        _failed("readme", e)


def _pass(force: bool = False, sweep: bool = False) -> bool:
    """One look at everything. Each part on its own: one failing never stops another."""
    with _LOCK:
        _WAIT[0] = WAIT_S
        d = _ready_folder()
        if d is None:
            return False
        if sweep:
            _sweep(d)
        _dirs_there(d)
        _files_there(d)
        first = _FIRST[0]
        now = _now()
        today = now.date()
        wrote = False
        bk = (_st(pf.folder() / pf.BOOKS[_which()]), _st(pf.folder() / pf.ACCOUNTS[_which()]),
              _st(pf.folder() / "state.json"), pf.accounts_on(), pf.paper_on())
        wt = (_st(pf.folder() / "watch.json"), _st(pf.folder() / "prices.json"), bool(getattr(config, "PORTFOLIO_WATCH", False)))
        parts = (
            ("records", lambda: bk, lambda: _records(d, now, bk)),
            ("watch", lambda: wt, lambda: _with_head("watch", d, ("watch.txt",),
                                                     *_cached("watch-text", wt, lambda: watch_text(now)))),
            ("desk", lambda: (_st(pf.folder() / "desk.jsonl"), today.isoformat(), getattr(config, "PORTFOLIO_ANALYST", False)),
             lambda: _desk(d, today, _DESK_FIRST[0])),
            ("names", lambda: (_names_seen(), bk, wt[0], wt[2]), lambda: _names(d, now)),
        )
        for name, seen, work in parts:
            try:
                sig = seen()
                if not force and not first and _SEEN.get(name) == sig:
                    continue
                _BUSY.discard(name)
                wrote = work() or wrote
                if name == "desk":
                    _DESK_FIRST[0] = False
                if name not in _BUSY and not any(st == name for s_ in _FAILING.values() for st, _k in s_):
                    _SEEN[name] = sig  # everything went: not looked at again until a source changes
                else:
                    _SEEN.pop(name, None)
                _fine(name)
            except Exception as e:  # noqa: BLE001
                _failed(name, e)
        if first:
            try:
                wrote = _book_placeholder(d) or wrote
                _fine("book-first")
            except Exception as e:  # noqa: BLE001
                _failed("book-first", e)
        _readme_safe(d, now, force=wrote or first)
        _FIRST[0] = False
        return wrote


def tick(every_s: float = EVERY_S) -> bool:
    """The bridge's once-a-minute desk poll, beside names.json: cheap checks, work only when something changed. Never
    raises."""
    try:
        if not on():
            return False
        mono, wall = time.monotonic(), time.time()
        if _LAST[0] is not None and mono - _LAST[0] < every_s and not wall - _LAST[1] >= every_s:
            return False  # a wall clock set backwards never pauses it: the monotonic clock still counts
        _LAST[0], _LAST[1] = mono, wall
        w = _pass()
        _fine("copies")
        return w
    except Exception as e:  # noqa: BLE001
        _failed("copies", e)
        return False


def start() -> bool:
    """The bridge's start: everything looked at once. Never raises."""
    try:
        if not on():
            return False
        _LAST[0], _LAST[1] = time.monotonic(), time.time()
        w = _pass(force=True, sweep=True)
        _fine("copies")
        return w
    except Exception as e:  # noqa: BLE001
        _failed("copies", e)
        return False


def _book_text(text: str, made_for: str, now: datetime) -> bytes:
    return _text(f"the Book as the house last showed it — made {_when(now)} for {made_for}\n\n" + str(text))


_LAST_BOOK: list = []   # the last Book copied by this process (bytes) — put back if book.txt is deleted by hand


_A_BOOK = re.compile(r"(PAPER )?the (paper )?book, [A-Z][a-z]{2} \d{1,2} \d{2}:\d{2}(\n|$)")


def book_made(text: str, made_for: str, wait: float = WAIT_S) -> bool:
    """A Book the house has just made (the text exactly as made) — book.txt, under one line saying when and for whom.
    Only a Book: a refusal or an error in its place ("(the book could not be read…)") leaves book.txt as it was. Never
    fetches anything; never raises."""
    try:
        if not on():
            return False
        if not _A_BOOK.match(str(text or "")):
            return False
        with _LOCK:
            _WAIT[0] = wait
            d = _ready_folder()
            if d is None:
                return False
            now = _now()
            try:
                data = _book_text(text, made_for, now)
                w = _put(d, ("book.txt",), data, "book")
                _LAST_BOOK[:] = [data]
                _fine("book")
            except Exception as e:  # noqa: BLE001
                _failed("book", e)
                return False
            _readme_safe(d, now, force=w)
            _fine("copies")
            return w
    except Exception as e:  # noqa: BLE001
        _failed("copies", e)
        return False


def alerts_day(day: str, text: str, wait: float = WAIT_S) -> bool:
    """ALERTS_ON: a line was added to the alert desk's journal — that day's file (alerts/YYYY-MM-DD.txt), the text as
    bookalert made it. One way, never read back. Never raises."""
    try:
        if not on() or not getattr(config, "ALERTS_ON", False):
            return False
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(day or "")):
            return False
        with _LOCK:
            _WAIT[0] = wait
            d = _ready_folder()
            if d is None:
                return False
            now = _now()
            try:
                w = _put(d, ("alerts", f"{day}.txt"), _text(str(text)), "alerts")
                _fine("alerts")
            except Exception as e:  # noqa: BLE001
                _failed("alerts", e)
                return False
            _readme_safe(d, now, force=w)
            _fine("copies")
            return w
    except Exception as e:  # noqa: BLE001
        _failed("copies", e)
        return False


def desk_day(day: str | None = None, wait: float = WAIT_S) -> bool:
    """A desk part went to the keeper's phone, or a reading was filed: that day's file now. Never raises."""
    try:
        if not on():
            return False
        import bookdesk
        with _LOCK:
            _WAIT[0] = wait
            d = _ready_folder()
            if d is None:
                return False
            now = _now()
            dy = day or bookdesk.now().date().isoformat()
            try:
                w = _desk(d, max(now.date(), date.fromisoformat(dy)), False, only=dy)
                _fine("desk")
            except Exception as e:  # noqa: BLE001
                _failed("desk", e)
                return False
            _readme_safe(d, now, force=w)
            _fine("copies")
            return w
    except Exception as e:  # noqa: BLE001
        _failed("copies", e)
        return False
