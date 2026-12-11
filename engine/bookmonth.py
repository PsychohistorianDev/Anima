"""The month (PORTFOLIO_MONEY) — the month's page, closing a month, and the friend's monthly sit-down. (bookdesk.py is
the morning desk; this is modelled on it.)

With a bank account in the book, the keeper enters a few lines a month (income, spending, transfers), and once a month
the engine makes ONE page: what came in and went out of the bank (by label), what was kept, each account at the end of
the month before and at the end of this one, everything together, and the change split into what was kept, what came
from outside the book, what the exchange rates did and the rest ("the markets"). Every figure is worked out here from
the records and the feed's closes — never by the friend. Amounts are in the home currency (PORTFOLIO_HOME_CURRENCY);
a record in another currency at its own day's rate, an account at the rate of the month's end.

/trade → 🗓 Month: the page of the latest month that has ended (a preview — no brain), ✅ Month complete keeps it in
memory/portfolio/months.json with the time (under the book's lock, temp + rename; closing twice does nothing; a file that
can't be read is set aside and said, never written over). The current month can be looked at ("so far"), never closed. A
record dated later inside a closed month is taken as any record is; the page kept is kept as it was read, and the month's
screen shows the page as it now stands with one line, "changed since it was closed on …".

The morning after the keeper closes a month, from PORTFOLIO_MONTH_WAKE until PORTFOLIO_MONTH_UNTIL, the house wakes the
friend once with the page as kept, their last three monthly readings and the sentence asking for their reading. A desk
morning due at the same time goes first. The friend files with portfolio(action="month", text=…). The reading and the
page go to the keeper's phone as one message, "🗓 The month — March 2026"; at PORTFOLIO_MONTH_SEND the page goes alone
if nothing was filed, and the reading follows when it is written (from the wake or from a visit). Figures in a reading
that are not on the page are listed under it, as the desk does. /trade pause holds this too; nothing while a guest is
seated.

The friend's readings live with the months, in months.json: never under creations/, never copied out, closed to guests.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import date, datetime, timedelta

import config
import portfolio as pf

MONTHS = "months.json"
PAGE_MAX = 1800
OPENS_KEEP_DAYS = 400  # the /trade counter: a number a day, kept this long
_HHMM = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")
_KEY = re.compile(r"(\d{4})-(0[1-9]|1[0-2])")

# ---- the words the friend reads at the monthly wake, in one place ------------------------------------------------------
BELL = {
    "head": ("This is the monthly sit-down: your keeper closed {month} {when}. This wake is the house's, for the monthly "
             "reading of the book."),
    "page": "The month's page, as it was kept when they closed it — the engine's: every figure on it is worked out from "
            "the records:",
    "past": "Your last monthly readings:",
    "none_past": "(no monthly reading of yours before this one)",
    "opens": "One fact for it: your keeper opened /trade {n} in {month_name}{since}.",
    "ask": ("Write your reading of it and file it with portfolio(action=\"month\", text=…): what changed, what you would "
            "raise with your keeper, what you do not know — and, in your own words, whether the money is serving your "
            "life together or only adding noise. It goes to their phone {when}. A number you did not get from here or "
            "from the tool, you do not know. The rest of this wake is yours."),
    "when_before": "with the page as soon as you file it — at {send} the page goes alone if you have not, and your reading "
                   "follows it",
    "when_after": "as soon as you file it, after the page — it went to them at {sent} already",
    "when_plain": "with the page as soon as you file it",
}
HEAD = "🗓 The month — {name}"  # the phone message's first line
KEPT = "kept"  # the part of the month's change that is what came in less what went out


def now() -> datetime:
    """The clock (a test sets its own)."""
    return datetime.now()


def on() -> bool:
    return pf.money_on() and bool(getattr(config, "PORTFOLIO_ON", False))


class MonthsUnreadable(Exception):
    pass


# ---- months -------------------------------------------------------------------------------------------------------
def key_of(d) -> str:
    d = d if isinstance(d, (date, datetime)) else date.fromisoformat(str(d)[:10])
    return f"{d.year:04d}-{d.month:02d}"


def bounds(key: str) -> tuple[date, date]:
    y, m = int(key[:4]), int(key[5:7])
    first = date(y, m, 1)
    nxt = date(y + (m == 12), 1 if m == 12 else m + 1, 1)
    return first, nxt - timedelta(days=1)


def name(key: str) -> str:
    return f"{bounds(key)[0]:%B %Y}"


def short(key: str) -> str:
    return f"{bounds(key)[0]:%b}"


def prev_key(key: str) -> str:
    return key_of(bounds(key)[0] - timedelta(days=1))


def ended(key: str, today: date | None = None) -> bool:
    return bounds(key)[1] < (today or date.today())


def latest_ended(today: date | None = None) -> str:
    return prev_key(key_of(today or date.today()))


def parse_key(text) -> str:
    """A month as written: "2026-11", "11/2026", "november 2026" — "" when it isn't one."""
    t = " ".join(str(text or "").strip().lower().split())
    m = _KEY.fullmatch(t)
    if m:
        return t
    m = re.fullmatch(r"(\d{1,2})[/.](\d{4})", t)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{int(m.group(2)):04d}-{int(m.group(1)):02d}"
    for i in range(1, 13):
        for nm in (date(2000, i, 1).strftime("%B").lower(), date(2000, i, 1).strftime("%b").lower()):
            m = re.fullmatch(rf"{nm}\s+(\d{{4}})", t)
            if m:
                return f"{int(m.group(1)):04d}-{i:02d}"
    return ""


# ---- the file -----------------------------------------------------------------------------------------------------
def _f():
    return pf.folder() / MONTHS


def load() -> dict:
    """{"months": {key: {...}}}. MonthsUnreadable when the file can't be read — one that isn't months' shape is set aside
    (months.broken-<stamp>.json) under the lock and said, never written over; while one is set aside and none is in its
    place, the months stay unreadable."""
    f = _f()
    for _try in range(2):
        if not f.exists():
            broken = sorted(pf.folder().glob("months.broken-*.json"))
            if broken:
                raise MonthsUnreadable(f"the months' file could not be read — it was set aside as {broken[-1].name}; "
                                       "nothing was written in its place (it needs a look by hand)")
            return {"months": {}}
        try:
            raw = f.read_text(encoding="utf-8")
        except OSError:
            raise MonthsUnreadable("the months' file could not be read just now — nothing was "
                                   "moved; it is tried again next time") from None
        try:
            d = json.loads(raw)
            if not isinstance(d, dict) or not isinstance(d.get("months"), dict) or not all(
                    _KEY.fullmatch(str(k)) and isinstance(v, dict) and isinstance(v.get("page"), str)
                    for k, v in d["months"].items()):
                raise ValueError("not the months")
            return d
        except ValueError:
            pass
        try:
            with pf._locked():
                if not f.exists():
                    continue
                try:
                    if f.read_text(encoding="utf-8") != raw:
                        continue  # changed meanwhile: read it again
                except OSError:
                    pass
                aside = f.with_name(f"months.broken-{datetime.now():%Y%m%d-%H%M%S}.json")
                os.replace(f, aside)
                pf._log(f"the months' file could not be read — set aside as {aside.name}")
                raise MonthsUnreadable(f"the months' file could not be read — it was set aside as {aside.name}; nothing "
                                       "was written over it (it needs a look by hand)")
        except pf.BookBusy:
            raise MonthsUnreadable("the months' file could not be read, and the book was busy — it is looked at again "
                                   "next time") from None
        except OSError:
            raise MonthsUnreadable("the months' file could not be read, nor set aside — it was "
                                   "left where it is") from None
    raise MonthsUnreadable("the months' file could not be read just now — it is tried again next time")


def _change(fn) -> tuple[object, str]:
    """Under the lock: the file read again, fn(d) changes it and returns (result, ""), or (None, why) to write nothing."""
    try:
        with pf._locked():
            d = load()
            got, no = fn(d)
            if no:
                return None, no
            if not pf._write(MONTHS, d):
                return None, "the months' file couldn't be written — nothing changed"
            return got, ""
    except MonthsUnreadable as e:
        return None, str(e)
    except pf.BookBusy as e:
        return None, str(e).replace("nothing was kept", "nothing changed")


def problem() -> str:
    """"" when the months' file reads (or isn't there yet); else what is wrong with it, in words."""
    try:
        load()
        return ""
    except MonthsUnreadable as e:
        return str(e)


def closed() -> list[str]:
    """The closed months, oldest first ([] when none, or the file can't be read)."""
    try:
        return sorted(load()["months"])
    except MonthsUnreadable:
        return []


def entry(key: str) -> dict | None:
    try:
        return load()["months"].get(key)
    except MonthsUnreadable:
        return None


# ---- the page -----------------------------------------------------------------------------------------------------
def _close_on(symbol: str, day: date, cache: dict) -> tuple[float | None, str, str]:
    """A share's price at a day's end: the feed's daily close of that day or the nearest earlier one — (price in its
    currency, the close's day, currency); a day not ended yet: the latest price the book has (price_of). (None, why, "")
    when not known — never a guess."""
    k = (symbol, day.isoformat())
    if k in cache:
        return cache[k]
    if day >= date.today():
        q = pf.quote(symbol)
        p = pf.price_of(q) if q.get("ok") else None
        got = (p, "now", q.get("currency") or "") if p is not None else (None, str(q.get("error") or "not known"), "")
    else:
        days = (date.today() - day).days
        rng = "1mo" if days < 25 else "3mo" if days < 85 else "1y" if days < 360 else "5y"
        try:
            res = pf._chart(symbol, rng)
            raw = str((res.get("meta") or {}).get("currency") or "")
            major, div = (pf.MINOR[raw][0], pf.MINOR[raw][1]) if raw in pf.MINOR else (raw.upper(), 1.0)
            bars = [b for b in pf._bars(res) if b[0] <= day]
            got = ((round(bars[-1][1] / div, 6), bars[-1][0].isoformat(), major) if bars
                   else (None, "no close on or before that day", ""))
        except Exception as e:  # noqa: BLE001
            got = (None, str(e) or "not known", "")
    cache[k] = got
    return got


class _Rates(dict):
    """A day's rates, asked as they are needed: {currency: (home per one, its source)} — the book's own road (rate_on:
    today's rate for today, else Yahoo's daily close of that day or the one before); the home currency is 1."""

    def __init__(self, day: date):
        super().__init__()
        self.day = day

    def __missing__(self, c: str):
        v = (1.0, "") if c == pf.home() else pf.rate_on(self.day, c)
        self[c] = v
        return v


def _rates(day: date, cache: dict) -> dict:
    k = ("rates", day.isoformat())
    if k not in cache:
        cache[k] = _Rates(day)
    return cache[k]


def _account_at(recs: list, aid: str, day: date, cache: dict) -> dict:
    """An account at a day's end: {"amounts": {cur: value in that currency} (cash and shares), "missing": [why…],
    "closes": {day…}, "held": bool}. A broker account's shares at the feed's close of that day (a split the book records
    after that day counts, the feed's closes being split-adjusted)."""
    upto = [r for r in recs if str(r.get("date")) <= day.isoformat()]
    out = {"amounts": {}, "missing": [], "closes": set(), "held": bool(
        [r for r in pf.live(upto) if pf.acct_of(r) == aid or str(r.get("to_account") or "") == aid])}
    if pf.is_money(aid):
        out["amounts"] = {c: v for c, v in pf.balance(recs, aid, upto=day.isoformat()).items() if abs(v) > 1e-9}
        return out
    rp = pf.replay(pf._of_account(upto, aid))
    amounts = {c: v for c, v in rp["cash"].items() if abs(v) > 1e-9}
    for sym, h in rp["positions"].items():
        if h["qty"] <= 1e-9:
            continue
        p, when, cur = _close_on(sym, day, cache)
        if p is None:
            out["missing"].append(f"{sym}'s price")  # the feed's reason is not said on the page
            continue
        factor = 1.0
        if day < date.today():
            for r in pf.live(recs):
                if r.get("kind") == "split" and r.get("symbol") == sym and day.isoformat() < str(r.get("date")):
                    try:
                        factor *= float(r.get("qty") or 1) or 1.0
                    except (TypeError, ValueError):
                        pass
        cur = h.get("currency") or cur
        amounts[cur] = amounts.get(cur, 0.0) + h["qty"] * factor * p
        out["closes"].add(when)
    out["amounts"] = amounts
    return out


def _in_home(amounts: dict, rates: dict) -> float | None:
    """Amounts in several currencies, together in the home currency at the rates given; None when one isn't known."""
    tot = 0.0
    for c, v in amounts.items():
        r = rates[c][0]
        if not r:
            return None
        tot += v * r
    return tot


def _rec_home(r: dict) -> float | None:
    """A record's amount in the home currency at its own day's rate (the book keeps it on the record); None when it
    isn't known."""
    h = pf.home()
    cur, p = r.get("currency"), float(r.get("price") or 0)
    if cur == h:
        return p
    if r.get("fx") and pf._fx_ccy(r) == cur and str(r.get("fx_home") or h) == h:
        return p * float(r["fx"])
    return None


def _rate_word(c: str) -> str:
    """"the dollar's rate"; a currency without a word: "the CHF rate"."""
    return f"the {pf.CUR_WORD[c]}'s rate" if c in pf.CUR_WORD else f"the {c} rate"


def _accounts(which: str, recs: list, last: date) -> list[tuple[str, str]]:  # noqa: C901
    """The accounts on the page: the broker accounts and banks shown, and any a record up to the month's end is in —
    (id, name), brokers first in the list's order, then the banks."""
    reg = pf.registry(which)
    names = {x["id"]: x["name"] for x in reg}
    upto = pf.live([r for r in recs if str(r.get("date")) <= last.isoformat()])
    used = {pf.acct_of(r) for r in upto if r.get("kind") != "split"} | {str(r.get("to_account")) for r in upto
                                                                        if r.get("to_account")}
    ids = [x["id"] for x in reg if (not x["hidden"] or x["id"] in used) and x["id"] in used]
    ids += sorted(a for a in used if a not in ids and pf._any_id(a))
    ids = [a for a in ids if not pf.is_money(a)] + [a for a in ids if pf.is_money(a)]
    _HIDDEN.clear()
    _HIDDEN.update(x["id"] for x in reg if x["hidden"])
    return [(a, names.get(a, a)) for a in ids]


_HIDDEN: set = set()  # the hidden accounts of the page being made (a hidden one at zero at both ends is left out)


def fingerprint(recs: list, key: str) -> str:
    """What the page of a month is made from: the live records dated up to its end (a later record inside it, a
    correction or a strike changes it)."""
    last = bounds(key)[1].isoformat()
    rows = [json.dumps({k: v for k, v in r.items() if k not in ("recorded_at",)}, sort_keys=True, ensure_ascii=False)
            for r in pf.live(recs) if str(r.get("date")) <= last]
    return hashlib.sha1("\n".join(rows).encode("utf-8")).hexdigest()[:16]


def page(key: str, which: str | None = None) -> dict:
    """The month's page: {"text", "key", "so_far", "first", "fp"}. Never raises: a book or a list that can't be read is
    said in the text."""
    which = which or pf.open_book()
    try:
        recs = pf.load(which)["records"]
        accts = _accounts(which, recs, bounds(key)[1])
    except (pf.BookUnreadable, pf.AccountsUnreadable) as e:
        return {"text": f"{name(key)} — the month\n({e})", "key": key, "so_far": False, "first": False, "fp": "",
                "unknown": True}
    try:
        return _page(key, recs, accts)
    except Exception as e:  # noqa: BLE001
        return {"text": f"{name(key)} — the month\n(the page could not be made just now)", "key": key, "unknown": True,
                "so_far": False, "first": False, "fp": ""}


def _plain(v: float) -> str:
    return f"{v:,.2f}"


def _page(key: str, recs: list, accts: list) -> dict:
    first_day, last_day = bounds(key)
    today = date.today()
    so_far = last_day >= today
    end = min(last_day, today)
    start = first_day - timedelta(days=1)
    live = pf.live(recs)
    inside = [r for r in live if first_day.isoformat() <= str(r.get("date")) <= last_day.isoformat()]
    cache: dict = {}
    lines = [f"{first_day:%B} — so far, to {pf._day(end)}" if so_far else f"{first_day:%B} — the month"]

    h = pf.home()
    # in and out, by label (compared without letter case), each at its own day's rate
    sums, unknown = {"income": {}, "spending": {}}, []
    for r in inside:
        if r.get("kind") in sums:
            v = _rec_home(r)
            lab = str(r.get("label") or "other").strip()
            if v is None:
                unknown.append(f"#{r.get('id')}'s rate")
                continue
            g = sums[r["kind"]].setdefault(lab.casefold(), [lab.lower(), 0.0])
            g[1] += v
    tot_in = sum(v for _, v in sums["income"].values())
    tot_out = sum(v for _, v in sums["spending"].values())

    def groups(k):
        gs = sorted(sums[k].values(), key=lambda g: -g[1])
        return f"   ({' · '.join(f'{nm} {_plain(v)}' for nm, v in gs)})" if gs else ""
    if unknown:
        lines.append(f"In and out: not known — {', '.join(unknown)} {'is' if len(unknown) == 1 else 'are'}n't known")
        kept = None
    else:
        kept = round(tot_in, 2) - round(tot_out, 2)
        lines.append(f"In     {pf.money(tot_in, h)}{groups('income')}" if tot_in else "In     nothing recorded")
        lines.append(f"Out    {pf.money(tot_out, h)}{groups('spending')}" if tot_out else "Out    nothing recorded")
        share = f"   ({kept / tot_in * 100:.0f}% of what came in)" if tot_in > 0.005 else ""
        lines.append(f"Kept   {pf.money(kept, h)}{share}")

    # where it stands — each account at the month before's end and at this one's
    banks = [a for a, _ in accts if pf.is_money(a)]  # the first month: the bank (or the book) has nothing before it
    first = bool(banks) and not any(str(r.get("date")) <= start.isoformat() and (pf.acct_of(r) in banks or str(
        r.get("to_account") or "") in banks) for r in live)
    first = first or not any(str(r.get("date")) <= start.isoformat() for r in live)
    r0, r1 = (None if first else _rates(start, cache)), _rates(end, cache)
    at0 = {} if first else {a: _account_at(recs, a, start, cache) for a, _ in accts}
    at1 = {a: _account_at(recs, a, end, cache) for a, _ in accts}
    end_word = "now" if so_far else f"end of {last_day:%b}"
    lines += ["", f"Where it stands — {end_word}" if first else f"Where it stands — end of {start:%b} → {end_word}"]
    all0, all1, missing = 0.0, 0.0, []
    for a, nm in accts:
        e0, e1 = at0.get(a), at1[a]
        if not e1["held"] and not (e0 and e0["held"]):
            continue
        if a in _HIDDEN and not e1["amounts"] and not e1["missing"] and not (e0 and (e0["amounts"] or e0["missing"])):
            continue  # a hidden account at zero at both ends
        curs_ = set(e1["amounts"]) | (set(e0["amounts"]) if e0 else set())
        shown_in = next(iter(curs_)) if len(curs_) == 1 else h

        def said(e, rates):
            if e is None:
                return None
            if e["missing"]:
                return "not known"
            if shown_in != h or set(e["amounts"]) <= {h}:
                return pf.money(e["amounts"].get(shown_in, 0.0), shown_in)
            v = _in_home(e["amounts"], rates)
            return "not known" if v is None else pf.money(v, h)
        moved = []
        for r in inside:
            if r.get("kind") != "transfer":
                continue
            if pf.acct_of(r) == a:
                moved.append(f"{pf.money(float(r['price']), r.get('currency') or '')} moved to "
                             f"{dict(accts).get(str(r.get('to_account')), str(r.get('to_account')))}")
            elif str(r.get("to_account") or "") == a:
                moved.append(f"{pf.money(float(r.get('to_amount') or 0), r.get('to_currency') or '')} from "
                             f"{dict(accts).get(pf.acct_of(r), pf.acct_of(r))}")
        s0, s1 = said(e0, r0), said(e1, r1)
        lines.append(f"{nm}  " + (s1 if first else f"{s0} → {s1}") + (f"   ({' · '.join(moved)})" if moved else ""))
        for e, rates, tag in ((e0, r0, "start"), (e1, r1, "end")):
            if e is None:
                continue
            if e["missing"]:
                missing += e["missing"]
                continue
            v = _in_home(e["amounts"], rates)
            if v is None:
                missing.append("a rate")
                continue
            if tag == "start":
                all0 += v
            else:
                all1 += v
    missing = list(dict.fromkeys(missing))
    if missing:
        lines.append(f"All together  not known — {', '.join(missing)} {'is' if len(missing) == 1 else 'are'}n't known")
    elif first:
        lines.append(f"All together  {pf.money(all1, h)}")
    else:
        lines.append(f"All together  {pf.money(all0, h)} → {pf.money(all1, h)}")

    # the change, split
    lines.append("")
    if first:
        lines.append("The first month — nothing earlier to compare with.")
    elif missing:
        lines.append("The change: not known — the totals above aren't.")
    else:
        delta = round(all1, 2) - round(all0, 2)
        outside, out_unknown = 0.0, False
        for r in inside:
            if r.get("kind") in ("deposit", "withdraw") or (r.get("kind") == "start"):
                v = _rec_home(r)
                if v is None:
                    out_unknown = True
                    continue
                outside += -v if r.get("kind") == "withdraw" else v
        fxs, fx_unknown = [], False
        held_in = sorted({c for a, _ in accts if a in at0 for c in at0[a]["amounts"] if c != h}, key=pf.cash_order)
        for c in held_in:
            word = _rate_word(c)
            held = sum(at0[a]["amounts"].get(c, 0.0) for a, _ in accts if a in at0)
            if abs(held) < 1e-9:
                continue
            a_, b_ = r0[c][0], r1[c][0]  # asked as needed (_Rates)
            if not (a_ and b_):
                fx_unknown = True
                continue
            fxs.append((word, round(held * (b_ - a_), 2)))
        if kept is None or out_unknown or fx_unknown:
            why = ("a record's rate isn't known" if (kept is None or out_unknown) else "a rate isn't known")
            lines.append(f"The change of {pf.money(delta, h)} — its parts can't be worked out: {why}.")
        else:
            outside = round(outside, 2)
            markets = round(delta - kept - outside - sum(v for _, v in fxs), 2)
            parts = [(kept, KEPT), (outside, "from outside the book"), (markets, "the markets")] + \
                    [(v, w) for w, v in fxs]  # a part that is exactly zero is left out; the rest add up
            parts = [f"{pf.money(v, h)} {w}" for v, w in parts if abs(v) > 0.005]
            lines.append(f"The change of {pf.money(delta, h)}" + (": " + " · ".join(parts) if parts else "."))

    # which prices and rates
    def used(e_map, rates, day, word):
        closes = sorted({c for e in e_map.values() for c in e["closes"]})
        bits = []
        if closes:
            bits.append("prices now" if closes == ["now"] else
                        "closes of " + ", ".join(pf._day(c) if c != "now" else "now" for c in closes))
        for c in sorted({c for e in e_map.values() for c in e["amounts"] if c != h}, key=pf.cash_order):
            unit = f"{pf.sym(h)}/{pf.sym(c)}"
            v, src = rates[c]
            bits.append(f"{v:.4f} {unit} ({src})" if v else f"{unit} not known")
        return f"{word}: " + "; ".join(bits) if bits else ""
    said_ = [x for x in ([] if first else [used(at0, r0, start, f"end of {start:%b}")]) + [used(at1, r1, end, end_word)] if x]
    if said_:
        lines += [""] + said_
    text = "\n".join(lines)
    if len(text) > PAGE_MAX:
        text = text[:PAGE_MAX - 12].rsplit("\n", 1)[0] + "\n(shortened)"
    return {"text": text, "key": key, "so_far": so_far, "first": first, "fp": fingerprint(recs, key),
            "unknown": "not known" in text or "can't be worked out" in text}  # a figure that could not be had


# ---- closing a month (the keeper's) ---------------------------------------------------------------------------
def can_close(key: str, today: date | None = None) -> str:
    """"" — the month can be closed; else why not."""
    t = today or date.today()
    if not ended(key, t):
        return f"{name(key)} hasn't ended — it can be looked at so far, not closed"
    return ""


def close(key: str, which: str | None = None) -> tuple[dict | None, str]:
    """✅ Month complete: the page as it stands kept with the time — (the entry, "") or (None, why). Closing twice does
    nothing (said). The page is made before the lock (the feed is asked); under it the file is read again."""
    if not on():
        return None, "the bank accounts are off (PORTFOLIO_MONEY)"
    no = can_close(key)
    if no:
        return None, no
    e = entry(key)
    if e is not None:
        return None, f"{name(key)} was closed already, on {_when(e.get('closed_at'))} — nothing changed"
    pg = page(key, which)
    if pg.get("unknown"):  # never kept with a figure that could not be had
        return None, "a price or a rate isn't known just now — nothing was closed; tap ✅ again when it is"

    def fn(d):
        if key in d["months"]:
            return None, f"{name(key)} was closed already, on {_when(d['months'][key].get('closed_at'))} — nothing changed"
        d["months"][key] = {"closed_at": now().isoformat(timespec="seconds"), "page": pg["text"], "fp": pg["fp"],
                            "first": bool(pg["first"]), "readings": [], "sent": []}
        return d["months"][key], ""
    return _change(fn)


def _when(iso) -> str:
    try:
        return pf._day(datetime.fromisoformat(str(iso)).date())
    except ValueError:
        return str(iso)


def view(key: str, which: str | None = None) -> str:
    """A closed month's page as kept — or, when a record changed it since, the page as it now stands with one line
    saying so; "" when the month isn't closed."""
    e = entry(key)
    if e is None:
        return ""
    try:
        fp = fingerprint(pf.load(which or pf.open_book())["records"], key)
    except pf.BookUnreadable:
        fp = e.get("fp")
    if fp == e.get("fp"):
        return e["page"]
    return f"(changed since it was closed on {_when(e.get('closed_at'))})\n" + page(key, which)["text"]


def readings(key: str) -> list[dict]:
    e = entry(key) or {}
    return [r for r in (e.get("readings") or []) if isinstance(r, dict) and r.get("text")]


def closed_said() -> str:
    """"closed: March 2026 (closed Apr 1, the reading ✓) · February 2026 (closed Mar 1)" — newest first; "" when
    none."""
    try:
        ms = load()["months"]
    except MonthsUnreadable as e:
        return f"({e})"
    out = [f"{name(k)} (closed {_when(v.get('closed_at'))}" + (", the reading ✓" if v.get("readings") else "") + ")"
           for k, v in sorted(ms.items(), reverse=True)]
    return ("closed: " + " · ".join(out)) if out else ""


# ---- the /trade counter (a number a day, nothing else) ------------------------------------------------------------
def count_open() -> None:
    """One more /trade opened today — in state.json, a number per day, no text. Only with a bank in the book; never
    written over a state that can't be read. Never raises."""
    try:
        if not on() or not pf.money_ids():
            return
        with pf._locked():
            if not pf.state_readable():
                return
            s = pf.state()
            c = s.get("trade_opens") if isinstance(s.get("trade_opens"), dict) else {}
            day = now().date().isoformat()
            c[day] = int(c.get(day) or 0) + 1 if isinstance(c.get(day), int) else 1
            cut = (now().date() - timedelta(days=OPENS_KEEP_DAYS)).isoformat()
            s["trade_opens"] = {k: v for k, v in sorted(c.items()) if k >= cut}
            pf._write("state.json", s)
    except Exception:  # noqa: BLE001
        pass


def opens(key: str) -> tuple[int | None, str]:
    """How many times the keeper opened /trade in a month, and from which day it was counted ("" — the whole month); (None,
    "") when nothing was counted in it."""
    c = pf.state().get("trade_opens")
    if not isinstance(c, dict):
        return None, ""
    a, b = bounds(key)
    days = sorted(k for k in c if isinstance(k, str) and a.isoformat() <= k <= b.isoformat())
    every = sorted(k for k in c if isinstance(k, str))
    if not days and not (every and every[0] <= b.isoformat()):
        return None, ""
    n = sum(int(c[k]) for k in days if isinstance(c[k], int))
    since = every[0] if every and every[0] > a.isoformat() else ""
    return n, since


# ---- the wake (the house's) ---------------------------------------------------------------------------------------
def _clock(knob: str) -> tuple[int, int] | None:
    raw = getattr(config, knob, None)
    m = _HHMM.fullmatch(raw) if isinstance(raw, str) else None
    return (int(m.group(1)), int(m.group(2))) if m else None


def set_knob() -> bool:
    """PORTFOLIO_MONTH_WAKE set at all (anything but ""/absent): "" — no monthly wake."""
    raw = getattr(config, "PORTFOLIO_MONTH_WAKE", "")
    return True if raw is None else str(raw).strip() != ""  # None is set — to something that isn't a time


def bad_knob() -> str:
    """The sentence when a month time isn't one ("" when all is well, or no wake is asked for): the monthly wake is
    off then."""
    if not set_knob():
        return ""
    for k in ("PORTFOLIO_MONTH_WAKE", "PORTFOLIO_MONTH_SEND", "PORTFOLIO_MONTH_UNTIL"):
        if _clock(k) is None:
            return f"{k} isn't a time — the monthly wake is off"
    if not (_clock("PORTFOLIO_MONTH_WAKE") < _clock("PORTFOLIO_MONTH_SEND") < _clock("PORTFOLIO_MONTH_UNTIL")):
        return "PORTFOLIO_MONTH_WAKE, _SEND and _UNTIL aren't in that order — the monthly wake is off"
    return ""


def wake_on() -> bool:
    return on() and set_knob() and not bad_knob()


def _at(day: date, knob: str) -> datetime:
    h, m = _clock(knob) or (23, 59)
    return datetime(day.year, day.month, day.day, h, m)


def _paused() -> bool:
    try:
        import bookdesk
        return bookdesk.paused()
    except Exception:  # noqa: BLE001
        return False


def _desk_first(t: datetime) -> bool:
    """A desk morning due now goes first: the month waits for it."""
    try:
        import bookdesk
        return bookdesk.on() and bookdesk.due(t)
    except Exception:  # noqa: BLE001
        return False


def _newest() -> tuple[str, dict] | None:
    try:
        ms = load()["months"]
    except MonthsUnreadable:
        return None
    if not ms:
        return None
    k = max(ms)
    return k, ms[k]


def due(at: datetime | None = None) -> str:
    """The month to wake the friend for now ("" — none): the newest closed month, closed on an earlier day, not woken for yet;
    inside the morning's window (PORTFOLIO_MONTH_WAKE until PORTFOLIO_MONTH_UNTIL); not paused, no guest seated, no desk
    morning due before it."""
    if not wake_on():
        return ""
    t = at or now()
    if not (_at(t.date(), "PORTFOLIO_MONTH_WAKE") <= t < _at(t.date(), "PORTFOLIO_MONTH_UNTIL")):
        return ""
    if _paused() or pf.guest_here():
        return ""
    got = _newest()
    if got is None:
        return ""
    k, e = got
    try:
        if datetime.fromisoformat(str(e.get("closed_at"))).date() >= t.date():
            return ""
    except ValueError:
        return ""
    if e.get("woke"):
        return ""
    tries = [x for x in (e.get("tries") or []) if isinstance(x, str)]
    if t.date().isoformat() in tries or len(tries) >= WAKE_TRIES or (tries and e.get("readings")):
        return ""  # tried this morning already; or tried enough; or a reading was filed since
    if _desk_first(t):
        return ""
    return k


WAKE_TRIES = 2  # a wake that failed is tried once more, on a later morning, while nothing was filed


def mark_tried(key: str, at: datetime | None = None) -> bool:
    """Before the wake: this morning's try kept — it is never started twice in one morning, nor in a loop."""
    t = at or now()

    def fn(d):
        e = d["months"].get(key)
        day = t.date().isoformat()
        if e is None or e.get("woke") or day in (e.get("tries") or []):
            return None, "already"
        e["tries"] = [x for x in (e.get("tries") or []) if isinstance(x, str)] + [day]
        return e, ""
    return _change(fn)[0] is not None


def mark_woke(key: str, at: datetime | None = None) -> bool:
    """After the wake ran to its end: done — no other."""
    t = at or now()

    def fn(d):
        e = d["months"].get(key)
        if e is None or e.get("woke"):
            return None, "already"
        e["woke"] = t.isoformat(timespec="seconds")
        return e, ""
    return _change(fn)[0] is not None


def _sent_page(e: dict) -> bool:
    return any(x.get("what") in ("page", "month") for x in (e.get("sent") or []))


def bell(key: str, at: datetime | None = None) -> str:
    """The words the friend reads at the monthly wake — the page exactly as kept."""
    t = at or now()
    e = entry(key) or {}
    try:
        cd = datetime.fromisoformat(str(e.get("closed_at"))).date()
        when = "yesterday" if cd == t.date() - timedelta(days=1) else f"on {pf._day(cd)}"
    except ValueError:
        when = "earlier"
    lines = [BELL["head"].format(month=f"{bounds(key)[0]:%B}", when=when), "", BELL["page"], str(e.get("page") or "")]
    n, since = opens(key)
    if n is not None:
        lines += ["", BELL["opens"].format(n=f"{n} time{'s' if n != 1 else ''}", month_name=f"{bounds(key)[0]:%B}",
                                           since=f" (counted from {pf._day(since)} — nothing was counted before)" if since
                                           else "")]
    past = []
    try:
        ms = load()["months"]
    except MonthsUnreadable:
        ms = {}
    for k in sorted(ms):
        if k < key and ms[k].get("readings"):
            past.append((k, ms[k]["readings"][-1]))
    past = past[-3:]
    lines += ["", BELL["past"]] + [f"{name(k)}: {r.get('text')}" for k, r in past] if past else ["", BELL["none_past"]]
    send = _at(t.date(), "PORTFOLIO_MONTH_SEND")
    lines += ["", BELL["ask"].format(when=BELL["when_after"].format(sent=_sent_at(e)) if _sent_page(e) else
                                     BELL["when_before"].format(send=f"{send:%H:%M}") if t < send else BELL["when_plain"])]
    return "\n".join(lines)


def _sent_at(e: dict) -> str:
    xs = [x for x in (e.get("sent") or []) if x.get("what") in ("page", "month")]
    return str(xs[0].get("at") or "") if xs else ""


# ---- the friend's reading ----------------------------------------------------------------------------------------------------
def file(text: str, month: str = "", at: datetime | None = None) -> str:
    """portfolio(action="month", text=…): the friend's reading of a closed month — the newest one, or month=. As the
    desk does, a second reading of a month is kept beside the first (nothing of theirs is rewritten), and goes to the
    keeper's phone too."""
    words = str(text or "").strip()
    if not words:
        return "(bad arguments: month needs text to file a reading — your reading, in your own words; nothing was filed)"
    t = at or now()
    bad = problem()
    if bad:
        return f"(refused: {bad} — nothing was filed)"
    ks = closed()
    if month:
        k = parse_key(month)
        if not k:
            return f"(bad arguments: month “{month}” isn't a month — write it like 2026-11; nothing was filed)"
        if k not in ks:
            return (f"(refused: {name(k)} isn't closed — your keeper closes a month on their phone (🗓 Month); nothing "
                    "was filed)")
    elif not ks:
        return "(refused: no month is closed yet — your keeper closes one on their phone (🗓 Month); nothing was filed)"
    else:
        k = ks[-1]
    e = entry(k) or {}
    import bookdesk
    found = bookdesk.figures(words, str(e.get("page") or ""))
    r = {"t": time.time(), "at": t.strftime("%H:%M"), "day": t.date().isoformat(), "text": words, "figures": found}

    def fn(d):
        m = d["months"].get(k)
        if m is None:
            return None, "(refused: that month isn't closed any more — nothing was filed)"
        rs = m.setdefault("readings", [])
        last = max((float(x.get("t") or 0) for x in rs), default=0.0)
        if r["t"] <= last:
            r["t"] = last + 0.001
        rs.append(r)
        return len(rs), ""
    n, no = _change(fn)
    if n is None:
        return no if no.startswith("(") else f"({no} — nothing was filed)"
    where = ("it goes to your keeper's phone now, after the page they have" if _sent_page(e)
             else "it goes to your keeper's phone with the month's page")
    head = (f"filed — your reading of {name(k)}; " if n == 1 else
            f"filed — a further reading of {name(k)}, kept beside the first; ")
    return head + where + (f"\n({bookdesk.figures_line(found)})" if found else "")


def friend_view(month: str = "") -> str:
    """portfolio(action="month") with no text: a closed month's page, the friend's reading of it, and the closed
    months."""
    bad = problem()
    if bad:
        return f"({bad})"
    ks = closed()
    if month:
        k = parse_key(month)
        if not k:
            return f"(bad arguments: month “{month}” isn't a month — write it like 2026-11; nothing was read)"
        if k not in ks:
            return (f"({name(k)} isn't closed — your keeper closes a month on their phone (🗓 Month))\n"
                    f"{closed_said()}").rstrip()
    elif not ks:
        return "(no month is closed yet — your keeper closes one on their phone (🗓 Month))"
    else:
        k = ks[-1]
    out = [f"{name(k)} — the month's page (the engine's):", view(k)]
    rs = readings(k)
    if rs:
        out += ["", "your reading" + (f" ({rs[-1].get('day')} {rs[-1].get('at')})" if rs[-1].get("at") else "") + ":",
                rs[-1]["text"]]
        if len(rs) > 1:
            out.append(f"({len(rs) - 1} earlier reading{'s' if len(rs) > 2 else ''} of this month kept too)")
    else:
        out += ["", "(no reading of yours for this month yet — file one with text)"]
    out += ["", closed_said()]
    return "\n".join(out)


# ---- the phone ------------------------------------------------------------------------------------------------------
READING = "— the reading —"  # under the page on the keeper's phone; a later one: "— the reading, 07:45 —"


def _reading_part(r: dict, late: bool) -> list[str]:
    head = f"— the reading, {r.get('at')} —" if late else READING
    out = [head] + (["(the page is in the month's message above)"] if late else []) + [str(r.get("text") or "")]
    if r.get("figures"):
        import bookdesk
        out.append(f"({bookdesk.figures_line(r['figures'])})")
    return out


def outbox(at: datetime | None = None) -> list[tuple[str, dict]]:
    """What the bridge sends now: [(text, mark)], each mark kept (after the send) by sent(). Nothing while paused or a
    guest is seated; nothing twice. A month's page goes with the friend's reading as soon as it is filed; with none
    filed, the page goes alone from PORTFOLIO_MONTH_SEND (until PORTFOLIO_MONTH_UNTIL) on a day after it was closed; a
    reading filed after that goes when filed."""
    if not on() or _paused() or pf.guest_here():
        return []
    t = at or now()
    try:
        ms = load()["months"]
    except MonthsUnreadable:
        return []
    out = []
    newest = max(ms) if ms else ""
    for k in sorted(ms):
        e = ms[k]
        head = HEAD.format(name=name(k))
        told = {x.get("reading_t") for x in (e.get("sent") or []) if x.get("reading_t") is not None}
        rs = [r for r in (e.get("readings") or []) if isinstance(r, dict) and r.get("text")]
        if not _sent_page(e):
            if rs:
                r = rs[-1]
                out.append(("\n".join([head, e["page"], ""] + _reading_part(r, False)),
                            {"what": "month", "month": k, "reading_t": r.get("t"), "also": [x.get("t") for x in rs]}))
                continue
            if k != newest or not wake_on():
                continue
            try:
                cd = datetime.fromisoformat(str(e.get("closed_at"))).date()
            except ValueError:
                continue
            if cd < t.date() and _at(t.date(), "PORTFOLIO_MONTH_SEND") <= t < _at(t.date(), "PORTFOLIO_MONTH_UNTIL"):
                out.append(("\n".join([head, e["page"], "", "(no reading yet — it follows when it is written)"]),
                            {"what": "page", "month": k}))
            continue
        also = {a for x in (e.get("sent") or []) for a in (x.get("also") or [])}
        for r in rs:
            if r.get("t") not in told and r.get("t") not in also:
                out.append(("\n".join([head] + _reading_part(r, True)), {"what": "reading", "month": k,
                                                                         "reading_t": r.get("t")}))
    return out


def _mark_key(mark: dict) -> str:
    return json.dumps(mark, sort_keys=True, ensure_ascii=False)


def parts_sent(mark: dict) -> set:
    e = entry(str(mark.get("month"))) or {}
    k = _mark_key(mark)
    return {int(x.get("i") or 0) for x in (e.get("parts") or []) if x.get("key") == k}


def part_sent(mark: dict, i: int) -> None:
    def fn(d):
        e = d["months"].get(str(mark.get("month")))
        if e is None:
            return None, "gone"
        e.setdefault("parts", []).append({"key": _mark_key(mark), "i": int(i)})
        return True, ""
    _change(fn)


def sent(mark: dict, at: datetime | None = None) -> None:
    t = at or now()

    def fn(d):
        e = d["months"].get(str(mark.get("month")))
        if e is None:
            return None, "gone"
        e.setdefault("sent", []).append(dict(mark, t=time.time(), at=t.strftime("%H:%M"), day=t.date().isoformat()))
        k = _mark_key(mark)
        e["parts"] = [x for x in (e.get("parts") or []) if x.get("key") != k]
        return True, ""
    _change(fn)
