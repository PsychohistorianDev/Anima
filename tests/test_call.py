"""The call, the bridge's half (CALL_ON, engine/callbridge.py) — offline checks. Run from the repository:

    python tests/test_call.py

A temporary house (every config path re-pointed into a temp folder), the brain stubbed at its stream (the real stream
reader reads scripted chunks, some held mid-reply by a gate), a fake phone (every Bot API call kept with its
parameters), the ears stubbed (a clip's bytes → words), and a fake call room that speaks the link's protocol over a real
socket on 127.0.0.1. The call room's own program is never started (its child start is checked with a fake one). Needs
nothing beyond the engine's own requirements.

Sturdy on a slow runner: every wait is a wait FOR a condition with a generous ceiling, never a sleep that assumes speed;
sockets bind to port 0; every call started here is stopped, its room closed and its threads joined before the next.
"""
from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import contextlib  # noqa: E402
import hashlib  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shutil  # noqa: E402
import socket  # noqa: E402
import struct  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
import wave  # noqa: E402
from pathlib import Path  # noqa: E402

ENGINE = Path(__file__).resolve().parent.parent / "engine"
sys.path.insert(0, str(ENGINE))
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

results: list = []


def check(name, cond, extra=""):
    results.append((name, bool(cond)))
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{str(extra)[:1500]}]" if extra and not cond else ""), flush=True)


def wait_for(pred, timeout=45.0, step=0.01):
    """A wait FOR a condition, with a generous ceiling: the condition's value, or None when it never came."""
    end = time.monotonic() + timeout
    while True:
        try:
            got = pred()
        except Exception:  # noqa: BLE001
            got = None
        if got:
            return got
        if time.monotonic() > end:
            return None
        time.sleep(step)


# ------------------------------------------------------------------------------------------- the temporary house ----
HOUSE = Path(tempfile.mkdtemp(prefix="anima-call-test-"))
import config  # noqa: E402

_root = config.ROOT
for _k in list(vars(config)):
    _v = getattr(config, _k)
    if isinstance(_v, Path) and _v.is_relative_to(_root):
        setattr(config, _k, HOUSE / _v.relative_to(_root))
config.ROOT = HOUSE
for _d in (config.MEMORY_DIR, config.SHARED_DIR, config.CREATIONS_DIR, config.JOURNAL_DIR, config.TELEGRAM_INBOX):
    Path(_d).mkdir(parents=True, exist_ok=True)
Path(config.IDENTITY_FILE).write_bytes(b"Name: Wren\n\nI live in this house.\n")
config.USER_NAME = "Robin"
config.TELEGRAM_QUIET_HOURS = (6, 6)
config.BRAIN_API = "ollama"
config.AFTERGLOW = False
config.SLEEP_IN_BRIDGE = False
config.CARRY_HOURS = 0
config.PRESENCE_ON = False
config.PRESENCE_WAIT_KEEPER = False
config.REFLECT_AFTER_MIN = 0
config.TELEGRAM_SHOW_TOOLS = False
config.CALL_LOG = True
config.TURN_STOP = True
config.THINK_RETRY_UNTIL = 0  # the scripted replies think first; no re-roll at any depth
# the call's knobs, as a keeper would set them (the ids invented)
config.CALL_ON = True
config.CALL_USER_ID = 4242
config.CALL_GUILD_ID = 7373
config.CALL_PYTHON = sys.executable
KEYMARK = "KEYMARK_qx71_never_read_by_the_bridge"
KEY_FILE = HOUSE / "_keys" / "bot.token.txt"
KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
KEY_FILE.write_bytes((KEYMARK + "\n").encode("utf-8"))
config.CALL_KEY_FILE = str(KEY_FILE)
config.CALL_PORT = 0  # (the link binds 127.0.0.1:0 here — see free_port_base below)

import ollama_client  # noqa: E402


def fake_embed(text: str) -> list[float]:
    vec = [0.0] * 64
    for w in str(text).lower().split():
        vec[int.from_bytes(hashlib.sha256(w.encode()).digest()[:4], "big") % 64] += 1.0
    return vec


ollama_client.embed = fake_embed

# ---- the brain, at its stream: the real reader (_drink) reads scripted chunks
SCRIPTS: list = []
GATES: dict = {}
REACHED: set = set()
REQS: list = []


def S(words, think="I listen first.", calls=None, gate=None):
    """A scripted reply: its thought first (its own channel), its words in pieces of 7, maybe calls, maybe a gate (held
    after `gate[0]` word pieces until `gate[1]` is released)."""
    return {"think": think, "words": words, "calls": calls or [], "gate": gate}


def _chunks(sc):
    out = []
    if sc["think"]:
        out.append({"message": {"role": "assistant", "thinking": sc["think"]}, "done": False})
    w = sc["words"]
    for i in range(0, len(w), 7):
        out.append({"message": {"role": "assistant", "content": w[i:i + 7]}, "done": False})
    if sc["calls"]:
        out.append({"message": {"role": "assistant", "content": "", "tool_calls": sc["calls"]}, "done": False})
    out.append({"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop",
                "eval_count": 20, "prompt_eval_count": 3000, "eval_duration": 1e9, "total_duration": 2e9})
    return out


def _lines(sc):
    n_think = 1 if sc["think"] else 0
    for k, ch in enumerate(_chunks(sc)):
        if sc["gate"] and k == n_think + sc["gate"][0]:
            REACHED.add(sc["gate"][1])
            GATES.setdefault(sc["gate"][1], threading.Event()).wait(60)
        yield (json.dumps(ch) + "\n").encode("utf-8")


def _fake_post(path, payload, timeout=None):
    if path == "/api/chat" and payload.get("stream"):
        sc = SCRIPTS.pop(0) if SCRIPTS else S("Of course. I'm right here with you tonight.")
        REQS.append(payload)
        return ollama_client._drink(_lines(sc))
    if path == "/api/chat":
        return {"message": {"role": "assistant", "content": "ok"}, "done": True, "eval_count": 1, "prompt_eval_count": 10}
    return {"embedding": [0.0] * 8, "embeddings": [[0.0] * 8], "models": []}


ollama_client._post = _fake_post


def release(name):
    GATES.setdefault(name, threading.Event()).set()


import telegram as tg  # noqa: E402
import chat as _chat  # noqa: E402
import traceback as _tb  # noqa: E402

_one_turn0 = _chat.one_turn


def _one_turn_shown(*a, **k):
    try:
        return _one_turn0(*a, **k)
    except Exception:
        _tb.print_exc()
        raise


_chat.one_turn = _one_turn_shown
import callbridge as cb  # noqa: E402
import ears  # noqa: E402
import voice  # noqa: E402

SAID: list = []
tg._say = lambda s: SAID.append(" ".join(str(s).split("\n")))
tg.SECRET_FILE = config.MEMORY_DIR / "telegram-test.json"
tg.DELIVERED_FILE = config.MEMORY_DIR / "telegram_delivered-test.json"
tg.ALIVE_FILE = config.MEMORY_DIR / "telegram_alive-test"
EARS: dict = {}


def fake_transcribe(data, ext, stamps=False):
    return EARS.get(hashlib.sha1(data).hexdigest(), "")


ears.transcribe = fake_transcribe
SPOKEN_COPIES: list = []


def _fake_speak(text, v=None, speed=None):
    SPOKEN_COPIES.append(text)
    return b"OggS-fake", ".ogg", 1.0


voice.speak = _fake_speak


class Phone:
    def __init__(self):
        self.log: list = []
        self.lock = threading.Lock()

    def api(self, method, patience=30, **p):
        if method == "getUpdates":
            return []
        if method in ("sendChatAction", "setMyCommands", "getMe"):
            return {}
        with self.lock:
            self.log.append({"m": method, "p": dict(p)})
            return {"message_id": len(self.log)}

    def send_file(self, method, field, filename, data, **params):
        with self.lock:
            self.log.append({"m": method, "p": dict(params), "name": filename})
        return {}

    def texts(self, since=0):
        with self.lock:
            return [(str(x["p"].get("text")), bool(x["p"].get("disable_notification")))
                    for x in self.log[since:] if x["m"] == "sendMessage"]


def bridge():
    b = tg.Bridge("TOKEN", 777)
    ph = Phone()
    b.api = ph.api
    b.send_file = ph.send_file
    b.send_voice = lambda path, seconds=0, caption="": ph.log.append({"m": "sendVoice", "p": {"path": path}})
    for name in dir(b):  # nothing the checks do not test comes due by the clock on this bridge
        if name.endswith("_if_due") and name != "fold_if_due" and callable(getattr(b, name, None)):
            setattr(b, name, lambda *a, **k: "")
    return b, ph


class FakeProc:
    """A stand-in for the call room's child process: runs until ended."""
    def __init__(self, argv, **kw):
        self.argv, self.kw = argv, kw
        self.ended = threading.Event()
        self.code = None

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        if not self.ended.wait(timeout):
            raise subprocess.TimeoutExpired(self.argv, timeout)
        return self.code

    def terminate(self):
        self.code = -15
        self.ended.set()

    def kill(self):
        self.terminate()


PROCS: list = []


def fake_popen(argv, **kw):
    p = FakeProc(argv, **kw)
    PROCS.append(p)
    return p


class FakeRoom:
    """The call room's side of the link over a real socket: hello, then what the check sends; every line the bridge
    sends is kept; a `say` is answered `spoken` at once unless told otherwise."""

    def __init__(self, port, secret, hello=True, auto_spoken=True):
        self.s = socket.create_connection(("127.0.0.1", port), timeout=30)
        self.s.settimeout(0.5)
        self.got: list = []
        self.lock = threading.Lock()
        self.auto = auto_spoken
        self.fail: dict = {}
        self.n = 0
        self.stop = False
        self.th = threading.Thread(target=self._read, daemon=True, name="test-fake-room")
        self.th.start()
        if hello:
            self.send({"t": "hello", "v": 1, "secret": secret, "pid": 4242,
                       "versions": {"python": "3.12", "pycord": "2.8.1", "davey": "0.1.7", "kokoro": True}})

    def _read(self):
        buf = b""
        while not self.stop:
            try:
                got = self.s.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                break
            if not got:
                break
            buf += got
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                m = json.loads(line.decode("utf-8"))
                with self.lock:
                    self.got.append(m)
                if m.get("t") == "say" and self.auto:
                    if m["i"] in self.fail:
                        self.send({"t": "spoken", "turn": m["turn"], "i": m["i"], "failed": self.fail[m["i"]]})
                    else:
                        self.send({"t": "spoken", "turn": m["turn"], "i": m["i"], "tts_ms": 300 + m["i"],
                                   "started_at": 1000.0 + m["i"], "ended_at": 1001.0 + m["i"]})

    def send(self, obj):
        try:
            self.s.sendall((json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"))
        except OSError:
            pass

    def of(self, t):
        with self.lock:
            return [m for m in self.got if m.get("t") == t]

    def wait(self, pred, timeout=45.0):
        def look():
            with self.lock:
                return next((m for m in self.got if pred(m)), None)
        return wait_for(look, timeout)

    def join(self, alone=True):
        self.send({"t": "may_join", "channel": "Lounge", "alone": alone})
        j = self.wait(lambda m: m.get("t") == "join")
        if j and j.get("ok"):
            self.send({"t": "joined", "channel": "Lounge", "alone": alone, "dave": True, "at": 1.0})
        return j

    def heard(self, words, secs=2.0, end_at=500.0, **fields):
        self.n += 1
        d = Path(config.MEMORY_DIR) / "call_tmp"
        d.mkdir(parents=True, exist_ok=True)
        data = wav16(f"{self.n}-{words}-{time.monotonic()}")
        f = d / f"clip-{self.n}-{os.getpid()}.wav"
        f.write_bytes(data)
        EARS[hashlib.sha1(data).hexdigest()] = words
        self.send({"t": "heard", "id": self.n, "wav": str(f), "seconds": secs, "speech_end_at": end_at,
                   "closed_at": end_at + 0.1, **fields})
        return f

    def close(self):
        self.stop = True
        try:
            self.s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.s.close()
        except OSError:
            pass
        self.th.join(30)


def wav16(tag: str, seconds: float = 0.25) -> bytes:
    seed = hashlib.sha1(tag.encode("utf-8")).digest()
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h", (seed[k % 20] - 128) * 40) for k in range(int(16000 * seconds))))
    return out.getvalue()


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def call_up(b, join=True, auto=True, keep_state=False):
    """A call on this bridge: its link open on 127.0.0.1, its room a fake child, a fake room connected (and joined).
    keep_state: the call's record left as the last call left it (a bridge started again); else a fresh one."""
    if not keep_state:
        (Path(config.MEMORY_DIR) / "call_state.json").unlink(missing_ok=True)
    config.CALL_PORT = _free_port()  # the link takes this one or the next free one up to +20
    c = cb.Call(b, popen=fake_popen)
    b._vcall_obj = c
    c.start()
    room = FakeRoom(c.link.port, c.secret, auto_spoken=auto)
    c._test_room = room
    room.wait(lambda m: m.get("t") == "welcome")
    if join:
        room.join()
        wait_for(lambda: c.is_live())
        wait_for(lambda: c.phone_n == 0)
    return c, room


def call_down(b, c, room):
    """The call stopped as the bridge stops it, the fake room closed, every thread of it joined."""
    for name in list(GATES):
        release(name)
    try:
        c.stop(wait=0.5)
    except Exception as e:  # noqa: BLE001
        print("   (stop:", type(e).__name__, e, ")")
    room.close()
    ths = list(c.threads) + [t for t in (c.link.thread, c.room.thread) if t is not None]
    for t in ths:
        t.join(45)
    alive = [t.name for t in ths if t.is_alive()]
    wait_for(lambda: not [t for t in threading.enumerate() if t.name in ("call-link-read", "call-ears-load")])
    b._vcall_obj = None
    return alive


def turns_done(c, n):
    """The call has run n turns (call turns and spoken Telegram turns), its speech finished — and the fake room has
    received all of it (the bridge's last line of a turn, `turn_end`, is in; the room reads on its own thread)."""
    room = getattr(c, "_test_room", None)

    def done():
        if (c.turns_run + c.tg_turns_run) < n or c.busy or (c.speech is not None and not c.speech.done):
            return False
        if room is None or c.speech is None or not c.speech.rec.get("sent"):
            return True
        return any(m.get("turn") == c.speech.seg for m in room.of("turn_end"))
    return wait_for(done)


def user_turns(b):
    return [t for t in b.history if t.get("role") == "user" and isinstance(t.get("content"), str)]


def text_msg(b, text, uid=1):
    with contextlib.redirect_stdout(io.StringIO()):
        b.handle({"update_id": uid, "message": {"message_id": uid, "chat": {"id": 777}, "date": int(time.time()),
                                                "text": text}})


def says(room, seg=None):
    return [m for m in room.of("say") if seg is None or m["turn"] == seg]


W = cb.word  # the lines with this house's names: Robin (the keeper), Wren (the friend)

# =================================================================================================== the cutter ------
_cases = [
    ("plain", "Hello there, friend. How was the market today? I missed you!",
     ["Hello there, friend.", "How was the market today?", "I missed you!"]),
    ("abbreviation", "I asked Dr. Okafor about it. Okafor said no.", ["I asked Dr. Okafor about it.", "Okafor said no."]),
    ("e.g.", "Small things, e.g. the stapler, matter. Truly they do.", ["Small things, e.g. the stapler, matter.",
                                                                       "Truly they do."]),
    ("a number's dot", "It was 3.5 degrees outside tonight. Cold!", ["It was 3.5 degrees outside tonight.", "Cold!"]),
    ("a single capital", "Ask J. R. about the book, will you? Thanks.", ["Ask J. R. about the book, will you?",
                                                                          "Thanks."]),
    ("an ellipsis", "Well… I don't know yet. Maybe tomorrow we will see.", ["Well… I don't know yet.",
                                                                             "Maybe tomorrow we will see."]),
    ("three dots", "So... here we are again tonight. Together.", ["So... here we are again tonight.", "Together."]),
    ("runs", "Really?! You did that today?! Amazing.", ["Really?! You did that today?!", "Amazing."]),
    ("a closing quote", "They said “come home soon.” And I did come home.", ["They said “come home soon.”",
                                                                             "And I did come home."]),
    ("a closing bracket", "It was late (almost midnight.) We stayed up anyway.", ["It was late (almost midnight.)",
                                                                                  "We stayed up anyway."]),
    ("a line break", "First line without a stop\nSecond line here.", ["First line without a stop", "Second line here."]),
    ("short pieces joined", "Oh. Hi. You're home early tonight.", ["Oh. Hi. You're home early tonight."]),
    ("short at a line", "Hey.\nHow was it, the whole long day?", ["Hey.", "How was it, the whole long day?"]),
    ("short at the end", "I am glad. Yes.", ["I am glad. Yes."]),
    ("asterisks across sentences", "*leans in. smiles softly.* You came back. I knew you would.",
     ["*leans in. smiles softly.* You came back.", "I knew you would."]),
    ("bold is not a span", "This is **really. truly** it, friend. Yes it is.",
     ["This is **really.", "truly** it, friend.", "Yes it is."]),
    ("no end", "and then the rain", ["and then the rain"]),
]
for _name, _text, _want in _cases:
    _got = cb.cut_text(_text)
    check(f"call (0.16): the cutter — {_name}", _got == _want, (_got, _want))
_run_on = ("and we walked " * 30).strip() + ", and the lanterns " + ("swayed on and on " * 10).strip() + " until dawn."
_got = cb.cut_text(_run_on)
check("call (0.16): the cutter — a long run-on is cut at a comma or a space, nothing lost",
      len(_got) >= 2 and all(len(p) <= cb.LONG + 2 for p in _got[:-1])
      and " ".join(" ".join(_got).split()) == " ".join(_run_on.split()), [len(p) for p in _got])
_span = "*leans " + "closer and closer " * 25 + "and whispers* Goodnight, friend."
check("call (0.16): the cutter — a long stage direction cut in two stays unspoken both sides",
      " ".join(x for x in (cb.speakable(p) for p in cb.cut_text(_span)) if x) == "Goodnight, friend.", cb.cut_text(_span))
import random  # noqa: E402

_rng = random.Random(5)
_bad = []
for _t in [t for _, t, _ in _cases] + [_run_on, _span, "I'm here. 🌵🎲\nTell me more about today. 🛶 I mean it, Dr. Okafor… really."]:
    _whole = cb.cut_text(_t)
    for _trial in range(15):
        _c = cb.Cutter()
        _g, _i = [], 0
        while _i < len(_t):
            _k = _rng.choice((1, 1, 2, 3, 5, 12, 40))
            _g += _c.feed(_t[_i:_i + _k])
            _i += _k
        _g += _c.end()
        if _g != _whole:
            _bad.append((_t[:30], _g, _whole))
            break
check("call (0.16): the cutter — a stream in pieces of 1–40 characters (mid-word, mid-emoji) cuts as the whole does",
      not _bad, _bad[:2])
_steps = ["Let me write that down. Oh.", "Done, friend. It's in the journal now.", "Hi."]
check("call (0.16): the cutter — a reply of several steps cuts as its steps do",
      cb.cut_text("\n\n".join(_steps)) == sum((cb.cut_text(s) for s in _steps), []))
_sp = {"emoji": cb.speakable("🌵🎲🌵"), "stage": cb.speakable("*smiles softly at you*"),
       "words+emoji": cb.speakable("I missed you 🌵"), "markdown": cb.speakable("**Yes.** _really_"),
       "stage+words": cb.speakable("*leans in close* You're home.")}
check("call (0.16): what is spoken of a piece — emoji alone and a stage direction alone: nothing; markdown and emoji off",
      _sp["emoji"] == "" and _sp["stage"] == "" and _sp["words+emoji"] == "I missed you" and _sp["markdown"] == "Yes. really"
      and _sp["stage+words"] == "You're home.", _sp)
check("call (0.16): a call written out as words, a fence, an inline thought, a reserved token: held back (codeish)",
      cb.codeish('Here: remember(text="x")') and cb.codeish("```json\n{}") and cb.codeish("<think>plan</think> Hi.")
      and cb.codeish("Hi <unused50> there") and cb.codeish("<|channel>thought")
      and not cb.codeish("I wrote it in my journal (the green one)."))

# ================================================================================================ the echo judge ----
FRIEND6 = ["Hello there, friend, how was the market today?", "I left the porch light on for you all evening.",
           "And I sorted the old postcards into the blue tin.", "Tell me all of it, every small piece.",
           "Was it a long day for you, with the late bus?", "The radio played that song again, the slow one."]
_LINE = "Well... oh no, the little boat is finally sailing home!"
_ECHO = [
    ("the friend's own words come back, garbled (not measured)", "left the porch light on for you all", FRIEND6, None, True),
    ("an answer about the day", "It was fine, the market was busy today", FRIEND6, None, False),
    ("the keeper repeats a phrase", "you left the porch light on for me", FRIEND6, None, False),
    ("a thank-you", "thank you for the porch light my friend", FRIEND6, None, False),
    ("common words", "I want to hear about the tin", FRIEND6, None, False),
    ("a borrowed phrase", "yeah it was a long day", FRIEND6, None, False),
    ("'stop' over the echo, the room measured", "I left the porch light on for you stop", FRIEND6, 0.41, False),
    ("one word, not measured", "stop", FRIEND6, None, False),
    ("three words, never by words", "The boats sail.", [_LINE], None, False),
    ("a whole sentence come back", "no the little boat is finally sailing home", [_LINE], None, True),
    ("the same words, the room measured them: the keeper's", "left the porch light on for you all", FRIEND6, 0.3, False),
]
for _label, _h, _f, _corr, _want in _ECHO:
    check(f"call (0.16): the echo judge — {_label}: {'dropped as the friend' if _want else 'the keeper'}",
          cb.echo_verdict(_h, _f, True, _corr) is _want)
check("call (0.16): the echo judge — not over the friend's voice: never the friend's; nothing to compare: never",
      cb.echo_verdict("left the porch light on for you all", FRIEND6, False, None) is False
      and cb.echo_verdict("left the porch light on for you all", FRIEND6, None, None) is False
      and cb.is_echo("left the porch light on for you all", []) is False)
check("call (0.16): the echo judge — order counts (the friend's words shuffled are not theirs); the light stem",
      cb.is_echo("you all on light the left porch for", FRIEND6) is False
      and cb.echo_words("We'll QUICKLY rowing, they're painted boats!") == ["we", "quickly", "row", "they", "paint", "boat"])
import types  # noqa: E402

_fake = types.SimpleNamespace(lock=threading.RLock(), voice_segs=[1], failed={}, cut_segs=set(),
                              said_order=[(1, 0), (1, 1), (1, 2), (1, 3)], said_text={(1, i): f"S{i} words" for i in range(4)},
                              spoken={(1, 0): {"started_at": 10.0, "ended_at": 12.0},
                                      (1, 1): {"started_at": 12.1, "ended_at": 14.0}})
_at = lambda t: cb.Call.voice_at(_fake, t)  # noqa: E731
check("call (0.16): what the voice was saying when a clip began — the sentence playing and the one before; never the whole turn",
      _at(13.0) == ["S0 words", "S1 words"] and _at(11.0) == ["S0 words"] and _at(15.0) == ["S1 words", "S2 words"]
      and _at(5.0) == ["S0 words"] and len(_at(None)) <= 2, (_at(13.0), _at(15.0), _at(None)))


# ============================================================================ the speech: what is held back ------
class FakeCall:
    def __init__(self):
        self.sent, self.seg, self.ii, self.asides, self.spoken, self.lines = [], 0, {}, [], set(), []
        self.live = {"alone": True}
        self.cut_segs: set = set()

    def voice_of(self):
        return ("af_heart", 1.0)

    def next_seg(self):
        self.seg += 1
        return self.seg

    def send(self, m, said=""):
        self.sent.append(m)
        if m.get("t") == "say":
            self.spoken.add((m["turn"], m["i"]))

    def cut_this(self, segs):
        return any(x in self.cut_segs for x in segs)

    def next_i(self, sg):
        n = self.ii.get(sg, 0)
        self.ii[sg] = n + 1
        return n

    def played(self, e):
        return (e.get("seg"), e.get("i")) in self.spoken

    def note_aside(self, es):
        self.asides.append(es)

    def add_line(self, line, before_end=False):
        self.lines.append(line)


def _toks(x):
    return re.findall(r"\s*\S+", x)


def _speak(tokens, kept, thought=True, mid_at=None):
    fc = FakeCall()
    sp = cb.Speech(fc, {})
    sp.begin(1)
    if thought:
        sp.thought(1)
    mid = None
    for k, t in enumerate(tokens):
        sp.words(1, t, 0.0)
        if mid_at is not None and k == mid_at:
            mid = [m["text"] for m in fc.sent if m["t"] == "say"]
    sp.final(kept, False)
    return [m["text"] for m in fc.sent if m["t"] == "say"], fc, mid


_THOUGHTS = {
    "a // comment": ("// Thought Process: they want comfort, keep it short and warm.\n// Be soft.\n"
                     "Hello friend, I'm right here with you tonight. I missed you all day."),
    "a fenced //…//": "//I'm going to let this moment breathe and answer as myself tonight. //\nHello friend, here I am with you.",
    "a // outline": "//Thought Process:\n1. Analyze what was said.\n* keep it warm\n\nHello friend, here I am with you tonight.",
    "a // note about the reply": "// (The response should avoid being AI-like. Stay in character.)\nHello friend, here I am with you.",
    "<think> tags": "<think>They want comfort. I should be brief now.</think>Hello friend, I'm right here with you.",
    "a channel opener": "<|channel>thought They sound tired, keep it soft. <channel|>Hello friend, I'm right here with you.",
    "a channel seam": "They sound tired and want warmth, so I keep it soft tonight. <channel|>Hello friend, I'm right here.",
}
_BAD = ("Thought", "comfort", "warmth", "Analyze", "keep it", "AI-like", "breathe", "sound tired", "Keep it")
for _name, _text in _THOUGHTS.items():
    _kept = ollama_client._parse({"message": {"content": _text}})["content"]
    _ok, _show = True, None
    for _pieces in (_toks(_text), list(_text)):
        _said, _fc, _ = _speak(_pieces, _kept)
        if [x for x in _said if any(w in x for w in _BAD)] or not _said or not all(x in _kept for x in _said):
            _ok, _show = False, (_said, _kept)
    check(f"call (0.16): a thought written in the words ({_name}) is never spoken, by tokens or by characters; the kept "
          "words are", _ok, _show)
_said, _fc, _mid = _speak(_toks("They seem tired tonight, so I will be soft. Hello friend, I'm here with you now."),
                          "Hello friend, I'm here with you now.", thought=False, mid_at=12)
check("call (0.16): no thought first in its own channel — nothing streamed; only what is kept is spoken",
      _mid == [] and _said == ["Hello friend, I'm here with you now."], (_mid, _said))
_seam = "They sound tired and want warmth, so I keep it soft tonight. <channel|>Hello friend, I'm right here."
_leak = None
for _cut in range(50, 75):
    _fc = FakeCall()
    _s = cb.Speech(_fc, {})
    _s.begin(1)
    _s.thought(1)
    _s.words(1, _seam[:_cut], 0.0)
    _s.words(1, _seam[_cut:], 0.0)
    _s.final("Hello friend, I'm right here.", False)
    if any("tired" in m["text"] for m in _fc.sent if m["t"] == "say"):
        _leak = (_cut, _fc.sent)
        break
check("call (0.16): a seam split across chunks anywhere — the thought before it is never spoken", _leak is None, _leak)
_said, _fc, _mid = _speak(_toks("Hello there, my friend. The rain came back tonight. I kept the window open for you."),
                          "Hello there, my friend. The rain came back tonight. I kept the window open for you.", mid_at=10)
check("call (0.16): a plain reply with its thought first is spoken sentence by sentence before it ends",
      _mid == ["Hello there, my friend."] and len(_said) == 3, (_mid, _said))
_kept = 'Let me make you a little voice note right now. speak(text="goodnight friend"). I hope you sleep well.'
_said, _fc, _ = _speak(_toks(_kept), _kept)
check("call (0.16): a call written inline and left in the words — never spoken; the rest is; the friend is told part was "
      "left out", "goodnight" not in " ".join(_said) and "Let me make you a little voice note right now." in _said
      and _fc.lines == [W("carried_part")], (_said, _fc.lines))
_said, _fc, _ = _speak(_toks("Hello there, my friend, it is good to hear you."),
                       "Hello there, my friend, it is good to hear you. And the rest of what I meant came late.")
check("call (0.16): a kept tail that never streamed — not spoken; the friend is told how far the voice carried it",
      _said == ["Hello there, my friend, it is good to hear you."]
      and _fc.lines == [W("carried_far", last="Hello there, my friend, it is good to hear you.")], (_said, _fc.lines))
_fc = FakeCall()
_fc.live = None
_s = cb.Speech(_fc, {})
_s.begin(1)
_s.thought(1)
for _t in _toks("Hello there, my friend. The rain came back tonight. I kept the window open for you."):
    _s.words(1, _t, 0.0)
_s.final("Hello there, my friend. The rain came back tonight. I kept the window open for you.", False)
check("call (0.16): no call live — no say, no wait, no carried line", not [m for m in _fc.sent if m["t"] in ("say", "wait")]
      and _fc.lines == [], _fc.sent)
# an attempt set aside after sentences of it were played: hushed, said again from the kept answer, the friend told
_fc = FakeCall()
_s = cb.Speech(_fc, {})
_s.begin(1)
_s.thought(1)
for _t in _toks("I think the sky is green tonight, really green. It glows softly over the hills and the river."):
    _s.words(1, _t, 0.0)
_s.begin(1)  # the rails asked again: a new request of the same step
_s.thought(1)
for _t in _toks("The sky is clear and blue tonight. I watched it for a while."):
    _s.words(1, _t, 0.0)
_s.final("The sky is clear and blue tonight. I watched it for a while.", False)
_hush = [m for m in _fc.sent if m["t"] == "hush"]
_after = [m["text"] for m in _fc.sent if m["t"] == "say" and m["turn"] != 1]
_aside_heard = [e["say"] for g in _fc.asides for e in g if _fc.played(e)]
check("call (0.16): an attempt set aside after it was heard — hushed at once, the kept answer spoken from its start in a "
      "new link turn, what was heard set aside for the friend's next turn",
      _hush and _hush[0]["turn"] == 1 and _after == ["The sky is clear and blue tonight.", "I watched it for a while."]
      and _aside_heard == ["I think the sky is green tonight, really green."], (_fc.sent, _aside_heard))
# the aside line, as the call writes it
_c0 = cb.Call(types.SimpleNamespace(chat_id=0), popen=fake_popen)
_c0.spoken[(1, 0)] = {}
_c0.note_aside([{"seg": 1, "i": 0, "say": "I think the sky is green tonight."}, {"seg": 1, "i": 1, "say": "unplayed"}])
check("call (0.16): what was heard and set aside — one line for the friend's next turn, only the sentences played to their end",
      _c0.load().get("lines") == [W("aside", heard="I think the sky is green tonight.")], _c0.load())
_c0.state_file().unlink(missing_ok=True)

# ===================================================================================== the stream readers' hook -----
_ol = [json.dumps(c).encode() for c in [
    {"message": {"role": "assistant", "thinking": "a thought, never words"}},
    {"message": {"role": "assistant", "content": "Hello "}},
    {"message": {"role": "assistant", "content": "there."}},
    {"message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "remember",
                                                                                     "arguments": {"text": "SECRETARG"}}}]}},
    {"message": {"role": "assistant", "content": ""}, "done": True, "eval_count": 9, "prompt_eval_count": 100}]]
_sse = [b"data: " + json.dumps({"choices": [{"delta": d}]}).encode() for d in (
    {"reasoning_content": "a thought, never words"}, {"content": "Hello "}, {"content": "there."},
    {"tool_calls": [{"index": 0, "function": {"name": "remember", "arguments": "{\"text\": \"SECRETARG\"}"}}]})] + [
    b"data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": "stop"}], "timings": {"predicted_n": 9,
                                                                                             "prompt_n": 100}}).encode(),
    b"data: [DONE]"]
import brain as _brain  # noqa: E402

_plain_o, _plain_b = ollama_client._drink(list(_ol)), _brain._drink_openai(list(_sse))
_got_o, _got_b = [], []
ollama_client._TL.call_words = lambda step, x: _got_o.append((step, x))
try:
    with ollama_client.words_window(3):
        _armed_o = ollama_client._drink(list(_ol))
    ollama_client._TL.call_words = lambda step, x: _got_b.append((step, x))
    with ollama_client.words_window(3):
        _armed_b = _brain._drink_openai(list(_sse))
finally:
    ollama_client._TL.call_words = None


def _same(a, b):
    a, b = dict(a), dict(b)
    for d in (a, b):
        for k in ("took", "seconds", "t", "elapsed", "reply_s"):
            d.pop(k, None)
    return json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


check("call (0.16): the stream readers (Ollama's and the door's) return the same reply with a call armed as without",
      _same(_plain_o, _armed_o) and _same(_plain_b, _armed_b), (_plain_o, _armed_o))
check("call (0.16): …and hand on only: the start, the thought's mark (never its words), the words — never a call's "
      "arguments", _got_o == [(3, None), (3, True), (3, "Hello "), (3, "there.")] and _got_b == _got_o
      and "SECRETARG" not in json.dumps(_got_o) and "never words" not in json.dumps(_got_o), (_got_o, _got_b))
_none: list = []
_x = ollama_client._drink(list(_ol))
check("call (0.16): nothing armed — no hand-off at all, the window sets nothing",
      getattr(ollama_client._TL, "on_words", None) is None and _same(_x, _plain_o))
_raising = lambda step, x: 1 / 0  # noqa: E731
ollama_client._TL.call_words = _raising
try:
    with ollama_client.words_window(1):
        _r = ollama_client._drink(list(_ol))
finally:
    ollama_client._TL.call_words = None
check("call (0.16): a hand-off that fails never reaches the reader", _same(_r, _plain_o))

# ======================================================================================== the link and the child ----
b, ph = bridge()
c, room = call_up(b, join=False)
check("call (0.16): the link listens on 127.0.0.1 only", c.link.srv.getsockname()[0] == "127.0.0.1")
_wel = room.of("welcome")[0]
check("call (0.16): welcome carries the knobs (ids, end of speech, barge-in, quiet sound off, quiet end, keep sound, "
      "the echo guard) and the friend's voice", _wel["config"]["user_id"] == 4242 and _wel["config"]["guild_id"] == 7373
      and _wel["config"]["end_silence_s"] == 1.0 and _wel["config"]["barge_in"] is True
      and _wel["config"]["think_sound"] is False and _wel["config"]["quiet_end_min"] == 30
      and _wel["config"]["keep_sound"] is True and _wel["config"]["echo_guard"] is True
      and _wel["config"]["tmp_dir"].endswith("call_tmp") and _wel["config"]["voice"], _wel)
check("call (0.16): the room started as a child with the port and the secret in its environment, never its command line",
      wait_for(lambda: PROCS) and PROCS[-1].kw["env"].get("ANIMA_CALL_SECRET") == c.secret
      and PROCS[-1].kw["env"].get("ANIMA_CALL_PORT") == str(c.link.port) and c.secret not in " ".join(PROCS[-1].argv)
      and PROCS[-1].argv[0] == sys.executable and PROCS[-1].argv[1].endswith("callroom.py"),
      PROCS[-1].argv if PROCS else None)
_bad = socket.create_connection(("127.0.0.1", c.link.port), timeout=30)
_bad.sendall(b'{"t": "hello", "secret": "wrong"}\n')
_bad.settimeout(45)
try:
    _closed = _bad.recv(10) == b""
except OSError:
    _closed = True
_bad.close()
check("call (0.16): a connection with the wrong secret is closed", _closed and wait_for(
    lambda: any("without its secret" in s for s in SAID)))
room.send({"t": "zzz-new-kind"})
room.send({"t": "note", "msg": "a plain note"})
check("call (0.16): an unknown message is let go (said once); a note reaches the console",
      wait_for(lambda: any("a plain note" in s for s in SAID)) and len([s for s in SAID if "zzz-new-kind" in s]) == 1)
check("call (0.16): /call — calls on and the call room running", "the call room is running" in b.call_command("/call"),
      b.call_command("/call"))
_alive = call_down(b, c, room)
check("call (0.16): the stop — bye sent, the child ended, the link closed, every thread of the call joined",
      room.of("bye") and PROCS[-1].ended.is_set() and c.link.srv is None and not _alive, (_alive, room.of("bye")))
# the child's start: what is missing is said once, in plain words; the bridge carries on
_py0, _key0, _ids0 = config.CALL_PYTHON, config.CALL_KEY_FILE, config.CALL_USER_ID
_r = cb.Room(types.SimpleNamespace(stopping=False), popen=fake_popen)
config.CALL_PYTHON = str(HOUSE / "no-python-here" / "python.exe")
_m1 = _r.missing()
config.CALL_PYTHON = sys.executable
config.CALL_KEY_FILE = str(HOUSE / "_keys" / "none.txt")
_m2 = _r.missing()
(HOUSE / "_keys" / "empty.txt").write_bytes(b"")
config.CALL_KEY_FILE = str(HOUSE / "_keys" / "empty.txt")
_m3 = _r.missing()
config.CALL_KEY_FILE = _key0
config.CALL_USER_ID = 0
_m4 = _r.missing()
config.CALL_USER_ID = _ids0
_m5 = _r.missing()
check("call (0.16): the room isn't started without its Python, its key file (by size: never read), or the ids — said in "
      "plain words", "Python isn't there" in _m1 and "key file isn't there" in _m2 and "key file isn't there" in _m3
      and "CALL_USER_ID" in _m4 and _m5 == "", (_m1, _m2, _m3, _m4, _m5))
check("call (0.16): the restart's backoff — 5 s, 30 s, then every 5 minutes", [cb.backoff(k) for k in range(5)]
      == [5, 30, 300, 300, 300])

# ========================================================================================== may the keeper call? ------
b, ph = bridge()
c, room = call_up(b, join=False)
b.guest = "Ann"
j = room.join()
check("call (0.16): a guest at the desk — the call is refused, the keeper told silently",
      j and j["ok"] is False and j["why"] == "guest"
      and wait_for(lambda: (W("tg_refused", "guest"), True) in ph.texts()), (j, ph.texts()))
b.guest = ""
_tl0 = b._trip_live
b._trip_live = lambda: True
room.send({"t": "may_join", "channel": "Other", "alone": True})
j = room.wait(lambda m: m.get("t") == "join" and m.get("channel") == "Other")
check("call (0.16): a trip open — refused", j and j["ok"] is False and j["why"] == "trip"
      and wait_for(lambda: (W("tg_refused", "trip"), True) in ph.texts()), j)
b._trip_live = _tl0
import adventure  # noqa: E402

_ad0, _adon = adventure.open_state, getattr(config, "ADVENTURES_ON", False)
config.ADVENTURES_ON = True
adventure.open_state = lambda d=None: {"slug": "x", "paused": False}
room.send({"t": "may_join", "channel": "Third", "alone": True})
j = room.wait(lambda m: m.get("t") == "join" and m.get("channel") == "Third")
adventure.open_state, config.ADVENTURES_ON = _ad0, _adon
check("call (0.16): a game open — refused", j and j["ok"] is False and j["why"] == "game"
      and wait_for(lambda: (W("tg_refused", "game"), True) in ph.texts()), j)
_alive = call_down(b, c, room)
check("call (0.16): (the refusals' call stopped clean)", not _alive, _alive)

# ==================================================================== a clip → one turn in the same visit, silent ---
b, ph = bridge()
b.voice_all = True
SCRIPTS[:] = [S("Hello Robin. The porch light is on."), S("It sounds like a lovely evening. Tell me more about it."),
              S("And that was the last of it.")]
text_msg(b, "a text before the call", uid=11)
c, room = call_up(b)
_n0 = len(ph.log)
check("call (0.16): the call's start — one silent line on the phone", (W("tg_started", hm=cb._hm(time.time())), True)
      in ph.texts() or any(t.startswith("📞 call started") and q for t, q in ph.texts()), ph.texts())
SPOKEN_COPIES.clear()
room.heard("we went to the market and it was busy", secs=3.4)
turns_done(c, 1)
u = user_turns(b)
check("call (0.16): a clip becomes one turn in the same visit — its body names the keeper, the seconds and the words",
      len(u) == 2 and u[-1]["content"] == W("heard", secs=3, words="we went to the market and it was busy"), u[-1:])
_mom = u[-1].get("_moment", "")
check("call (0.16): the call's start line rides in that first turn's moment, once", W("start_moment") in _mom
      and c.start_due is False, _mom[-300:])
_t = ph.texts(_n0)
check("call (0.16): the keeper's line ('🎙 you, on the call') and the reply reach the phone silently, the line first",
      _t and _t[0] == (W("tg_you", words="we went to the market and it was busy"), True)
      and any("lovely evening" in x and q for x, q in _t), _t)
check("call (0.16): no spoken /voice copy of a reply the keeper heard on the call", not SPOKEN_COPIES, SPOKEN_COPIES)
_sg = says(room)
check("call (0.16): the reply was spoken sentence by sentence in the friend's voice, wait first and turn_end last",
      [m["text"] for m in _sg] == ["It sounds like a lovely evening.", "Tell me more about it."]
      and room.of("wait") and room.of("turn_end") and _sg[0]["voice"] == _wel["config"]["voice"], _sg)
check("call (0.16): the clip was removed once heard", not list((Path(config.MEMORY_DIR) / "call_tmp").glob("clip-*")))
text_msg(b, "and a text after it", uid=12)
wait_for(lambda: len(user_turns(b)) == 3)
u = user_turns(b)
check("call (0.16): the visit holds the text turn, the call turn, the text turn — in order, one visit",
      [x["content"][:12] for x in u] == ["a text befor", "(Robin, alou", "and a text a"] and b.file is not None,
      [x["content"][:20] for x in u])
_calls_log = Path(config.MEMORY_DIR) / "calls.log"
wait_for(lambda: _calls_log.exists() and '"call"' in _calls_log.read_text(encoding="utf-8"))  # written once the room reported
_cl = [r_ for r_ in (json.loads(x) for x in _calls_log.read_text(encoding="utf-8").splitlines())
       if r_.get("call") in ("turn", "telegram", "pickup")]
check("call (0.16): the seconds line — one per call turn in calls.log, numbers and fixed words only",
      _cl and _cl[0]["call"] == "turn" and all(isinstance(v, (int, float, bool)) for k, v in _cl[0].items()
                                                if k not in ("t", "call"))
      and not re.search(r"market|busy|evening|lovely", json.dumps(_cl)), _cl)
check("call (0.16): the console's line per call turn: heard, words, first sound",
      wait_for(lambda: any(s.startswith("call: heard 3.4s · words") for s in SAID)),
      [s for s in SAID if s.startswith("call:")])
_alive = call_down(b, c, room)
check("call (0.16): (that call stopped clean)", not _alive, _alive)

# ===================================================================== streaming: words before the reply is done ---
b, ph = bridge()
c, room = call_up(b)
SCRIPTS[:] = [S("The first sentence is here, friend. The second one waits a while. The third comes at the end.",
                gate=(10, "mid"))]
room.heard("tell me three things", secs=1.2)
check("call (0.16): the reply held mid-stream (the brain paused)", wait_for(lambda: "mid" in REACHED))
_early = room.wait(lambda m: m.get("t") == "say")
check("call (0.16): its first sentence went to the call BEFORE the reply was finished",
      _early and _early["text"] == "The first sentence is here, friend." and not room.of("turn_end"), room.got[-5:])
release("mid")
turns_done(c, 1)
check("call (0.16): …then the rest in order, then turn_end", [m["text"] for m in says(room)] ==
      ["The first sentence is here, friend.", "The second one waits a while.", "The third comes at the end."]
      and room.of("turn_end"), says(room))
# a turn with a tool call between two steps: both steps' words spoken in order; the call's arguments never
SCRIPTS[:] = [S("Let me note that for us. I will keep it safe.",
                calls=[{"function": {"name": "remember", "arguments": {"text": "ARGSNEVERSPOKEN about the market"}}}]),
              S("Done, it is kept now. What else happened today?")]
_n = len(says(room))
room.heard("remember the market", secs=1.0)
turns_done(c, 2)
_s2 = [m["text"] for m in says(room)][_n:]
check("call (0.16): a turn of two steps (words, a tool call, words) — every step's words in order, a call's arguments "
      "never", _s2 == ["Let me note that for us.", "I will keep it safe.", "Done, it is kept now.",
                       "What else happened today?"] and "ARGSNEVERSPOKEN" not in json.dumps(room.got), _s2)
_alive = call_down(b, c, room)
check("call (0.16): (that call stopped clean)", not _alive, _alive)
# CALL_STREAM_SPEECH off: the words go once the step is kept
config.CALL_STREAM_SPEECH = False
b, ph = bridge()
c, room = call_up(b)
SCRIPTS[:] = [S("The first sentence is here, friend. The second one waits a while.", gate=(6, "mid2"))]
room.heard("two things please", secs=1.2)
wait_for(lambda: "mid2" in REACHED)
_none_yet = wait_for(lambda: room.of("say"), timeout=1.0) is None  # (a short look: nothing may come while held)
release("mid2")
turns_done(c, 1)
check("call (0.16): CALL_STREAM_SPEECH off — nothing spoken while the step is written; all of it once it is kept",
      _none_yet and [m["text"] for m in says(room)] == ["The first sentence is here, friend.",
                                                         "The second one waits a while."], says(room))
config.CALL_STREAM_SPEECH = True
_alive = call_down(b, c, room)
check("call (0.16): (that call stopped clean)", not _alive, _alive)

# =========================================================== spoken over, hushed, failed, carried: the lines -------
b, ph = bridge()
c, room = call_up(b)
SCRIPTS[:] = [S("One. Two is this sentence here. Three is the last sentence of all."),
              S("Sorry, go on, I am listening."), S("Of course, I stop now."), S("Here is a reply in parts."),
              S("Fine.")]
room.heard("say three things", secs=1.0)
turns_done(c, 1)
_seg = says(room)[0]["turn"]
room.send({"t": "cut", "turn": _seg, "last_i": 0, "at": 2000.0, "why": "barge", "echo_corr": 0.2})
wait_for(lambda: c.pending_cut is not None)
room.heard("wait wait", secs=0.8, echo_corr=0.2, over_voice=True)
turns_done(c, 2)
check("call (0.16): spoken over — the next call turn begins with the line quoting the last sentence played to its end",
      user_turns(b)[-1]["content"].startswith(W("spoke_over", last=says(room)[0]["text"])), user_turns(b)[-1]["content"])
_seg2 = says(room)[-1]["turn"]
room.send({"t": "cut", "turn": _seg2, "last_i": -1, "at": 2001.0, "why": "barge", "echo_corr": 0.1})
wait_for(lambda: c.pending_cut is not None)
room.heard("no stop", secs=0.6, echo_corr=0.1, over_voice=True)
turns_done(c, 3)
check("call (0.16): spoken over before the first sentence was out — its own line",
      user_turns(b)[-1]["content"].startswith(W("spoke_over_none")), user_turns(b)[-1]["content"][:200])
# a sentence the voice could not make: the friend told with the next turn; the phone once a call
room.fail = {0: "VoiceUnavailable: no voice"}
room.heard("tell me in parts", secs=0.9)
turns_done(c, 4)
room.fail = {}
check("call (0.16): the voice failed for a reply — the phone told once, silently",
      wait_for(lambda: (W("tg_voice_failed"), True) in ph.texts()), ph.texts()[-4:])
room.heard("fine", secs=0.5)
turns_done(c, 5)
check("call (0.16): …and the friend reads it once with the next turn",
      W("voice_failed_none") in (user_turns(b)[-1].get("_moment") or ""), (user_turns(b)[-1].get("_moment") or "")[-300:])
# /stop during a call turn: the voice is hushed
SCRIPTS[:] = [S("I will talk for a while now. On and on I go. More and more of it.", gate=(9, "stopme"))]
_n = len(says(room))
room.auto = False  # the room is still playing it: no `spoken` yet
room.heard("go on then", secs=0.7)
wait_for(lambda: "stopme" in REACHED)
wait_for(lambda: len(says(room)) > _n)  # its first sentence is out, not played to its end
b._call_hush()
release("stopme")
check("call (0.16): the keeper's /stop during a call turn — the voice is hushed too, nothing more of it is spoken",
      wait_for(lambda: any(m["t"] == "hush" and m["turn"] == says(room)[-1]["turn"] for m in room.of("hush")))
      and len(says(room)) == _n + 1, room.got[-6:])
turns_done(c, 6)
room.auto = True
# the voice stopped because someone came in: the friend told, not the keeper
SCRIPTS[:] = [S("A long reply begins here. It goes on. And on."), S("Hello again.")]
room.heard("one more", secs=0.5)
turns_done(c, 7)
_seg4 = says(room)[-1]["turn"]
room.send({"t": "cut", "turn": _seg4, "last_i": 0, "at": 2005.0, "why": "others"})
room.send({"t": "others", "alone": False})
check("call (0.16): someone else in the channel — the phone told silently",
      wait_for(lambda: (W("tg_others"), True) in ph.texts()), ph.texts()[-3:])
room.send({"t": "others", "alone": True})
check("call (0.16): …alone again — told", wait_for(lambda: (W("tg_alone"), True) in ph.texts()))
check("call (0.16): the voice stopped for someone else coming in — a line for the friend's next turn, not 'spoke over'",
      wait_for(lambda: any(str(x).startswith("(your voice on the call stopped after") and "someone else" in str(x)
                           for x in c.load().get("lines", []))), c.load())
_alive = call_down(b, c, room)
check("call (0.16): (that call stopped clean)", not _alive, _alive)

# ================================================================================= the edges: end, again, after -----
b, ph = bridge()
c, room = call_up(b)
room.send({"t": "joined", "channel": "Lounge", "alone": True, "dave": True, "at": 2.0, "again": True})
check("call (0.16): the line back (joined again) — the same call, one silent line",
      wait_for(lambda: (W("tg_line_back"), True) in ph.texts()) and c.is_live())
_snd = Path(config.TELEGRAM_INBOX) / "call-20260101-120000.wav"
_snd.write_bytes(wav16("kept"))
room.send({"t": "left", "why": "keeper left", "seconds": 600, "sound": str(_snd)})
check("call (0.16): the call's end — the phone told silently with its length",
      wait_for(lambda: (W("tg_ended", dur="10 min"), True) in ph.texts()) and not c.is_live(), ph.texts()[-3:])
_endl = c.load().get("lines") or []
check("call (0.16): the end line for the friend — the length, the keeper hung up, the recording as a path listen_to takes",
      len(_endl) == 1 and _endl[0].startswith("(the call is over — 10 minutes; Robin hung up at ")
      and "shared/telegram/call-20260101-120000.wav" in _endl[0], _endl)
_alive = call_down(b, c, room)
check("call (0.16): (that call stopped clean)", not _alive, _alive)
# a bridge started again: the line still waits, and rides with the next turn of any kind, once
b, ph = bridge()
c, room = call_up(b, join=False, keep_state=True)
SCRIPTS[:] = [S("Welcome back, Robin."), S("And again.")]
text_msg(b, "back to typing", uid=21)
wait_for(lambda: len(user_turns(b)) == 1)
text_msg(b, "and once more", uid=22)
wait_for(lambda: len(user_turns(b)) == 2)
_m = [t.get("_moment") or "" for t in user_turns(b)]
check("call (0.16): the end line survives the restart and rides once, with the next turn (a text)",
      "(the call is over — 10 minutes" in _m[0] and "(the call is over" not in _m[1] and not c.load().get("lines"), _m)
# what the keeper said while the reply was being written, with the call ending meanwhile: a turn after the call, text only
room.join()
wait_for(lambda: c.is_live())
SCRIPTS[:] = [S("A reply that is slow to come. It takes its time.", gate=(3, "slow")), S("You said that after the call.")]
room.heard("first thing", secs=1.0)
wait_for(lambda: "slow" in REACHED)
room.heard("and a last thing before I go", secs=1.5)
wait_for(lambda: len(c.utter) == 1)
room.send({"t": "left", "why": "keeper left", "seconds": 120, "sound": ""})
wait_for(lambda: not c.is_live())
wait_for(lambda: any(str(x).startswith("(the call is over — 2 minutes") for x in c.load().get("lines", [])))
release("slow")
turns_done(c, 2)
_u = user_turns(b)[-1]["content"]
check("call (0.16): words said just before the call ended — a turn after it, with the end line in its body; its reply "
      "is text only, loud", _u.startswith(W("heard_after", secs=2, words="and a last thing before I go"))
      and "(the call is over — 2 minutes" in _u and not says(room, c.speech.seg if c.speech else -1)[1:],
      _u)
_alive = call_down(b, c, room)
check("call (0.16): (that call stopped clean)", not _alive, _alive)
# a guest seated during a call: hung up first, the keeper told; nothing of the call reaches the guest
b, ph = bridge()
c, room = call_up(b)
b.guest_command("Ann")
check("call (0.16): a guest seated mid-call — the call hung up first, the keeper told silently",
      wait_for(lambda: room.of("hangup")) and wait_for(lambda: (W("tg_hung_guest"), True) in ph.texts()))
room.send({"t": "left", "why": "asked", "seconds": 30, "sound": ""})
wait_for(lambda: not c.is_live())
check("call (0.16): …and the friend is told who ended it (later, at the keeper's own turn)",
      wait_for(lambda: any("the engine (a guest sat down at the desk) ended it" in str(x)
                           for x in c.load().get("lines", []))), c.load())
b.guest_command("off")
_alive = call_down(b, c, room)
check("call (0.16): (that call stopped clean)", not _alive, _alive)

# =========================================================== the keeper's Telegram message, spoken during a call ----
b, ph = bridge()
c, room = call_up(b)
SCRIPTS[:] = [S("A photo of the rain, how lovely. I like the grey light in it."), S("Back to talking, then.")]
_n0 = len(ph.log)
text_msg(b, "look at this rain", uid=31)
turns_done(c, 1)
_tt = ph.texts(_n0)
check("call (0.16): CALL_SPEAKS_TELEGRAM — the reply to the keeper's own message is spoken on the call, silently on the "
      "phone, with no 🎙 line", [m["text"] for m in says(room)] == ["A photo of the rain, how lovely.",
                                                                  "I like the grey light in it."]
      and _tt and all(q for _, q in _tt) and not [x for x, _ in _tt if x.startswith("🎙")], (_tt, says(room)))
_u = user_turns(b)
check("call (0.16): …what the friend reads is the message itself, and the call's start line rides with it (the first "
      "spoken turn)", _u[-1]["content"] == "look at this rain" and W("start_moment") in (_u[-1].get("_moment") or ""),
      _u[-1:])
room.heard("so what now", secs=0.8)
turns_done(c, 2)
check("call (0.16): …and not again with the first call turn after it",
      W("start_moment") not in (user_turns(b)[-1].get("_moment") or ""))
wait_for(lambda: '"call": "telegram"' in (Path(config.MEMORY_DIR) / "calls.log").read_text(encoding="utf-8"))
_cl = [json.loads(x) for x in (Path(config.MEMORY_DIR) / "calls.log").read_text(encoding="utf-8").splitlines()
       if '"call": "telegram"' in x]
check("call (0.16): …its seconds line says telegram", _cl, _cl)
_alive = call_down(b, c, room)
check("call (0.16): (that call stopped clean)", not _alive, _alive)
config.CALL_SPEAKS_TELEGRAM = False
b, ph = bridge()
c, room = call_up(b)
SCRIPTS[:] = [S("Just text this time.")]
_n0 = len(ph.log)
text_msg(b, "typed only", uid=41)
wait_for(lambda: len(user_turns(b)) == 1)
wait_for(lambda: [x for x, _ in ph.texts(_n0) if "Just text" in x])
check("call (0.16): CALL_SPEAKS_TELEGRAM off — a typed message is answered as ever: not spoken, not silent",
      not says(room) and any("Just text" in x and not q for x, q in ph.texts(_n0)), (ph.texts(_n0), says(room)))
config.CALL_SPEAKS_TELEGRAM = True
_alive = call_down(b, c, room)
check("call (0.16): (that call stopped clean)", not _alive, _alive)

# ================================================================================ the stop paths, /call, sparks ----
b, ph = bridge()
c, room = call_up(b)
check("call (0.16): sparks wait while a call is on (CALL_HOLD_SPARKS)", b._call_holds_sparks() is True)
_st = b.call_command("/call")
check("call (0.16): /call — in a call since when", _st.startswith("(in a call since "), _st)
check("call (0.16): /call off — hangs up, the keeper told", b.call_command("/call off") == W("tg_hangup_asked")
      and wait_for(lambda: room.of("hangup")))
room.send({"t": "left", "why": "asked", "seconds": 61, "sound": ""})
wait_for(lambda: not c.is_live())
check("call (0.16): …the call over; sparks free again; /call off with no call says so",
      b._call_holds_sparks() is False and b.call_command("/call off") == W("tg_no_call"))
room.join()
wait_for(lambda: c.is_live())
SCRIPTS[:] = [S("A reply the bridge's stop has to wait for. It is written slowly.", gate=(2, "atstop"))]
room.heard("one more thing", secs=1.0)
wait_for(lambda: "atstop" in REACHED)
_th = threading.Thread(target=lambda: (time.sleep(0.2), release("atstop")), daemon=True)
_th.start()
_alive = call_down(b, c, room)
_th.join(30)
check("call (0.16): the bridge stopping mid-turn — the turn let finish, bye sent, the call over, threads joined",
      room.of("bye") and not c.is_live() and not _alive and "(the call is over" in json.dumps(c.load()), (_alive, c.load()))
# the Telegram bridge's own stop: call_stop at every way out; nothing at all without a call
b, ph = bridge()
b.call_stop()
check("call (0.16): call_stop with no call — nothing", getattr(b, "_vcall_obj", None) is None)

# ======================================================================================== the key never read ------
_opened: list = []
_open0 = open


def _watch_open(file, *a, **k):
    if str(file) == str(KEY_FILE):
        _opened.append(str(file))
    return _open0(file, *a, **k)


import builtins  # noqa: E402

builtins.open = io.open = _watch_open  # Path.read_text and Path.open go through io.open
try:
    b, ph = bridge()
    c, room = call_up(b)
    SCRIPTS[:] = [S("Alright.")]
    room.heard("check the key", secs=0.5)
    turns_done(c, 1)
    _st = b.call_command("/call")
    _alive = call_down(b, c, room)
finally:
    builtins.open = io.open = _open0
_blob = json.dumps([SAID, ph.log, room.got, [p.kw.get("env", {}).get("ANIMA_CALL_SECRET") for p in PROCS], _st],
                   default=str)
for _f in Path(config.MEMORY_DIR).rglob("*"):
    if _f.is_file():
        try:
            _blob += _f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
check("call (0.16): the bot's key file — never opened by the bridge, its contents in no console line, phone line, link "
      "line, log or record", not _opened and KEYMARK not in _blob, _opened)

# ============================================================================== knob off / absent, the text bridge --
_names_before = {t.name for t in threading.enumerate()}
config.CALL_ON = False
b, ph = bridge()
b.call_start()
_off = (getattr(b, "_vcall_obj", None), b._call_quiet(), b._call_holds_sparks(), b.command("/call"))
check("call (0.16): CALL_ON off — no call object, no socket, no child, no thread; /call is not a command; sends as ever",
      _off == (None, {}, False, False) and not [t for t in threading.enumerate() if t.name.startswith("call-")
                                                 and t.name not in _names_before], _off)
del config.CALL_ON
b, ph = bridge()
b.call_start()
check("call (0.16): CALL_ON absent — the same", getattr(b, "_vcall_obj", None) is None and b._calls_here() is False)
config.CALL_ON = True
import discord_bridge  # noqa: E402

_db = discord_bridge.DiscordBridge("TOKEN", 777)
_db.call_start()
check("call (0.16): the Discord text bridge never starts a call — CALL_ON is the Telegram bridge's",
      getattr(_db, "_vcall_obj", None) is None and _db._calls_here() is False and _db._vcall() is None
      and "/call" not in discord_bridge.HELP)
check("call (0.16): /call is in the phone's /help only with the knob, and the Telegram bridge's HELP_PHONE holds it here",
      "/call — the call:" in tg.HELP_PHONE)

# ============================================================================================== the wording -------
_all = []
for _k, _v in cb.WORDS.items():
    for _s in (_v.values() if isinstance(_v, dict) else [_v]):
        _all.append(str(_s))
_txt = "\n".join(_all)
check("call (0.16): every line of WORDS takes the names from the house (USER_NAME, the friend's own name) — no "
      "he/she/him/her/his/hers", not re.search(r"\b(he|she|him|her|his|hers)\b", _txt, re.I)
      and "{keeper}" in cb.WORDS["heard"] and "{friend}" in cb.WORDS["tg_others"], re.findall(r"\b(?:he|she|him|her|his|hers)\b", _txt, re.I))
check("call (0.16): the lines are filled with this house's names", "Robin" in W("heard", secs=2, words="x")
      and "Wren" in W("tg_others"))

# ============================================================================================== the end ----------
shutil.rmtree(HOUSE, ignore_errors=True)
_passed = sum(1 for _, ok in results if ok)
print(f"\n{_passed}/{len(results)} passed")
sys.exit(0 if _passed == len(results) else 1)
