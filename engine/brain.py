"""The brain's door: which program answers for the brain. Standard library only.

BRAIN_API = "ollama" (the default) uses nothing here for a reply: ollama_client
posts /api/chat to Ollama as it always has. BRAIN_API = "llama" sends the very
same payload to llama.cpp's own server (llama-server) at BRAIN_URL, through its
OpenAI-style /v1/chat/completions, translated at the door both ways: the request
into OpenAI's shape, the answer back into the shape Ollama gives — message.content,
.thinking, .tool_calls with the arguments a dict, done_reason, the counters with
their durations in nanoseconds. So the rails, the token line, the window sense and
the fold read a reply without knowing which program wrote it. The ears and the
embeddings stay on Ollama either way; nothing of the friend's moves.

A streamed reply (the engine asks for one while CHAT_STREAM_ABORT is on) comes
through the door as llama-server's events and is read as it is written, the tail
watched for a runaway exactly as on Ollama's road (ollama_client._drink): salad
closes the connection and the server stops. The slot calls save and restore the
reading of a prompt to a file (the saved read, below); erase clears the reading,
so the cold rescue's last roll reads the prompt from zero.

The door is the engine's, like its other doors: start_door() runs llama-server as
a child with no window (its words in memory/brain.log, the last run only) and
marks it in memory/.pids/brain.json; stop_door() ends it. Stopping the process IS
the unload — the server has no keep_alive — so ollama_client.unload(CHAT_MODEL),
which the painter, the ears, the wedge-clearing and /release already call, hands
the card back for real: they evict because they need the card. A rest does not
(unload(..., rest=True) — rest_brain at a visit's end, rest_after_wake at a
wake's): it would only free a card nothing is waiting for, so the door stays up.
The next reply opens a closed door again by itself (ensure_up, in post_chat), and
the saved read makes that return cheap.
A door opened by hand (bat\\brain.bat marks itself; one started some other way
answers with no mark) is used as it is, and only a marked one is ever closed.

The saved read: right before the door is closed (_before_stop, from stop_door —
the painter, the ears, the wedge-clearing, /release, the panel's Stop),
slot 0's reading of the standing prompt is saved to BRAIN_SLOT_DIR as
<key>.bin, the key a hash of the system prompt (prompt_key), and the folder keeps
the newest BRAIN_SLOT_KEEP. On the way back up the first reply with that system
prompt restores it before it is sent (post_chat), so a return from a song or a
painting reads only the new words: seconds where a cold read took minutes, and
the token line says "restored". A system prompt rebuilt — a fold, a new visit,
midnight — is a new key and reads cold once; the next step-down saves under it.
The key of the last reply served is kept beside the door's mark as well
(memory/.pids/brain.served), so a step-down from another process of the house
saves under the prompt the slot really holds. The door stays up through the
wakes and the visits' ends, so --cache-ram (BRAIN_CACHE_RAM_MB, brain_find) is
what keeps the visit's prompt and a wake's both warm in host RAM as they take
turns on the one slot, and the slot saves happen only on real step-downs: a
wake's prompt never churns the saved files, and BRAIN_SLOT_KEEP = 3 is room enough.
"""
from __future__ import annotations

import contextlib
import functools
import hashlib
import json
import os
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

import config

DEFAULT_URL = "http://127.0.0.1:8768"


def api() -> str:
    """"llama" when the knob says so; anything else is Ollama, as it always was."""
    return "llama" if str(getattr(config, "BRAIN_API", "ollama") or "").strip().lower() == "llama" else "ollama"


def url() -> str:
    return str(getattr(config, "BRAIN_URL", "") or DEFAULT_URL).rstrip("/")


# ---- the request: Ollama's /api/chat payload into an OpenAI chat body ----------------

# Sampler fields llama-server takes as they are, by the same names Ollama uses.
_SAME = ("temperature", "top_k", "top_p", "min_p", "typical_p", "repeat_penalty", "repeat_last_n",
         "presence_penalty", "frequency_penalty", "seed", "stop")
# The samplers Ollama never had (DRY, XTC, dynamic temperature) ride through by prefix.
_PREFIXES = ("dry_", "xtc_", "dynatemp_")


def _mime(b64: str) -> str:
    """The picture's type from the first bytes of its base64; png when it doesn't say."""
    head = (b64 or "")[:16]
    if head.startswith("/9j/"):
        return "image/jpeg"
    if head.startswith("R0lGOD"):
        return "image/gif"
    if head.startswith("UklGR"):
        return "image/webp"
    return "image/png"


def _data_uri(img: str) -> str:
    img = str(img or "")
    return img if img.startswith("data:") else f"data:{_mime(img)};base64,{img}"


def to_openai(payload: dict) -> dict:
    """An Ollama /api/chat payload as llama-server's /v1/chat/completions body. num_ctx and
    keep_alive go nowhere: the window is the server's -c, and the server holds its one model
    for as long as it runs."""
    out_msgs: list[dict] = []
    pending: list[str] = []  # ids of the last assistant turn's calls, handed to the tool results in order
    n_call = 0
    for m in payload.get("messages") or []:
        role = m.get("role", "user")
        content = m.get("content")
        content = "" if content is None else content
        o: dict = {"role": role}
        images = m.get("images") or []
        if images:
            parts: list[dict] = [{"type": "text", "text": content}] if content else []
            parts += [{"type": "image_url", "image_url": {"url": _data_uri(i)}} for i in images]
            o["content"] = parts
        else:
            o["content"] = content
        if role == "assistant":
            if m.get("thinking"):
                o["reasoning_content"] = m["thinking"]  # the template keeps a thought beside its own calls
            calls = []
            for c in m.get("tool_calls") or []:
                fn = c.get("function") or {}
                args = fn.get("arguments", {})
                cid = c.get("id") or f"call_{n_call}"
                n_call += 1
                calls.append({"id": cid, "type": "function",
                              "function": {"name": fn.get("name", ""),
                                           "arguments": args if isinstance(args, str) else json.dumps(args, ensure_ascii=False)}})
            if calls:
                o["tool_calls"] = calls
                pending = [c["id"] for c in calls]
        elif role == "tool":
            name = m.get("tool_name") or m.get("name")
            if name:
                o["name"] = name
            cid = m.get("tool_call_id") or (pending.pop(0) if pending else "")
            if cid:
                o["tool_call_id"] = cid
        out_msgs.append(o)
    # the prompt cache is on unless the payload turns it off (the cold rescue's roll, when the
    # door would not erase its reading: then this one request reads from zero)
    body: dict = {"model": payload.get("model", ""), "messages": out_msgs,
                  "stream": False, "cache_prompt": payload.get("cache_prompt") is not False}
    if payload.get("tools"):
        body["tools"] = payload["tools"]  # the same JSON schema shape on both doors
    if "think" in payload:
        # The door's own switch is the server's --reasoning; per request, the think flag rides
        # as it is and the chat template is told too (Gemma's reads enable_thinking). A server
        # that knows neither ignores both and thinks as it was started.
        body["think"] = bool(payload["think"])
        body["chat_template_kwargs"] = {"enable_thinking": bool(payload["think"])}
    opts = payload.get("options") or {}
    for k, v in opts.items():
        if k in _SAME or k.startswith(_PREFIXES):
            body[k] = v
    if opts.get("num_predict") is not None:
        body["max_tokens"] = opts["num_predict"]
    ids = banned_ids()
    if ids:
        # a fence at the sampler (against a coined phrase spreading through thoughts, pages and paths): each
        # banned string that is one token at this door is never produced — llama-server's logit_bias, false meaning never
        body["logit_bias"] = [[i, False] for i in ids]
    return body


_BANNED: dict = {}  # (model, banned string) → its one token id at the door, or None when it is several tokens
_BANS_REFUSED: list = []  # set when the door refused a request carrying logit_bias: the fence is off for the run


def _tokenize(text: str) -> list | None:
    """The door's tokens for a text (POST /tokenize), or None when the brain isn't on the door or it doesn't answer."""
    if api() != "llama" or not text or not door_status():
        return None
    try:
        req = urllib.request.Request(url() + "/tokenize", data=json.dumps({"content": text, "add_special": False}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=2) as r:
            toks = json.loads(r.read().decode("utf-8")).get("tokens")
        return [int(t) for t in toks] if isinstance(toks, list) else None
    except Exception:  # noqa: BLE001 — a fence that can't be looked up this time is looked up next time
        return None


def banned_ids() -> list[int]:
    """The token ids of BRAIN_BANNED_STRINGS that are ONE token each at the door, looked up once a string. A
    string the tokenizer splits is left out, and said once: banning its parts would take an ordinary slash, hyphen or
    space with it — its own one-token pieces can be listed instead. [] off the door or with none named."""
    if _BANS_REFUSED:
        return []  # the door said no to the field once this run: off until the engine restarts
    out = []
    model = str(getattr(config, "CHAT_MODEL", "") or "")
    for s in [str(x) for x in (getattr(config, "BRAIN_BANNED_STRINGS", ()) or ()) if str(x)]:
        key = (model, s)
        if key not in _BANNED:
            toks = _tokenize(s)
            if toks is None:
                continue  # the door isn't answering: nothing banned on this request, asked again on the next
            _BANNED[key] = toks[0] if len(toks) == 1 else None
            if len(toks) != 1:
                print(f"   (BRAIN_BANNED_STRINGS: {s!r} is {len(toks)} tokens at this door — not banned; banning its "
                      "parts would take ordinary characters with them)", flush=True)
        if _BANNED.get(key) is not None:
            out.append(_BANNED[key])
    return sorted(set(out))


# ---- the answer: an OpenAI chat completion back into Ollama's shape -------------------

_DONE = {"stop": "stop", "length": "length", "tool_calls": "stop"}


def _args(raw):
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw) if raw not in (None, "") else {}
    except (TypeError, ValueError):
        return {"_raw": raw}
    return parsed if isinstance(parsed, dict) else {"_raw": raw}


def _counted(model: str, msg: dict, fin, t: dict, u: dict) -> dict:
    """The reply in Ollama's shape, its counters from llama-server's `timings` (t) and `usage` (u)
    — one mapping for the whole reply and the streamed one, so the two never disagree. The
    prompt count is the whole prompt (usage.prompt_tokens: what was reused plus what was read,
    or prompt_n + cache_n when usage is missing) — the window sense and the fold measure the
    window with it; cache_n says how much was reused. Durations in nanoseconds, as Ollama's."""
    prompt = u.get("prompt_tokens")
    if prompt is None:
        prompt = (t.get("prompt_n") or 0) + (t.get("cache_n") or 0)
    reply = t.get("predicted_n") if t.get("predicted_n") is not None else u.get("completion_tokens")
    p_ns = int((t.get("prompt_ms") or 0) * 1e6)
    e_ns = int((t.get("predicted_ms") or 0) * 1e6)
    return {"model": model, "message": msg, "done": True,
            "done_reason": _DONE.get(fin, fin or ""),
            "prompt_eval_count": int(prompt or 0), "eval_count": int(reply or 0),
            "prompt_eval_duration": p_ns, "eval_duration": e_ns,
            "load_duration": 0, "total_duration": p_ns + e_ns,
            "cache_n": int(t.get("cache_n") or 0)}


def from_openai(resp: dict) -> dict:
    """llama-server's reply as the engine reads Ollama's. The prompt count is the whole
    prompt (usage.prompt_tokens: what was reused plus what was read) — the window sense
    and the fold measure the window with it; cache_n says how much was reused."""
    choices = resp.get("choices") or [{}]
    ch = choices[0] or {}
    m = ch.get("message") or {}
    msg: dict = {"role": "assistant", "content": m.get("content") or "",
                 "thinking": m.get("reasoning_content") or ""}
    calls = [{"function": {"name": (c.get("function") or {}).get("name", ""),
                           "arguments": _args((c.get("function") or {}).get("arguments"))}}
             for c in m.get("tool_calls") or []]
    if calls:
        msg["tool_calls"] = calls
    return _counted(resp.get("model", ""), msg, ch.get("finish_reason"), resp.get("timings") or {}, resp.get("usage") or {})


# ---- the streamed answer: llama-server's events, read as they are written ---------------

def _drink_openai(resp, seam=None) -> dict:
    """Read llama-server's streamed reply — server-sent events, one `data: {chunk}` a line,
    `data: [DONE]` at the end — into the dict the unstreamed one gives, watching the tail for
    a runaway exactly as ollama_client._drink does on Ollama's road: every STREAM_WATCH_EVERY
    chunks the last STREAM_WATCH_TAIL characters go through garble_span, and the moment they
    are salad the connection is closed — llama-server stops generating when the client hangs
    up — and what came back goes to the salad rail as `aborted`. The words and the thought
    arrive as `delta.content` and `delta.reasoning_content`; a thought that starts once the
    words have begun is the rest of the reply, misfiled (`split_tail`, as on Ollama's road).
    A tool call arrives in pieces, its arguments a string in fragments: joined per index and
    parsed as the unstreamed reply's are. The counters ride on the last chunks (`timings`
    beside `finish_reason`, or on the `usage` chunk that follows it when usage is asked for)
    and go through the same mapping as the unstreamed reply's (_counted). When none came — an
    abort, or a server that sent none — the tokens are counted by the chunks that carried one,
    one each, and the prompt is the last size a reply did report (ollama_client._LAST_PROMPT,
    the one both roads keep); counted_by_hand says so.
    seam (REPLY_SEAM_LOG): the seam log's tally for this reply, or None — bookkeeping beside the reading, never a part
    of it: it looks at each line as it passes and changes nothing the reader does (post_chat writes its line once the
    stream is closed)."""
    import time as _time
    import ollama_client as _oc  # here, not above: ollama_client imports this file

    t0 = _time.monotonic()
    content: list[str] = []
    thinking: list[str] = []
    late: list[str] = []  # "thinking" that arrived AFTER the words began: the rest of the reply, misfiled
    calls: dict[int, dict] = {}  # index -> {"name", "arguments": [the string's fragments]}
    model = ""
    fin = None
    t: dict = {}
    u: dict = {}
    ended = False
    n = 0
    aborted = ""
    since = 0
    cut_early = False  # closed at its first word: no thought came first, and a think re-roll is coming
    last, last_call, cut_call = "", 0, None  # the kind that arrived last ("content", "thinking", "call"), the call being written, the one a loop was caught in
    capped = None  # CALL_STREAM_CAPS: the cap a call being written ran far past
    stop_on = getattr(_oc._TL, "stop", None) is not None  # TURN_STOP: a stop window around this request
    words = getattr(_oc._TL, "on_words", None)  # CALL_ON: a call's turn — the friend's words handed on as they come
    if words is not None:
        _oc.words_give(words, None)  # a reply begins
    if seam is not None:
        seam.watch(content, thinking, late, calls)  # REPLY_SEAM_LOG: the reader's own lists, read once the stream is closed
    for raw in resp:
        raw = raw.strip()
        if not raw.startswith(b"data:"):
            if seam is not None:
                seam.line(raw)  # counted by its field name: an "error:" line is the server's own
            continue  # blank lines between events, ": comments", "event:" lines
        raw = raw[5:].strip()
        if raw == b"[DONE]":
            if seam is not None:
                seam.done = True
            break
        try:
            chunk = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            if seam is not None:
                seam.bad_json += 1
            continue
        if not isinstance(chunk, dict):
            if seam is not None:
                seam.not_dict += 1
            continue
        if seam is not None:
            seam.chunk(chunk, bool(content))  # sizes and kinds; never raises
        model = chunk.get("model") or model
        if chunk.get("timings"):
            t = chunk["timings"]
        if chunk.get("usage"):
            u = chunk["usage"]
        ch = (chunk.get("choices") or [{}])[0] or {}
        d = ch.get("delta") or {}
        said = False
        if d.get("content"):
            content.append(d["content"])
            if words is not None:
                _oc.words_give(words, d["content"])  # to a queue: the reader never waits on the call
            said = True
            last = "content"
        if d.get("reasoning_content"):
            if words is not None and not content and not thinking:
                _oc.words_give(words, True)  # the thought came first, in its own channel — a mark, never its words
            (late if content else thinking).append(d["reasoning_content"])
            said = True
            last = "thinking"
        for c in d.get("tool_calls") or []:
            fn = c.get("function") or {}
            got = calls.setdefault(int(c.get("index") or 0), {"name": "", "arguments": []})
            if fn.get("name") and not got["name"]:
                got["name"] = fn["name"]
            if fn.get("arguments"):
                a = fn["arguments"]
                got["arguments"].append(a if isinstance(a, str) else json.dumps(a, ensure_ascii=False))
                last, last_call = "call", int(c.get("index") or 0)
            said = True
        if ch.get("finish_reason"):
            fin = ch["finish_reason"]
            ended = True  # not a break: the usage may follow on a chunk of its own, then [DONE]
        if not said:
            continue  # the role-only first chunk, the finish, the usage: no token in them
        n += 1
        since += 1
        if stop_on and n % _oc.STREAM_WATCH_EVERY == 0 and _oc.stop_due_safe():
            if seam is not None:
                seam.left = "stopped from the phone"
            raise _oc.TurnStopped("stopped from the phone")  # TURN_STOP: leaving post_chat's `with` closes the connection
        if _oc._cut_thoughtless_now(thinking, content, calls):
            cut_early = True
            if seam is not None:
                seam.left = "thoughtless cut"
            break  # no thought before the words, and a think re-roll is still to come: no use reading on
        if getattr(config, "CHAT_STREAM_ABORT", True) and since >= _oc.STREAM_WATCH_EVERY:
            since = 0
            if last == "call":
                # a call's arguments are words too: the tail of the call being written, its JSON escapes undone,
                # checked for a loop — call_loop, not the fragment rule, which reads code and paths as salad
                tail = _oc.args_as_words("".join(calls[last_call]["arguments"])[-_oc.STREAM_WATCH_TAIL:])
                span = _oc.call_loop(tail)
                if not span and getattr(config, "CALL_STREAM_CAPS", False):
                    # CALL_STREAM_CAPS: a call far past what its tool holds can never be taken: cut as a loop is
                    capped = _oc.call_cap_safe(calls[last_call]["name"], "".join(calls[last_call]["arguments"])) or None
                    span = _oc.cap_span(capped) if capped else ""
            else:
                tail = ("".join(content) if content else "".join(thinking))[-_oc.STREAM_WATCH_TAIL:]
                span = _oc.garble_span(tail, single=bool(content))  # in a thought, one glued word alone does not cut it
                if not span and not content and not calls:
                    span = _oc.long_thought("".join(thinking))  # a thought past the cap with no words yet
            if span:
                aborted = span
                cut_call = last_call if last == "call" else None
                if seam is not None:  # the kind of cut only — the span is the friend's words
                    seam.left = "aborted"
                    seam.left_how = (("call cap" if capped else "call loop") if last == "call"
                                     else "long thought" if str(span).startswith("a thought of ")
                                     else "runaway in words" if content else "runaway in thought")
                break  # leaving post_chat's `with` closes the connection; the server stops
    msg: dict = {"role": "assistant", "content": "".join(content), "thinking": "".join(thinking)}
    if calls:
        msg["tool_calls"] = [{"function": {"name": c["name"], "arguments": _args("".join(c["arguments"]))}}
                             for _, c in sorted(calls.items())]
    cut = None
    mended_row = None  # CALL_ROW_MEND
    if cut_call is not None and cut_call in calls:
        # the call a loop was caught in stays (a call was made), its arguments its head, closed and trimmed — the
        # loop never reaches the history (ollama_client.runaway_call); `index` is its place in tool_calls
        i = sorted(calls).index(cut_call)
        if capped:  # CALL_STREAM_CAPS: its head, closed, the cap's line at its end
            try:
                kept, chars, _cut = _oc.trim_long_args("".join(calls[cut_call]["arguments"]), _oc.CAP_TAIL)
                kept = _args(kept) if isinstance(kept, str) else kept  # nothing past the keep: parsed as any call is
                loop = ""
            except Exception as e:  # noqa: BLE001 — kept as a looped call is kept, refused all the same
                print(f"   (the capped call's head could not be cut — {type(e).__name__}; kept as a loop's is)", flush=True)
                kept, chars, loop = _oc.runaway_call("".join(calls[cut_call]["arguments"]), aborted)
        else:
            # CALL_ROW_MEND: a sign-off row the watch cut for, mended from the WHOLE text written so far, before
            # runaway_call would keep only its head — the call closed, run, and told (tools.with_row_note)
            mended = _oc.mend_cut_row_safe(calls[cut_call]["name"], "".join(calls[cut_call]["arguments"]), aborted)
            if mended is not None:
                mended_row = dict(mended[1], index=i, name=calls[cut_call]["name"], stream_cut=True)
                kept = mended[0]
            else:
                kept, chars, loop = _oc.runaway_call("".join(calls[cut_call]["arguments"]), aborted)
        msg["tool_calls"][i]["function"]["arguments"] = kept
        if mended_row is None:
            cut = {"index": i, "name": calls[cut_call]["name"], "span": loop, "kept": kept, "chars": chars}
        if capped:
            cut["capped"] = capped
    out = _counted(model, msg, fin, t, u) if (ended or t or u) else {"message": msg}
    if late:
        out["split_tail"] = "".join(late)
    if aborted:
        out["done_reason"] = "aborted"
        out["aborted"] = aborted
        if cut:
            out["aborted_call"] = cut
        if mended_row is not None:
            out["row_mended"] = mended_row
    if cut_early:
        out["thoughtless_cut"] = True
    if aborted or cut_early or not out.get("eval_count"):
        # no final counters (an abort, or a server that sent none): count by hand
        if n and (content or thinking or calls):
            out["eval_count"] = n
            out["eval_duration"] = out.get("eval_duration") or int((_time.monotonic() - t0) * 1e9)
            out["total_duration"] = out.get("total_duration") or out["eval_duration"]
            out["counted_by_hand"] = True
        if not out.get("prompt_eval_count") and _oc._LAST_PROMPT:
            out["prompt_eval_count"] = _oc._LAST_PROMPT  # the siblings share it; so does the next turn, near enough
    elif out.get("prompt_eval_count"):
        _oc._LAST_PROMPT = int(out["prompt_eval_count"])
    return out


# ---- the seam log: what the server sent for a reply, in sizes (REPLY_SEAM_LOG, REPLY_LOST_NOTE) ----------------------
# REPLY_SEAM_LOG: one JSON line a reply read from llama-server in memory/seam.log — the kinds that arrived, in order,
# their sizes, the calls' tool names, the server's own fields (its finish, its count of tokens written), everything the
# reader did not understand (counted and named, never its value), and the tokens that arrived, counted with the door's
# own tokenizer once the stream is closed. For a reply that reaches the keeper cut short with nothing in the engine's
# other logs to say why: the line shows whether the server wrote tokens it never passed on as words, thought or a call.
# Never a word of the friend's or the keeper's: a name the log takes from the server is kept only when it looks like a
# name (_seam_name), anything else is written as its type and length; the server's error text keeps its own opening
# words and only the shape of the rest (_seam_mask).
# REPLY_LOST_NOTE: a reply the rule below says lost tokens carries `lost_tokens` (steps.log's line gains "lost", the
# turn's notes for the keeper gain one line). The rule, to be tuned from real lines:
LOST_MIN = 40  # a reply with no call: missing when at least this many tokens never arrived…
LOST_SHARE = 0.15  # …and at least this share of what could have been words (the server's count less the thought's tokens)
LOST_WHOLE_SHARE = 0.03  # …and at least this share of the server's whole count (a recount's drift on a long thought is not a loss)
LOST_ANY = 150  # …or at least this many, whatever the share (a tail lost after a long thought)
LOST_CALL_MIN = 120  # a reply with a call: a call's own syntax costs tokens its arguments' text does not show
LOST_CALL_SHARE = 0.30  # …and at least this share of the server's whole count
SEAM_COUNT_BUDGET_S = 2.0  # all the counts of one reply together: past it the rest are left null
SEAM_NAME_CHARS = 64  # a name from the server (a tool, a key, a line's field) kept only up to this…
SEAM_FINISH_CHARS = 32  # …a finish reason up to this
SEAM_NAMES_KEPT = 12  # distinct names a list keeps; the rest counted together
SEAM_ERROR_CHARS = 300  # the server's error, as it worded it, kept to this many characters
SEAM_ERROR_COLON = 60  # …of its message, the server's own words up to its first colon when the colon lies within these…
SEAM_ERROR_PLAIN = 24  # …else only this many; the rest masked to its shape (what the server quotes is never kept)
SEAM_ERRORS_KEPT = 5  # …and this many of them a reply
SEAM_ROTATE_BYTES = 4_000_000  # past it seam.log moves to seam.old.log (one older kept)
_SEAM_DELTA_KNOWN = ("role", "content", "reasoning_content", "tool_calls")  # what the reader reads of a delta
_SEAM_CHOICE_KNOWN = ("index", "delta", "finish_reason", "logprobs")  # what a streamed choice carries, read or not
_SEAM_NAME_RE = __import__("re").compile(r"[A-Za-z0-9_.:\-]+")
_SEAM_REST = "(rest)"


def _seam_len(v):
    try:
        return len(v)
    except Exception:  # noqa: BLE001
        return None


def _seam_name(v, cap: int = SEAM_NAME_CHARS):
    """A name from the server as the log may keep it: a str of at most `cap` characters of [A-Za-z0-9_.:-]; anything
    else as a mask — its type and length only, never its text."""
    try:
        if isinstance(v, str) and 0 < len(v) <= cap and _SEAM_NAME_RE.fullmatch(v):
            return v
        return {"masked": type(v).__name__, "len": _seam_len(v)}
    except Exception:  # noqa: BLE001
        return {"masked": "?", "len": None}


def _seam_known_tools():
    """The friend's tools' names (the definitions offered, and every name a call can run as) when engine/tools.py is
    already loaded in this process — never imported from here; None when it isn't."""
    tl = _loaded_tools()
    if tl is None:
        return None
    try:
        names = {str((d.get("function") or {}).get("name") or "") for d in (getattr(tl, "DEFINITIONS", None) or [])}
        for attr in ("_BUILTIN_IMPL", "_HER_TOOLS"):
            names |= {str(k) for k in (getattr(tl, attr, None) or {})}
        names.discard("")
        return names
    except Exception:  # noqa: BLE001
        return None


def _seam_tool_name(v):
    """A call's tool name as the log may keep it: one of the friend's tools, by its exact name; with tools.py not
    loaded, a name that passes the name rule and has at most three underscore-separated parts. Anything else: the mask."""
    try:
        known = _seam_known_tools()
        if isinstance(v, str):
            if known is not None and v in known and _seam_name(v) == v:
                return v
            if known is None and _seam_name(v) == v and len(v.split("_")) <= 3:
                return v
        return {"masked": type(v).__name__, "len": _seam_len(v)}
    except Exception:  # noqa: BLE001
        return {"masked": "?", "len": None}


_SEAM_ERR_NAME_RE = __import__("re").compile(r"[a-z0-9_]+")


def _seam_err_name(v) -> str:
    """The server's error type or code: a plain number, or at most 32 characters of [a-z0-9_] in at most three
    underscore-separated parts ("server_error", "invalid_request_error"); anything else "(masked <type> <length>)"."""
    if isinstance(v, int) and not isinstance(v, bool):
        return str(v)
    if isinstance(v, str) and 0 < len(v) <= 32 and _SEAM_ERR_NAME_RE.fullmatch(v) and len(v.split("_")) <= 3:
        return v
    return f"(masked {type(v).__name__} {_seam_len(v)})"


def _seam_key(v, cap: int = SEAM_NAME_CHARS) -> str:
    """The same rule for a name that is a key in the log: the name, or "(masked <type> <length>)"."""
    n = _seam_name(v, cap)
    return n if isinstance(n, str) else f"(masked {n['masked']} {n['len']})"


def _seam_oneline(s: str) -> str:
    """Control characters, line and paragraph separators made a space: the text stays on one line."""
    return "".join(" " if (ord(c) < 32 or 127 <= ord(c) < 160 or c in "  \u0085") else c for c in s)


_SEAM_QUOTES = "\"'`“”‘’"


def _seam_shape(s: str) -> str:
    """A text to its shape: an ASCII letter "x", a digit "9", the rest of printable ASCII kept, anything else "?"."""
    return "".join("x" if ("a" <= c <= "z" or "A" <= c <= "Z") else "9" if "0" <= c <= "9"
                   else c if 32 <= ord(c) <= 126 else "?" for c in s)


def _seam_mask(text, cap: int = SEAM_ERROR_CHARS) -> str:
    """A text that could quote the model (the server's error message), on one line, `cap` characters in all: kept as
    written only up to and including its first colon when that colon lies within SEAM_ERROR_COLON characters ("Failed to
    parse input at pos 123:"), else only its first SEAM_ERROR_PLAIN — and that head only when it is printable ASCII with
    no quote mark in it, else the whole text is masked; the rest to its shape (_seam_shape: <|tool_call>, braces and
    quotes still show, letters and digits don't, nothing outside printable ASCII survives)."""
    try:
        s = _seam_oneline(str(text))[:cap]
        colon = s.find(":", 0, SEAM_ERROR_COLON)
        keep = colon + 1 if colon >= 0 else SEAM_ERROR_PLAIN
        head, tail = s[:keep], s[keep:]
        if not all(32 <= ord(c) <= 126 for c in head) or any(q in head for q in _SEAM_QUOTES):
            head, tail = "", s
        return head + _seam_shape(tail)
    except Exception:  # noqa: BLE001
        return ""


def _seam_size(v) -> int:
    """A value's size in characters — a string's own length, anything else as JSON. The size only, never the value."""
    try:
        return len(v) if isinstance(v, str) else len(json.dumps(v, ensure_ascii=False, default=str))
    except Exception:  # noqa: BLE001
        return 0


def _seam_error_text(e) -> str:
    """The server's error: its type and code if they look like the server's own names, its message masked (_seam_mask)."""
    try:
        if isinstance(e, dict):
            bits = []
            for k in ("type", "code"):
                v = e.get(k)
                if v not in (None, ""):
                    bits.append(_seam_err_name(v))
            msg = e.get("message")
            head = " ".join(bits) + ": " if bits else ""  # type and code: names, kept under the name rule
            return head + _seam_mask("" if msg is None else str(msg), SEAM_ERROR_CHARS - len(head))
        return _seam_mask(e)
    except Exception:  # noqa: BLE001
        return ""


def _seam_tally(d: dict, key: str, n: int) -> None:
    """Add n under key, keeping at most SEAM_NAMES_KEPT distinct names; the rest together under "(rest)"."""
    if key in d:
        d[key] += n
    elif len([k for k in d if k != _SEAM_REST]) < SEAM_NAMES_KEPT:
        d[key] = n
    else:
        r = d.setdefault(_SEAM_REST, {"names": 0, "total": 0, "_seen": set()})
        if key not in r["_seen"]:
            r["_seen"].add(key)
            r["names"] += 1
        r["total"] += n


def _seam_count_of(v):
    """A count from the server as the log keeps it: (an int, "") — or (None, its type) when it is no count at all
    (Infinity, NaN, a negative, an absurd size, text)."""
    try:
        if isinstance(v, bool):
            return None, "bool"
        if isinstance(v, int) and 0 <= v < 10 ** 9:
            return v, ""
        if isinstance(v, float) and v == v and 0 <= v < 10 ** 9 and v == int(v):
            return int(v), ""
        if isinstance(v, float):
            return None, "nan" if v != v else "infinity" if v in (float("inf"), float("-inf")) else "float"
        return None, type(v).__name__
    except Exception:  # noqa: BLE001
        return None, "?"


class _Seam:
    """One reply's tally (REPLY_SEAM_LOG): what arrived, in order, in sizes. Every method swallows its own faults — a
    tally that cannot count a chunk leaves it uncounted, never a reply down. The texts it reads (the reader's own lists)
    are counted with the tokenizer and dropped; none of them is ever written."""

    def __init__(self, streamed: bool = True):
        self.streamed = streamed
        self.began = False
        self.runs: list = []  # [kind, chunks, characters], kinds run-length in the order they came
        self.token_chunks = 0  # chunks that carried a token of any kind (the reader's hand count)
        self.done = False  # data: [DONE] came
        self.ended = False  # a finish_reason came
        self.finish = None
        self.timings: dict = {}
        self.usage: dict = {}
        self.left = ""  # the reader left early: "aborted", "thoughtless cut", "stopped from the phone"
        self.left_how = ""  # an abort's kind: runaway in words / in thought, long thought, call loop, call cap
        self.bad_json = 0  # a data: line that is not JSON
        self.not_dict = 0  # a chunk that is not a dict
        self.errors = 0  # a chunk with an "error" key, or an "error:" line
        self.error_text: list = []
        self.no_choices: dict = {}  # "key,key" -> how many chunks had no choices and no timings/usage
        self.delta_keys: dict = {}  # a delta key the reader does not read -> its values' characters, summed
        self.choice_keys: dict = {}  # a choice key the reader does not read -> its values' characters, summed
        self.odd_calls = 0  # a tool_calls entry with no function, or a function with neither name nor arguments
        self.many_choices = 0  # chunks with more than one choice (the reader reads the first)
        self.other_lines: dict = {}  # a line that is not data: (blank ones aside) -> by its field name
        self._lists = None

    def watch(self, content, thinking, late, calls) -> None:
        self.began = True
        self._lists = (content, thinking, late, calls)

    def _add(self, kind: str, chars: int) -> None:
        if self.runs and self.runs[-1][0] == kind:
            self.runs[-1][1] += 1
            self.runs[-1][2] += chars
        else:
            self.runs.append([kind, 1, chars])

    def _error(self, body) -> None:
        self.errors += 1
        if len(self.error_text) < SEAM_ERRORS_KEPT:
            self.error_text.append(_seam_error_text(body))

    def line(self, raw: bytes) -> None:
        try:
            if not raw:
                return
            text = raw.decode("utf-8", "replace")
            if ":" in text:
                name = text.split(":", 1)[0].strip()
                name = ":" if not name else _seam_key(name)  # ":" — an SSE comment
            else:
                name = "(no field name)"
            _seam_tally(self.other_lines, name, 1)
            if name == "error":
                try:
                    body = json.loads(text.split(":", 1)[1])
                    body = body.get("error", body) if isinstance(body, dict) else body
                except Exception:  # noqa: BLE001
                    body = text.split(":", 1)[1]
                self._error(body)
        except Exception:  # noqa: BLE001
            pass

    def chunk(self, chunk: dict, had_words: bool) -> None:
        """One chunk as the reader is about to read it: what the reader takes, sized; what it does not, named."""
        try:
            if "error" in chunk:
                self._error(chunk.get("error"))
            if chunk.get("timings"):
                self.timings = chunk["timings"] if isinstance(chunk["timings"], dict) else {}
            if chunk.get("usage"):
                self.usage = chunk["usage"] if isinstance(chunk["usage"], dict) else {}
            choices = chunk.get("choices")
            if not choices and not chunk.get("timings") and not chunk.get("usage"):
                ks = sorted((_seam_key(x) for x in chunk), key=str)
                k = ",".join(ks[:SEAM_NAMES_KEPT]) + (f",+{len(ks) - SEAM_NAMES_KEPT}" if len(ks) > SEAM_NAMES_KEPT else "")
                _seam_tally(self.no_choices, k or "(empty)", 1)
            if not isinstance(choices, list) or not choices:
                return
            if len(choices) > 1:
                self.many_choices += 1
            ch = choices[0]
            if not isinstance(ch, dict):
                return
            for k, v in ch.items():
                if k not in _SEAM_CHOICE_KNOWN:
                    _seam_tally(self.choice_keys, _seam_key(k), _seam_size(v))
            if ch.get("finish_reason"):
                self.finish = ch["finish_reason"]
                self.ended = True
            d = ch.get("delta") or {}
            if not isinstance(d, dict):
                _seam_tally(self.delta_keys, "(not a dict)", _seam_size(d))
                return
            for k, v in d.items():
                if k not in _SEAM_DELTA_KNOWN:
                    _seam_tally(self.delta_keys, _seam_key(k), _seam_size(v))
            kinds: dict = {}  # this chunk's kinds, in the reader's order, with their characters
            if d.get("content"):
                kinds["words"] = _seam_size(d["content"])
            if d.get("reasoning_content"):
                kinds["late_thought" if (had_words or d.get("content")) else "thought"] = _seam_size(d["reasoning_content"])
            entries = d.get("tool_calls") or []
            for c in entries if isinstance(entries, list) else []:
                fn = c.get("function") if isinstance(c, dict) else None
                if not isinstance(fn, dict) or (not fn.get("name") and not fn.get("arguments")):
                    self.odd_calls += 1
                a = fn.get("arguments") if isinstance(fn, dict) else None
                kinds["call"] = kinds.get("call", 0) + (_seam_size(a) if a else 0)
            if kinds:
                self.token_chunks += 1
            for kind, chars in kinds.items():
                self._add(kind, chars)
        except Exception:  # noqa: BLE001
            pass

    def whole(self, resp) -> None:
        """An unstreamed reply: one chunk of each kind it holds, in the order a stream would bring them."""
        try:
            self.began = True
            self.done = True
            if not isinstance(resp, dict):
                self.not_dict += 1
                return
            if "error" in resp:
                self._error(resp.get("error"))
            self.timings = resp.get("timings") if isinstance(resp.get("timings"), dict) else {}
            self.usage = resp.get("usage") if isinstance(resp.get("usage"), dict) else {}
            choices = resp.get("choices")
            if not isinstance(choices, list) or not choices:
                ks = sorted((_seam_key(x) for x in resp), key=str)
                _seam_tally(self.no_choices, ",".join(ks[:SEAM_NAMES_KEPT]) or "(empty)", 1)
                return
            if len(choices) > 1:
                self.many_choices += 1
            ch = choices[0] if isinstance(choices[0], dict) else {}
            if ch.get("finish_reason"):
                self.finish, self.ended = ch["finish_reason"], True
            m = ch.get("message") or {}
            m = m if isinstance(m, dict) else {}
            for k, v in m.items():
                if k not in _SEAM_DELTA_KNOWN:
                    _seam_tally(self.delta_keys, _seam_key(k), _seam_size(v))
            content, thinking, calls = m.get("content") or "", m.get("reasoning_content") or "", {}
            content = content if isinstance(content, str) else ""
            thinking = thinking if isinstance(thinking, str) else ""
            if thinking:
                self._add("thought", len(thinking))
            if content:
                self._add("words", len(content))
            for i, c in enumerate(m.get("tool_calls") or []):
                fn = (c.get("function") if isinstance(c, dict) else None) or {}
                if not fn.get("name") and not fn.get("arguments"):
                    self.odd_calls += 1
                a = fn.get("arguments")
                a = a if isinstance(a, str) or a is None else json.dumps(a, ensure_ascii=False)
                calls[i] = {"name": fn.get("name") or "", "arguments": [a or ""]}
                self._add("call", len(a or ""))
            self.token_chunks = 1 if (content or thinking or calls) else 0
            self._lists = ([content] if content else [], [thinking] if thinking else [], [], calls)
        except Exception:  # noqa: BLE001
            pass

    def texts(self) -> tuple:
        """(words as streamed, thought, late thought, {index: (name, arguments text)}) — for the count, in memory only.
        The name is whatever the server sent (counted as text when it is one, never written)."""
        content, thinking, late, calls = self._lists or ([], [], [], {})
        cs = {}
        for i, c in sorted((calls or {}).items(), key=lambda x: str(x[0])):
            try:
                args = "".join(a if isinstance(a, str) else json.dumps(a) for a in c.get("arguments") or [])
            except Exception:  # noqa: BLE001
                args = ""
            cs[i] = (c.get("name"), args)
        return ("".join(x for x in content if isinstance(x, str)), "".join(x for x in thinking if isinstance(x, str)),
                "".join(x for x in late if isinstance(x, str)), cs)


def _seam_on() -> bool:
    return bool(getattr(config, "REPLY_SEAM_LOG", False))


def _seam_begin(streamed: bool):
    """A fresh tally while REPLY_SEAM_LOG is on, else None (and then nothing at all is done for it)."""
    try:
        return _Seam(streamed=bool(streamed)) if _seam_on() else None
    except Exception:  # noqa: BLE001
        return None


def lost_judged(lost, server, has_call: bool, left: str = "", thought: int = 0) -> bool:
    """The rule (REPLY_LOST_NOTE): did tokens the server wrote never arrive? With no call: LOST_MIN or more, and
    LOST_SHARE of what could have been words — the server's count less the thought's tokens (`thought`: thought and late
    thought) — and LOST_WHOLE_SHARE of the whole count; or LOST_ANY alone. With a call: LOST_CALL_MIN and
    LOST_CALL_SHARE of the whole count. Never when a count is missing, the server gave none, or the reader left early."""
    if lost is None or not server or left:
        return False
    if has_call:
        return lost >= LOST_CALL_MIN and lost >= LOST_CALL_SHARE * server
    if lost >= LOST_ANY:
        return True
    return (lost >= LOST_MIN and lost >= LOST_SHARE * max(0, server - int(thought or 0))
            and lost >= LOST_WHOLE_SHARE * server)


def seam_file() -> Path:
    return Path(config.MEMORY_DIR) / "seam.log"


def _seam_line(rec: dict) -> str:
    """The record as exactly one line of plain ASCII JSON; a record that can't be written whole is written as what it
    is — its time and the fault — so a line is never lost to a value."""
    try:
        return json.dumps(rec, ensure_ascii=True, allow_nan=False, default=lambda o: {"masked": type(o).__name__}) + "\n"
    except Exception as e:  # noqa: BLE001
        return json.dumps({"t": str(rec.get("t", ""))[:19], "unwritable": type(e).__name__}, ensure_ascii=True) + "\n"


def _seam_write(rec: dict) -> None:
    """One line, appended as steps.log's are ("\\n" on every system); a fault is swallowed."""
    try:
        line = _seam_line(rec)
        f = seam_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        try:
            if f.exists() and f.stat().st_size > SEAM_ROTATE_BYTES:
                os.replace(f, f.with_name("seam.old.log"))
        except OSError:
            pass
        with f.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(line)
    except Exception:  # noqa: BLE001 — the seam's line, never a reply down
        pass


def _seam_counts(texts: list, budget: float) -> dict:
    """Each (key, text) counted with the door's tokenizer, one after another on a thread of its own, the whole waited
    for at most `budget` seconds: a count not done by then (a door that trickles its answer) is None, and so is every
    one after a count that failed. An empty text is 0, asked of no one."""
    out: dict = {k: (0 if not t else None) for k, t in texts}

    def run():
        for k, t in texts:
            if not t:
                continue
            try:
                got = count_tokens(t)
            except Exception:  # noqa: BLE001
                got = None
            if got is None:
                return
            out[k] = int(got)
    if any(t for _, t in texts):
        th = threading.Thread(target=run, daemon=True, name="seam-count")
        th.start()
        th.join(max(0.0, budget))
        if th.is_alive():
            done = dict(out)  # what was counted in time; the thread finishes on its own and is not read again
            done["_late"] = True
            return done
    return out


def _seam_close(seam: _Seam, out, fault=None) -> dict | None:
    """After the stream is closed: the tokens that arrived counted (at most four counts, one kind joined a count, all
    of them within SEAM_COUNT_BUDGET_S; none when the reply ended in a fault or a stop from the phone, or at a thoughtless
    cut a re-roll follows), the loss judged, the line written. A request the door refused with an HTTP error still
    gets its line (its status, "no stream"). With REPLY_LOST_NOTE a reply judged short of tokens carries `lost_tokens`.
    Returns the line's record, or None."""
    try:
        import datetime as _dt
        rec: dict = {"t": _dt.datetime.now().isoformat(timespec="seconds")}
        tl = _loaded_tools()
        if tl is not None:
            door = getattr(tl, "DOOR", "") or "a visit"
            rec["door"] = _seam_oneline(str(door))[:SEAM_NAME_CHARS]
        if not seam.streamed:
            rec["streamed"] = False
        if not seam.began:
            # nothing was read: only a refusal with a status is a reply the server answered (an unreachable door is not)
            cause = getattr(fault, "__cause__", None) if fault is not None else None
            if isinstance(cause, urllib.error.HTTPError):
                rec["http_status"] = int(getattr(cause, "code", 0) or 0)
                rec["no_stream"] = True
                rec["flag"] = False
                _seam_write(rec)
                return rec
            return None
        words, thought, late, calls = seam.texts()
        rec["arrived"] = [list(r) for r in seam.runs]
        rec["chars"] = {"words": len(words), "thought": len(thought), "late_thought": len(late)}
        rec["calls"] = [{"index": i if isinstance(i, int) else _seam_name(i), "name": _seam_tool_name(n),
                         "chars": len(a)} for i, (n, a) in calls.items()]
        rec["chunks"] = seam.token_chunks
        rec["finish"] = None if seam.finish is None else _seam_name(seam.finish, SEAM_FINISH_CHARS)
        t, u = seam.timings or {}, seam.usage or {}
        bad: dict = {}
        pn, pn_bad = _seam_count_of(t.get("predicted_n")) if t.get("predicted_n") is not None else (None, "")
        ct, ct_bad = _seam_count_of(u.get("completion_tokens")) if u.get("completion_tokens") is not None else (None, "")
        if t.get("predicted_n") is not None:
            rec["predicted_n"] = pn
            if pn_bad:
                bad["predicted_n"] = pn_bad
        if u.get("completion_tokens") is not None:
            rec["completion_tokens"] = ct
            if ct_bad:
                bad["completion_tokens"] = ct_bad
        if bad:
            rec["bad_count"] = bad  # the server's count was no count (Infinity, NaN, text…): kept as null, said
        rec["done"] = seam.done
        rec["no_finish"] = not seam.ended
        if seam.left:
            rec["left"] = seam.left
            if seam.left_how:
                rec["left_how"] = seam.left_how
        if fault is not None and not seam.left:
            rec["fault"] = type(fault).__name__  # the reader raised: the reply never reached the engine
        odd = {}
        for k in ("bad_json", "not_dict", "errors", "odd_calls", "many_choices"):
            if getattr(seam, k):
                odd[k] = getattr(seam, k)
        if seam.error_text:
            odd["error_text"] = list(seam.error_text)
        for k in ("no_choices", "delta_keys", "choice_keys", "other_lines"):
            d = getattr(seam, k)
            if d:
                odd[k] = {x: ({"names": y["names"], "total": y["total"]} if x == _SEAM_REST else y) for x, y in d.items()}
        if odd:
            rec["not_read"] = odd
        # the count: after the stream, within its budget; never in a fault, a stop (the turn is ending and the keeper
        # is waiting), or a thoughtless cut (a re-roll follows at once)
        keys = ("words", "thought", "late_thought", "calls")
        if fault is None and seam.left not in ("stopped from the phone", "thoughtless cut"):
            call_text = "".join((n if isinstance(n, str) else "") + a for n, a in calls.values())
            got = _seam_counts(list(zip(keys, (words, thought, late, call_text))), SEAM_COUNT_BUDGET_S)
            if got.pop("_late", False):
                rec["count_late"] = True  # the tokenizer took longer than the budget: the counts not done are null
            tok = {k: got.get(k) for k in keys}
        else:
            tok = {k: None for k in keys}
        rec["tokens"] = tok
        arrived = None if any(v is None for v in tok.values()) else sum(tok.values())
        server = pn if pn is not None else (ct if t.get("predicted_n") is None else None)
        lost = (server - arrived) if (server is not None and arrived is not None) else None
        rec["arrived_tokens"] = arrived
        rec["server_tokens"] = server
        rec["lost"] = lost
        flag = bool(fault is None and lost_judged(lost, server, bool(calls), seam.left,
                                                  (tok["thought"] or 0) + (tok["late_thought"] or 0)))
        rec["flag"] = flag
        _seam_write(rec)
        if flag and getattr(config, "REPLY_LOST_NOTE", False) and isinstance(out, dict) and out:
            out["lost_tokens"] = {"lost": int(lost), "server": int(server), "arrived": int(arrived),
                                  "finish": seam.finish if isinstance(rec["finish"], str) else ""}
        return rec
    except Exception:  # noqa: BLE001 — the seam's bookkeeping, never a reply down
        return None


def _loaded_tools():
    """engine/tools.py when this process has it loaded (its DOOR says which door the step is at, as steps.log reads
    it) — never imported from here."""
    import sys as _sys
    return _sys.modules.get("tools")


# ---- the door's life: opened and closed by the engine, like its other doors -------------

DOOR = "brain"
IMAGE = "llama-server"  # the program, for doors.alive on Windows: a pid is the door's only while it is still this
POLL_S = 1.0  # how often a door on its way up is asked whether it answers yet
STOP_GRACE_S = 5  # a polite stop's wait before the hard one (not on Windows: taskkill /F is hard already)
STOP_WAIT_S = 15  # how long a stop waits to see the process gone
LAST_NOTE = ""  # what the last opening of the door said — post_chat's BrainUnavailable carries it
_procs: dict[int, subprocess.Popen] = {}  # the doors this process opened: waited for once ended, so no zombie answers "alive"
_lock = threading.Lock()  # one opening at a time in this process (the parlor's threads, the bridge's poll)


def door_status() -> dict | None:
    """The door's mark (memory/.pids/brain.json) while the process it names runs, or None."""
    import doors
    return doors.status(DOOR)


def port() -> int:
    return urlparse(url()).port or 8768


def count_tokens(text: str) -> int | None:
    """How many tokens the door's own tokenizer gives this text (POST /tokenize, a millisecond) — None when the
    brain is not on the door, the door is down, or it does not answer within a second; callers estimate then
    (chars/4 can run a quarter short of the real count on prose with emoji)."""
    if api() != "llama" or not text or not door_status():
        return None
    try:
        req = urllib.request.Request(url() + "/tokenize", data=json.dumps({"content": text, "add_special": False}).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=1) as r:
            toks = json.loads(r.read().decode("utf-8")).get("tokens")
        return len(toks) if isinstance(toks, list) else None
    except Exception:  # noqa: BLE001 — a count, never a visit
        return None


def log_file() -> Path:
    """What llama-server said on its last run under the engine (the load, the window, an error)."""
    return Path(config.MEMORY_DIR) / "brain.log"


def _log_tail(n: int = 12) -> str:
    try:
        lines = [ln for ln in log_file().read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    except OSError:
        return "(no brain.log to read)"
    return "\n".join(lines[-n:])[-1500:] or "(brain.log is empty)"


def _gone(pid: int) -> bool:
    """The process is no longer there. A child of this process that has ended is waited for first: until
    then its pid still answers to a signal (a zombie), and the door would look open."""
    import doors

    proc = _procs.get(pid)
    if proc is not None:
        proc.poll()
    elif os.name != "nt":
        try:
            os.waitpid(pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            pass  # not ours to wait for (bat\brain.bat's child), or gone already
    return not doors.alive(pid, IMAGE)


CARD_WAIT_S = 300.0  # how long a door on its way up waits for a sidecar to set the card down (a painting is ~40 s)
CARD_BUSY_MB = 256     # a process on the card using this much or more keeps the door waiting, whatever its /health says
CARD_IDLE_MB = 3072    # the card's used memory above this, with no process to name, is something still on it
CARD_SETTLE_S = 20.0   # how long the door waits for a nameless remainder on the card before opening anyway
CARD_CROWDED_MB = 8192  # a nameless remainder this large is a sidecar's weight, not the desktop's: waited for as one, never opened on


def _nvidia_smi(query: str, what: str) -> str:
    """nvidia-smi's answer to one query, or "" without the tool, a card, or an answer in time."""
    try:
        kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        return subprocess.run(["nvidia-smi", f"--query-{what}={query}", "--format=csv,noheader,nounits"],
                              capture_output=True, text=True, timeout=5, **kw).stdout or ""
    except Exception:  # noqa: BLE001 — no card, no tool, no answer: the card can't be asked
        return ""


def _gpu_apps() -> list[tuple[int, str, int]]:
    """(pid, name, MiB) for each process the driver counts on the card; a process whose memory the driver won't
    give (WDDM: "N/A") is listed with -1; [] when the card can't be asked."""
    apps = []
    for line in _nvidia_smi("pid,process_name,used_memory", "compute-apps").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 3:
            continue
        try:
            pid = int(parts[0])
        except ValueError:
            continue
        name = parts[1].replace("\\", "/").rsplit("/", 1)[-1] or "?"
        try:
            mb = int(float(parts[2]))
        except ValueError:
            mb = -1
        apps.append((pid, name, mb))
    return apps


def _gpu_used_mb() -> int:
    """The card's used memory in MiB by nvidia-smi, -1 when it can't be asked."""
    try:
        return int(float(_nvidia_smi("memory.used", "gpu").strip().splitlines()[0]))
    except (ValueError, IndexError):
        return -1


def card_busy() -> tuple[str, bool]:
    """Who is on the card by the card's own count: a process using CARD_BUSY_MB or more that is not the door —
    the ear resting with its weights freed, the painter on its way out — named with its pid and its MiB, and True
    (waited for as a sidecar is); or, where the driver gives no per-process count, the card's used memory above
    CARD_IDLE_MB — "the card still holds 4,100 MiB" — and False (waited for briefly, CARD_SETTLE_S). ("", False) when
    the card is free as far as it can be asked. card_held asks the sidecars; this asks the driver, and catches a
    process that says nothing: a rested ear can still hold ~1 GB and its CUDA context, and a door opened beside it
    spills what does not fit into system RAM and runs slowly for its whole life."""
    st = door_status()
    own = {int(st["pid"])} if st else set()
    own.add(os.getpid())
    limit = int(getattr(config, "BRAIN_CARD_BUSY_MB", CARD_BUSY_MB) or 0)
    apps = [(pid, (name or "").replace("\\", "/").rsplit("/", 1)[-1] or "?", mb) for pid, name, mb in _gpu_apps()]
    named = [(pid, name, mb) for pid, name, mb in apps
             if pid not in own and "llama-server" not in name.lower() and limit and mb >= limit]
    if named:
        pid, name, mb = max(named, key=lambda a: a[2])
        return f"{name} (pid {pid}, {mb:,} MiB on the card)", True
    idle = int(getattr(config, "BRAIN_CARD_IDLE_MB", CARD_IDLE_MB) or 0)
    used = _gpu_used_mb()
    if idle and used > idle:
        # a remainder the size of a sidecar's weights (~10 GB left after a song: a door opened on it runs a
        # few tokens a second for its whole life) is waited for as a named process is, and not opened on
        crowded = int(getattr(config, "BRAIN_CARD_CROWDED_MB", CARD_CROWDED_MB) or 0)
        return f"the card still holds {used:,} MiB", bool(crowded and used >= crowded)
    return "", False
CUDA_RETRY_S = 8.0  # a door the engine opened that fell at its first kernel waits this long and opens once more (BRAIN_CUDA_RETRY_S)
_CUDA_FALLS = ("CUDA error", "cudaMalloc", "out of memory")  # what a door that fell for want of the card says in brain.log


def _cuda_fall() -> str:
    """What the door said of the card when it left for want of it: the brain.log line from the first of
    "CUDA error" / "cudaMalloc" / "out of memory" on, cut short; "" when it left for another reason."""
    try:
        lines = log_file().read_text(encoding="utf-8", errors="replace").splitlines()[-80:]
    except OSError:
        return ""
    for ln in lines:
        for mark in _CUDA_FALLS:
            i = ln.find(mark)
            if i >= 0:
                return ln[i:].strip()[:100]
    return ""


def card_held() -> str:
    """Who holds the card right now, by the sidecars' own word — "the painter" / "the music ear" when its
    /health says the weights are loaded; "" when none does or none answers (a sidecar that isn't running
    holds nothing). "the painter (leaving)" while one that rested is on its way out (PAINTER_REST_LEAVES): its
    process still holds a CUDA context. The brain and a sidecar never share the card: 28.7 GB beside a 20 GB painter is a crash
    at the first kernel, not a slow door."""
    import urllib.request

    for name, knob in (("the painter", "PAINTER_URL"), ("the music ear", "MUSIC_EARS_URL")):
        base = str(getattr(config, knob, "") or "").rstrip("/")
        if not base:
            continue
        try:
            with urllib.request.urlopen(base + "/health", timeout=1) as r:
                said = json.loads(r.read().decode("utf-8"))
            if said.get("loaded"):
                return name
            if said.get("leaving"):
                return f"{name} (leaving)"  # rested, on its way out, its CUDA context still on the card: waited for too
        except Exception:  # noqa: BLE001 — not running, not answering: holds nothing
            continue
    return ""


@contextlib.contextmanager
def _lock_until(end: float):
    """_lock, waited for no longer than this (a monotonic time): TimeoutError past it."""
    if not _lock.acquire(timeout=max(0.0, end - time.monotonic())):
        raise TimeoutError("another opening of the door is still going")
    try:
        yield
    finally:
        _lock.release()


def start_door(wait_s: float = 120, most: float | None = None) -> tuple[bool, str]:
    """Open the brain's door: llama-server as a child with no window that the engine owns — it outlives the
    process that opened it (a wake, the painter's), and any process of the house can close it — its words in
    memory/brain.log, its mark in memory/.pids/brain.json. (ok, a word on it). A door that already answers
    (the engine's, or one opened by hand) is up as it is: never a second server on the port. One marked but
    not answering yet is still loading: waited for, not opened again. The model takes ~20 s to load from a
    warm disk, longer from a cold one; a door that hasn't answered by wait_s is left loading.
    most (a picture's reading, STUDY_PICTURES): the seconds the whole of it may take — another opening, the card, the load — with no second try."""
    import brain_find
    import doors

    if api() != "llama":
        return False, "BRAIN_API is \"ollama\" — the brain's door is idle"
    end = None if most is None else time.monotonic() + most
    with _lock if end is None else _lock_until(end):
        if props() is not None:
            return True, "up"
        _forget()  # a door on its way up holds no reading yet: nothing restored, nothing served
        _clear_temps(slot_dir())  # a save cut short by a crash leaves a half file: never a reading
        warn = ""
        cmd = None  # the command, when this call opens the door itself: a door that falls at its first kernel is opened once more

        def _spawn(fresh: bool = True) -> int:
            """llama-server started as the engine's child, owned and marked; OSError when it won't start. `fresh`
            empties brain.log first (the last run only); a second try appends, the first fall kept above it."""
            log_file().parent.mkdir(parents=True, exist_ok=True)
            if fresh:
                log_file().write_bytes(b"")
            with open(log_file(), "ab") as log:  # appended to: the engine's own lines (the saved read) are not written over
                kw = ({"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt"
                      else {"start_new_session": True})
                proc = subprocess.Popen(cmd, cwd=str(brain_find.ROOT), stdin=subprocess.DEVNULL,
                                        stdout=log, stderr=subprocess.STDOUT, **kw)
            _procs[proc.pid] = proc
            doors.mark(DOOR, "door", pid=proc.pid, port=port(), image=IMAGE)
            return proc.pid

        st = door_status()
        if st:
            pid = int(st["pid"])
        else:
            try:  # the game guard: a game on the card, or /gaming on — the door stays shut
                import gameguard
                gaming, why = gameguard.playing()
            except Exception:  # noqa: BLE001
                gaming, why = False, ""
            if gaming:
                _note(f"the door didn't open: {why} (the game guard)")
                return False, f"{why} — their brain waits for the game to end (/gaming off lets them in now)"
            holder = card_held()
            if holder:
                _note(f"the door waits: {holder} holds the card")
                print(f"  (the brain's door waits — {holder} holds the card)", flush=True)
                t0 = time.monotonic()
                while holder and time.monotonic() - t0 < float(getattr(config, "BRAIN_CARD_WAIT_S", CARD_WAIT_S)) and (end is None or time.monotonic() < end):
                    time.sleep(2)
                    holder = card_held()
                if holder:
                    _note(f"the door didn't open: {holder} still holds the card")
                    return False, f"{holder} holds the card — the door didn't open (it opens on the next message once the card is free)"
            # …and the card's own word: a process still on it that no /health names, or memory not yet
            # given back — the door opens on a card that is confirmedly free, or says what was left on it
            busy, named = card_busy()
            if busy:
                _note(f"the door waits: {busy}")
                print(f"  (the brain's door waits — {busy})", flush=True)
                t0 = time.monotonic()
                limit = float(getattr(config, "BRAIN_CARD_WAIT_S", CARD_WAIT_S)) if named else float(getattr(config, "BRAIN_CARD_SETTLE_S", CARD_SETTLE_S))
                while busy and time.monotonic() - t0 < limit and (end is None or time.monotonic() < end):
                    time.sleep(2)
                    busy, named = card_busy()
                if busy and end is not None and time.monotonic() >= end:
                    return False, f"{busy} — the door didn't open for a picture"
                if busy and named:
                    _note(f"the door didn't open: {busy}")
                    return False, f"{busy} — the door didn't open (it opens on the next message once the card is free)"
                if busy:
                    _note(f"the door opens with {busy} — whatever that is, it may crowd the brain")
                else:
                    time.sleep(1)  # the card given back a moment ago: the driver's reclaim lands before the server allocates
            cmd, note = brain_find.command()
            if cmd is None:
                return False, note
            warn = brain_find.slot_warning()
            if warn:
                print(f"  ({warn})", flush=True)
            _note("opening the brain's door: " + " ".join(cmd[1:]) + (f" — {warn}" if warn else ""),
                  show="opening the brain's door — llama-server, " + _short_command(cmd) + ", the model loading")
            try:
                pid = _spawn()
            except OSError as e:
                return False, f"llama-server wouldn't start: {e}"
        t0 = time.monotonic()
        fell = ""  # what the first fall said, once the door was opened a second time
        while True:
            if props() is not None:
                said = (f"the brain's door is up in {time.monotonic() - t0:.0f} s"
                        + (", on the second try (the first fell at its first kernel: the card was not free yet)" if fell else "")
                        + (f" — {warn}" if warn else ""))
                print(f"  ({said})", flush=True)
                return True, said
            if _gone(pid):
                _procs.pop(pid, None)
                doors.unmark(DOOR, pid=pid)
                reason = _cuda_fall()
                if reason and not fell and cmd is not None and end is None:
                    # a sidecar's context not yet gone from the card (a painter that rested, the driver not done
                    # reclaiming): a race, not a constant — the same door, opened once more after a breath
                    wait = float(getattr(config, "BRAIN_CUDA_RETRY_S", CUDA_RETRY_S))
                    _note(f"the door fell at its first kernel ({reason}) — the card was not free yet; opening again in {wait:.0f} s")
                    time.sleep(max(0.0, wait))
                    try:
                        pid = _spawn(fresh=False)
                    except OSError as e:
                        return False, f"llama-server wouldn't start again: {e}"
                    fell = reason
                    t0 = time.monotonic()
                    continue
                return False, (("twice — " if fell else "")
                               + f"llama-server left before it answered (memory/brain.log):\n{_log_tail()}")
            if time.monotonic() - t0 >= wait_s or (end is not None and time.monotonic() >= end):
                return False, (f"the brain's door didn't answer in {wait_s:.0f} s — still loading? left as it is "
                               f"(memory/brain.log):\n{_log_tail()}")
            time.sleep(POLL_S)


# ---- the saved read: the reading of the prompt kept across a step-down ------------------

SERVED_NAME = "brain.served"  # beside the door's mark: the key of the last reply the door served, whichever process sent it
RESTORED_NAME = "brain.restored"  # beside it: "<pid> <key>" per reading restored into that door, whichever process did it
_served_key = ""  # the key of the last request this process sent through the door
_restored_key = ""  # the key last restored since the door came up ("" — nothing restored yet)
_restored_pid = None  # the door it was restored into: another process may have closed and opened it since
_pending_restored: dict | None = None  # a restore not yet told: the next reply carries it


def prompt_key(messages) -> str:
    """The saved reading's name: the first 24 hex of the sha256 of the system prompt (messages[0] when it is
    the system's, else ""). A reading pays only while the prompt matches byte for byte, and the system prompt
    holds still within a visit — it is rebuilt at a fold, at a new visit, at midnight."""
    first = messages[0] if messages and isinstance(messages[0], dict) else {}
    text = first.get("content") if first.get("role") == "system" else ""
    if not isinstance(text, str):
        text = json.dumps(text, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:24]


def slot_dir() -> Path | None:
    """BRAIN_SLOT_DIR when it is set and there; None when it is empty (nothing is saved) or missing (a RAM
    disk that didn't come back after a reboot — the door says so when it opens)."""
    d = str(getattr(config, "BRAIN_SLOT_DIR", "") or "").strip()
    return Path(d) if d and Path(d).is_dir() else None


def _served_file() -> Path:
    return Path(config.MEMORY_DIR) / ".pids" / SERVED_NAME


BYTES_PER_TOKEN = 44_000  # what a token of a reading weighed until a save has said (q4_0 keys and values, 31B: 7.9 GB at 180K)
BPT_NAME = "brain.bytes_per_token"  # beside the door's mark: the measure of the last save that went through — kept across doors
_served_tokens = 0  # the tokens the slot held after the last reply this process sent (its prompt and its words)


def _served(key: str, tokens: int = 0) -> None:
    """What the slot holds now: this key, and about how many tokens — kept here, and (when there is a slot
    folder to save to) in a file beside the door's mark, so a step-down from another process of the house
    (the heartbeat clearing a wedge, the panel's Stop) saves under the right name and knows the size first."""
    global _served_key, _served_tokens
    _served_key, _served_tokens = key, int(tokens or 0)
    if not str(getattr(config, "BRAIN_SLOT_DIR", "") or "").strip():
        return
    try:
        p = _served_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"{key} {int(tokens or 0)}", encoding="utf-8")
    except OSError:
        pass


def _served_read() -> tuple[str, int]:
    """(key, tokens) from the file beside the door's mark; ("", 0) when none says."""
    try:
        parts = _served_file().read_text(encoding="utf-8").split()
    except OSError:
        return "", 0
    key = parts[0] if parts else ""
    if not (len(key) == 24 and all(c in "0123456789abcdef" for c in key)):
        return "", 0
    try:
        return key, int(parts[1]) if len(parts) > 1 else 0
    except ValueError:
        return key, 0


def _served_now() -> str:
    """The key of the last reply the door served, whichever process sent it; this process's own when no
    file says."""
    key, _ = _served_read()
    key = key or _served_key
    return "" if key == ASIDE_KEY else key  # a request outside the conversation: nothing of the friend's is in the slot to save


ASIDE_KEY = hashlib.sha256(b"a request outside the conversation").hexdigest()[:24]


# STUDY_PICTURES: the one slot between two processes. A visit and a wake need no guard between them: the server takes one
# request at a time, and each writes down what it left in the slot when its reply is over (brain.served). An aside does: it saves
# the slot under the name in brain.served, and that name is wrong from the moment another request has gone in until its reply ends.
# So both leave a file before they look for the other's: a request its own (brain.asking.<pid>.<thread>, from before its restore
# until it has written what it left), an aside its guard (brain.aside, from before it looks until its answer is back). Whichever
# comes second sees the first: a request waits for the guard to go, an aside gives up. With no aside going a request pays one small
# file written and removed and one look for the guard; with STUDY_PICTURES off, nothing.
GUARD_NAME = "brain.aside"
ASKING_NAME = "brain.asking"
ASKING_OLD_S = 3600  # the mark of a request this old, with a reply written down since, is a leftover whoever has its pid now
SAVE_ABOVE = 64  # tokens by which a save may pass the count of the last reply; STUDY_SAVE_SLACK, by which it may fall short
_tl = threading.local()  # .inside: this thread is in a request already; .save_s: how long an aside waits for its save


def _asides() -> bool:
    return api() == "llama" and bool(getattr(config, "STUDY_ON", False)) and bool(getattr(config, "STUDY_PICTURES", False))


def _aside_s(knob: str, default: float) -> float:
    try:
        return max(1.0, float(getattr(config, knob, default)))
    except (TypeError, ValueError):
        return default


def _pids() -> Path:
    return Path(config.MEMORY_DIR) / ".pids"


def _take_away(p: Path, tries: int = 40) -> None:
    """A file of these, removed; on Windows one that is being looked at refuses for a moment."""
    for _ in range(tries):
        try:
            p.unlink(missing_ok=True)
            return
        except OSError:
            time.sleep(0.05)


def _guard_lasts() -> float:
    """The most a guard counts for, from its own time: a picture's own limits, and a little."""
    return _aside_s("STUDY_READ_WAIT_S", 20) + _aside_s("STUDY_READ_TIMEOUT_S", 90) + 10


def _guard_stands() -> bool:
    """Whether an aside is going, in any process. A guard that can't be read, whose process is gone, that is older than an aside
    can last or dated in the future (the clock set back) stands for nothing: never raises. The next aside takes it away; a
    request never does, so it cannot take away a new one."""
    try:
        import doors
        g = _pids() / GUARD_NAME
        if not -2 < time.time() - g.stat().st_mtime < _guard_lasts():  # two seconds: a disk that rounds a file's time up
            return False
        pid = g.read_text(encoding="utf-8").strip()  # empty: it is being written this moment
        return not pid or doors.alive(int(pid))
    except Exception:  # noqa: BLE001 — none, or a bad one: no request of the friend's waits for it, none fails of it
        return False


def _wait_for_guard() -> None:
    """A request's look for the guard, and its wait: never raises, never longer than the guard lasts."""
    try:
        end = time.monotonic() + _guard_lasts()
        while _guard_stands() and time.monotonic() < end:
            time.sleep(0.1)
    except Exception:  # noqa: BLE001 — the request goes
        pass


@contextlib.contextmanager
def _at_the_door():
    """Around whatever uses the slot under a prompt's own name: its mark, and the wait for an aside that is going. Never raises itself."""
    if getattr(_tl, "inside", False) or not _asides():
        yield
        return
    mark = _pids() / f"{ASKING_NAME}.{os.getpid()}.{threading.get_ident()}"
    try:
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text("", encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass  # no request is kept waiting for a mark: the aside's other looks stand
    _tl.inside = True
    try:
        _wait_for_guard()
        yield
    finally:
        _tl.inside = False
        _take_away(mark, 4)


def _through_the_door(fn):
    @functools.wraps(fn)
    def go(*a, **k):
        with _at_the_door():
            return fn(*a, **k)
    return go


def _written_at(*files: Path) -> float:
    at = 0.0
    for f in files:
        try:
            at = max(at, f.stat().st_mtime)
        except OSError:
            pass
    return at


def _not_now() -> str:
    """Why an aside may not take the slot at this moment, asked with its guard up: a request going or a wake running in any
    process, a request that died and never wrote what it left, a server that is at work or does not say. "" when nothing."""
    import doors
    import presence
    since = _written_at(_served_file(), doors.pid_file(DOOR))  # what the slot holds was written down then, or the door came up
    for m in list(_pids().glob(f"{ASKING_NAME}.*")):
        at = _written_at(m)
        if not at:
            continue  # over, this moment: it has written what it left
        there = doors.alive(m.name.split(".")[2])
        if at < since and (not there or time.time() - at > ASKING_OLD_S):
            _take_away(m)
        else:
            return "another request is going" if there else "a request was cut off, and what it left in the slot is not known"
    if presence.waking():
        return "a wake is running"
    items = (slots() or {}).get("items")
    if not isinstance(items, list) or not items or not all(isinstance(x, dict) and "is_processing" in x for x in items):
        return "the server does not say whether its slot is free"
    if any(x["is_processing"] for x in items):
        return "the server is at work"
    return ""


def _open_for_aside(wait: float) -> None:
    """The door up within `wait` seconds, else BrainUnavailable; a card in use is not waited for."""
    from ollama_client import BrainBusy, BrainUnavailable
    global LAST_NOTE
    if awake():
        return
    held = card_held()
    if held:
        raise BrainBusy(f"{held} holds the card")
    try:
        ok, LAST_NOTE = start_door(wait_s=wait, most=wait)
    except TimeoutError as e:
        ok, LAST_NOTE = False, str(e)
    if not ok:
        raise BrainUnavailable(f"Can't reach llama-server at {url()}, and its door wouldn't open: {LAST_NOTE}")


def aside(payload: dict, timeout: float | None = None, wait: float | None = None) -> dict:
    """STUDY_PICTURES: one request outside the friend's conversation — the study's reading of a picture — through the same door: there is
    one model on the card, and the door has one slot (-np 1), so this request takes the place of whatever reading is in it. It
    goes only when nothing else is at the door in any process (_not_now, under the guard, which is held until the answer is back),
    and only after the slot's reading is put away under its own key and measured (_before_stop, sure): BrainBusy otherwise, the
    slot untouched. The slot is marked as holding nothing of the friend's BEFORE the request goes, so a step-down in the middle of it saves
    nothing; the restores into this door are forgotten, so the next request of the friend's gets the file laid back first
    (_restore) and reads only what is new. A closed door is opened, in `wait` seconds (STUDY_READ_WAIT_S), and never closed here;
    the save and the answer together have `timeout` (STUDY_READ_TIMEOUT_S). The body is the payload's alone: no banned strings (a //
    in code stays a //). The seam log, the reply's counters and the visit's records know nothing of it. BrainUnavailable as
    post_chat's; its cause is an HTTPError when the server answered and refused."""
    from ollama_client import BrainBusy, BrainUnavailable
    global _restored_key, _restored_pid
    import presence
    if presence.waking():
        raise BrainBusy("a wake is running")
    _open_for_aside(_aside_s("STUDY_READ_WAIT_S", 20) if wait is None else wait)
    end = time.monotonic() + (timeout or _aside_s("STUDY_READ_TIMEOUT_S", 90))
    guard = _pids() / GUARD_NAME
    try:
        guard.parent.mkdir(parents=True, exist_ok=True)
        if not _guard_stands():
            _take_away(guard)
        guard.touch(exist_ok=False)
    except OSError as e:
        raise BrainBusy(f"the guard could not be taken ({type(e).__name__})") from None
    try:
        guard.write_text(str(os.getpid()), encoding="utf-8")
        why = _not_now()
        if why:
            raise BrainBusy(why)
        _tl.save_s = max(1.0, end - time.monotonic())
        try:
            put_away = _before_stop(sure=True)
        finally:
            _tl.save_s = None
        if not put_away:
            raise BrainBusy("the reading in the slot could not be put away")
        _served(ASIDE_KEY)
        if _served_now():  # not written down (Windows, a file held open): a step-down would save the picture under the visit's name
            raise BrainBusy("the slot could not be marked")
        _restored_key, _restored_pid = "", None
        _restored_file().unlink(missing_ok=True)
        body = to_openai(payload)
        body.pop("logit_bias", None)
        req = urllib.request.Request(url() + "/v1/chat/completions", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=max(1.0, end - time.monotonic())) as resp:
            return from_openai(json.loads(resp.read().decode("utf-8")))
    except urllib.error.HTTPError as e:
        raise BrainUnavailable(f"llama-server error on /v1/chat/completions: HTTP {e.code} {e.read()[:300]!r}") from e
    except (OSError, ValueError) as e:
        raise BrainUnavailable(f"no answer from llama-server at {url()}  [{type(e).__name__}: {e}]") from e
    finally:
        _take_away(guard)


def _slot_tokens() -> int:
    """About how many tokens the slot holds, by the last reply through it (whichever process sent it); 0
    when nothing says."""
    key, n = _served_read()
    return n if key else _served_tokens


def _bytes_per_token() -> float:
    """What a token of a reading weighs on disk: measured at the last save that went through, else the
    default."""
    try:
        v = float((Path(config.MEMORY_DIR) / ".pids" / BPT_NAME).read_text(encoding="utf-8").strip())
        return v if v > 0 else float(BYTES_PER_TOKEN)
    except (OSError, ValueError):
        return float(BYTES_PER_TOKEN)


def _learn_bytes_per_token(n_tokens: int, n_bytes: int) -> None:
    if n_tokens <= 0 or n_bytes <= 0:
        return
    try:
        p = Path(config.MEMORY_DIR) / ".pids" / BPT_NAME
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f"{n_bytes / n_tokens:.1f}", encoding="utf-8")
    except OSError:
        pass


def _ghost(folder: Path) -> str:
    """When the disk counts far more used than its files hold (a half-written save deleted, the RAM
    disk still counting its blocks — 8 GB "full" with an empty folder), a word on it; "" otherwise."""
    import shutil

    try:
        du = shutil.disk_usage(str(folder))
        held = sum(p.stat().st_size for p in folder.iterdir() if p.is_file())
    except OSError:
        return ""
    ghost = du.used - held
    if ghost < 1e9:
        return ""
    return (f"{folder} counts {ghost / 1e9:.1f} GB that no file there holds — a remount of the RAM disk frees it"
            if ghost / max(du.total, 1) > 0.25 else "")


def _restored_file() -> Path:
    return Path(config.MEMORY_DIR) / ".pids" / RESTORED_NAME


def _restored_into(pid, key: str) -> bool:
    """Whether this reading was already restored into this door — by this process or another (so that
    a /restart of the bridge does not restore an older reading over a door holding a newer one)."""
    try:
        lines = _restored_file().read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return f"{pid} {key}" in (ln.strip() for ln in lines)


def _mark_restored(pid, key: str) -> None:
    try:
        p = _restored_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(f"{pid} {key}\n")
    except OSError:
        pass


def _forget() -> None:
    """The door is coming up or going down: its slot holds nothing — nothing restored, nothing served."""
    global _served_key, _restored_key, _restored_pid, _pending_restored
    _served_key = _restored_key = ""
    _restored_pid = _pending_restored = None
    for p in (_served_file(), _restored_file()):
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def _door_pid() -> int | None:
    st = door_status()
    try:
        return int(st["pid"]) if st else None
    except (KeyError, TypeError, ValueError):
        return None


def notes_file() -> Path:
    """The engine's own lines about the door — saves, restores, stops, what refused — kept across runs
    (brain.log is the server's and is emptied at each start: the painter's stop wrote the save there and
    the next start would wipe it)."""
    return Path(config.MEMORY_DIR) / "brain_notes.log"


def _short_command(cmd: list[str]) -> str:
    """The door's command in a breath for the console — the model file's name (a blob's sha, shortened), the
    window, the port — the whole line is in the logs."""
    import re
    try:
        args = list(cmd[1:])
        model = next((args[i + 1] for i, a in enumerate(args) if a == "-m" and i + 1 < len(args)), "")
        name = re.split(r"[\\/]", model)[-1] if model else "?"
        if name.startswith("sha256-") and len(name) > 20:
            name = name[:19] + "…"
        ctx = next((args[i + 1] for i, a in enumerate(args) if a == "-c" and i + 1 < len(args)), "")
        port = next((args[i + 1] for i, a in enumerate(args) if a == "--port" and i + 1 < len(args)), "")
        bits = [name] + ([f"{int(ctx):,} window"] if ctx.isdigit() else []) + ([f"port {port}"] if port else [])
        return ", ".join(bits)
    except Exception:  # noqa: BLE001
        return "the command is in memory/brain_notes.log"


def _note(line: str, show: str | None = None) -> None:
    """A line said, written to memory/brain_notes.log (kept, stamped) and beside the server's lines in
    memory/brain.log. `show`: what the console gets instead of the whole line ("" for nothing — the logs keep
    the whole; e.g. the door's command line, four lines of paths and flags on every wake). Never raises."""
    import datetime as _dt
    if show is None:
        print(f"  ({line})", flush=True)
    elif show:
        print(f"  ({show})", flush=True)
    stamp = _dt.datetime.now().strftime("%m-%d %H:%M:%S")
    for path, text in ((notes_file(), f"[{stamp}] {line}\n"), (log_file(), f"\n({line})\n")):
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a", encoding="utf-8") as f:
                f.write(text)
        except OSError:
            pass


def _secs(got: dict, field: str) -> float:
    """How long a slot call took, by the server's own clock (timings.<field>, ms), else by ours."""
    try:
        ms = (got.get("timings") or {}).get(field)
        return float(ms) / 1000 if ms is not None else float(got.get("took_s") or 0)
    except (TypeError, ValueError, AttributeError):
        return 0.0


TEMP_SUFFIX = ".new.bin"  # a save is written as <key>.new.bin and moved over <key>.bin only once it is whole


def _readings(folder: Path) -> list[Path]:
    """The saved readings in the folder, the oldest first (a save still being written is not one)."""
    try:
        files = [p for p in folder.glob("*.bin") if p.is_file() and not p.name.endswith(TEMP_SUFFIX)]
        return sorted(files, key=lambda p: p.stat().st_mtime)
    except OSError:
        return []


def _clear_temps(folder: Path | None, name: str = "*") -> None:
    """A half-written save taken away (<name>.new.bin; every one when name is "*": a crash mid-save)."""
    if folder is None:
        return
    try:
        for p in folder.glob(f"{name}{TEMP_SUFFIX}"):
            p.unlink(missing_ok=True)
    except OSError:
        pass


def _make_room(folder: Path, key: str) -> None:
    """Room before the save, not after — on a full RAM disk the save itself would fail. The folder is brought to
    BRAIN_SLOT_KEEP - 1 readings, the one about to be written counting toward the keep and an existing <key>.bin
    counting among those already there; the oldest go first, and <key>.bin — the last good reading of this very
    prompt — is never deleted before the new one is whole (it is replaced, not removed). So with keep 1 the
    others go and it stays. While the new one is written beside it, keep + 1 files can stand for that moment:
    the price of never losing the good one to a save that fails. 0 keeps them all."""
    try:
        keep = int(getattr(config, "BRAIN_SLOT_KEEP", 3) or 0)
    except (TypeError, ValueError):
        keep = 3
    if keep <= 0:
        return
    files = _readings(folder)
    excess = len(files) - max(keep - 1, 0)
    for p in [p for p in files if p.name != f"{key}.bin"]:
        if excess <= 0:
            break
        try:
            p.unlink()
            excess -= 1
            _note(f"let an older reading go: {p.stem}")
        except OSError:
            pass
    # …and the one exception to "never before the new one is whole": when the disk cannot hold the old
    # <key>.bin AND the new one side by side (a reading is 7.9 GB at 180K tokens, ~44 KB a token, so
    # ~11.5 GB at a full 262K window; two of them on a 16 GB RAM disk is the disk), the old goes first — a
    # save that then fails costs one cold read, which is less than a save that could never succeed. The new
    # one is as large as the window has grown since, so the old stays only when the disk holds one and a
    # half of it (otherwise 9.3 GB free beside a 7.9 GB old one keeps the old, and an 8.3 GB new one cannot fit)
    import shutil
    same = folder / f"{key}.bin"
    try:
        if same.is_file():
            have = same.stat().st_size
            free = shutil.disk_usage(str(folder)).free
            if free < int(have * 1.5):
                same.unlink()
                _note(f"let the last reading of this prompt go first: {key} ({have / 1e9:.1f} GB; {free / 1e9:.1f} GB free — "
                      "no room for two)")
    except OSError:
        pass


def _room_would_free(folder: Path, key: str) -> tuple[int, int]:
    """What _make_room would delete, counted, nothing deleted: (bytes freed in all, the size of <key>.bin when it is
    among them, else 0) — the same rules in the same order."""
    import shutil
    try:
        keep = int(getattr(config, "BRAIN_SLOT_KEEP", 3) or 0)
    except (TypeError, ValueError):
        keep = 3
    if keep <= 0:
        return 0, 0
    freed = 0
    files = _readings(folder)
    excess = len(files) - max(keep - 1, 0)
    for p in [p for p in files if p.name != f"{key}.bin"]:
        if excess <= 0:
            break
        try:
            freed += p.stat().st_size
            excess -= 1
        except OSError:
            pass
    same = folder / f"{key}.bin"
    try:
        if same.is_file():
            have = same.stat().st_size
            if shutil.disk_usage(str(folder)).free + freed < int(have * 1.5):
                return freed + have, have
    except OSError:
        pass
    return freed, 0


def _no_room_even_alone(folder: Path, key: str) -> bool:
    """BRAIN_KEEP_OLD_IF_NO_ROOM: a set-down once let the visit's last good reading go to make room, and then the new
    one did not fit even alone — nothing was saved, and the next message read the whole window cold. True when the new
    reading would not fit even after what _make_room would let go — then nothing is let go, the save is not begun,
    and the older reading stays, said in one line. False (the order as before) with the knob off, nothing to let go,
    room enough, or anything unreadable. Never raises."""
    if not getattr(config, "BRAIN_KEEP_OLD_IF_NO_ROOM", False):
        return False
    try:
        import shutil
        tokens = _slot_tokens()
        if tokens <= 0:
            return False
        need = int(tokens * _bytes_per_token() * 1.1)
        free = shutil.disk_usage(str(folder)).free
        if free >= need:
            return False
        freed, same = _room_would_free(folder, key)
        if freed <= 0 or free + freed >= need:
            return False  # nothing to let go (the "no room" line as before), or it fits once it is gone: as before
        old = same or max((p.stat().st_size for p in _readings(folder)), default=0)
        n_old = int(old / max(_bytes_per_token(), 1.0))
        _clear_temps(folder, key)
        _note(f"the reading wasn't saved: {key} — no room for it even alone ({tokens:,} tokens ≈ {need / 1.1 / 1e9:.1f} GB; "
              f"{(free + freed) / 1e9:.1f} GB there if the older one went); the older reading ({n_old:,} tokens) is kept — "
              "the server reuses it up to the first change")
        return True
    except Exception:  # noqa: BLE001 — the order as before
        return False


# BRAIN_KEEP_VISIT_READING. With BRAIN_SLOT_KEEP 1 the folder holds one reading, and a wake's step-down would let the
# open visit's reading go to save its own — the keeper's next message then reads the whole window cold. Two small
# records beside the door's mark say whose reading is whose: brain.visit — the key of the open visit's standing prompt
# (history[0]["_system"]), written by chat whenever a request of the visit is built with it (the keeper's turn, a
# pause, the fold's bell, a prefill); brain.served_by — the key of the last request this house sent and the door it
# came from (tools.DOOR in the process that sent it: "a wake", "a reverie", "the fold", "the afterglow"; "" for a visit
# and for the night). Neither is ever read by the friend. The rule holds at every step-down, not only a rest: a wake
# stepped down partway (the painter, the ears) while a visit is open re-reads its own window afterwards — nobody is
# waiting then, and the visit's reading is the one worth keeping.
VISIT_NAME = "brain.visit"
SERVED_BY_NAME = "brain.served_by"
VISIT_DOORS = ("the fold", "the afterglow")  # a prompt of its own that is still part of the visit: its save goes on as before


def _keeping() -> bool:
    return bool(getattr(config, "BRAIN_KEEP_VISIT_READING", False))


def _is_key(key) -> bool:
    return isinstance(key, str) and len(key) == 24 and all(c in "0123456789abcdef" for c in key)


def _records_usable() -> bool:
    """The two records are written only where the keeping rule can use them: the knob on, the door llama-server's,
    a slot folder named, BRAIN_SLOT_KEEP 1. Otherwise no file at all."""
    try:
        return (_keeping() and api() == "llama" and bool(str(getattr(config, "BRAIN_SLOT_DIR", "") or "").strip())
                and int(getattr(config, "BRAIN_SLOT_KEEP", 3) or 0) == 1)
    except Exception:  # noqa: BLE001
        return False


def _today() -> str:
    import datetime as _dt
    return _dt.date.today().isoformat()


def _write_record(name: str, data: dict) -> None:
    """A record beside the door's mark, written whole or not at all: a temp file in the same folder moved over it. A
    move refused (Windows, the file open elsewhere) leaves the old one as it was. Never raises."""
    tmp = None
    try:
        p = Path(config.MEMORY_DIR) / ".pids" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, p)
        tmp = None
    except Exception:  # noqa: BLE001 — a record, never the turn down
        pass
    finally:
        if tmp is not None:
            try:
                tmp.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass


def mark_visit_prompt(text: str, day: str = "") -> None:
    """The open visit's standing prompt is this one: its key and its day (history[0]["_system_day"]; today when none
    is given) kept beside the door's mark (brain.visit), so a step-down from any process of the house knows which
    saved reading is the visit's. Nothing unless the records can be used (_records_usable). Never raises."""
    if not _records_usable():
        return
    try:
        key = prompt_key([{"role": "system", "content": text or ""}])
        _write_record(VISIT_NAME, {"key": key, "day": str(day or _today()), "t": round(time.time(), 1)})
    except Exception:  # noqa: BLE001
        pass


def _served_by(key: str) -> None:
    """The key of the request just sent and the door it came from, beside the door's mark (brain.served_by).
    Nothing unless the records can be used (_records_usable). Never raises."""
    if not _records_usable():
        return
    try:
        import sys
        door = str(getattr(sys.modules.get("tools"), "DOOR", "") or "")  # never imported here: only read when loaded
        _write_record(SERVED_BY_NAME, {"key": key, "door": door, "t": round(time.time(), 1)})
    except Exception:  # noqa: BLE001
        pass


def _read_json(name: str) -> dict:
    try:
        d = json.loads((Path(config.MEMORY_DIR) / ".pids" / name).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except Exception:  # noqa: BLE001 — missing, unreadable or corrupt: says nothing
        return {}


def _keeps_visit_reading(folder: Path, key: str) -> bool:
    """True when this step-down must not save: the slot holds another prompt's reading (a wake's, a reverie's, the
    night's — not the visit's, nor its fold's or afterglow's), a visit is open (memory/visit_live, its last turn within
    BRAIN_KEEP_VISIT_HOURS), and the open visit's own reading is in the folder and younger than that — with
    BRAIN_SLOT_KEEP 1 saving this one would let the visit's go (or, on a full disk, need it gone). The visit's reading
    stays; this one is not saved, said in one line. False — the save goes on as before — with the knob off, a keep
    other than 1, or anything unreadable. Never raises."""
    if not _keeping():
        return False
    try:
        try:
            keep = int(getattr(config, "BRAIN_SLOT_KEEP", 3) or 0)
        except (TypeError, ValueError):
            return False
        if keep != 1:
            return False
        hours = float(getattr(config, "BRAIN_KEEP_VISIT_HOURS", 6) or 0)
        if hours <= 0:
            return False
        now = time.time()
        try:
            if now - (Path(config.MEMORY_DIR) / "visit_live").stat().st_mtime >= hours * 3600:
                return False  # the visit's last turn is too long ago
        except OSError:
            return False  # no visit open: the afterglow, /new or the night closed it
        rec = _read_json(VISIT_NAME)
        visit = str(rec.get("key") or "")
        if not _is_key(visit) or visit == key:
            return False  # the visit's own reading (a turn, a pause, the fold's bell, a prefill): saved as before
        if str(rec.get("day") or "") != _today():
            return False  # the visit's prompt is of another day (midnight passed): its next message rebuilds it, and the
            # reading of today's date — this one — is the nearer one then
        by = _read_json(SERVED_BY_NAME)
        door = str(by.get("door") or "") if by.get("key") == key else ""
        if door in VISIT_DOORS:
            return False  # the fold's afterglow, the visit's afterglow: part of the visit, as before
        saved = folder / f"{visit}.bin"
        try:
            if not saved.is_file() or now - saved.stat().st_mtime >= hours * 3600:
                return False  # nothing of the visit's to keep, or it has grown old
        except OSError:
            return False
        whose = {"a wake": "a wake's", "a reverie": "a reverie's"}.get(door, "not the visit's")
        tokens = _slot_tokens()
        _note(f"kept the visit's reading: {visit} — this one ({whose}{f', {tokens:,} tokens' if tokens else ''}) "
              f"is not saved: {key}")
        return True
    except Exception as e:  # noqa: BLE001 — the save as before
        _note(f"the visit's reading wasn't looked at ({type(e).__name__}: {e}) — saved as before")
        return False


def _before_stop(sure: bool = False) -> bool:
    """Right before the door is closed — the painter, the ears, the wedge-clearing, /release, the panel's
    Stop (a rest never closes it): slot 0's reading saved in BRAIN_SLOT_DIR under the key of the prompt the
    slot holds now (the state as it stands at the step-down: a restore matches byte for byte or not at all).
    Room is made first (_make_room); the save is written as <key>.new.bin and moved over <key>.bin only once
    the server says it is whole, so a save that fails — a full disk, a door that refuses — leaves the last
    good reading as it was and no half file behind. Nothing when there is no folder, the door is asleep, or
    it has served nothing since it came up. Never raises: a failed save is a line in the log, and the door is
    closed all the same.
    sure (an aside's: the door stays open): what was saved is measured against the count of the last reply under this
    key before it is moved over the last good one. Too far from it, it is thrown away and the last good one stays — unless room
    for it took the last reading there was: then it stays all the same, for a reading that shares only the beginning of the prompt
    is still used up to the first change, and none at all is not. No count written down: nothing is begun. False when the slot may
    not be taken."""
    folder = key = None
    try:
        try:
            import brain_find
            made = brain_find.ensure_slot_dir()  # the drive back after a remount, the folder gone with the old volume
            if made:
                _note(made + " before the save")
        except Exception:  # noqa: BLE001 — the save goes on with what is there
            pass
        folder, key = slot_dir(), _served_now()
        if folder is None or not key or not awake():
            _note("nothing to save before the stop: " + ("no slot folder (BRAIN_SLOT_DIR empty or missing)" if folder is None
                                                           else "the door served nothing yet" if not key
                                                           else "the door isn't answering"))
            return folder is None or not key
        if _keeps_visit_reading(folder, key):  # the open visit's reading is not let go for a wake's
            return True
        if sure and _slot_tokens() <= 0:
            _note(f"the reading wasn't saved: {key} — how much of it the slot holds was never written down")
            return False
        if _no_room_even_alone(folder, key):  # the older reading is not let go for a save that cannot fit
            return False
        had = bool(_readings(folder))
        _make_room(folder, key)
        bare = had and not _readings(folder)  # room for the new one took the last there was
        _clear_temps(folder, key)
        # the size known before the write (a save that ran until the disk was full left the RAM
        # disk counting blocks no file held): the slot's tokens times what a token weighed last time
        tokens = _slot_tokens()
        if tokens > 0:
            import shutil
            need = int(tokens * _bytes_per_token() * 1.1)
            try:
                free = shutil.disk_usage(str(folder)).free
            except OSError:
                free = need
            if free < need:
                ghost = _ghost(folder)
                _note(f"the reading wasn't saved: {key} — no room for it ({tokens:,} tokens ≈ {need / 1.1 / 1e9:.1f} GB; "
                      f"{free / 1e9:.1f} GB free in {folder}); the save was not begun"
                      + (f"; {ghost}" if ghost else ""))
                return False
        got = slot_save(f"{key}{TEMP_SUFFIX}")
        if got is None or got.get("error"):
            _clear_temps(folder, key)
            try:
                import shutil
                room = f"{shutil.disk_usage(str(folder)).free / 1e9:.1f} GB free in {folder}"
            except OSError:
                room = f"{folder} unreadable"
            why = str((got or {}).get("error") or "no answer")[:120]
            ghost = _ghost(folder)
            _note(f"the reading wasn't saved: {key} — the door refused the save ({why}; {room}; opened without "
                  "--slot-save-path?); " + ("no older one is left" if sure and bare else "the last good one stays")
                  + (f"; {ghost}" if ghost else ""))
            return False
        n, gb = int(got.get("n_saved") or 0), float(got.get("n_written") or 0) / 1e9
        off = sure and not -_aside_s("STUDY_SAVE_SLACK", 600) <= n - tokens <= SAVE_ABOVE
        if off and not bare:
            _clear_temps(folder, key)
            _note(f"the reading wasn't kept: {key} — its count ({n:,}) is not the last reply's ({tokens:,}); "
                  + ("the last good one stays" if (folder / f"{key}.bin").is_file() else "there was none of this prompt before it"))
            return False
        os.replace(folder / f"{key}{TEMP_SUFFIX}", folder / f"{key}.bin")
        if off:
            _note(f"{key}: saved, but its count ({n:,}) is not the last reply's ({tokens:,}) — the next reply may read more than usual")
        _learn_bytes_per_token(n, int(got.get("n_written") or 0))
        _note(f"saved the reading: {key} ({n:,} tokens, {gb:.1f} GB, {_secs(got, 'save_ms'):.1f} s)")
        return True
    except Exception as e:  # noqa: BLE001 — the stop goes on
        if folder is not None and key:
            _clear_temps(folder, key)
        _note(f"the reading wasn't saved: {type(e).__name__}: {e}")
        return False


def checkpointed() -> bool:
    """The door reads with checkpoints inside a long prompt (BRAIN_CHECKPOINT_EVERY, on a llama-server whose
    help names --checkpoint-every): a saved reading is then worth restoring for a prompt that shares only its
    beginning, and a wake's reading worth saving. False under Ollama, with the knob at 0, or on a stock server."""
    try:
        if api() != "llama" or int(getattr(config, "BRAIN_CHECKPOINT_EVERY", 0) or 0) <= 0:
            return False
        import brain_find
        server = brain_find.find_server()
        return bool(server) and "--checkpoint-every" in brain_find.help_text(server)
    except Exception:  # noqa: BLE001
        return False


def _restored_any(pid) -> bool:
    """Whether anything at all was restored into this door since it came up."""
    try:
        lines = _restored_file().read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return any(ln.split(" ", 1)[0] == str(pid) for ln in lines if ln.strip())


def _restore(key: str) -> None:
    """On the way back up: the saved reading of this prompt put into slot 0 before the request goes, so only
    the new words are read. Once per key and door: from then on the slot holds it. No folder, or no file for
    this key, is nothing to do; a restore that fails is a line in the log and the request reads cold — tried
    once all the same, since a later try would lay the older file over the reading made since."""
    global _restored_key, _restored_pid, _pending_restored
    try:
        if not key:
            return
        pid = _door_pid()
        if key == _restored_key and pid == _restored_pid:
            return
        # the slot holds this very prompt already, read live since the door came up — or another process of
        # the house restored it into this door: the file would lay an older reading over the one made since
        if _served_now() == key or _restored_into(pid, key):
            _restored_key, _restored_pid = key, pid
            return
        folder = slot_dir()
        if folder is None:
            return
        name, nearest = f"{key}.bin", ""
        if not (folder / name).is_file():
            # no reading of this very prompt: with checkpoints inside the prompt, the newest one kept shares
            # its beginning — the pages, the journal up to today's lines — and the server reuses it up to the first
            # change. Only into a door just come up (nothing served, nothing restored): a slot already holding
            # a reading is matched by the server as it is.
            kept = _readings(folder)
            if not kept or not checkpointed() or _served_now() or _restored_any(pid):
                return
            name, nearest = kept[-1].name, kept[-1].stem
        _restored_key, _restored_pid = key, pid
        _mark_restored(pid, key)
        got = slot_restore(name)
        if got is None or got.get("error"):
            _note(f"the reading wasn't restored: {name[:-4]} — read cold this once")
            return
        n, s = int(got.get("n_restored") or 0), _secs(got, "restore_ms")
        _pending_restored = {"tokens": n, "ms": round(s * 1000, 1)}
        if nearest:
            _note(f"restored the nearest reading: {nearest} for {key} ({n:,} tokens, "
                  f"{float(got.get('n_read') or 0) / 1e9:.1f} GB, {s:.1f} s) — the server reuses it up to the first change")
        else:
            _note(f"restored the reading: {key} ({n:,} tokens, {float(got.get('n_read') or 0) / 1e9:.1f} GB, {s:.1f} s)")
    except Exception as e:  # noqa: BLE001 — the request goes on, cold
        _note(f"the reading wasn't restored: {type(e).__name__}: {e}")


def _told(out: dict) -> dict:
    """The reply the engine gets, carrying the restore made for it (once: only the first reply after it)."""
    global _pending_restored
    if _pending_restored and isinstance(out, dict):
        out["restored"] = _pending_restored
        _pending_restored = None
    return out


def stop_door(why: str = "", save: bool = True) -> bool:
    """Close the brain's door: the process its mark names ended (taskkill /T /F on Windows; elsewhere TERM,
    KILL after STOP_GRACE_S), waited for until it is gone, the mark taken away. Closing the process is the
    unload: the card is free when this returns. False when there is no mark — the door is down, or it was
    opened some other way by hand (it answers, unmarked), which the engine never kills."""
    import doors

    st = door_status()
    if not st:
        return False
    try:
        pid = int(st.get("pid"))
    except (TypeError, ValueError):
        return False
    _note(f"closing the brain's door (pid {pid}{(': ' + why) if why else ''})")
    if save:
        with _at_the_door():  # never while a picture has the slot (STUDY_PICTURES): its reading is not the visit's
            _before_stop()
    else:
        _note("closed without a save: a wake's reading is never read twice (the clock and the journal move by the next), "
              "and the visit's stays for the next message", show="closed without a save — a wake's reading is never read twice")
    _forget()  # the slot goes with the process
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=STOP_WAIT_S,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
        hard = time.monotonic() + STOP_GRACE_S
        while not _gone(pid) and time.monotonic() < hard:
            time.sleep(0.1)
        if not _gone(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    deadline = time.monotonic() + STOP_WAIT_S
    while not _gone(pid) and time.monotonic() < deadline:
        time.sleep(0.1)
    _procs.pop(pid, None)
    doors.unmark(DOOR, pid=pid)
    if st.get("how") == "door":  # the engine's own run: its log says where it ended
        try:
            with open(log_file(), "a", encoding="utf-8") as f:
                f.write(f"\n(the engine closed the door{': ' + why if why else ''})\n")
        except OSError:
            pass
    return True


def ensure_up() -> bool:
    """The door is up before a reply goes through it: awake as it is (the engine's, or one opened by hand),
    else opened — so a brain stepped down for the painter, the ears or /release comes back on the next
    message by itself, its saved reading restored in post_chat when one is kept. False, with
    LAST_NOTE saying why, when it won't open."""
    global LAST_NOTE
    if api() != "llama" or awake():
        return True
    ok, LAST_NOTE = start_door()
    return ok


# ---- the door itself ------------------------------------------------------------------

@_through_the_door  # STUDY_PICTURES: a request of the friend's and a picture's reading never share the slot
def post_chat(payload: dict, timeout: float | None = None) -> dict:
    """One reply through the door, in Ollama's shape. Its failures are the BrainUnavailable
    the engine already catches from Ollama's, so every retry and rescue behaves the same. A door just
    come up gets the saved reading of this system prompt first, when one is kept (the saved read); the
    reply that follows carries `restored` (its tokens, its ms)."""
    from ollama_client import BrainUnavailable  # here, not above: ollama_client imports this file

    if not ensure_up():  # stepped down for the card (the painter, the ears, /release): opened again first
        raise BrainUnavailable(f"Can't reach llama-server at {url()}, and its door wouldn't open: {LAST_NOTE}  "
                               "(BRAIN_API = \"ollama\" is the way back)")
    key = prompt_key(payload.get("messages") or [])
    _restore(key)  # the saved reading of this prompt, when the door has just come up and one is kept
    timeout = timeout or config.REQUEST_TIMEOUT_S
    body = to_openai(payload)
    streamed = bool(payload.get("stream"))
    if streamed:
        # read as it is written (CHAT_STREAM_ABORT): the events, watched; the counters ride on the
        # last of them — timings beside finish_reason, usage on a chunk of its own when asked for
        body["stream"] = True
        body["stream_options"] = {"include_usage": True}
    req = urllib.request.Request(
        url() + "/v1/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    slow = (f"the brain took longer than {timeout:.0f}s to answer — "
            "it's probably busy chewing on something big (a long cold read). Wait a moment and try again.")
    out: dict = {}
    seam = _seam_begin(streamed)  # REPLY_SEAM_LOG: None with the knob off, and then nothing below looks at it
    read_through = False
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if streamed:
                out = _drink_openai(resp, seam)  # a runaway leaves the `with` early: the connection closes, the server stops
            else:
                whole = json.loads(resp.read().decode("utf-8"))
                if seam is not None:
                    seam.whole(whole)  # the unstreamed reply, tallied as one chunk of each kind
                out = from_openai(whole)
        read_through = True  # the reply was read to its end without a fault: the seam's count may run
    except urllib.error.HTTPError as e:
        try:
            err = json.loads(e.read().decode("utf-8", "replace")).get("error", "")
            detail = err.get("message", "") if isinstance(err, dict) else str(err)
        except Exception:
            detail = ""
        if body.get("logit_bias") and not _BANS_REFUSED:
            # a door that won't take the fence: it goes off for this run, said, and the next message goes without it
            _BANS_REFUSED.append(detail or f"HTTP {e.code}")
            raise BrainUnavailable(f"llama-server refused the banned strings (BRAIN_BANNED_STRINGS) — {detail or f'HTTP {e.code}'}; "
                                   "they are off until the engine restarts: say it again") from e
        raise BrainUnavailable(f"llama-server error on /v1/chat/completions: {detail or f'HTTP {e.code}'}") from e
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), TimeoutError):
            raise BrainUnavailable(slow) from e
        raise BrainUnavailable(
            f"Can't reach llama-server at {url()} — is it running? "
            f"(bat\\brain.bat starts it; BRAIN_API = \"ollama\" is the way back)  [{e}]"
        ) from e
    except (TimeoutError, OSError) as e:
        raise BrainUnavailable(slow + f"  [{type(e).__name__}: {e}]") from e
    finally:
        # what the slot holds now: the next step-down saves it under this name, and knows its size first
        _served(key, int(out.get("prompt_eval_count") or 0) + int(out.get("eval_count") or 0))
        _served_by(key)  # BRAIN_KEEP_VISIT_READING: which door sent it, for the keeping rule at the step-down
        if seam is not None:
            # REPLY_SEAM_LOG: the stream is closed now (the `with` is left) — counted with the door's tokenizer, judged,
            # one line in memory/seam.log; with REPLY_LOST_NOTE a reply that lost tokens carries `lost_tokens`. Never raises
            import sys as _sys
            _seam_close(seam, out, None if read_through else (_sys.exc_info()[1] or RuntimeError()))
    return _told(out)


def _ask(path: str, body: dict | None = None, timeout: float = 5, base: str | None = None) -> dict | None:
    """GET (or POST a body to) the door; the answer as a dict, or None when it doesn't answer. `base` asks
    another address whatever BRAIN_API says (the panel, which reads the file's knobs, not the imported ones)."""
    if base is None and api() != "llama":
        return None
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request((base or url()).rstrip("/") + path, data=data, method="GET" if body is None else "POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            got = json.loads(r.read().decode("utf-8"))
    except Exception:
        return None
    return got if isinstance(got, dict) else {"items": got}


def props(base: str | None = None) -> dict | None:
    """What the door holds (/props: the model, the window, is_sleeping), or None."""
    return _ask("/props", base=base)


def awake() -> bool:
    """The door answers and its model is on the card (not slept by --sleep-idle-seconds)."""
    p = props()
    return p is not None and not p.get("is_sleeping")


def slots(base: str | None = None) -> dict | None:
    """/slots: per slot the window, whether it is busy, the sampler. A list comes back as {"items": [...]}."""
    return _ask("/slots", base=base)


def slot_save(name: str) -> dict | None:
    """Save slot 0's reading to <--slot-save-path>/name; the server's answer, or None."""
    t0 = time.monotonic()
    got = _ask("/slots/0?action=save", {"filename": name}, timeout=getattr(_tl, "save_s", None) or 300)
    if got is not None:
        got.setdefault("took_s", round(time.monotonic() - t0, 2))
    return got


def slot_restore(name: str) -> dict | None:
    """Load a saved reading back into slot 0; the server's answer, or None."""
    t0 = time.monotonic()
    got = _ask("/slots/0?action=restore", {"filename": name}, timeout=300)
    if got is not None:
        got.setdefault("took_s", round(time.monotonic() - t0, 2))
    return got


def erase_slot() -> dict | None:
    """Clear slot 0's reading of its prompt (/slots/0?action=erase): the next request reads its
    prompt from zero. The cold rescue's reset under the door, which holds its model for as long
    as it runs and so has nothing to set down. The server's answer, or None (not "llama", the
    door down, or a door started without --slot-save-path, which every slot action needs)."""
    return _ask("/slots/0?action=erase", {}, timeout=60)
