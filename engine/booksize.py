"""The stop-and-size block (SIZE_ON) — the keeper's own rules worked out from the book, never advice.

After the friend's reading on an alert, and after a reading the keeper asks for with /read NAME [price], the house sends
the keeper one message of its own: the stop SIZE_ATR_MULT × the SIZE_ATR_DAYS-day ATR under the price, and the shares
that lose at most SIZE_RISK_PCT% of the SIZE_ACCOUNT account at that stop — never more than SIZE_NAME_PCT% of the
account in one name nor more than its cash, and no number when SIZE_MAX_POSITIONS other names are held. An upper limit,
not a suggestion: the sums are the house's, never the friend's. Names in the core list (SIZE_CORE, or the phone's /core
list) get no block. A name asked about with /read goes to the front of the analyst's research for the coming night
(names.json's "research_next").

The sums (work()) are pure arithmetic on what is on this computer:
- the ATR: Wilder's (the first bar's true range its high − low, the seed the plain average of the first N true ranges,
  then (prev × (N − 1) + TR) / N), from the keeper's own price store in SIZE_PRICES_DIR (index.csv and
  daily/<FILE>.csv, read only, tolerant), as of the file's last row;
- the stop: the entry less SIZE_ATR_MULT × the ATR;
- the account's value: its cash in every currency and its shares at the last price the book has (portfolio.quote and
  price_of, as the Book values them), in the share's currency at the book's own rates (portfolio.rate);
- shares by the rule: floor(SIZE_RISK_PCT% of the value / (MULT × ATR)), lowered by the room SIZE_NAME_PCT% of the
  account leaves for the name, then by the cash.
Every amount is a Decimal; floors are floors; figures are rounded only where they are shown. A refusal is one line,
never a guess. Buy side only.

The price store (SIZE_PRICES_DIR; the engine never fills it):
  index.csv          columns symbol (EXCHANGE:SYMBOL or SYMBOL), source_symbol (the symbol as the book writes it),
                     file (daily/<FILE>.csv), currency (a three-letter code), status ("ok" — any other row is not used)
  daily/<FILE>.csv   columns date (YYYY-MM-DD), open, high, low, close, volume[, adj_close] — one row a finished day

size.json (memory/portfolio/, written under the book's lock, temp + rename): "core" — the phone's list of core names
(once set, it wins over SIZE_CORE). size-asks.json: the names asked with /read (the research queue). A file that can't
be read is set aside as <name>.broken-<stamp>.json and said, never written over.
"""
from __future__ import annotations

import csv
import io
import json
import math
import os
import re
import stat
import time
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from fractions import Fraction
from pathlib import Path

import config
import portfolio as pf

SIZE_FILE = "size.json"       # the phone's core list
ASKS_FILE = "size-asks.json"  # the names asked with /read: the analyst's research queue
NOTICE_FILE = "size.notice.json"  # a damaged core list's notice, kept until it is said (across a restart)
STORE_STALE_DAYS = 7      # the store's last day more than this many calendar days before today: no block
ASK_DAYS = 3              # an ask stays at the front of the research queue this long, or until its page is written
ALERT_DAYS = 5            # the alerts on the name shown in the /read bell: this many days back
STORE_MAX_BYTES = 32 * 1024 * 1024
ASKS_KEPT = 20
READ_ID = "read:"         # a /read's journal id: never an alert's ("<chat>:<message>", both whole numbers)
PRICE_OLD_DAYS = 4        # a price older than this many calendar days: no block
RATE_OLD_DAYS = 7         # a rate older than this: no block
LOST_S = 24 * 3600        # a /read a restart lost is said when it was asked in the last day


def _friend() -> str:
    try:
        import chat
        return chat.friend_name()
    except Exception:  # noqa: BLE001
        return "the friend"


def _keeper() -> str:
    return str(getattr(config, "USER_NAME", "") or "").strip() or "the keeper"


# ---- the words the keeper reads ----------------------------------------------------------------------------------------
HEAD = "The house's arithmetic for {name} — your own rules worked out; an upper limit, not a suggestion."
STOP = "Stop: {stop} — {mult} × the {days}-day ATR ({atr}, as of the close of {asof}) under {entry}; {pct}% under."
SHARES = "Shares: {n} at most — about {cost}, {share}% of the {acct} account. {decided}; lost at the stop: {lost}% of the account."
DECIDED = {"rule": "The {risk}% decided it", "name": "The {name_pct}% a name decided it", "cash": "The cash decided it"}
FILLED = "A stop can be filled worse than its price."
HOLD = "You hold {qty} {name} there already; the {name_pct}% leaves room for {more} more."
HOLD_NONE = "You hold {qty} {name} there already; the {name_pct}% leaves no room for more."
SHORT = "The ATR rests on {n} days."
FIVE = "{N} positions are held in the {acct} account: no number."
NONE_FITS = "No share fits: {why}."
NONE_WHY = {"rule": "the {risk}% allows less than one share at this stop",
            "name": "the {name_pct}% a name leaves room for less than one share",
            "cash": "the cash in the {acct} account is less than one share"}
PRICE_HELD = "The price is the alert's, from {came}."
PRICE_LAST = "The price is the last the house has: {px}, at {when}."
PRICE_YOURS = "The price is yours: {px}."
REFUSED = "No stop or size for {name}: {why}."
PRICE_STALE = "The account is valued with {sym}'s price of {day} (the feed did not answer)."
RATE_STALE = "The account is valued with the {rate_word} rate of {day} (the feed did not answer)."
NOT_SHARE = "/read is for shares; {name} is {what}."
NOT_SHARE_WHAT = {"index": "an index", "future": "a future", "currency": "a currency"}
STALE_TAIL = " (the feed did not answer)"
CORE_READ = "{name} is marked core: no stop or size."
TEST = "(test) "
# the reasons, in words (the refusal line) and as a word for the journal and the day's copy (no figure in either)
WHY = {
    "knob": ("{knob} in the settings is not a number the sums can use", "the settings"),
    "account_knob": ("SIZE_ACCOUNT in the settings is not an account's name", "the settings"),
    "unnamed": ("no account is named for the sums (SIZE_ACCOUNT in the settings is empty)", "no account named"),
    "no_store": ("no price store is set (SIZE_PRICES_DIR in the settings is empty)", "no price store"),
    "store": ("{name} is not in the price store", "not in the price store"),
    "store_bad": ("the price store could not be read", "the price store could not be read"),
    "stale": ("the price store's last day for {name} is {last}", "old prices"),
    "future": ("the price store's last day for {name} is {last}, after today", "the store's dates"),
    "split": ("a split of {sym} is not yet in the book — open /book once, then ask again", "a split not in the book"),
    "price_old": ("the last price of {sym} the house has is from {day}", "an old price"),
    "rate_old": ("the {rate_word} rate the house has is from {day}", "an old rate"),
    "not_share": ("it is {what}, not a share", "not a share"),
    "few": ("the price store has {n_days} of {name} — the {days}-day ATR needs {need}", "too few days"),
    "currency": ("the price store gives {name} in {cur}, and the sums work only in a currency's main unit (a three-letter "
                 "code)", "the currency"),
    "no_price": ("{what}", "no price"),
    "stop_zero": ("{mult} × the ATR is more than the price, so the stop would be at or under zero", "the stop at zero"),
    "no_account": ("the book has no account called {acct}", "no such account"),
    "hidden": ("the {acct} account is hidden in the book", "the account is hidden"),
    "bank": ("{acct} is a bank account in the book, not a broker one", "a bank account"),
    "book": ("the book could not be read", "the book could not be read"),
    "rate": ("the {cur_word}'s rate is not known", "a rate is missing"),
    "pos_price": ("the house has no price for {sym}, held in the {acct} account", "a price is missing"),
    "empty": ("the {acct} account's value is not above zero", "nothing in the account"),
    "tripped": ("the house tripped on the sums", "tripped"),
    "core": ("{name} is marked core", "core"),
}
COPY_ALERT = "{hm} — the house's stop-and-size block went with the reading on {name}"
COPY_ALERT_NOT = "{hm} — the house's stop-and-size block was not worked out: {why}"
NUMBER_WORDS = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six", 7: "Seven", 8: "Eight", 9: "Nine",
                10: "Ten"}
CORE_ASIDE = "The list of core names could not be read and was set aside; the list is back to: {names}."
_CODE = re.compile(r"[A-Z]{3}", re.ASCII)


def read_wait(name: str, mins: str) -> str:
    """A /read that has to wait (a wake, a turn of the keeper's or a call's, an alert's turn): said once, promising no
    reading."""
    fn = _friend()
    return (f"{fn} is busy — {name} waits. If {fn} is still busy in {mins}, you get the stop and the size without the "
            "reading.")


def read_lost(name: str) -> str:
    return f"Your /read of {name} was lost when the bridge restarted — ask again."


def now() -> datetime:
    """The clock (the alert desk's, so a test's clock drives both)."""
    try:
        import bookalert
        return bookalert.now()
    except Exception:  # noqa: BLE001
        return datetime.now()


_SAID: set = set()


def _log_once(key: str, line: str) -> None:
    if key in _SAID:
        return
    _SAID.add(key)
    try:
        pf._log(line)
    except Exception:  # noqa: BLE001
        pass


def on() -> bool:
    """SIZE_ON and the book on. Off or absent: nothing of the block exists."""
    return bool(getattr(config, "SIZE_ON", False)) and bool(getattr(config, "PORTFOLIO_ON", False))


def show_friend() -> bool:
    """SIZE_SHOW_FRIEND: the block stands in the friend's bell too — True only when it is True."""
    return getattr(config, "SIZE_SHOW_FRIEND", False) is True


# ---- the knobs -------------------------------------------------------------------------------------------------------
_KNOBS = (  # name, default, lowest, highest, whole number
    ("SIZE_RISK_PCT", 1.0, 0.1, 5.0, False),
    ("SIZE_ATR_MULT", 3, 0.1, 20, False),
    ("SIZE_ATR_DAYS", 14, 1, 250, True),
    ("SIZE_NAME_PCT", 20, 0.1, 100, False),
    ("SIZE_MAX_POSITIONS", 5, 1, 100, True),
    ("SIZE_SHORT_DAYS", 60, 0, 100000, True),
)


def knobs() -> dict | str:
    """The sums' settings as Decimals ({"risk", "mult", "days", "name_pct", "max_pos", "short", "acct"}), or the name of
    the first one that can't be used (said once in the book's log). An empty SIZE_ACCOUNT is "" in "acct" (no account
    named: said in the refusal, not in the log — it is how the knob ships)."""
    out: dict = {}
    keys = ("risk", "mult", "days", "name_pct", "max_pos", "short")
    for (name, default, lo, hi, whole), key in zip(_KNOBS, keys):
        v = getattr(config, name, default)
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) and lo <= v <= hi \
            and (not whole or float(v) == int(v))
        if not ok:
            _log_once(f"knob-{name}", f"{name} isn't a number the house's stop-and-size sums can use (from {lo:g} to "
                                      f"{hi:g}{', whole' if whole else ''}) — no stop or size is worked out until it is")
            return name
        out[key] = Decimal(int(v)) if whole else Decimal(str(v))
    acct = getattr(config, "SIZE_ACCOUNT", "")
    if acct is None or (isinstance(acct, str) and not acct.strip()):
        out["acct"] = ""
        return out
    if not isinstance(acct, str):
        _log_once("knob-SIZE_ACCOUNT", "SIZE_ACCOUNT isn't an account's name — no stop or size is worked out until it is")
        return "SIZE_ACCOUNT"
    out["acct"] = " ".join(acct.split())
    return out


# ---- size.json: the phone's core list, the names asked ---------------------------------------------------------------
_SYM_OK = re.compile(r"[A-Z0-9.^=_-]{1,15}", re.ASCII)


def plain_symbol(raw) -> str:
    """A name as the keeper types it, as one symbol: "abcd" → ABCD, "NASDAQ:ABCD" → ABCD (an exchange with a suffix gets
    it, as the alert desk writes it), "ABCD.B" as it is; "" when it isn't one."""
    t = str(raw or "").strip().upper()
    if ":" in t:
        import bookalert
        ex, _, tk = t.partition(":")
        if not ex or not tk:
            return ""
        t = bookalert.book_symbol(t) or tk
    return t if _SYM_OK.fullmatch(t) and re.search(r"[A-Z0-9]", t) else ""


def _read_file(name: str, key: str, item) -> tuple[dict, str]:
    """(the file's contents, "" — read / "missing" / "unreadable"): a dict whose `key`, when there, is a list of `item`."""
    f = pf.folder() / name
    try:
        raw = f.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return {}, "missing"
    except (OSError, UnicodeDecodeError):
        return {}, "unreadable"
    try:
        d = json.loads(raw)
    except ValueError:
        return {}, "unreadable"
    if not isinstance(d, dict):
        return {}, "unreadable"
    if key in d and not (isinstance(d[key], list) and all(isinstance(x, item) for x in d[key])):
        return {}, "unreadable"
    return d, ""


def _read_size() -> tuple[dict, str]:
    """size.json (the core list), and how it read."""
    return _read_file(SIZE_FILE, "core", str)


def _read_asks() -> tuple[dict, str]:
    """size-asks.json — the names asked with /read, the research queue."""
    return _read_file(ASKS_FILE, "asked", dict)


def _set_aside(name: str = SIZE_FILE) -> str:
    """Under the lock: an unreadable file of these moved aside under a name of its own — what was done, in words."""
    f = pf.folder() / name
    stem = name[:-5]
    base = f"{stem}.broken-{datetime.now():%Y%m%d-%H%M%S}"
    aside, n = f.with_name(base + ".json"), 1
    while aside.exists():
        n += 1
        aside = f.with_name(f"{base}-{n}.json")
    try:
        os.replace(f, aside)
    except OSError as e:
        pf._log(f"{name} could not be read, nor set aside ({type(e).__name__})")
        return ""
    pf._log(f"{name} could not be read — set aside as {aside.name}")
    return f"{name} could not be read — it was set aside as {aside.name}"


def _change(fn, name: str = SIZE_FILE) -> tuple[bool, str]:
    """The file changed by fn(d) under the book's lock (temp + rename). (written, what was said of an unreadable one)."""
    reader = _read_size if name == SIZE_FILE else _read_asks
    try:
        with pf._locked():
            d, bad = reader()
            said = ""
            if bad == "unreadable":
                said = _set_aside(name)
                if not said:
                    return False, f"{name} could not be read, nor set aside — nothing changed"
                d = {}
            fn(d)
            return pf._write(name, d), said
    except pf.BookBusy:
        return False, ""


def _knob_core() -> list[str]:
    raw = getattr(config, "SIZE_CORE", ())
    if isinstance(raw, str):
        raw = [x for x in re.split(r"[,\s]+", raw) if x]
    try:
        return [plain_symbol(x) for x in raw if plain_symbol(x)]
    except TypeError:
        return []


def core_list() -> list[str]:
    """The core names: the phone's list once set (size.json), else SIZE_CORE. A size.json that can't be read is set
    aside at once (under the book's lock), the list is SIZE_CORE's again, and the next /read or /core reply says so once
    (take_notice)."""
    d, bad = _read_size()
    if bad == "unreadable":
        try:
            with pf._locked():
                d2, bad2 = _read_size()
                if bad2 == "unreadable" and _set_aside(SIZE_FILE):
                    names = ", ".join(_knob_core()) or "none"
                    pf._write(NOTICE_FILE, {"line": CORE_ASIDE.format(names=names), "said": False})
                d = d2 if not bad2 else {}
        except pf.BookBusy:
            _log_once("size-unreadable", "size.json could not be read — the core names are SIZE_CORE's until it is set "
                                         "aside")
            d = {}
    if "core" in d:
        return [plain_symbol(x) for x in d["core"] if plain_symbol(x)]
    return _knob_core()


def take_notice() -> str:
    """The one line about a damaged core list, once — kept in size.notice.json (under the book's lock) until it is said,
    so a restart does not lose it; "" when there is none."""
    try:
        with pf._locked():
            d = pf._read(NOTICE_FILE, {})
            if not isinstance(d, dict) or d.get("said") is not False or not isinstance(d.get("line"), str):
                return ""
            if not pf._write(NOTICE_FILE, dict(d, said=True)):
                return ""
            return d["line"]
    except pf.BookBusy:
        return ""


def _forms(sym: str) -> set:
    import bookalert
    return {x.upper() for x in bookalert._forms(str(sym or ""))}


def is_core(sym: str) -> bool:
    forms = _forms(sym)
    return any(c.upper() in forms for c in core_list())


def set_core(sym: str, yes: bool) -> tuple[bool, str, bool]:
    """(written, said of an unreadable file, changed) — the name added to (or taken off) the phone's core list; the list
    starts from SIZE_CORE the first time."""
    s = plain_symbol(sym)
    start = core_list()
    changed = [False]

    def fn(d):
        have = [plain_symbol(x) for x in d["core"]] if isinstance(d.get("core"), list) else list(start)
        have = [x for x in have if x]
        forms = _forms(s)
        if yes and not any(x in forms for x in have):
            have.append(s)
            changed[0] = True
        elif not yes and any(x in forms for x in have):
            have = [x for x in have if x not in forms]
            changed[0] = True
        d["core"] = have
    ok, said = _change(fn)
    return ok, said, changed[0]


def note_ask(research: str) -> bool:
    """A /read whose name was found: the name at the front of the analyst's research queue (newest last)."""
    t = time.time()

    def fn(d):
        asks = [x for x in (d.get("asked") or []) if isinstance(x, dict)]
        asks.append({"symbol": research, "t": t, "day": now().date().isoformat()})
        d["asked"] = asks[-ASKS_KEPT:]
    ok, _said = _change(fn, ASKS_FILE)
    return ok


_RES_DATE = re.compile(r"updated\s+(\d{4}-\d{2}-\d{2})")


def _page_since(sym: str, day: str) -> bool:
    """A research page for that name dated on or after that day in the analyst's research/ folder — found by the desk's
    own tests (a plain *.md file directly there, regular, not binary; its name by line 1 or the file's name; its date
    "updated YYYY-MM-DD" on line 1, else the file's time)."""
    import bookdesk
    d = bookdesk._analyst_dir()
    if d is None:
        return False
    forms = _forms(sym)
    try:
        for q in (d / "research").iterdir():
            if not bookdesk._RESEARCH_FILE.fullmatch(q.name):
                continue
            try:
                st = os.lstat(q)
            except OSError:
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            try:
                got = bookdesk._page(q, 400 * 86400.0, bookdesk._page_cap("PORTFOLIO_RESEARCH_CHARS"), True)
            except OSError:
                continue
            if got is None or bookdesk._research_symbol(got[0], q.name).upper() not in forms:
                continue
            m = _RES_DATE.search(got[0].split("\n", 1)[0])
            dated = m.group(1) if m else datetime.fromtimestamp(got[1].st_mtime).date().isoformat()
            if dated >= day:
                return True
    except OSError:
        return False
    return False


def research_next() -> str | None:
    """The newest name asked with /read in the last ASK_DAYS days whose research page has not been written since — for
    names.json's "research_next"; None with none (names.json then as before). Never raises."""
    try:
        if not on():
            return None
        d, _bad = _read_asks()
        asks = [x for x in (d.get("asked") or []) if isinstance(x, dict)]
        t_now = time.time()
        for a in reversed(asks):
            sym, t, day = a.get("symbol"), a.get("t"), a.get("day")
            if not (isinstance(sym, str) and plain_symbol(sym) and isinstance(t, (int, float))
                    and not isinstance(t, bool) and isinstance(day, str)):
                continue
            if not 0 <= t_now - float(t) < ASK_DAYS * 86400:
                continue
            if _page_since(sym, day):
                continue
            return sym
        return None
    except Exception:  # noqa: BLE001
        return None


# ---- the price store -------------------------------------------------------------------------------------------------
_PLAIN_FILE = re.compile(r"[A-Za-z0-9._^=-]{1,40}", re.ASCII)
_INDEX: dict = {"sig": None, "rows": None, "path": None}


class StoreBad(Exception):
    """The price store could not be read."""


class NoStore(StoreBad):
    """No price store is set (SIZE_PRICES_DIR empty)."""


def store_dir() -> Path | None:
    raw = getattr(config, "SIZE_PRICES_DIR", "")
    raw = str(raw or "").strip() if isinstance(raw, (str, os.PathLike)) else ""
    return Path(raw) if raw else None


def _read_small(p: Path, cap: int) -> str:
    st = os.lstat(p)
    if not stat.S_ISREG(st.st_mode):
        raise OSError("not a regular file")
    if st.st_size > cap:
        raise OSError("too large")
    with open(p, "rb") as fh:
        data = fh.read(cap + 1)
    if b"\x00" in data:
        raise OSError("not text")
    return data.decode("utf-8-sig")


def store_index() -> list[dict]:
    """index.csv's rows ({column: value}); NoStore with no folder set, StoreBad when it can't be read. Read again only
    when it changed."""
    d = store_dir()
    if d is None:
        raise NoStore("no folder")
    p = d / "index.csv"
    try:
        st = os.lstat(p)
        sig = (st.st_size, st.st_mtime_ns)
        if sig == _INDEX["sig"] and str(p) == _INDEX["path"] and _INDEX["rows"] is not None:
            return _INDEX["rows"]
        text = _read_small(p, STORE_MAX_BYTES)
        rows = list(csv.DictReader(io.StringIO(text)))
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise StoreBad(type(e).__name__) from None
    if not rows or not {"symbol", "source_symbol", "file", "status"} <= set(rows[0].keys()):
        raise StoreBad("not the store's index")
    _INDEX.update(sig=sig, rows=rows, path=str(p))
    return rows


def store_row(forms, tv: str = "") -> dict | None:
    """The store's row for a name: EXCHANGE:SYMBOL against "symbol" first, then any of its forms against "source_symbol"
    or the symbol part of "symbol", case-blind. Only a row whose status is "ok". StoreBad when unreadable."""
    rows = store_index()
    want = {str(f).upper() for f in forms if f}
    hit = None
    if tv:
        hit = next((r for r in rows if str(r.get("symbol") or "").strip().upper() == tv.upper()), None)
    if hit is None:
        hit = next((r for r in rows if str(r.get("source_symbol") or "").strip().upper() in want
                    or str(r.get("symbol") or "").strip().upper().rpartition(":")[2] in want), None)
    if hit is None or str(hit.get("status") or "").strip() != "ok":
        return None
    return hit


def _dec(s) -> Decimal | None:
    try:
        v = Decimal(str(s).strip())
    except (InvalidOperation, ValueError):
        return None
    return v if v.is_finite() and v > 0 else None


def bars(row: dict) -> list[tuple[date, Decimal, Decimal, Decimal]]:
    """The name's daily file as (date, high, low, close), in date order; a row with an empty or unreadable price (or
    date) is skipped, a second row of the same day too. StoreBad when the file can't be read."""
    d = store_dir()
    f = str(row.get("file") or "").strip().replace("\\", "/")
    head, _, name = f.partition("/")
    if d is None or head != "daily" or not name.lower().endswith(".csv") or not _PLAIN_FILE.fullmatch(name[:-4]):
        raise StoreBad("the index names no daily file")
    try:
        text = _read_small(d / "daily" / name, STORE_MAX_BYTES)
        rd = csv.DictReader(io.StringIO(text))
        out: dict = {}
        for r in rd:
            try:
                day = date.fromisoformat(str(r.get("date") or "").strip())
            except ValueError:
                continue
            h, lo, c = _dec(r.get("high")), _dec(r.get("low")), _dec(r.get("close"))
            if h is None or lo is None or c is None or day in out:
                continue
            out[day] = (day, h, lo, c)
    except (OSError, UnicodeDecodeError, csv.Error) as e:
        raise StoreBad(type(e).__name__) from None
    return [out[k] for k in sorted(out)]


def atr(rows: list, n: int) -> Decimal | None:
    """Wilder's average true range of n days as of the last row: the first row's true range is its high − low; every
    later one the largest of high − low, |high − the close before|, |low − the close before|; the first value is the
    plain average of the first n true ranges (rows 0..n−1), then (prev × (n − 1) + TR) / n. None with fewer than n
    rows."""
    if n < 1 or len(rows) < n:
        return None
    with localcontext() as ctx:
        ctx.prec = 40
        trs = [rows[0][1] - rows[0][2]]
        for i in range(1, len(rows)):
            _d, h, lo, _c = rows[i]
            pc = rows[i - 1][3]
            trs.append(max(h - lo, abs(h - pc), abs(lo - pc)))
        a = sum(trs[:n], Decimal(0)) / n
        for tr in trs[n:]:
            a = (a * (n - 1) + tr) / n
        return +a


# ---- the book: the account -------------------------------------------------------------------------------------------
def _D(v) -> Decimal:
    """A float of the book's cash or share count as a Decimal at six places: the float dust of many records added up
    (14999.999999999998) is the 15000 the records say. Prices and rates are not rounded (_Dx)."""
    return Decimal(str(round(float(v), 6)))


def _Dx(v) -> Decimal:
    """A price or a rate as the book has it, whole (its shortest repr)."""
    return Decimal(str(float(v)))


def _day_of(iso) -> date | None:
    try:
        return date.fromisoformat(str(iso)[:10])
    except (TypeError, ValueError):
        return None


def quote_day(q: dict) -> date | None:
    """The day of the price the book values a quote at (price_of's rule): the last trade's day when it is newer than
    the last close, else that close's day."""
    if pf.at_trade(q):
        d = _day_of(q.get("last_date"))
        if d is None and q.get("last_time"):
            try:
                d = datetime.fromtimestamp(int(q["last_time"])).date()
            except (TypeError, ValueError, OverflowError, OSError):
                d = None
        return d
    return _day_of(q.get("close_date"))


def rate_day(r: dict) -> date | None:
    """The day of a rate: its own time ("YYYY-MM-DDTHH:MM:SSZ" or "YYYY-MM-DD"), else when it was fetched."""
    d = _day_of(r.get("time")) if r.get("time") else None
    if d is None:
        try:
            d = datetime.fromtimestamp(float(r.get("fetched_at"))).date()
        except (TypeError, ValueError, OverflowError, OSError):
            d = None
    return d


def _old(d: date | None, days: int = PRICE_OLD_DAYS) -> bool:
    return d is None or (now().date() - d).days > days


def split_missing(recs: list, quotes: dict) -> str:
    """A held name whose quote lists a split dated after its first buy that the book's records do not carry yet — the
    test portfolio.apply_splits makes, made here without writing anything: its symbol; "" when none."""
    rp = pf.replay(recs)
    have = {(r.get("symbol"), r.get("date")) for r in recs if r.get("kind") == "split"}
    for sym, h in sorted(rp["positions"].items()):
        q = quotes.get(sym)
        if q is None or h["qty"] <= 1e-9:
            continue
        for sp in q.get("splits") or []:
            if not isinstance(sp, dict) or "date" not in sp:
                continue
            if (sym, sp["date"]) in have or not h.get("first") or sp["date"] <= str(h["first"]):
                continue
            return sym
    return ""


def rate_word(cur: str) -> str:
    """"dollar", "euro", … — the book's word for a currency, else its code."""
    return pf.CUR_WORD.get(cur, cur)


def account(k: dict, share_cur: str, forms: set) -> dict:
    """The account's figures in the share's currency: {"ok", "value", "cash", "held_qty", "names", "holds", "acct",
    "notes"} — or {"ok": False, "why", **fields}. The Book's own road: replay_accounts, quote + price_of, the book's
    rates (units of the home currency per one unit of each other currency). A split the feed reports that the book does
    not carry yet: no figures; a price or a rate too old: no figures; one the feed could not refresh (the cache's,
    "stale") but young: said in "notes"."""
    which = pf.open_book()
    try:
        reg = pf.registry(which)
        acc = pf.find_account(k["acct"], which, reg)
    except pf.AccountsUnreadable:
        return {"ok": False, "why": "book"}
    if acc is None:
        return {"ok": False, "why": "no_account"}
    if pf.is_money(acc["id"]):
        return {"ok": False, "why": "bank"}
    if acc.get("hidden"):
        return {"ok": False, "why": "hidden"}
    try:
        recs = pf.load(which)["records"]
    except pf.BookUnreadable:
        return {"ok": False, "why": "book"}
    rp = pf.replay_accounts(recs).get(acc["id"]) or {"positions": {}, "cash": {}}
    until = time.time() + pf.LOOK_BUDGET_S
    held = {s: h for s, h in rp["positions"].items() if h["qty"] > 1e-9}
    need = {share_cur} | {c for c, v in rp["cash"].items() if abs(v) > 1e-9} | {h["currency"] for h in held.values()}
    home = pf.home()
    notes: list = []
    per: dict = {}
    for c in sorted(need):
        if c == home:
            per[c] = Decimal(1)
            continue
        r = pf.rate(c, until=until)
        if not r.get("ok") or pf._rate_ok(r.get("rate")) is None:
            return {"ok": False, "why": "rate", "cur_word": rate_word(c)}
        d = rate_day(r)
        if _old(d, RATE_OLD_DAYS):
            return {"ok": False, "why": "rate_old", "rate_word": rate_word(c), "day": day_said(d) if d else "an unknown day"}
        if r.get("stale"):
            notes.append(RATE_STALE.format(rate_word=rate_word(c), day=day_said(d)))
        per[c] = _Dx(r["rate"])
    quotes = {s: pf.quote(s, until=until) for s in sorted(held)}
    miss = split_missing(recs, quotes)
    if miss:
        return {"ok": False, "why": "split", "sym": miss}
    with localcontext() as ctx:
        ctx.prec = 40
        cash_h = sum((_D(v) * per[c] for c, v in rp["cash"].items() if abs(v) > 1e-9), Decimal(0))
        cash_f = sum((Fraction(_D(v)) * Fraction(per[c]) for c, v in rp["cash"].items() if abs(v) > 1e-9), Fraction(0))
        pos_h = Decimal(0)
        pos_f = Fraction(0)
        held_qty = Decimal(0)
        for s, h in sorted(held.items()):
            q = quotes[s]
            p = pf.price_of(q) if q.get("ok") else None
            if p is None:
                return {"ok": False, "why": "pos_price", "sym": s}
            d = quote_day(q)
            if _old(d):
                return {"ok": False, "why": "price_old", "sym": s, "day": day_said(d) if d else "an unknown day"}
            if q.get("stale"):
                notes.append(PRICE_STALE.format(sym=s, day=day_said(d)))
            pos_h += _D(h["qty"]) * _Dx(p) * per[h["currency"]]
            pos_f += Fraction(_D(h["qty"])) * Fraction(_Dx(p)) * Fraction(per[h["currency"]])
            if s.upper() in forms:
                held_qty += _D(h["qty"])
        to = per[share_cur]
        to_f = Fraction(to)
        return {"ok": True, "value": (cash_h + pos_h) / to, "cash": cash_h / to, "held_qty": held_qty,
                "value_f": (cash_f + pos_f) / to_f, "cash_f": cash_f / to_f,
                "names": len(held), "holds": any(s.upper() in forms for s in held), "acct": acc["name"],
                "notes": notes}


# ---- the block -------------------------------------------------------------------------------------------------------
def _q(v: Decimal, places: str = "0.01") -> Decimal:
    return v.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def price_said(v: Decimal, entry: Decimal | None = None) -> str:
    """A price as shown (display only): to the cent; when the entry price is under 1, to four places — the entry, the
    ATR and the stop alike, so the block can be redone by hand."""
    ref = v if entry is None else entry
    if abs(ref) < 1:
        return f"{_q(v, '0.0001'):,.4f}"
    return f"{_q(v):,.2f}"


def days_said(n: int) -> str:
    """"1 usable day", "18 usable days"."""
    return f"{n} usable day" + ("" if n == 1 else "s")


def share_kind(name: str) -> str:
    """"index", "future", "currency" for a name that is not a share (^ABC, AB=F, ABC=X); "" for a share."""
    t = str(name or "").strip().upper()
    if t.startswith("^"):
        return "index"
    if t.endswith("=F"):
        return "future"
    if t.endswith("=X"):
        return "currency"
    return ""


def pct_said(v: Decimal) -> str:
    return f"{_q(v, '0.1'):.1f}"


def knob_said(v: Decimal) -> str:
    """2.0 → "2", 1.5 → "1.5", 20 → "20" (never "2E+1")."""
    return format(v.normalize(), "f")


def qty_said(v: Decimal) -> str:
    """A share count: "12", "2,120", "0.5" — thousands separated."""
    t = format(v.normalize(), "f")
    whole, dot, frac = t.partition(".")
    return f"{int(whole):,}" + (dot + frac if dot else "")


def amount_said(v: Decimal, cur: str) -> str:
    """"$2,988" — the whole amount, for "about …"; a currency with no sign in the book: "2,988 CHF"."""
    sign = pf.SYMBOLS.get(cur, "")
    return f"{sign}{int(_q(v, '1')):,}" + ("" if sign else f" {cur}")


def day_said(d: date) -> str:
    return f"{d:%b} {d.day}"


def refusal(name: str, why: str, test: bool = False, **f) -> dict:
    """A refusal: one line, its reason word."""
    words, word = WHY.get(why, WHY["tripped"])
    try:
        line = REFUSED.format(name=name, why=words.format(name=name, **f))
    except (KeyError, IndexError):
        line = REFUSED.format(name=name, why=WHY["tripped"][0])
        word = WHY["tripped"][1]
    return {"ok": False, "why": why, "word": word, "text": (TEST if test else "") + line, "lines": [line],
            "figures": {}, "name": name}


def price_arg(raw) -> Decimal | None:
    """A price the keeper typed: a positive number ("12.5", "12.50", "$12.50", "1,250.25"); None when it isn't one."""
    v = pf.num(raw)
    if v is None or not math.isfinite(v) or v <= 0:
        return None
    t = str(raw).strip()
    for s in list(pf.SYMBOLS.values()) + [",", " "]:
        t = t.replace(s, "")
    d = _dec(t)
    return d if d is not None else _dec(repr(v))


def work(name: str, entry, *, forms=None, tv: str = "", price_line: str = "", test: bool = False,
         read: bool = False, entry_old: str = "") -> dict:
    """The block for one name at one entry price: {"ok", "why", "word", "text", "lines", "figures"}. The figures are
    exact Decimals (the tests read them). A core name: {"ok": False, "why": "core", "text": ""} on an alert (nothing at
    all), the core line on /read. Never raises: a fault is the "tripped" refusal."""
    try:
        return _work(name, entry, forms=forms, tv=tv, price_line=price_line, test=test, read=read, entry_old=entry_old)
    except Exception as e:  # noqa: BLE001
        try:
            print(f"  (the house's stop-and-size sums tripped — {type(e).__name__}: {e})", flush=True)
        except Exception:  # noqa: BLE001
            pass
        return refusal(name, "tripped", test)


def _work(name, entry, *, forms, tv, price_line, test, read, entry_old="") -> dict:
    forms = {str(x).upper() for x in (forms or _forms(name))}
    if is_core(name):
        line = CORE_READ.format(name=name) if read else ""
        return {"ok": False, "why": "core", "word": WHY["core"][1], "text": ((TEST if test else "") + line) if line else "",
                "lines": [line] if line else [], "figures": {}, "name": name}
    if share_kind(name):
        return refusal(name, "not_share", test, what=NOT_SHARE_WHAT[share_kind(name)])
    k = knobs()
    if isinstance(k, str):
        return refusal(name, "account_knob" if k == "SIZE_ACCOUNT" else "knob", test, knob=k)
    if not k["acct"]:
        return refusal(name, "unnamed", test)
    try:
        row = store_row(forms, tv)
    except NoStore:
        return refusal(name, "no_store", test)
    except StoreBad:
        return refusal(name, "store_bad", test)
    if row is None:
        return refusal(name, "store", test)
    raw_cur = str(row.get("currency") or "").strip()
    cur = raw_cur.upper()
    if raw_cur in pf.MINOR or not _CODE.fullmatch(raw_cur):  # pence, agorot, … (GBp is not GBP) or no code at all
        return refusal(name, "currency", test, cur=raw_cur or "a currency it does not say")
    try:
        rows = bars(row)
    except StoreBad:
        return refusal(name, "store_bad", test)
    n = int(k["days"])
    if not rows:
        return refusal(name, "few", test, n_days=days_said(0), days=n, need=n)
    last = rows[-1][0]
    if (now().date() - last).days > STORE_STALE_DAYS:
        return refusal(name, "stale", test, last=day_said(last))
    if last > now().date():  # a store that says it knows a day not come yet
        return refusal(name, "future", test, last=day_said(last))
    a = atr(rows, n)
    if a is None:
        return refusal(name, "few", test, n_days=days_said(len(rows)), days=n, need=n)
    if entry_old:  # the last price the house has for the name is too old to start from
        return refusal(name, "price_old", test, sym=name, day=entry_old)
    e = entry if isinstance(entry, Decimal) and entry.is_finite() and entry > 0 else _dec(entry) if entry is not None \
        else None
    if e is None:
        return refusal(name, "no_price", test, what="the alert's price could not be read" if not read else
                       f"the house has no price for {name}")
    with localcontext() as ctx:
        ctx.prec = 40
        dist = k["mult"] * a
        stop = e - dist
        if stop <= 0:
            return refusal(name, "stop_zero", test, mult=knob_said(k["mult"]))
        acc = account(k, cur, forms)
        if not acc["ok"]:
            why = acc.pop("why")
            acc.pop("ok", None)
            return refusal(name, why, test, acct=k["acct"], **acc)
        value, cash = acc["value"], acc["cash"]
        if value <= 0:
            return refusal(name, "empty", test, acct=acc["acct"])
        loss = value * k["risk"] / 100
        # the floors in exact arithmetic (Fractions) on the same inputs: never a share more than exact arithmetic on the
        # account's (rounded) cash and share counts, its prices and rates, and the ATR allows
        value_f, e_f, dist_f = acc["value_f"], Fraction(e), Fraction(k["mult"]) * Fraction(a)
        rule = max(0, math.floor(value_f * Fraction(k["risk"]) / 100 / dist_f))
        room_f = value_f * Fraction(k["name_pct"]) / 100 - Fraction(acc["held_qty"]) * e_f
        room = max(0, math.floor(room_f / e_f))
        cash_n = max(0, math.floor(acc["cash_f"] / e_f))
        shares, decided = rule, "rule"
        if room < shares:
            shares, decided = room, "name"
        if cash_n < shares:
            shares, decided = cash_n, "cash"
        five = acc["names"] >= int(k["max_pos"]) and not acc["holds"]
        fig = {"entry": e, "atr": a, "atr_days": n, "asof": last.isoformat(), "rows": len(rows), "mult": k["mult"],
               "stop": stop, "stop_pct": dist / e * 100, "value": value, "cash": cash, "loss_allowed": loss,
               "by_rule": rule, "room": room, "by_cash": cash_n, "shares": None if five else shares,
               "decided": None if five else decided, "held_qty": acc["held_qty"], "names": acc["names"],
               "currency": cur, "five": five}
        f = {"risk": knob_said(k["risk"]), "name_pct": knob_said(k["name_pct"]), "acct": acc["acct"]}
        lines = [HEAD.format(name=name),
                 STOP.format(stop=price_said(stop, e), mult=knob_said(k["mult"]), days=n, atr=price_said(a, e),
                             asof=day_said(last), entry=price_said(e, e), pct=pct_said(dist / e * 100))]
        if five:
            lines.append(FIVE.format(N=NUMBER_WORDS.get(int(k["max_pos"]), str(int(k["max_pos"]))), acct=acc["acct"]))
        elif shares <= 0:
            lines.append(NONE_FITS.format(why=NONE_WHY[decided].format(**f)))
            fig["lost_pct"] = Decimal(0)
        else:
            cost = shares * e
            lost = shares * dist / value * 100
            fig.update(cost=cost, cost_pct=cost / value * 100, lost_pct=lost)
            lines.append(SHARES.format(n=f"{shares:,}", cost=amount_said(cost, cur), share=pct_said(cost / value * 100),
                                       acct=acc["acct"], decided=DECIDED[decided].format(**f), lost=pct_said(lost)))
        if acc["holds"]:
            more = room
            lines.append((HOLD if more > 0 else HOLD_NONE).format(qty=qty_said(acc["held_qty"]), name=name,
                                                                   more=f"{more:,}", **f))
        if len(rows) < int(k["short"]):
            lines.append(SHORT.format(n=len(rows)) if len(rows) != 1 else "The ATR rests on 1 day.")
        lines += acc.get("notes") or []  # a price or a rate the feed could not refresh, named
        if price_line:
            lines.append(price_line)
        lines.append(FILLED)
    text = "\n".join(lines)
    return {"ok": True, "why": "", "word": "", "text": (TEST if test else "") + text, "lines": lines, "figures": fig,
            "name": name}


def _plain_num(v: Decimal) -> str:
    """A figure for the journal: to six places, no trailing zeros, never in exponent form ("50", "4.12")."""
    return format(_q(v, "0.000001").normalize(), "f")


def journal_fields(got: dict) -> dict:
    """The "size" line's fields: that the block went or was refused, the reason word, and the stop's inputs — never an
    amount of the account (no value, no cash, no share count)."""
    out = {"what": "went" if got.get("ok") else "refused", "why": got.get("word") or ""}
    fig = got.get("figures") or {}
    if got.get("ok"):
        out.update(entry=_plain_num(fig["entry"]), atr=_plain_num(fig["atr"]), atr_days=fig["atr_days"], asof=fig["asof"],
                   mult=_plain_num(fig["mult"]), stop=_plain_num(fig["stop"]))
    return out


# ---- the bell's part (SIZE_SHOW_FRIEND) ------------------------------------------------------------------------------
FRIEND_END = "— end of the house's arithmetic —"


def friend_head(name: str) -> str:
    k = _keeper()
    return (f"[engine: the house's arithmetic on {name} — {k}'s own rules worked out by the house, an upper limit and not "
            f"advice. It goes to {k} as the house's message after your reading; it is not yours to redo:]")


def with_block(bell_text: str, got: dict | None) -> str:
    """The bell with the block under its own engine bracket, just before the ask (the bell's last paragraph). Nothing to
    show (a core name): the bell as it was."""
    if not got or not got.get("text"):
        return bell_text
    head, sep, ask = bell_text.rpartition("\n\n")
    if not sep:
        return bell_text
    name = got.get("name") or ""
    return "\n".join([head, "", friend_head(name)] + got["text"].split("\n") + [FRIEND_END, "", ask])


# ---- /read: the name, the bell ---------------------------------------------------------------------------------------
def resolve(raw: str) -> dict | None:
    """The name the keeper typed, found in the book (held), on the watch list, or in the price store's index: {"name" (as
    the book or the store write it), "quote" (the symbol the book asks prices for), "tv" (EXCHANGE:SYMBOL when one was
    typed), "research" (the symbol for the analyst's queue), "how", "forms"}; None when it is nowhere."""
    import bookalert
    t = str(raw or "").strip().upper()
    tv = t if ":" in t else ""
    sym = plain_symbol(t)
    if not sym:
        return None
    forms_l = bookalert._forms(sym)
    held = bookalert._held()
    for f in forms_l:
        if f.upper() in held:
            return {"name": f.upper(), "quote": f.upper(), "tv": tv, "research": f.upper(), "how": "held",
                    "forms": _forms(f)}
    for f in forms_l:
        if bookalert._watched(f):
            return {"name": f.upper(), "quote": f.upper(), "tv": tv, "research": f.upper(), "how": "watched",
                    "forms": _forms(f)}
    try:
        row = store_row({x.upper() for x in forms_l}, tv)
    except StoreBad:
        row = None
    if row is not None:
        listed = str(row.get("symbol") or "").strip().upper().rpartition(":")[2] or sym
        src = str(row.get("source_symbol") or "").strip().upper() or listed
        return {"name": listed, "quote": src, "tv": str(row.get("symbol") or "").strip().upper(), "research": listed,
                "how": "store", "forms": _forms(listed) | _forms(src), "kind": share_kind(listed) or share_kind(src)}
    return None


def alerts_lines(forms: set, es: list | None = None) -> list[str]:
    """The alerts on the name in the last ALERT_DAYS days, from the alert journal: when, and the kinds in words — nothing
    else. Test alerts are left out."""
    import bookalert
    import bookdesk
    es = es if es is not None else bookalert.entries()
    since = now().timestamp() - ALERT_DAYS * 86400
    out = []
    for e in es:
        if e.get("type") != "alert" or e.get("unreadable") or e.get("test"):
            continue
        b = str(e.get("book") or "").upper()
        tk = str(e.get("sym") or "").upper().rpartition(":")[2]
        if not ({x for x in (b, tk) if x} & forms):
            continue
        w = e.get("posted") if bookalert._ok_ts(e.get("posted")) else bookalert._wall(e)
        if not bookalert._ok_ts(w) or float(w) < since:
            continue
        t = datetime.fromtimestamp(float(w))
        out.append(f"· {bookdesk.day_label(t)} {t:%H:%M} — {bookalert.kinds_words(e)}")
    return out


READ_ALERTS = "The alerts on {name} in the last five days, from the alert desk:"
READ_NO_ALERTS = "(no alert on it in the last five days)"
READ_NOTHING = ("The house has nothing on {name} beyond what is above: no ledger or notes of yours, no page of the "
                "analyst's, no alert lately. Say so plainly — that you have not read up on it — rather than guess.")
# ALERTS_SESSION_PAGES: the same line, true with the trading session's pages read too
READ_NOTHING_SESSION = ("The house has nothing on {name} beyond what is above: no ledger or notes of yours, no page of the "
                        "analyst's or of the trading session's, no alert lately. Say so plainly — that you have not read "
                        "up on it — rather than guess.")
READ_COPY_SESSION = " ({friend} had the trading session's page, not the analyst's)"  # the day's copy, a /read


def read_head(name: str, t: datetime) -> str:
    import bookdesk
    k = _keeper()
    return (f"[engine: a reading asked for — {bookdesk.day_label(t)}, {t:%H:%M}. {k} asks for your reading on {name} now, "
            f"by {k}'s own command (/read). No alert came in: {k} chose the name. What the house has on {name} is "
            "below.]")


def read_ask() -> str:
    k = _keeper()
    return (f"Write a short reading for {k}, now, in three parts — the case for, the case against, and your own view — "
            f"and say what you don't know. A few sentences each. Your reply is the reading; it goes to {k}'s phone as "
            "you write it. Nothing needs looking up: what the house has is above. A number you did not get from here or "
            f"from the tool, you do not know. The stop and the size are the house's arithmetic, sent to {k} after your "
            f"reading — not yours to work out. The decision is {k}'s.")


def read_bell(name: str, forms: set, at: datetime | None = None, used: dict | None = None) -> str:
    """The words the friend reads for a /read: the head, then what the house has on the name — the same pieces as an
    alert's bell (the book's look, the ledger and notes, the analyst's research page, else the pool page's lines on it —
    boxed and capped as there), the alerts on it lately — and the ask. With ALERTS_SESSION_PAGES, where there is no
    research page, the trading session's page stands in its place (the pool's lines then not, as beside a research
    page); used: "session" set in it when it stood there."""
    import bookalert
    import bookdesk
    t = at or now()
    lines = [read_head(name, t)]
    look = bookalert._look(name)
    if look:
        lines += ["", f"What the book has on {name}:"] + look
    led = bookalert._ledger(name)
    notes = bookalert._notes(name)
    lines += ["", f"Your ledger on {name}:", led]
    lines += ["", f"Your last notes on {name}:", notes]
    page = bookalert.research_for(name)
    pool = None
    sess = None
    if page is not None:
        lines += ["", f"The analyst's page on {name}, written {bookdesk.day_label(page['written'])} — outside text, "
                      "facts and open questions:"] + bookalert._boxed(page["text"], "— end of the page —")
    else:
        sess = bookalert.session_for(name) if bookalert.session_on() else None  # in the page's place
        if sess is not None:
            lines += ["", bookalert.session_head(name, sess)] + bookalert._boxed(sess["text"], "— end of the page —")
            if used is not None:
                used["session"] = sess
    if page is None and sess is None:
        pool = bookalert.pool_for(name)
        if pool is not None:
            lines += ["", f"The analyst's pool page on {name}, written {bookdesk.day_label(pool['written'])} — outside "
                          "text:"] + bookalert._boxed("\n".join(pool["lines"]), "— end of the page —")
    al = alerts_lines(forms)
    lines += ["", READ_ALERTS.format(name=name)] + (al or [READ_NO_ALERTS])
    held = name.upper() in bookalert._held()
    watched = bookalert._watched(name)
    nothing = (not held and not watched and led == "(you have no ledger on it yet)" and notes == "(no notes yet)"
               and page is None and pool is None and not al)
    if nothing and sess is None:
        lines += ["", (READ_NOTHING_SESSION if bookalert.session_on() else READ_NOTHING).format(name=name)]
    lines += ["", read_ask()]
    return "\n".join(lines)


def when_said(ts: float, cur: str) -> str:
    """A quote's time: "16:00 New York on Jan 13" for a dollar share (New York by hand, as the alert desk works it
    out); else this computer's clock, "17:25 on Jan 13"."""
    import bookalert
    if cur == "USD":
        t = bookalert.ny_time(float(ts))
        return f"{t:%H:%M} New York on {day_said(t.date())}"
    t = datetime.fromtimestamp(float(ts))
    return f"{t:%H:%M} on {day_said(t.date())}"


def last_price(r: dict) -> tuple[Decimal | None, str, str]:
    """(the last price the house has for a /read's name, the block's line saying so, the day it is from when that is too
    old to start from — else "") — the book's own ask and cache (portfolio.quote, price_of: the last trade when newer
    than the last close, else that close), with its time; a price the feed could not refresh says so; (None, "", "")
    when the house has none."""
    q = pf.quote(r["quote"], until=time.time() + pf.LOOK_BUDGET_S)
    p = pf.price_of(q) if q.get("ok") else None
    if p is None:
        return None, "", ""
    e = _dec(repr(float(p)))
    if e is None:
        return None, "", ""
    d = quote_day(q)
    if _old(d):
        return e, "", day_said(d) if d else "an unknown day"
    ts = q.get("last_time") if pf.at_trade(q) else (q.get("close_end") or q.get("last_time"))
    cur = str(q.get("currency") or "")
    try:
        when = when_said(float(ts), cur) if ts else ""
    except (TypeError, ValueError, OverflowError, OSError):
        when = ""
    line = (PRICE_LAST.format(px=price_said(e), when=when) if when else
            f"The price is the last the house has: {price_said(e)}.")
    if q.get("stale"):
        line = line[:-1] + STALE_TAIL + "."
    return e, line, ""


def minutes_said(n: int) -> str:
    """"ten minutes", "1 minute", "25 minutes"."""
    words = {k: v.lower() for k, v in NUMBER_WORDS.items()}
    w = words.get(n, str(n))
    return f"{w} minute" + ("" if n == 1 else "s")


def lost_reads(es: list, now_ts: float) -> list[dict]:
    """The "asked" lines of the last 24 hours with no later line of the same id: /reads a restart lost."""
    later = {str(e.get("id")) for e in es if e.get("type") != "asked"}
    out = []
    for e in es:
        if e.get("type") != "asked" or not str(e.get("id") or "").startswith(READ_ID) or str(e.get("id")) in later:
            continue
        try:
            w = float(e.get("wall") if e.get("wall") is not None else e.get("t"))
        except (TypeError, ValueError):
            continue
        if 0 <= now_ts - w <= LOST_S:
            out.append(e)
    return out


def journal_for_lost() -> list:
    """The alert journal, for the restart's look — without adding a look at the journal to the alert desk's polls: the
    lines this process already holds when the file is as it left it; else the file searched for an "asked" line first,
    and parsed only when there is one. Never raises."""
    try:
        import bookalert
        sig = bookalert._sig()
        if sig is None:
            return []
        if sig == bookalert._CACHE["sig"]:
            return list(bookalert._CACHE["list"])
        with open(pf.folder() / bookalert.JOURNAL, "rb") as fh:
            raw = fh.read()
        if b'"asked"' not in raw:
            return []
        return bookalert.entries()
    except Exception:  # noqa: BLE001
        return []


def new_id() -> str:
    return f"{READ_ID}{int(time.time() * 1000)}"


def read_copy_lines(day: str, full: list[dict]) -> list[tuple[float, str, list[str]]]:
    """The day's copy: one line a /read asked that day — that the keeper asked, whether a reading was written, whether
    the block went (no figures; the reading's words only with ALERTS_COPY_READINGS). [(when, line, the words' lines)]."""
    import bookalert
    asks = [e for e in full if e.get("type") == "asked" and e.get("day") == day
            and str(e.get("id") or "").startswith(READ_ID)]
    out = []
    for a in asks:
        rid = a.get("id")
        mine = [e for e in full if e.get("id") == rid]
        t = bookalert._dt(bookalert._wall(a)) or now()
        rd = next((e for e in mine if e.get("type") == "reading"), None)
        fl = next((e for e in mine if e.get("type") == "failed"), None)
        sz = next((e for e in mine if e.get("type") == "size"), None)
        name = str(a.get("book") or "")
        head = f"{t:%H:%M} — the keeper asked for a reading on {name} (/read)"
        if rd is not None:
            said = "a reading was written"
        elif fl is not None:
            said = "no reading"
        else:
            said = f"it is with {_friend()}"
        if fl is not None and fl.get("why") == "lost":
            line = f"{head}; lost in a restart"
        elif fl is not None and fl.get("why") == "guest":
            line = f"{head}; the book was closed (a guest was seated)"
        elif sz is None:
            line = f"{head}; {said}"
        elif sz.get("what") == "went":
            line = f"{head}; {said}; the house's block went"
        else:
            line = f"{head}; {said}; the house's block was not worked out: {sz.get('why')}"
        if rd is not None and rd.get("page") == "session" and bookalert.session_on():  # whose page the friend had
            line += READ_COPY_SESSION.format(friend=_friend())
        words: list[str] = []
        if rd is not None and getattr(config, "ALERTS_COPY_READINGS", False):
            words = [f"    {x}" for x in str(rd.get("text") or "").split("\n")]
        out.append((bookalert._wall(a), line, words))
    return sorted(out, key=lambda x: x[0])
