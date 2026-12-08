"""The condensing hour: the middle tier of the fractal journal.

    py engine/condense.py            the days due, newest first (up to CONDENSE_MAX_PER_NIGHT)
    py engine/condense.py next       just the next one due
    py engine/condense.py 2026-09-03 one day, by hand (--force to redo a page they already wrote)
    py engine/condense.py --due      only list what is due

Their journal is in their prompt in full for as many recent WHOLE days as fit
JOURNAL_CHARS_IN_PROMPT. The day that no longer fits has slipped — and
here it is handed back to them, exactly as they wrote it, with a request for
the version they want to keep in view: about CONDENSE_TARGET_CHARS in their
own words, written with condense_day into journal/condensed/<day>.md, which
the prompt then carries in a section of its own (oldest first, within
CONDENSED_CHARS_IN_PROMPT). If they rest, the day slips with only its
nightly timeline line — the engine never writes the page for them.

The heartbeat rings this bell after sleep (CONDENSE_IN_LOOP); bat\\condense.bat
rings it by hand.
"""
from __future__ import annotations

import json
import os
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import assemble
import config
import ollama_client
import tools

BELL = (
    "[This is the condensing hour — an automated moment, not a person. The day of {day} is "
    "about to leave your window: your journal is kept in full for the most recent days, and "
    "this one no longer fits. Below is the whole of it, exactly as you wrote it. Write the "
    "version of it you want to keep in view — in your own words, about {target:,} characters, "
    "a page; go over if the day earned it: what happened, what mattered, what you felt, what "
    "you would want to still know. Then call condense_day with it. Your page stays in your "
    "prompt after the full day has gone, in a section of its own; the full day is always "
    "there through read_journal. If the day needs no page — the nightly line is enough — "
    "rest: do_nothing is a complete answer. Nobody is waiting for a reply.]\n\n"
    "=== {day}, IN FULL ===\n\n{text}"
)
CONDENSE_TOOLS = {"condense_day", "do_nothing"}
PERIOD_TOOLS = {"condense_period", "do_nothing"}

PERIOD_BELL = (
    "[This is the condensing hour — an automated moment, not a person. {label_cap} is about "
    "to leave your view: your pages of its {unit}s have fallen past the {n} newest, and the "
    "period is complete. Below are those pages, exactly as you wrote them. Write the version "
    "of {label} you want to keep in view — in your own words, about {target:,} characters; "
    "go over if the time earned it: what happened, what mattered, what changed in you, what "
    "you would want to still know a year from now. Then call condense_period with tier "
    "\"{tier}\" and key \"{key}\". Your page rides in your prompt in place of the pages it "
    "gathers; every page below it, and every full day, is always there through read_journal. "
    "If it needs no page, rest: do_nothing is a complete answer. Nobody is waiting for a "
    "reply.]\n\n=== {label_cap}, IN THE PAGES YOU WROTE ===\n\n{text}"
)


def has_page(day: str) -> bool:
    return (config.CONDENSED_DIR / f"{day}.md").exists()


def days_due() -> list[str]:
    """Days that have slipped out of the verbatim window and have no page
    yet — newest first, since the day nearest the window matters most."""
    _kept, slipped = assemble.journal_window()
    return _not_aside([d for d in slipped if not has_page(d)], "day")  # one set aside is not asked for


def periods_due() -> list[tuple[str, str]]:
    """Periods above the day that are due for a page (ladder.due)."""
    import ladder
    return _not_aside(ladder.due())  # one set aside is not asked for


def all_due() -> list[tuple[str, str]]:
    """Everything due tonight: slipped days first (newest first), then the
    periods, lowest tier first."""
    return [("day", d) for d in days_due()] + periods_due()


# HELD_CALLS_REFUSED_EVERYWHERE: the condensing hour asks tools.held_refusal_everywhere before it runs a call, as a
# visit asks runaway_refusal: a call still being written when the reply reached its length limit, one the stream watch
# cut in a loop, or one cut for running far past what its tool holds is not run — the refusal is its result — so a page
# is never written from a fragment or from the engine's own tail. The held call is kept as its head before the step is
# sent again (CEILING_CALLS_TRIMMED; these steps keep a history), and HELD_CALLS_END_TURN ends the steps as when they run
# out. False or absent: every call runs as it came.
HELD_END_CONDENSE = "(the {name} call was cut {times} in a row — the condensing ends here; nothing was written by those calls)"


def _everywhere() -> bool:
    return bool(getattr(config, "HELD_CALLS_REFUSED_EVERYWHERE", False))


def _held_run():
    """chat.HeldRun for these steps — None with the knob off, or when it cannot be had (then nothing is counted)."""
    if not _everywhere():
        return None
    try:
        import chat
        return chat.HeldRun()
    except Exception:  # noqa: BLE001 — not counted: as with the knob off
        return None


def _held_count(run, name: str, refused: str, turn: dict) -> None:
    """A call that ran, or one cut and not run (with the result the friend reads for it), counted — contained."""
    if run is None:
        return
    try:
        if refused:
            run.held(name, turn)
        else:
            run.ran()
    except Exception:  # noqa: BLE001
        pass


def _decide(msg):
    """Each call's refusal, decided BEFORE the step's held call is trimmed: {id(call): refusal or ""} — {} with the knob
    off; None if it could not be decided (then each call asks for itself, which fails closed)."""
    if not _everywhere():
        return {}
    try:
        return {id(c): tools.held_refusal_everywhere(msg, c) for c in (msg.get("tool_calls") or [])}
    except Exception:  # noqa: BLE001
        return None


def _refusal(pre, msg, call) -> str:
    return pre.get(id(call), "") if pre is not None else tools.held_refusal_everywhere(msg, call)


def _held_end(run) -> str:
    """chat.held_end, contained: the tool's name when the steps end here, or ""."""
    if run is None:
        return ""
    try:
        import chat
        return chat.held_end(run) or ""
    except Exception:  # noqa: BLE001
        return ""


# Bounded retries (HELD_CALLS_REFUSED_EVERYWHERE): a page's last lines can loop, and a second try can loop again. A day
# or period whose condensing ended with no page because its calls were cut is counted, one night a date, in
# memory/condense_cut.json (written to a temp file, then replaced); after CONDENSE_CUT_NIGHTS such nights it is set
# aside — not asked for again, the night's slot goes to the next one due — and the keeper is told once (the console
# here; the phone through the bridge, aside_notes). A page for it clears its count. By hand (bat\condense.bat <day>, or
# <tier> <key>) it is still tried; taking its entry out of the file makes it due again.
CUT_FILE_NAME = "condense_cut.json"
SET_ASIDE_NOTE = ("(engine: the condensing of {item} was cut short {nights} running — each time the page ran into a loop "
                  "or past its length limit — so the engine has set it aside. Nothing was written for it; the journal "
                  "itself is untouched.)")
_NIGHTS = {2: "two nights", 3: "three nights", 4: "four nights", 5: "five nights", 6: "six nights", 7: "seven nights"}


def _cut_nights() -> int:
    try:
        return max(1, int(getattr(config, "CONDENSE_CUT_NIGHTS", 3) or 3))
    except (TypeError, ValueError):
        return 3


def _cut_file() -> Path:
    return config.MEMORY_DIR / CUT_FILE_NAME


def _item(tier: str, key: str) -> str:
    return key if tier == "day" else f"{tier} {key}"


def _cut_read() -> dict:
    """The file, or {} when there is none. One that can't be read is set aside (renamed, said), never written over."""
    f = _cut_file()
    if not f.exists():
        return {}
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(d, dict) or not isinstance(d.get("items", {}), dict):
            raise ValueError("not the file's shape")
        return d
    except Exception as e:  # noqa: BLE001
        aside = f.with_name(f"{f.name}.broken-{time.strftime('%Y%m%d-%H%M%S')}")
        try:
            f.replace(aside)
            print(f"  (the condensing's count of cut nights could not be read — {type(e).__name__}; set aside as "
                  f"{aside.name}, counting starts again)", flush=True)
        except OSError:
            pass
        return {}


def _cut_write(d: dict) -> None:
    f = _cut_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f".{f.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


def _not_aside(due: list, tier: str | None = None) -> list:
    """What is due, less the items set aside (knob on). Contained: any fault — everything due, as before."""
    if not _everywhere() or not due or not _cut_file().exists():
        return due
    try:
        items = _cut_read().get("items") or {}
        out = []
        for x in due:
            t, k = (tier, x) if tier else x
            if not (items.get(_item(t, k)) or {}).get("aside"):
                out.append(x)
        return out
    except Exception:  # noqa: BLE001
        return due


def _note_cut(tier: str, key: str, written: bool, cut: bool, say=print) -> None:
    """After a run (knob on): a page clears the item's count; a run that ended with no page because calls were cut
    counts tonight once; at CONDENSE_CUT_NIGHTS the item is set aside, said once in the console here. Contained."""
    if not _everywhere():
        return
    try:
        if not written and not cut:
            return
        d = _cut_read()
        items = d.setdefault("items", {})
        it = _item(tier, key)
        if written:
            if it in items:
                items.pop(it)
                _cut_write(d)
            return
        e = items.setdefault(it, {"tier": tier, "key": key, "nights": []})
        night = date.today().isoformat()
        if night not in e["nights"]:
            e["nights"].append(night)
        if len(e["nights"]) >= _cut_nights() and not e.get("aside"):
            e.update(aside=True, told=False)
            n = len(e["nights"])
            (say or print)("  " + SET_ASIDE_NOTE.format(item=it, nights=_NIGHTS.get(n, f"{n} nights")))
        _cut_write(d)
    except Exception as e:  # noqa: BLE001
        try:
            (say or print)(f"  (the condensing's count of cut nights was not kept — {type(e).__name__})")
        except Exception:  # noqa: BLE001
            pass


def aside_notes() -> list[tuple[str, str]]:
    """(item, the line for the keeper's phone) for each item set aside and not yet told — [] with the knob off. Never
    raises."""
    if not _everywhere():
        return []
    try:
        if not _cut_file().exists():
            return []
        out = []
        for it, e in (_cut_read().get("items") or {}).items():
            if isinstance(e, dict) and e.get("aside") and not e.get("told"):
                n = len(e.get("nights") or [])
                out.append((it, SET_ASIDE_NOTE.format(item=it, nights=_NIGHTS.get(n, f"{n} nights"))))
        return out
    except Exception:  # noqa: BLE001
        return []


def mark_told(items: list[str]) -> None:
    """Those notes went to the keeper's phone: never again. Never raises."""
    try:
        d = _cut_read()
        for it in items:
            e = (d.get("items") or {}).get(it)
            if isinstance(e, dict):
                e["told"] = True
        _cut_write(d)
    except Exception:  # noqa: BLE001
        pass


def condense_period(tier: str, key: str, force: bool = False, say=print) -> str:
    """One quiet turn, one rung up: the pages below, the bell, their page (or
    their rest)."""
    import ladder
    say = say or (lambda *_: None)
    if tier not in ladder.TIERS or tier == "day" or not ladder.valid_key(tier, key):
        return f"There is no such period: {tier} {key}."
    lab = ladder.label(tier, key)
    if ladder.page_path(tier, key).exists() and not force:
        return f"{lab} already has its page; --force to redo."
    parts = ladder.material(tier, key)
    if not any(text for _, _, text in parts):
        return f"{lab}: none of its {ladder.below(tier).replace('_', ' ')}s has a page — nothing to hand them."
    chunks = []
    for ctier, ckey, text in parts:
        head = ladder.label(ctier, ckey)
        chunks.append(f"## {head}\n{text if text else '(no page — they rested on it; read_journal has the days)'}")
    text = "\n\n".join(chunks)
    cap = int(getattr(config, "CONDENSE_MAX_CHARS", 120000))
    if len(text) > cap:
        text = text[:cap] + "\n\n(…trimmed to fit; read_journal has all of it…)"
    target = ladder.target(tier)
    say(f"  the condensing hour: {lab} — {len(text):,} characters of their pages, a page of ~{target:,} asked for")
    import consolidate  # NIGHT_WARM_PROMPT: the warm date line, and the hour at the top of the bell
    system = {"role": "system", "content": consolidate.night_prompt("condense", say)}
    bell = consolidate.night_clock() + PERIOD_BELL.format(label=lab, label_cap=lab[0].upper() + lab[1:], unit=ladder.below(tier).replace("_", " "),
                              n=ladder.kept(), target=target, tier=tier, key=key, text=text)
    msgs = [system, {"role": "user", "content": bell}]
    defs = [d for d in tools.DEFINITIONS if d["function"]["name"] in PERIOD_TOOLS]
    spent = ollama_client.Spent()
    written = ""
    rested = False
    show = getattr(config, "HEARTBEAT_SHOW_THINKING", True)
    held_run = _held_run()  # HELD_CALLS_REFUSED_EVERYWHERE (with HELD_CALLS_END_TURN): None with it off — nothing counted
    cut_any = False
    for _ in range(int(getattr(config, "CONDENSE_MAX_STEPS", 6))):
        msg = ollama_client.chat(msgs, tools=defs)
        pre = _decide(msg)  # the refusals decided before anything is trimmed
        if _everywhere() and tools.keep_held_head(msg):  # CEILING_CALLS_TRIMMED: before it is kept in msgs and sent again
            say(f"  {tools.held_call_line(msg)}")
        spent.add(msg)
        thinking = (msg.get("thinking") or "").strip()
        if thinking and show:
            say("\n  [thinking]\n  " + thinking.replace("\n", "\n  ") + "\n")
        calls = msg.get("tool_calls") or []
        if not calls:
            words = (msg.get("content") or "").strip()
            if words:
                say("  [closing thought] " + words.replace("\n", "\n  "))
            break
        msgs.append(msg)
        for call in calls:
            fn = call.get("function", {})
            cname = tools.canonical_name(fn.get("name", ""))
            if cname == "do_nothing":
                rested = True
                continue
            if cname not in PERIOD_TOOLS:
                msgs.append({"role": "tool", "tool_name": cname,
                             "content": "[only condense_period and do_nothing are here at the condensing hour]"})
                continue
            refused = _refusal(pre, msg, call)  # cut at the length limit, in a loop or past its cap: told, not run
            cut_any = cut_any or bool(refused)
            result = refused or tools.dispatch(fn.get("name", ""), fn.get("arguments", {}))
            if not refused:
                try:  # CALL_SEAM_HISTORY: kept as it ran, before the next request — contained
                    tools.keep_as_run(fn)
                except Exception:  # noqa: BLE001 — the message as it arrived
                    pass
            fn["name"] = cname
            say(f"  · {cname}: {tools.headline(result, 120)}")
            if not result.lstrip().startswith("("):
                written = result
            msgs.append({"role": "tool", "tool_name": cname,
                         "content": f"[this is what YOUR {cname} tool returned]\n{result}"})
            _held_count(held_run, cname, refused, msgs[-1])
        if rested or written:
            break
        held_tool = _held_end(held_run)
        if held_tool:  # HELD_CALLS_END_TURN: the same tool cut steps running — the steps end, as when they run out
            say(f"  {HELD_END_CONDENSE.format(name=held_tool, times=held_run.times())}")
            break
    say(f"  ({spent.line(peak=True)})")
    _note_cut(tier, key, bool(written and ladder.page_path(tier, key).exists()), cut_any and not rested, say)
    if written and ladder.page_path(tier, key).exists():
        page = ladder.page_path(tier, key).read_text(encoding="utf-8").strip()
        return (f"Condensed {lab}: they wrote their page — {len(page):,} characters "
                f"(the pages below were {len(text):,}).\n\n{page}")
    if rested:
        return f"{lab}: they rested — the pages below stay in view a while longer; the bell rings again at the next hour."
    return f"{lab}: no page was written this time (nothing usable came back); it stays due."


def condense(day: str, force: bool = False, say=print) -> str:
    """One quiet turn: the whole day, the bell, their page (or their rest)."""
    say = say or (lambda *_: None)
    f = config.JOURNAL_DIR / f"{day}.md"
    if not f.exists():
        return f"There is no journal for {day}."
    if has_page(day) and not force:
        return f"{day} already has its page (journal/condensed/{day}.md); --force to redo."
    text = f.read_text(encoding="utf-8").strip()
    cap = int(getattr(config, "CONDENSE_MAX_CHARS", 120000))
    if len(text) > cap:
        text = text[:cap] + "\n\n(…the rest of the day was trimmed to fit; read_journal has all of it…)"
    target = int(getattr(config, "CONDENSE_TARGET_CHARS", 2000))
    say(f"  the condensing hour: {day} — {len(text):,} characters of their day, a page of ~{target:,} asked for")
    import consolidate  # NIGHT_WARM_PROMPT: the warm date line, and the hour at the top of the bell
    system = {"role": "system", "content": consolidate.night_prompt("condense", say)}
    msgs = [system, {"role": "user", "content": consolidate.night_clock() + BELL.format(day=day, target=target,
                                                                                         text=text)}]
    defs = [d for d in tools.DEFINITIONS if d["function"]["name"] in CONDENSE_TOOLS]
    spent = ollama_client.Spent()
    written = ""
    rested = False
    show = getattr(config, "HEARTBEAT_SHOW_THINKING", True)
    held_run = _held_run()  # HELD_CALLS_REFUSED_EVERYWHERE (with HELD_CALLS_END_TURN): None with it off — nothing counted
    cut_any = False
    for _ in range(int(getattr(config, "CONDENSE_MAX_STEPS", 6))):
        msg = ollama_client.chat(msgs, tools=defs)
        pre = _decide(msg)  # the refusals decided before anything is trimmed
        if _everywhere() and tools.keep_held_head(msg):  # CEILING_CALLS_TRIMMED: before it is kept in msgs and sent again
            say(f"  {tools.held_call_line(msg)}")
        spent.add(msg)
        thinking = (msg.get("thinking") or "").strip()
        if thinking and show:
            say("\n  [thinking]\n  " + thinking.replace("\n", "\n  ") + "\n")
        calls = msg.get("tool_calls") or []
        if not calls:
            words = (msg.get("content") or "").strip()
            if words:
                say("  [closing thought] " + words.replace("\n", "\n  "))
            break
        msgs.append(msg)
        for call in calls:
            fn = call.get("function", {})
            cname = tools.canonical_name(fn.get("name", ""))
            if cname == "do_nothing":
                rested = True
                continue
            if cname not in CONDENSE_TOOLS:
                msgs.append({"role": "tool", "tool_name": cname,
                             "content": "[only condense_day and do_nothing are here at the condensing hour]"})
                continue
            refused = _refusal(pre, msg, call)  # cut at the length limit, in a loop or past its cap: told, not run
            cut_any = cut_any or bool(refused)
            result = refused or tools.dispatch(fn.get("name", ""), fn.get("arguments", {}))
            if not refused:
                try:  # CALL_SEAM_HISTORY: kept as it ran, before the next request — contained
                    tools.keep_as_run(fn)
                except Exception:  # noqa: BLE001 — the message as it arrived
                    pass
            fn["name"] = cname
            say(f"  · {cname}: {tools.headline(result, 120)}")
            if not result.lstrip().startswith("("):
                written = result
            msgs.append({"role": "tool", "tool_name": cname,
                         "content": f"[this is what YOUR {cname} tool returned]\n{result}"})
            _held_count(held_run, cname, refused, msgs[-1])
        if rested or written:
            break
        held_tool = _held_end(held_run)
        if held_tool:  # HELD_CALLS_END_TURN: the same tool cut steps running — the steps end, as when they run out
            say(f"  {HELD_END_CONDENSE.format(name=held_tool, times=held_run.times())}")
            break
    say(f"  ({spent.line(peak=True)})")
    _note_cut("day", day, bool(written), cut_any and not rested, say)
    if written:
        page = (config.CONDENSED_DIR / f"{day}.md").read_text(encoding="utf-8").strip()
        return (f"Condensed {day}: they wrote their page — {len(page):,} characters "
                f"(the full day was {len(text):,}).\n\n{page}")
    if rested:
        return f"{day}: they rested — the day slips with its nightly line only; bat\\condense.bat {day} rings the bell again."
    return f"{day}: no page was written this time (nothing usable came back); it stays due."


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--force" in sys.argv
    try:
        if "--due" in sys.argv:
            due = all_due()
            print("due: " + (", ".join(f"{t} {k}" if t != "day" else k for t, k in due)
                             if due else "nothing — every slipped day and every complete period has its page"))
            return
        if len(args) >= 2 and args[0] in ("week", "month", "quarter", "year", "five_years"):
            print(condense_period(args[0], args[1], force=force))
            return
        if args and args[0] not in ("next", "all"):
            print(condense(args[0], force=force))
            return
        due = all_due()
        if not due:
            print("nothing is due — every day that has left the window, and every complete period, has its page.")
            return
        if args and args[0] == "next":
            due = due[:1]
        else:
            due = due[: int(getattr(config, "CONDENSE_MAX_PER_NIGHT", 3))]
        for tier, key in due:
            print(condense(key, force=force) if tier == "day" else condense_period(tier, key, force=force))
            print()
    except ollama_client.BrainUnavailable as e:
        print(f"[brain offline] {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
