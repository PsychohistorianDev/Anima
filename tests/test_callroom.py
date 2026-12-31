"""Offline checks for engine/callroom.py, the call room (no Discord, no key, no bridge). Plain script:

    python tests/test_callroom.py        (prints passed/failed/skipped; exit 1 if any failed)

Needs numpy only. Checks marked [library] need py-cord 2.8.1 + davey 0.1.7 + PyNaCl (the call room's own Python) and
are skipped plainly without them; [opus] also needs libopus loaded. Every wait is a wait FOR a condition with a
generous ceiling; every socket and thread a check starts is closed and joined.
"""
from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import re
import math
import os
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import traceback
import wave
import zlib
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import run_page

run_page.watch()  # before the imports that may be missing: a failure there is told too
import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "engine"))
import callroom as cr  # noqa: E402

HAVE_DISCORD = cr.discord is not None
# A made-up key for the checks that it is never shown. Deliberately NOT in the shape of a real bot key: a string that
# looks like one is taken for a leaked secret by a host's scanner, and the push is refused.
FAKE_KEY = "made-up-key-for-these-checks--0123456789-abcdefghijklmnopqrstuvwxyz--not-a-key"
FAKE_SECRET = "link-secret-ab12cd34ef56-for-tests"

# Saved before any test applies the mends (the "changed library" test needs the stock functions).
_STOCK = {}
if HAVE_DISCORD:
    from discord.voice.receive import reader as _R

    _STOCK = {n: _R.PacketDecryptor.__dict__[n] for n in cr.STOCK_SOURCE_SHA1}

RESULTS: list[tuple[str, str, str]] = []


def test(fn=None, *, needs=None):
    def deco(f):
        f._needs = needs
        TESTS.append(f)
        return f
    return deco(fn) if fn else deco


TESTS: list = []


class Skip(Exception):
    pass


# ------------------------------------------------------------------------------- helpers
def cfg(**kw):
    return cr.make_config(kw)


def tone_frames(seconds, frac=0.064, freq=200.0, phase0=0):
    """Whole 20 ms stereo frames of a sine at `frac` of full scale (0.064 -> RMS 4.5 %, an ordinary speaking level)."""
    n = int(round(seconds / cr.FRAME_S))
    out = []
    for k in range(n):
        t = (np.arange(cr.FRAME_SAMPLES) + (phase0 + k) * cr.FRAME_SAMPLES) / cr.RATE
        x = np.round(32767 * frac * np.sin(2 * np.pi * freq * t)).astype("<i2")
        out.append(np.repeat(x, 2).tobytes())
    return out


def zero_frames(seconds):
    return [bytes(cr.FRAME_BYTES)] * int(round(seconds / cr.FRAME_S))


class Feeder:
    """Feeds frames to a Segmenter frame by frame with a fake clock and RTP timestamps; ticks every 20 ms."""

    def __init__(self, seg):
        self.seg = seg
        self.t = 0.0
        self.ts = 1000

    def frames(self, frames, dave=False):
        for fr in frames:
            self.seg.feed(fr, dave, self.ts, self.t)
            self.t += cr.FRAME_S
            self.ts = (self.ts + cr.FRAME_SAMPLES) & 0xFFFFFFFF
            self.seg.tick(self.t)

    def nothing(self, seconds):
        """No packets at all (the keeper's client stops sending); time and the RTP clock run on."""
        n = int(round(seconds / cr.FRAME_S))
        for _ in range(n):
            self.t += cr.FRAME_S
            self.ts = (self.ts + cr.FRAME_SAMPLES) & 0xFFFFFFFF
            self.seg.tick(self.t)


def make_seg(**kw):
    got = NS(utts=[], speech=[], drops=[], speech_now=[])
    c = cfg(**kw)
    seg = cr.Segmenter(c, on_speech=lambda at: got.speech.append(at), on_utterance=got.utts.append, on_drop=got.drops.append)
    return seg, got


def dominant_freq(x, rate):
    x = np.asarray(x, dtype=np.float64)
    spec = np.abs(np.fft.rfft(x * np.hanning(x.size)))
    return np.fft.rfftfreq(x.size, 1.0 / rate)[int(np.argmax(spec))]


def approx(a, b, tol):
    assert abs(a - b) <= tol, f"{a} != {b} (+-{tol})"


class FakeClock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t

    async def sleep(self, d):
        self.t += max(0.0, d)
        await asyncio.sleep(0)


class FakeOut:
    """A voice connection: plays a sentence frame by frame advancing the fake clock 20 ms each;
    the quiet sound (loop) plays in real time until cut."""

    def __init__(self, clock, hook=None):
        self.clock = clock
        self.hook = hook
        self.played = []  # (kind, frames, cut, natural, started_clock)
        self.sources = []

    def connected(self):
        return True

    async def play(self, src, seconds):
        self.sources.append(src)
        start = self.clock()
        n = 0
        while True:
            fr = src.read()
            if not fr:
                break
            n += 1
            if src.loop:
                await asyncio.sleep(0.001)
            else:
                self.clock.t += cr.FRAME_S
                if self.hook:
                    self.hook(src, n)
                await asyncio.sleep(0)
        self.played.append(("think" if src.loop else "sentence", n, src.is_cut, src.natural_end, start))
        return True


class FakeSynth:
    def __init__(self, frames=10, fail_texts=(), hold=False):
        self.frames = frames
        self.fail = set(fail_texts)
        self.hold = hold
        self.calls = []

    def submit(self, text, voice, speed):
        fut = asyncio.get_running_loop().create_future()
        self.calls.append((text, voice, speed, fut))
        if not self.hold:
            self.resolve(fut, text)
        return fut

    def resolve(self, fut, text):
        if fut.done():
            return
        if text in self.fail:
            fut.set_result(cr.SynthResult(b"", 7, 0.0, "VoiceUnavailable: no voice"))
        else:
            pcm = b"".join(tone_frames(self.frames * cr.FRAME_S, 0.2, 300))
            fut.set_result(cr.SynthResult(pcm, 42, self.frames * cr.FRAME_S))

    def release_all(self):
        for text, _v, _s, fut in self.calls:
            self.resolve(fut, text)


async def until(cond, timeout=30.0):
    t0 = time.monotonic()
    while not cond():
        if time.monotonic() - t0 > timeout:
            raise AssertionError("timed out waiting")
        await asyncio.sleep(0.001)


def make_player(clock, synth, hook=None, **kw):
    sent = []
    out = FakeOut(clock, hook)
    sp = cr.Speaker(cr.think_pattern(), clock=clock)
    sp.out = out
    pl = cr.Player(synth.submit, sp, sent.append, clock=clock, sleep=clock.sleep, **kw)
    pl.start()
    return pl, sp, out, sent


def of(sent, t):
    return [m for m in sent if m.get("t") == t]


@contextlib.contextmanager
def captured_log(name="callroom", level=logging.INFO):
    buf = io.StringIO()
    h = logging.StreamHandler(buf)
    h.setLevel(level)
    lg = logging.getLogger(name)
    old = lg.level
    lg.setLevel(level)
    lg.addHandler(h)
    try:
        yield buf
    finally:
        lg.removeHandler(h)
        lg.setLevel(old)


def detach_room_logging():
    for name in ("", cr._PLOG_NAME):
        lg = logging.getLogger(name)
        for h in list(lg.handlers):
            if getattr(h, "_callroom", False):
                lg.removeHandler(h)
                try:
                    h.close()
                except Exception:
                    pass


# =============================================================================== segmenter
@test
def seg_speech_then_packets_stop():
    seg, got = make_seg()
    f = Feeder(seg)
    f.frames(tone_frames(1.0))
    last = f.t - cr.FRAME_S
    f.nothing(0.9)
    assert not got.utts, "closed too early"
    f.nothing(0.3)
    assert len(got.utts) == 1, got.utts
    u = got.utts[0]
    approx(u.speech_end_at, last, 1e-9)
    approx(u.closed_at - u.speech_end_at, 1.0, 0.021)
    approx(u.seconds, 1.0, 0.001)
    approx(u.voiced_s, 1.0, 0.001)
    assert u.why == "silence" and got.speech == [0.0]


@test
def seg_speech_then_silence_frames():
    seg, got = make_seg()
    f = Feeder(seg)
    f.frames(tone_frames(0.8))
    f.frames(zero_frames(2.0))
    assert len(got.utts) == 1
    u = got.utts[0]
    approx(u.closed_at - u.speech_end_at, 1.0, 0.021)
    approx(u.seconds, 0.8 + 0.3, 0.001)  # 0.3 s tail kept
    approx(u.voiced_s, 0.8, 0.001)


@test
def seg_two_phrases_0_6_apart_are_one():
    seg, got = make_seg()
    f = Feeder(seg)
    f.frames(tone_frames(0.5))
    f.nothing(0.6)  # packets stop between the phrases
    f.frames(tone_frames(0.5))
    f.nothing(1.5)
    assert len(got.utts) == 1, len(got.utts)
    u = got.utts[0]
    approx(u.gap_filled_s, 0.6, 0.001)
    approx(u.seconds, 1.6, 0.001)  # the pause stays a pause
    pcm = np.frombuffer(u.pcm, dtype="<i2")
    mid = pcm[int(0.55 * 48000) * 2:int(1.05 * 48000) * 2]
    assert np.all(mid == 0), "the gap is silence"
    assert len(got.speech) == 1


@test
def seg_two_phrases_1_4_apart_are_two():
    seg, got = make_seg()
    f = Feeder(seg)
    f.frames(tone_frames(0.5))
    f.nothing(1.4)
    f.frames(tone_frames(0.5))
    f.nothing(1.5)
    assert len(got.utts) == 2, len(got.utts)
    assert len(got.speech) == 2
    approx(got.utts[0].seconds, 0.5, 0.001)


@test
def seg_click_dropped():
    seg, got = make_seg()
    f = Feeder(seg)
    f.frames(tone_frames(0.1, 0.3))
    f.nothing(2.0)
    assert not got.utts and not got.speech and len(got.drops) == 1


@test
def seg_monologue_cut_at_60():
    seg, got = make_seg()
    f = Feeder(seg)
    f.frames(tone_frames(70.0))
    f.nothing(1.5)
    assert len(got.utts) == 2, len(got.utts)
    a, b = got.utts
    assert a.why == "max" and b.why == "silence"
    approx(a.seconds, 60.0, 0.001)
    approx(b.seconds, 10.0, 0.03)
    approx(a.seconds + b.seconds, 70.0, 0.03)
    assert len(got.speech) == 2
    approx(b.start_at, 60.0, 0.021)  # the next one began at once


@test
def seg_pre_roll_kept():
    seg, got = make_seg()
    f = Feeder(seg)
    quiet = tone_frames(0.5, 0.003, 150)  # RMS 0.2 %: under the floor
    f.frames(quiet)
    f.frames(tone_frames(0.6))
    f.nothing(1.5)
    u = got.utts[0]
    pre = b"".join(quiet[-10:])
    assert u.pcm[:len(pre)] == pre, "the last 0.2 s before the first voiced frame are kept"
    approx(u.seconds, 0.8, 0.001)
    approx(u.start_at, 0.5, 1e-9)
    # no pre-roll across a gap in the packets
    seg2, got2 = make_seg()
    f2 = Feeder(seg2)
    f2.frames(quiet)
    f2.nothing(0.5)
    f2.frames(tone_frames(0.6))
    f2.nothing(1.5)
    approx(got2.utts[0].seconds, 0.6, 0.001)


@test
def seg_dave_failed_frames_are_silence():
    seg, got = make_seg()
    f = Feeder(seg)
    f.frames(tone_frames(0.5))
    last = f.t - cr.FRAME_S
    f.frames(tone_frames(2.0, 0.3), dave=True)  # even loud, a DAVE stand-in is never speech
    assert len(got.utts) == 1
    u = got.utts[0]
    approx(u.speech_end_at, last, 1e-9)
    approx(u.voiced_s, 0.5, 0.001)
    assert u.dave_silence_frames >= 49
    # DAVE stand-ins alone never start an utterance
    seg2, got2 = make_seg()
    Feeder(seg2).frames(tone_frames(1.0, 0.3), dave=True)
    seg2.tick(10)
    assert not got2.utts and not got2.speech


@test
def seg_speech_event_after_min_speech():
    seg, got = make_seg()
    f = Feeder(seg)
    when = []
    seg.on_speech = lambda at: when.append((at, f.t))
    f.frames(zero_frames(0.2))
    f.frames(tone_frames(0.28))
    assert not when
    f.frames(tone_frames(0.04))
    assert len(when) == 1
    at, sent_t = when[0]
    approx(at, 0.2, 1e-9)  # "at" is the first voiced frame
    assert sent_t > at


@test
def seg_floor_is_config():
    seg, got = make_seg(voice_floor=0.05)
    f = Feeder(seg)
    f.frames(tone_frames(1.0, 0.064))  # RMS 4.5 % < 5 %
    f.nothing(2)
    assert not got.utts
    seg, got = make_seg(voice_floor=0.04)
    f = Feeder(seg)
    f.frames(tone_frames(1.0, 0.064))
    f.nothing(2)
    assert len(got.utts) == 1


# =============================================================================== sound conversion
@test
def downsample_tone_stays_440():
    x = 0.9 * np.sin(2 * np.pi * 440 * np.arange(48000) / 48000)
    pcm = np.repeat(np.round(32767 * x).astype("<i2"), 2).tobytes()
    y = cr.to_16k_mono(pcm)
    assert y.dtype == np.dtype("<i2") and y.size == 16000
    approx(dominant_freq(y, 16000), 440, 1.0)
    peak = np.max(np.abs(y.astype(np.int32)))
    assert 0.85 * 32767 < peak <= 32767, peak
    mid = y[1000:-1000].astype(np.float64)
    approx(np.sqrt(np.mean(mid ** 2)) / 32768, 0.9 / math.sqrt(2), 0.01)
    # anti-alias: a 10 kHz tone (would fold to 6 kHz) is gone
    z = 0.5 * np.sin(2 * np.pi * 10000 * np.arange(48000) / 48000)
    yz = cr.to_16k_mono(np.repeat(np.round(32767 * z).astype("<i2"), 2).tobytes())[200:-200].astype(np.float64)
    assert np.sqrt(np.mean(yz ** 2)) < 0.5 * 32767 / math.sqrt(2) * 0.01, "more than 40 dB down"
    # stereo channels averaged
    l = np.round(32767 * 0.5 * np.sin(2 * np.pi * 440 * np.arange(4800) / 48000)).astype("<i2")
    st = np.stack([l, np.zeros_like(l)], axis=1).reshape(-1).tobytes()
    approx(np.max(np.abs(cr.to_16k_mono(st)[100:-100])) / 32767, 0.25, 0.02)
    assert cr.to_16k_mono(b"").size == 0


@test
def upsample_24k_to_48k_stereo():
    x = np.round(32767 * 0.8 * np.sin(2 * np.pi * 440 * np.arange(24000) / 24000)).astype("<i2")
    pcm = cr.to_48k_stereo(x, 24000)
    assert len(pcm) % cr.FRAME_BYTES == 0
    a = np.frombuffer(pcm, dtype="<i2").reshape(-1, 2)
    assert np.array_equal(a[:, 0], a[:, 1])
    assert a.shape[0] == 48000
    approx(dominant_freq(a[:, 0], 48000), 440, 1.0)
    assert np.max(np.abs(a.astype(np.int32))) <= 32767
    # through a wav, as voice.synthesize_here returns it
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(24000)
        w.writeframes(x[:12345].tobytes())
    pcm2, secs = cr.wav_to_48k_stereo(buf.getvalue())
    approx(secs, 12345 / 24000, 1e-9)
    assert len(pcm2) == 24960 * 4  # 24690 samples padded to whole frames


# =============================================================================== sources + quiet sound
@test
def frame_source_cut_and_natural_end():
    pcm = b"".join(tone_frames(0.2, 0.5, 440))
    s = cr.FrameSource(pcm)
    frames = []
    while True:
        fr = s.read()
        if not fr:
            break
        frames.append(fr)
    assert len(frames) == 10 and s.natural_end
    s = cr.FrameSource(pcm)
    s.read(), s.read()
    s.cut()
    last = s.read()
    assert len(last) == cr.FRAME_BYTES
    a = np.frombuffer(last, dtype="<i2")
    assert abs(int(a[-1])) <= 1 and abs(int(a[-2])) <= 1, "faded to zero: no click"
    assert s.read() == b"" and not s.natural_end
    s = cr.FrameSource(pcm)
    for _ in range(10):
        s.read()
    s.cut()
    assert s.read() == b"" and s.natural_end, "cut after the last frame still counts as played to the end"


@test
def think_pattern_soft_no_clicks():
    p = cr.think_pattern(-30.0, 2.5)
    a = np.frombuffer(p, dtype="<i2").reshape(-1, 2)
    assert np.array_equal(a[:, 0], a[:, 1])
    assert a.shape[0] == 120000 and len(p) % cr.FRAME_BYTES == 0
    x = a[:, 0].astype(np.int32)
    assert abs(x[0]) <= 1 and abs(x[-1]) <= 1, "first and last samples near zero"
    peak = np.max(np.abs(x)) / 32767
    approx(20 * math.log10(peak), -30.0, 0.5)
    env = np.array([np.max(np.abs(x[i:i + 240])) for i in range(0, x.size, 240)])  # 5 ms blocks
    loud = env > 50
    runs = int(np.sum(loud[1:] & ~loud[:-1]) + loud[0])
    assert runs == 2, f"two pips, got {runs}"
    on = np.flatnonzero(np.abs(x) > 50)
    assert on[-1] / 48000 < 0.3, "then quiet until the next period"
    # each pip starts and ends at zero (Hann)
    m = int(0.08 * 48000)
    assert abs(x[m - 1]) <= 2 and abs(x[m]) <= 2
    # louder / longer when configured
    approx(20 * math.log10(np.max(np.abs(np.frombuffer(cr.think_pattern(-20.0, 4.0), dtype="<i2"))) / 32767), -20, 0.5)
    assert len(cr.think_pattern(-30, 4.0)) == 4 * 48000 * 4
    # cut in the middle of a pip -> the frame goes to zero
    s = cr.FrameSource(p, loop=True)
    s.read()
    s.cut()
    f = np.frombuffer(s.read(), dtype="<i2")
    assert abs(int(f[-1])) <= 1 and s.read() == b""


@test
def think_gate_and_reasons():
    g = cr.ThinkGate(1.5)
    assert not g.update(True, 0.0) and not g.update(True, 1.49) and g.update(True, 1.5) and g.update(True, 9)
    assert not g.update(False, 9.1)
    assert not g.update(True, 9.2) and not g.update(True, 10.6) and g.update(True, 10.7)
    W = cr.think_wanted
    base = dict(enabled=True, in_call=True, alone=True, turn_open=True, playing=False, ready=False, keeper_speaks=False)
    assert W(**base)
    for k, v in (("enabled", False), ("in_call", False), ("alone", False), ("turn_open", False), ("playing", True),
                 ("ready", True), ("keeper_speaks", True)):
        assert not W(**{**base, k: v}), k


# =============================================================================== player
def run(coro):
    return asyncio.run(coro)


@test
def player_order_across_turns():
    async def go():
        clock = FakeClock()
        synth = FakeSynth()
        pl, sp, out, sent = make_player(clock, synth)
        pl.wait(1)
        pl.say(1, 1, "b", "af_heart", 1.0)  # out of order: i 1 before i 0
        pl.say(1, 0, "a", "af_heart", 1.0)
        await asyncio.sleep(0)
        pl.say(2, 0, "c", "af_heart", 1.0)  # a newer turn while turn 1 plays: behind it
        pl.say(1, 2, "d", "af_heart", 1.0)
        pl.turn_end(1)
        pl.turn_end(2)
        await until(lambda: len(of(sent, "spoken")) == 4)
        assert [(m["turn"], m["i"]) for m in of(sent, "spoken")] == [(1, 0), (1, 1), (1, 2), (2, 0)]
        assert not pl.turn_open() and not pl.is_speaking()
        await pl.stop()

    run(go())


@test
def player_spoken_times_and_gap():
    async def go():
        clock = FakeClock(500.0)
        pl, sp, out, sent = make_player(clock, FakeSynth(frames=25), gap_s=0.12)
        pl.say(3, 0, "one", "v", 1.0)
        pl.say(3, 1, "two", "v", 1.0)
        pl.turn_end(3)
        await until(lambda: len(of(sent, "spoken")) == 2)
        s0, s1 = of(sent, "spoken")
        approx(s0["ended_at"] - s0["started_at"], 25 * 0.02, 1e-6)
        approx(s1["started_at"] - s0["ended_at"], 0.12, 1e-6)
        assert s0["tts_ms"] == 42 and "failed" not in s0
        await pl.stop()

    run(go())


@test
def player_hush():
    async def go():
        clock = FakeClock()
        holder = {}

        def hook(src, n):
            if n == 5 and not holder.get("done"):
                holder["done"] = True
                holder["pl"].hush(1)

        pl, sp, out, sent = make_player(clock, FakeSynth(), hook)
        holder["pl"] = pl
        for i in range(3):
            pl.say(1, i, f"s{i}", "v", 1.0)
        await until(lambda: out.played and pl.playing is None)  # the cut sentence is over and the player past it
        assert out.played[0][1] == 6 and out.played[0][2], out.played  # stopped at once (5 + one faded frame)
        assert not of(sent, "spoken") and not of(sent, "cut")
        assert not pl.say(1, 3, "late", "v", 1.0), "a say for a hushed turn is ignored"
        assert len(out.played) == 1 and not pl.turn_open()
        # the next turn plays normally
        pl.say(2, 0, "next", "v", 1.0)
        pl.turn_end(2)
        await until(lambda: of(sent, "spoken"))
        assert of(sent, "spoken")[0]["turn"] == 2
        await pl.stop()

    run(go())


@test
def player_cut_reports_last_i():
    async def go():
        for barge_in_sentence, want_last in ((1, 0), (0, -1)):
            clock = FakeClock()
            holder = {}

            def hook(src, n, b=barge_in_sentence, h=holder):
                if len(h["out"].played) == b and n == 3 and not h.get("done"):
                    h["done"] = True
                    h["ok"] = h["pl"].barge(clock())

            pl, sp, out, sent = make_player(clock, FakeSynth(), hook)
            holder.update(pl=pl, out=out)
            for i in range(3):
                pl.say(7, i, f"s{i}", "v", 1.0)
            await until(lambda: of(sent, "cut") and pl.playing is None and len(out.played) == barge_in_sentence + 1)
            c = of(sent, "cut")
            assert len(c) == 1 and c[0]["turn"] == 7 and c[0]["last_i"] == want_last and c[0]["why"] == "barge", c
            assert holder["ok"]
            assert [m["i"] for m in of(sent, "spoken")] == list(range(want_last + 1))
            assert not pl.say(7, 3, "late", "v", 1.0)
            assert len(out.played) == barge_in_sentence + 1
            await pl.stop()

    run(go())


@test
def player_failed_synthesis_and_blocked():
    async def go():
        clock = FakeClock()
        reason = {"r": None}
        pl, sp, out, sent = make_player(clock, FakeSynth(fail_texts={"bad"}), blocked=lambda: reason["r"])
        pl.say(1, 0, "bad", "v", 1.0)
        pl.say(1, 1, "good", "v", 1.0)
        pl.turn_end(1)
        await until(lambda: len(of(sent, "spoken")) == 2)
        a, b = of(sent, "spoken")
        assert a["i"] == 0 and "VoiceUnavailable" in a["failed"] and isinstance(a["started_at"], float)
        assert b["i"] == 1 and "failed" not in b
        reason["r"] = "not alone"
        pl.say(2, 0, "x", "v", 1.0)
        assert of(sent, "spoken")[-1]["failed"] == "not alone"
        await pl.stop()

    run(go())


@test
def hush_is_final_for_that_turn():
    """After hush of turn k every later say for k is ignored, as after a cut; the bridge goes on with a new turn."""
    async def go():
        d = tmpdir()
        try:
            r = CallRig(d, synth=FakeSynth(frames=5))
            r.begin()
            r.call.handle({"t": "say", "turn": 3, "i": 0, "text": "a", "voice": "v", "speed": 1.0})
            r.call.handle({"t": "hush", "turn": 3})
            for i in (1, 2):
                r.call.handle({"t": "say", "turn": 3, "i": i, "text": "late", "voice": "v", "speed": 1.0})
            r.call.handle({"t": "turn_end", "turn": 3})
            # a hush for a turn not begun yet is final too
            r.call.handle({"t": "hush", "turn": 4})
            r.call.handle({"t": "say", "turn": 4, "i": 0, "text": "x", "voice": "v", "speed": 1.0})
            r.call.handle({"t": "say", "turn": 5, "i": 0, "text": "new", "voice": "v", "speed": 1.0})
            r.call.handle({"t": "turn_end", "turn": 5})
            await until(lambda: of(r.sent, "spoken") and not r.call.player.turn_open())  # every turn finished
            assert [(m["turn"], m["i"]) for m in of(r.sent, "spoken")] == [(5, 0)]
            assert not of(r.sent, "cut"), "hush sends no cut"
            assert [c[0] for c in r.synth.calls] == ["a", "new"], "late says are not even synthesized"
            await r.call.end("asked")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def link_sets_tcp_nodelay():
    async def go():
        br = FakeBridge()
        try:
            link = cr.Link(br.port, FAKE_SECRET, lambda m: None)
            await link.open()
            sock = link.writer.get_extra_info("socket")
            assert sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY) != 0
            link.writer.close()
        finally:
            br.close()

    run(go())


@test(needs="library")
def standalone_quiet_sound_only_with_flag_and_warm_voice():
    async def go():
        d = tmpdir()
        try:
            for flag in (False, True):
                o = cr.Options(engine=None, key=d / "k", log=d / "l.log", standalone=True, user_id=1, guild_id=2, think_sound=flag)
                room = cr.Room(o, None)
                room.apply_config({})
                assert room.cfg["think_sound"] is flag and room.call.cfg["think_sound"] is flag
                assert room.link.think_sound is flag
                assert room.warm_voice() == ("am_michael", 1.0)
                room.synth.shutdown()
            assert cr.parse_args(["--key", "k", "--standalone"]).think_sound is False
            assert cr.parse_args(["--key", "k", "--standalone", "--think-sound"]).think_sound is True
            room = cr.Room(cr.Options(engine=None, key=d / "k", log=d / "l", port=1, secret="s"), None)
            room.apply_config({"user_id": 1, "guild_id": 2})
            assert room.warm_voice() == ("af_heart", 1.0) and room.cfg["think_sound"] is False
            room.apply_config({"voice": "af_heart(2)+af_nicole(1)", "speed": 1.1, "think_sound": True})
            assert room.warm_voice() == ("af_heart(2)+af_nicole(1)", 1.1) and room.cfg["think_sound"] is True
            room.synth.shutdown()
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def player_reports_a_sentence_the_connection_lost():
    async def go():
        clock = FakeClock()
        pl, sp, out, sent = make_player(clock, FakeSynth())

        async def dead(src, seconds):  # the voice connection is gone: nothing is read
            return False

        out.play = dead
        pl.say(1, 0, "x", "v", 1.0)
        pl.turn_end(1)
        await until(lambda: of(sent, "spoken"))
        s = of(sent, "spoken")[0]
        assert s.get("failed") == "not connected"
        await pl.stop()

    run(go())


@test
def player_newer_turn_not_blocked_by_open_empty_turn():
    async def go():
        clock = FakeClock()
        pl, sp, out, sent = make_player(clock, FakeSynth())
        pl.wait(1)  # turn 1 began, never said anything, no turn_end
        pl.say(2, 0, "x", "v", 1.0)
        await until(lambda: of(sent, "spoken"))
        assert of(sent, "spoken")[0]["turn"] == 2
        assert not pl.say(1, 0, "old", "v", 1.0), "an older turn after a newer one is stale"
        await pl.stop()

    run(go())


@test
def player_drop_all_reports_each_turn():
    async def go():
        clock = FakeClock()
        synth = FakeSynth(hold=True)
        pl, sp, out, sent = make_player(clock, synth)
        pl.say(4, 0, "a", "v", 1.0)
        pl.say(5, 0, "b", "v", 1.0)
        pl.wait(6)
        pl.drop_all(clock(), "others")
        cuts = of(sent, "cut")
        assert [(c["turn"], c["last_i"], c["why"]) for c in cuts] == [(4, -1, "others"), (5, -1, "others")]
        assert all(f.cancelled() for *_x, f in synth.calls)
        assert not pl.turn_open()
        await pl.stop()

    run(go())


# =============================================================================== the call (think sound, barge, alone, kept sound)
class CallRig:
    def __init__(self, tmp: Path, synth=None, **kw):
        self.clock = FakeClock(10_000.0)
        self.sent = []
        self.synth = synth or FakeSynth(frames=50)
        c = cfg(tmp_dir=str(tmp / "tmp"), sound_dir=str(tmp / "sound"), **kw)
        self.call = cr.Call(c, self.sent.append, self.synth, clock=self.clock)
        self.call.player.sleep = self.clock.sleep
        self.out = FakeOut(self.clock)
        self.ts = 5000

    def begin(self, alone=True):
        self.call.begin(self.out, channel="General", alone=alone, dave=True)

    def frames(self, frames, advance=True):
        for fr in frames:
            self.call.on_frame(fr, False, self.ts, self.clock())
            self.ts += cr.FRAME_SAMPLES
            if advance:
                self.clock.t += cr.FRAME_S
            self.call.tick(self.clock())

    def idle(self, seconds):
        for _ in range(int(round(seconds / cr.FRAME_S))):
            self.clock.t += cr.FRAME_S
            self.call.tick(self.clock())


def tmpdir():
    return Path(tempfile.mkdtemp(prefix="callroom-test-"))


@test
def call_think_sound_starts_after_delay_and_stops_for_each_reason():
    async def go():
        d = tmpdir()
        try:
            r = CallRig(d, synth=FakeSynth(hold=True), think_sound=True)
            r.begin()
            sp = r.call.speaker

            async def ticks(seconds):
                for _ in range(int(round(seconds / 0.02))):
                    r.clock.t += 0.02
                    r.call.tick(r.clock())
                    await asyncio.sleep(0)

            # nothing open: never
            await ticks(3)
            assert not sp.thinking
            # wait -> after 1.5 s
            r.call.handle({"t": "wait", "turn": 1})
            await ticks(1.4)
            assert not sp.thinking
            await ticks(0.2)
            assert sp.thinking, "starts after think_sound_after_s"
            # 1. the keeper starts speaking -> stops at once
            r.frames(tone_frames(0.04), advance=False)
            await until(lambda: not sp.thinking and r.out.played and r.out.played[-1][0] == "think")
            assert not sp.thinking and r.out.played[-1][0] == "think" and r.out.played[-1][2]
            r.call.seg.reset()
            await ticks(1.6)
            assert sp.thinking, "re-arms while the friend's turn is still open"
            # 2. a sentence is ready -> stops before the sentence plays
            r.call.handle({"t": "say", "turn": 1, "i": 0, "text": "hello", "voice": "v", "speed": 1.0})
            await ticks(0.5)
            assert sp.thinking, "a sentence still being made does not stop it"
            r.synth.release_all()
            await until(lambda: any(p[0] == "sentence" for p in r.out.played))
            kinds = [p[0] for p in r.out.played]
            i_sent = kinds.index("sentence")
            assert kinds[i_sent - 1] == "think" and r.out.played[i_sent - 1][2], "the tone was cut before the sentence"
            # 3. turn_end with an empty queue -> no tone
            r.call.handle({"t": "turn_end", "turn": 1})
            await ticks(3)
            assert not sp.thinking
            # 4. hush
            r.call.handle({"t": "wait", "turn": 2})
            await ticks(1.6)
            assert sp.thinking
            r.call.handle({"t": "hush", "turn": 2})
            assert sp.think.is_cut, "hush stops it at once"
            await until(lambda: not sp.thinking)
            # 5. not alone
            r.call.handle({"t": "wait", "turn": 3})
            await ticks(1.6)
            assert sp.thinking
            r.call.set_alone(False)
            assert sp.think.is_cut, "not alone stops it at once"
            await until(lambda: not sp.thinking)
            await ticks(3)
            assert not sp.thinking
            # think_sound off -> silence
            r.call.set_alone(True)
            r.call.cfg["think_sound"] = False
            r.call.handle({"t": "wait", "turn": 4})
            await ticks(3)
            assert not sp.thinking
            await r.call.end("asked")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def call_hand_over_and_speech_order():
    async def go():
        d = tmpdir()
        try:
            r = CallRig(d)
            r.begin()
            r.frames(tone_frames(1.2))
            r.idle(1.2)
            await until(lambda: of(r.sent, "heard"))
            kinds = [m["t"] for m in r.sent]
            assert kinds[:3] == ["joined", "speech", "heard"], kinds
            h = of(r.sent, "heard")[0]
            p = Path(h["wav"])
            assert p.is_absolute() and p.exists() and p.name.startswith("heard-")
            with wave.open(str(p)) as w:
                assert (w.getnchannels(), w.getsampwidth(), w.getframerate()) == (1, 2, 16000)
                approx(w.getnframes() / 16000, 1.2, 0.001)
            approx(h["seconds"], 1.2, 0.01)
            assert h["closed_at"] >= h["speech_end_at"] + 1.0 - 1e-6
            assert h["written_at"] >= h["closed_at"]
            # the keeper says a last word and the call ends before the silence timer: still handed over, before `left`
            r.frames(tone_frames(0.6))
            await r.call.end("keeper left")
            kinds = [m["t"] for m in r.sent]
            assert kinds[-2:] == ["heard", "left"], kinds
            left = r.sent[-1]
            assert left["why"] == "keeper left" and left["sound"].endswith((".ogg", ".wav")) and left["parts"] == 1
            assert Path(left["sound"]).exists()
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def call_barge_in_cuts_and_keeps_the_keepers_words():
    async def go():
        for barge_in in (True, False):
            d = tmpdir()
            try:
                r = CallRig(d, synth=FakeSynth(frames=100), barge_in=barge_in, echo_guard=False)  # today's behaviour
                r.begin()
                state = {"k": 0}

                def hook(src, n):  # while the friend's sentence plays, the keeper talks (one of the keeper's frames per frame of the friend's)
                    if 20 <= n < 60 and state["k"] < 40:
                        state["k"] += 1
                        r.call.on_frame(tone_frames(0.02, phase0=state["k"])[0], False, r.ts, r.clock())
                        r.ts += cr.FRAME_SAMPLES
                        r.call.tick(r.clock())

                r.out.hook = hook
                for i in range(3):
                    r.call.handle({"t": "say", "turn": 9, "i": i, "text": f"s{i}", "voice": "v", "speed": 1.0})
                r.call.handle({"t": "turn_end", "turn": 9})
                if barge_in:
                    await until(lambda: of(r.sent, "cut") and r.out.played and r.call.player.playing is None)
                    assert len(of(r.sent, "cut")) == 1, of(r.sent, "cut")
                    c = of(r.sent, "cut")[0]
                    assert c["last_i"] == -1 and c["why"] == "barge"
                    first = r.out.played[0]
                    assert first[2] and first[1] < 100, "the friend's sentence was stopped"
                    approx(c["at"] - (r.clock.t - (first[1] - 45) * 0.02), 0, 1.0)
                else:
                    await until(lambda: len(of(r.sent, "spoken")) == 3)
                    assert not of(r.sent, "cut"), "barge_in false: the friend keeps speaking"
                r.idle(1.5)
                await until(lambda: of(r.sent, "heard"))
                h = of(r.sent, "heard")[0]
                if barge_in:
                    assert 25 <= state["k"] < 40, state  # the friend stopped after ~0.5 s of the keeper's voice; so did the test's talking
                approx(h["seconds"], state["k"] * 0.02, 0.001)  # all of the keeper's words, from their beginning
                await r.call.end("asked")
            finally:
                shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def call_others_and_alone_again():
    async def go():
        d = tmpdir()
        try:
            r = CallRig(d, synth=FakeSynth(frames=200))
            r.begin()
            r.call.handle({"t": "say", "turn": 1, "i": 0, "text": "x", "voice": "v", "speed": 1.0})
            r.call.handle({"t": "say", "turn": 1, "i": 1, "text": "y", "voice": "v", "speed": 1.0})
            state = {}

            def hook(src, n):
                if n == 10 and "x" not in state:
                    state["x"] = 1
                    r.call.set_alone(False)

            r.out.hook = hook
            await until(lambda: r.out.played and of(r.sent, "cut"))
            assert r.out.played[0][2], "playback stopped"
            assert {"t": "others", "alone": False} in r.sent
            c = of(r.sent, "cut")
            assert len(c) == 1 and c[0]["why"] == "others" and c[0]["last_i"] == -1
            # the keeper talks while someone else is there: nothing handed over
            r.frames(tone_frames(1.0))
            r.idle(1.5)
            # not alone: nothing is even begun (no clip being written) — and below, the one clip comes after "alone again"
            assert not r.call.pending and not of(r.sent, "speech") and not of(r.sent, "heard")
            r.call.handle({"t": "say", "turn": 2, "i": 0, "text": "z", "voice": "v", "speed": 1.0})
            assert of(r.sent, "spoken")[-1]["failed"] == "not alone"
            r.call.set_alone(True)
            assert {"t": "others", "alone": True} in r.sent
            r.frames(tone_frames(1.0))
            r.idle(1.5)
            await until(lambda: of(r.sent, "heard"))
            ks = [m["t"] for m in r.sent]
            back = r.sent.index({"t": "others", "alone": True})
            assert ks.count("heard") == 1 and ks.index("heard") > back and ks.index("speech") > back, ks
            await r.call.end("asked")
            assert r.sent[-1]["t"] == "left"
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def call_quiet_end():
    async def go():
        d = tmpdir()
        try:
            r = CallRig(d, quiet_end_min=1.0)
            r.begin()
            r.clock.t += 59
            assert r.call.tick(r.clock()) is None
            r.frames(tone_frames(0.5))
            r.clock.t += 59
            assert r.call.tick(r.clock()) is None, "the keeper's speech resets the quiet clock"
            r.clock.t += 2
            assert r.call.tick(r.clock()) == "quiet"
            await r.call.end("quiet")
            assert r.sent[-1]["why"] == "quiet"
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def kept_sound_file():
    d = tmpdir()
    try:
        k = cr.SoundKeeper(d / "sound", True, time.mktime((2026, 12, 10, 21, 5, 7, 0, 0, -1)))
        assert k.finish() == ("", 0) and not (d / "sound").exists(), "no speech -> no file"
        a = np.full(8000, 1000, dtype="<i2")
        b = np.full(11200, -1000, dtype="<i2")
        k.append(a)
        k.append(b)
        path, parts = k.finish(ffmpeg=None)
        assert path.endswith("call-20261210-210507.wav") and parts == 1, path
        with wave.open(path) as w:
            assert (w.getnchannels(), w.getframerate(), w.getsampwidth()) == (1, 16000, 2)
            x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        assert x.size == 8000 + 8000 + 11200
        assert np.all(x[:8000] == 1000) and np.all(x[8000:16000] == 0) and np.all(x[16000:] == -1000)
        # a second call in the same second does not overwrite it
        k2 = cr.SoundKeeper(d / "sound", True, time.mktime((2026, 12, 10, 21, 5, 7, 0, 0, -1)))
        k2.append(a)
        assert k2.finish(ffmpeg=None)[0].endswith("call-20261210-210507-2.wav")
        # off -> nothing
        k3 = cr.SoundKeeper(d / "s3", False, time.time())
        k3.append(a)
        assert k3.finish() == ("", 0) and not (d / "s3").exists()
        ff = shutil.which("ffmpeg")
        if ff:
            k4 = cr.SoundKeeper(d / "s4", True, time.time())
            k4.append(np.round(8000 * np.sin(np.arange(32000) / 10)).astype("<i2"))
            p, _n = k4.finish()
            assert p.endswith(".ogg") and Path(p).stat().st_size > 0 and not Path(p).with_suffix(".wav").exists()
        else:
            print("      (ffmpeg not on PATH here: the .ogg conversion was not exercised)")
    finally:
        shutil.rmtree(d, ignore_errors=True)


# =============================================================================== following the keeper, presence
@test
def follow_decisions():
    D = cr.decide
    assert D(None, "out", None, None, None) == "idle"
    assert D(10, "out", None, None, None) == "ask"
    assert D(10, "asking", None, 10, None) == "wait"
    assert D(11, "asking", None, 10, None) == "ask"
    assert D(None, "asking", None, 10, None) == "cancel"
    assert D(10, "out", None, None, 10) == "idle", "refused (or ended for quiet): not again in that channel"
    assert D(11, "out", None, None, 10) == "ask", "a new channel is a new join"
    assert D(10, "in", 10, None, None) == "stay"
    assert D(11, "in", 10, None, None) == "move"
    assert D(None, "in", 10, None, None) == "leave"
    assert D(None, "connecting", 10, None, None) == "leave"


@test
def humans_besides_counts_unknown_as_human():
    keeper, me, bot, anna = 1, 99, 3, 4
    members = {keeper: NS(id=keeper, bot=False), bot: NS(id=bot, bot=True), anna: NS(id=anna, bot=False)}
    guild = NS(get_member=members.get)
    ch = NS(voice_states={keeper: 0, me: 0})
    assert cr.humans_besides(ch, me, keeper, guild) == []
    ch.voice_states[bot] = 0
    assert cr.humans_besides(ch, me, keeper, guild) == [], "other bots do not count"
    ch.voice_states[anna] = 0
    assert cr.humans_besides(ch, me, keeper, guild) == [anna]
    del ch.voice_states[anna]
    ch.voice_states[555] = 0  # not in the cache
    assert cr.humans_besides(ch, me, keeper, guild) == [555]


@test
def config_from_welcome():
    c = cr.make_config({"user_id": "123456789012345678", "guild_id": 876543210987654321, "end_silence_s": 1,
                        "max_utterance_s": 60, "barge_in": False, "keep_sound": "yes", "quiet_end_min": -5,
                        "think_sound_after_s": "x", "new_knob": 3})
    assert c["user_id"] == 123456789012345678 and c["guild_id"] == 876543210987654321
    assert c["end_silence_s"] == 1.0 and isinstance(c["max_utterance_s"], float)
    assert c["barge_in"] is False
    assert c["keep_sound"] is True, "a non-bool keeps the default"
    assert c["quiet_end_min"] == 0.0, "clamped"
    assert c["think_sound_after_s"] == 1.5
    assert "new_knob" not in c
    assert set(c) == set(cr.DEFAULTS)
    assert cr.make_config({})["think_sound"] is False, "no quiet sound unless the bridge asks for it"
    v = cr.make_config({"voice": "af_heart(2)+af_nicole(1)", "speed": 1.1})
    assert v["voice"] == "af_heart(2)+af_nicole(1)" and v["speed"] == 1.1
    assert cr.make_config({})["voice"] == "" and cr.make_config({})["speed"] == 1.0


# =============================================================================== the key
@test
def key_file_rules():
    d = tmpdir()
    try:
        def w(text, enc="utf-8"):
            p = d / "k.txt"
            p.write_text(text, encoding=enc)
            return p

        for text in ("", "  \n\t"):
            try:
                cr.read_key(w(text))
                raise AssertionError("empty accepted")
            except cr.KeyFileError as e:
                assert "empty" in str(e) and str(d / "k.txt") in str(e)
        try:
            cr.read_key(d / "missing.txt")
            raise AssertionError
        except cr.KeyFileError as e:
            assert "does not exist" in str(e) and str(d / "missing.txt") in str(e)
        assert cr.read_key(w(f"  {FAKE_KEY}\r\n")) == FAKE_KEY
        assert cr.read_key(w(FAKE_KEY, "utf-8-sig")) == FAKE_KEY
        assert cr.read_key(w(f"Bot {FAKE_KEY}")) == FAKE_KEY
        try:
            cr.read_key(w(f"{FAKE_KEY}\nsecond"))
            raise AssertionError
        except cr.KeyFileError as e:
            assert FAKE_KEY not in str(e) and FAKE_KEY[:12] not in str(e)
    finally:
        shutil.rmtree(d, ignore_errors=True)


class FakeBridge:
    """A bridge on 127.0.0.1 in its own thread: checks the secret, sends welcome, records lines. The thread wakes by itself
    to see `stop`: on Windows a shutdown or a close from another thread does not wake a read already waiting."""

    def __init__(self, secret=FAKE_SECRET, config=None, extra=()):
        self.secret = secret
        self.config = config or {}
        self.extra = list(extra)
        self.lines: list[dict] = []
        self.hellos: list[dict] = []
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(4)
        self.port = self.srv.getsockname()[1]
        self.stop = False
        self.th = threading.Thread(target=self._run, daemon=True)
        self.th.start()

    def _lines(self, c):
        """The connection's lines, until the other end closes it or the fake is stopped."""
        buf = b""
        while not self.stop:
            try:
                got = c.recv(65536)
            except socket.timeout:
                continue
            except OSError:
                return
            if not got:
                return
            buf += got
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                yield line

    def _run(self):
        self.srv.settimeout(0.2)
        while not self.stop:
            try:
                c, _ = self.srv.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with c:
                c.settimeout(0.2)
                lines = self._lines(c)
                first = next(lines, None)
                if first is None:
                    continue
                hello = json.loads(first)
                self.hellos.append(hello)
                if hello.get("secret") != self.secret:
                    continue
                try:
                    c.sendall("".join(json.dumps(m) + "\n" for m in
                                      [{"t": "welcome", "v": 1, "config": self.config}, *self.extra]).encode())
                    for line in lines:
                        self.lines.append(json.loads(line))
                except (OSError, ValueError):
                    pass

    def close(self):
        """Stops: the thread sees it, closes the open connection and ends; then the listener (nothing left for later checks)."""
        self.stop = True
        self.th.join(30)
        self.srv.close()
        assert not self.th.is_alive(), "the fake bridge's thread did not end"


def wait_for(cond, timeout=30.0):
    """A wait FOR a condition (never a sleep that assumes speed)."""
    t0 = time.monotonic()
    while not cond():
        if time.monotonic() - t0 > timeout:
            raise AssertionError("timed out waiting")
        time.sleep(0.01)


@test(needs="library")
def key_never_in_any_output():
    """main() as the bridge starts it, with a real key file; Discord's login is replaced by a stub
    that logs the key (as a careless library might) and refuses it. Neither the log, the console
    nor any line over the link may hold the key, a piece of it, or its length; nor the secret."""
    import discord

    d = tmpdir()
    br = FakeBridge(config={"user_id": 1, "guild_id": 2, "tmp_dir": str(d)})
    try:
        keyfile = d / "bot.token.txt"
        keyfile.write_text(FAKE_KEY + "\n")
        logfile = d / "callroom.log"

        async def fake_static_login(http_self, token):
            logging.getLogger("discord.client").warning("login with %s", token)
            logging.getLogger("discord.voice.state").info("voice key %s", token)
            raise discord.LoginFailure("Improper token has been passed.")

        out = io.StringIO()
        env = {"ANIMA_CALL_PORT": str(br.port), "ANIMA_CALL_SECRET": FAKE_SECRET}
        with mock.patch.dict(os.environ, env), mock.patch.object(discord.http.HTTPClient, "static_login", fake_static_login), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            rc = cr.main(["--engine", str(d / "no-engine"), "--key", str(keyfile), "--log", str(logfile)])
            secret_left = os.environ.get("ANIMA_CALL_SECRET")
        wait_for(lambda: any(m.get("t") == "note" for m in br.lines))
        assert rc == cr.EXIT_KEY_REFUSED, rc
        assert secret_left is None, "the secret is taken out of the environment"
        text = logfile.read_text(encoding="utf-8")
        assert "login with [REDACTED]" in text and "voice key [REDACTED]" in text
        link = json.dumps(br.lines) + json.dumps([{k: v for k, v in h.items() if k != "secret"} for h in br.hellos])
        for blob in (text, out.getvalue(), link):
            assert FAKE_KEY not in blob and FAKE_KEY[:16] not in blob and FAKE_KEY[-16:] not in blob
            assert not __import__("re").search(rf"\b{len(FAKE_KEY)}\b", blob), "the key's length"
            assert FAKE_SECRET not in blob
        assert br.hellos[0]["secret"] == FAKE_SECRET and br.hellos[0]["pid"] == os.getpid()
        v = br.hellos[0]["versions"]
        assert v["pycord"] == "2.8.1" and v["davey"] == "0.1.7" and v["python"].startswith("3.")
        notes = [m["msg"] for m in br.lines if m["t"] == "note"]
        assert any("refused the bot key" in n for n in notes), notes
        # (the "Kokoro could not be loaded" note may come after this quick exit: tested in synth_through_an_engine_folder)
    finally:
        br.close()
        detach_room_logging()
        shutil.rmtree(d, ignore_errors=True)


@test(needs="library")
def missing_key_note_and_exit_3():
    d = tmpdir()
    br = FakeBridge(config={"user_id": 1, "guild_id": 2})
    try:
        env = {"ANIMA_CALL_PORT": str(br.port), "ANIMA_CALL_SECRET": FAKE_SECRET}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()):
            rc = cr.main(["--key", str(d / "nokey.txt"), "--log", str(d / "c.log")])
        wait_for(lambda: any(m.get("t") == "note" for m in br.lines))
        assert rc == cr.EXIT_KEY
        notes = [m["msg"] for m in br.lines if m["t"] == "note"]
        assert notes and "does not exist" in notes[0] and str(d / "nokey.txt") in notes[0]
        assert "does not exist" in (d / "c.log").read_text(encoding="utf-8")
        (d / "empty.txt").write_text("  \n")
        br2 = FakeBridge(config={"user_id": 1, "guild_id": 2})
        with mock.patch.dict(os.environ, {"ANIMA_CALL_PORT": str(br2.port), "ANIMA_CALL_SECRET": FAKE_SECRET}), \
                contextlib.redirect_stdout(io.StringIO()):
            rc = cr.main(["--key", str(d / "empty.txt"), "--log", str(d / "c.log")])
        wait_for(lambda: any(m.get("t") == "note" for m in br2.lines))
        br2.close()
        assert rc == cr.EXIT_KEY and "empty" in [m for m in br2.lines if m["t"] == "note"][0]["msg"]
    finally:
        br.close()
        detach_room_logging()
        shutil.rmtree(d, ignore_errors=True)


# =============================================================================== the link
@test
def link_hello_unknown_reconnect_exit():
    async def go():
        got = []
        br = FakeBridge(config={"user_id": 5}, extra=[{"t": "zzz"}, {"t": "zzz"}, {"t": "wait", "turn": 1}, "not a dict"])
        link = cr.Link(br.port, FAKE_SECRET, got.append)
        try:
            with captured_log() as buf:
                cfg_ = await link.open()
                assert cfg_ == {"user_id": 5}
                h = br.hellos[0]
                assert h["t"] == "hello" and h["v"] == 1 and h["secret"] == FAKE_SECRET and set(h["versions"]) == {"python", "pycord", "davey", "kokoro"}
                serve = asyncio.ensure_future(link.serve())
                await until(lambda: len(got) == 3)
                for m in got:
                    if m["t"] not in ("wait",):
                        link.unknown(m["t"])
                link.send({"t": "speech", "at": 1.5})
                link.send({"t": "say_back", "text": "the friend's words", "secret": "x"})
                await until(lambda: len(br.lines) == 2)
                assert [m["t"] for m in got] == ["zzz", "zzz", "wait"]
                assert buf.getvalue().count("unknown message 'zzz'") == 1, "unknown logged once"
                assert "the friend's words" not in buf.getvalue() and FAKE_SECRET not in buf.getvalue()
                # the bridge drops the link: serve returns; left is kept and sent after the reconnect
                br.stop = True
                br.srv.close()
                link.writer.close()
                why = await asyncio.wait_for(serve, 30)
                assert isinstance(why, str) and not link.connected
                assert not link.send({"t": "left", "why": "error", "seconds": 3, "sound": ""})
                br2 = FakeBridge(config={"user_id": 6})
                link.port = br2.port
                c2 = await link.open_within(30.0, 0.1)
                assert c2 == {"user_id": 6}
                await until(lambda: br2.lines)
                assert br2.lines[0]["t"] == "left"
                br2.close()
                link.writer.close()
                # nobody listening any more -> gives up after the window
                assert await link.open_within(0.5, 0.1) is None
            # wrong secret -> plain error
            br3 = FakeBridge(secret="other")
            l3 = cr.Link(br3.port, FAKE_SECRET, got.append)
            try:
                await l3.open()
                raise AssertionError("wrong secret accepted")
            except cr.LinkError as e:
                assert "wrong secret" in str(e) and FAKE_SECRET not in str(e)
            br3.close()
        finally:
            br.close()

    run(go())


@test(needs="library")
def room_link_lost_reconnects_then_exits():
    async def go():
        d = tmpdir()
        br = FakeBridge(config={"user_id": 1, "guild_id": 2, "tmp_dir": str(d)})
        try:
            opts = cr.Options(engine=None, key=d / "k", log=d / "l.log", port=br.port, secret=FAKE_SECRET)
            room = cr.Room(opts, None)
            room.apply_config(await room.link.open())
            orig = room.link.open_within
            room.link.open_within = lambda w, e, refused_limit=None: orig(30.0, 0.1, refused_limit=refused_limit)
            task = asyncio.ensure_future(room.link_loop())
            await asyncio.sleep(0.1)
            room.link.writer.close()  # the link drops once ...
            await until(lambda: len(br.hellos) >= 2)  # ... the room comes back
            assert room.exit_code is None
            br.close()
            room.link.writer.close()  # ... drops again and the bridge is gone
            t0 = time.monotonic()
            await asyncio.wait_for(task, 60)
            assert room.exit_code == cr.EXIT_LINK
            assert time.monotonic() - t0 < 25, "refused three times: out at once, not after the 30 s window"
            room.synth.shutdown()
        finally:
            br.close()
            shutil.rmtree(d, ignore_errors=True)

    run(go())


# =============================================================================== the Discord shell with fakes
class FakeVC:
    def __init__(self, guild, channel):
        self.guild, self.channel = guild, channel
        self.connected = True
        self.recording = False
        self._reader = None
        self.listeners = []
        self.played = []
        self._connection = NS(dave_session=NS(ready=True), mode="aead_xchacha20_poly1305_rtpsize",
                              add_socket_listener=self.listeners.append,
                              remove_socket_listener=lambda cb: self.listeners.remove(cb) if cb in self.listeners else None)
        self.secret_key = [1] * 32
        self._ssrc_to_id = {}

    def is_connected(self):
        return self.connected

    def start_recording(self, sink, cb):
        self.recording = True
        self.sink = sink
        self._reader = NS(callback=lambda data: None)
        self.listeners.append(self._reader.callback)

    def is_recording(self):
        return self.recording

    def stop_recording(self):
        self.recording = False

    def play(self, src, wait_finish=True):
        fut = asyncio.get_running_loop().create_future()

        async def pump():
            n = 0
            while src.read():
                n += 1
                await asyncio.sleep(0)
            self.played.append(n)
            fut.set_result(None)

        asyncio.ensure_future(pump())
        return fut

    async def disconnect(self, force=False):
        self.connected = False
        self.guild.voice_client = None

    def cleanup(self):
        self.guild.voice_client = None


class FakeGuildWorld:
    KEEPER, BOT, ANNA, MUSIC = 1, 99, 5, 6

    def __init__(self):
        self.members = {self.KEEPER: NS(id=self.KEEPER, bot=False), self.ANNA: NS(id=self.ANNA, bot=False),
                        self.MUSIC: NS(id=self.MUSIC, bot=True), self.BOT: NS(id=self.BOT, bot=True)}
        self.channels = {}
        self.states = {}
        self.guild = NS(id=2, voice_client=None, get_channel=self.channels.get, get_member=self.members.get,
                        _voice_state_for=self.states.get, voice_channels=[])
        for cid, name in ((10, "General"), (11, "Quiet"), (12, "Music")):
            self.add_channel(cid, name)
        for m in self.members.values():
            m.guild = self.guild
        self.connects = []
        self.fail_connects = 0

    def add_channel(self, cid, name):
        world = self

        async def connect(timeout=30.0, reconnect=True, ch_id=cid):
            world.connects.append(ch_id)
            if world.fail_connects:
                world.fail_connects -= 1
                raise ConnectionError("no route")
            vc = FakeVC(world.guild, world.channels[ch_id])
            world.guild.voice_client = vc
            world.move(world.BOT, ch_id)
            return vc

        ch = NS(id=cid, name=name, voice_states={}, connect=connect)
        self.channels[cid] = ch
        self.guild.voice_channels.append(ch)

    def move(self, uid, cid):
        """-> (before, after) voice states, as on_voice_state_update gets them."""
        old = self.states.get(uid)
        before = NS(channel=old.channel if old else None)
        for ch in self.channels.values():
            ch.voice_states.pop(uid, None)
        if cid is None:
            self.states.pop(uid, None)
            return before, NS(channel=None)
        ch = self.channels[cid]
        ch.voice_states[uid] = object()
        self.states[uid] = NS(channel=ch)
        return before, NS(channel=ch)


@test(needs="library")
def room_follows_asks_joins_and_leaves():
    async def go():
        d = tmpdir()
        try:
            W = FakeGuildWorld()
            opts = cr.Options(engine=None, key=d / "k", log=d / "l.log", port=1, secret="s")
            room = cr.Room(opts, None)
            sent = []
            room.link = NS(send=lambda m: sent.append(m) or True, unknown=lambda t: None, connected=True)
            room.apply_config({"user_id": W.KEEPER, "guild_id": 2, "tmp_dir": str(d), "sound_dir": str(d / "s"), "keep_sound": False})
            room.client = NS(get_guild=lambda gid: W.guild if gid == 2 else None, user=NS(id=W.BOT))
            room.call.synth = FakeSynth()
            room.call.player.submit = room.call.synth.submit
            room.cleanup_timeout = 0.5

            async def keeper_in(cid, who=W.KEEPER):
                b, a = W.move(who, cid)
                await room.on_voice_change(W.members[who], b, a)  # awaited whole: what it sends is sent

            def kinds():
                return [m["t"] for m in sent]

            await room.evaluate()
            assert sent == [], "the keeper is not in voice: nothing"
            await keeper_in(10)
            assert sent[-1] == {"t": "may_join", "channel": "General", "alone": True}
            room.on_link_message({"t": "join", "ok": True})
            await until(lambda: room.phase == "in")
            j = sent[-1]
            assert j["t"] == "joined" and j["channel"] == "General" and j["alone"] and j["dave"] and "again" not in j
            vc = W.guild.voice_client
            assert vc.recording and len(vc.listeners) == 1 and isinstance(vc.listeners[0], cr.PacketGate), \
                "the gate replaces the receiver's own socket listener"
            # another human comes and goes; a bot does not count
            await keeper_in(10, W.MUSIC)
            assert kinds()[-1] == "joined"
            await keeper_in(10, W.ANNA)
            assert sent[-1] == {"t": "others", "alone": False}
            await keeper_in(None, W.ANNA)
            assert sent[-1] == {"t": "others", "alone": True}
            # the friend speaks
            room.on_link_message({"t": "say", "turn": 1, "i": 0, "text": "hi", "voice": "af_heart", "speed": 1.0})
            room.on_link_message({"t": "turn_end", "turn": 1})
            await until(lambda: of(sent, "spoken"))
            assert vc.played == [10]
            # hangup -> left (asked); not asked again while the keeper stays
            room.on_link_message({"t": "hangup"})
            await until(lambda: room.phase == "out")
            assert of(sent, "left")[-1]["why"] == "asked" and not vc.connected and vc.listeners == []
            await room.evaluate()
            assert kinds()[-1] == "left", "no new may_join after hangup while the keeper stays"
            # the keeper leaves and comes back -> asked again; the bridge says no -> not again in that channel
            await keeper_in(None)
            await keeper_in(10)
            assert kinds()[-1] == "may_join"
            room.on_link_message({"t": "join", "ok": False, "why": "guest"})
            await room.evaluate()
            assert kinds()[-1] == "may_join" and room.phase == "out"
            n = len(sent)
            await room.evaluate()
            assert len(sent) == n
            # the keeper moves to another channel -> a new join
            await keeper_in(11)
            assert sent[-1]["t"] == "may_join" and sent[-1]["channel"] == "Quiet"
            room.on_link_message({"t": "join", "ok": True})
            await until(lambda: room.phase == "in")
            # the keeper moves again while in a call -> leave + ask for the new one
            await keeper_in(12)
            assert kinds()[-2:] == ["left", "may_join"] and of(sent, "left")[-1]["why"] == "keeper left"
            room.on_link_message({"t": "join", "ok": True})
            await until(lambda: room.phase == "in")
            # Discord drops the bot's connection -> note, rejoin, joined again
            n_join = len(of(sent, "joined"))
            n_may = kinds().count("may_join")
            W.fail_connects = 1
            with mock.patch.object(cr.asyncio, "sleep", new=fast_sleep):
                await room.on_voice_change(W.members[W.BOT], NS(channel=W.channels[12]), NS(channel=None))
                await until(lambda: len(of(sent, "joined")) == n_join + 1)
            assert any("dropped" in m["msg"] for m in of(sent, "note"))
            assert room.phase == "in"
            assert of(sent, "joined")[-1]["again"] is True, "a rejoin after a dropped connection is marked again"
            assert kinds().count("may_join") == n_may, "no may_join for the rejoin"
            # the keeper leaves -> left (the keeper left)
            await keeper_in(None)
            await until(lambda: room.phase == "out")
            assert of(sent, "left")[-1]["why"] == "keeper left"
            # an answer naming another channel than the one last asked about is ignored
            await keeper_in(10)
            await keeper_in(11)
            assert sent[-1]["channel"] == "Quiet"
            room.on_link_message({"t": "join", "ok": True, "channel": "General"})  # handled at once (no task)
            assert room.phase == "asking"
            room.on_link_message({"t": "join", "ok": True, "channel": "Quiet"})
            await until(lambda: room.phase == "in")
            j = of(sent, "joined")[-1]
            assert j["channel"] == "Quiet" and "again" not in j, "the keeper left and came back: a fresh call"
            await keeper_in(None)
            await until(lambda: room.phase == "out")
            # asking, then the keeper leaves before the answer -> the late answer is ignored
            await keeper_in(10)
            await keeper_in(None)
            room.on_link_message({"t": "join", "ok": True})  # handled at once (no task): ignored
            assert room.phase == "out"
            room.synth.shutdown()
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


_real_sleep = asyncio.sleep


async def fast_sleep(d, *a, **k):
    await _real_sleep(min(d, 0.01))


# =============================================================================== the voice through a stand-in engine folder
@test
def synth_through_an_engine_folder():
    """Synth puts --engine first on sys.path, imports voice, calls synthesize_here(text, voice, speed),
    and turns its 24 kHz mono wav into 48 kHz stereo frames; a missing voice is a plain error, never a crash."""
    d = tmpdir()
    saved_path = list(sys.path)
    saved_voice = sys.modules.pop("voice", None)
    try:
        (d / "voice.py").write_text(
            "import io, wave, math\n"
            "CALLS = []\n"
            "def synthesize_here(text, voice, speed):\n"
            "    CALLS.append((text, voice, speed))\n"
            "    if voice == 'bad': raise RuntimeError('no such voice')\n"
            "    n = int(24000 * 0.5)\n"
            "    b = io.BytesIO()\n"
            "    with wave.open(b, 'wb') as w:\n"
            "        w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000)\n"
            "        w.writeframes(b''.join(int(8000*math.sin(2*math.pi*440*i/24000)).to_bytes(2,'little',signed=True) for i in range(n)))\n"
            "    return b.getvalue(), n / 24000\n", encoding="utf-8")

        async def go():
            s = cr.Synth(d)
            assert s.warm("am_michael").result(5) >= 0
            r = await s.submit("Hello there.", "af_heart(2)+af_nicole(1)", 1.1)
            assert r.error is None and r.tts_ms >= 0 and len(r.pcm) == 25 * cr.FRAME_BYTES
            approx(r.seconds, 0.5, 1e-9)
            a = np.frombuffer(r.pcm, dtype="<i2").reshape(-1, 2)
            approx(dominant_freq(a[:, 0], 48000), 440, 2)
            bad = await s.submit("x", "bad", 1.0)
            assert bad.error and "no such voice" in bad.error
            mod = sys.modules["voice"]
            assert mod.CALLS[0] == ("Hello.", "am_michael", 1.0), "warm-up: one word, thrown away"
            s.warm("af_heart(2)+af_nicole(1)", 1.1).result(5)
            assert mod.CALLS[-1] == ("Hello.", "af_heart(2)+af_nicole(1)", 1.1)
            mod.CALLS.pop()
            assert mod.CALLS[1] == ("Hello there.", "af_heart(2)+af_nicole(1)", 1.1)
            assert sys.path[0] == str(d)
            s.shutdown()
            s2 = cr.Synth(d / "nowhere")
            r2 = await s2.submit("x", "v", 1.0)
            assert r2.error and "could not be loaded" in r2.error and s2.error
            s2.shutdown()

        run(go())
    finally:
        sys.path[:] = saved_path
        sys.modules.pop("voice", None)
        if saved_voice is not None:
            sys.modules["voice"] = saved_voice
        shutil.rmtree(d, ignore_errors=True)



# =============================================================================== more of the room
@test
def barge_sends_one_cut_while_the_cut_sentence_drains():
    async def go():
        clock = FakeClock()
        res = []

        def hook(src, n):
            if pl.playing is None or pl.playing.turn != 1:
                return
            if n == 3:
                res.append(pl.barge(clock()))
            elif n == 4:  # the faded last frame of the cut sentence: the keeper is still talking
                res.append(pl.barge(clock()))

        pl, sp, out, sent = make_player(clock, FakeSynth(), hook)
        pl.say(1, 0, "a", "v", 1.0)
        pl.say(1, 1, "b", "v", 1.0)
        pl.say(2, 0, "c", "v", 1.0)
        await until(lambda: len(res) == 2 and len(out.played) >= 2)  # turn 1 cut and turn 2 played after it
        assert res == [True, False] and len(of(sent, "cut")) == 1, (res, of(sent, "cut"))
        await pl.stop()

    run(go())


@test
def late_say_after_the_call_makes_no_turn():
    async def go():
        d = tmpdir()
        try:
            r = CallRig(d)
            r.begin()
            await r.call.end("keeper left")
            n_turns, maxt = len(r.call.player.turns), r.call.player.max_turn
            r.call.handle({"t": "wait", "turn": 8})
            r.call.handle({"t": "say", "turn": 8, "i": 0, "text": "late", "voice": "v", "speed": 1.0})
            r.call.handle({"t": "turn_end", "turn": 8})
            r.call.handle({"t": "hush", "turn": 8})
            s = of(r.sent, "spoken")
            assert len(s) == 1 and s[0]["failed"] == "not in a call" and s[0]["turn"] == 8
            assert len(r.call.player.turns) == n_turns == 0 and r.call.player.max_turn == maxt
            assert not r.synth.calls
            # the fixed reasons
            assert (cr.FAIL_NOT_IN_CALL, cr.FAIL_NOT_ALONE, cr.FAIL_NOT_CONNECTED) == ("not in a call", "not alone", "not connected")
            r2 = CallRig(d)
            r2.begin(alone=False)
            r2.call.handle({"t": "say", "turn": 1, "i": 0, "text": "x", "voice": "v", "speed": 1.0})
            r2.call.unbind("error")
            r2.call.set_alone(True)
            r2.call.handle({"t": "say", "turn": 2, "i": 0, "text": "y", "voice": "v", "speed": 1.0})
            assert [m["failed"] for m in of(r2.sent, "spoken")] == ["not alone", "not connected"]
            assert not r2.call.player.turns, "a refused say makes no turn"
            await r2.call.end("asked")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def kept_sound_split_in_parts():
    d = tmpdir()
    try:
        k = cr.SoundKeeper(d, True, time.mktime((2026, 12, 10, 22, 0, 0, 0, 0, -1)))
        k.PART_BYTES = 100_000
        clip = np.full(16000, 500, dtype="<i2")  # 1 s = 32 000 bytes
        for _ in range(7):
            k.append(clip)
        first, n = k.finish(ffmpeg=None)
        names = sorted(p.name for p in d.iterdir())
        # a part holds two 1 s clips (44 + 32000 + 16000 + 32000 bytes); a third would pass 100 000
        assert n == 4 and first.endswith("call-20261210-220000.wav"), (first, n, names)
        assert names == ["call-20261210-220000-part2.wav", "call-20261210-220000-part3.wav",
                         "call-20261210-220000-part4.wav", "call-20261210-220000.wav"]
        for p in d.iterdir():
            assert p.stat().st_size <= 100_000
        total = 0
        for p in d.iterdir():
            with wave.open(str(p)) as w:
                total += w.getnframes()
        assert total == 7 * 16000 + 3 * 8000, "every clip kept, 0.5 s between clips inside a part"
        assert cr.SoundKeeper.PART_BYTES == 35_000_000
    finally:
        shutil.rmtree(d, ignore_errors=True)


@test
def kept_sound_conversion_stops_on_bye_and_keeps_the_wav():
    if os.name == "nt":
        raise Skip("uses a shell script as a slow ffmpeg")
    d = tmpdir()
    try:
        slow = d / "slow-ffmpeg"
        slow.write_bytes(b'#!/bin/sh\nfor a; do last="$a"; done\nprintf HALF > "$last"\nsleep 30\n')  # bytes: LF, always
        slow.chmod(0o755)
        k = cr.SoundKeeper(d / "s", True, time.time())
        k.append(np.full(16000, 300, dtype="<i2"))
        out = {}
        th = threading.Thread(target=lambda: out.setdefault("r", k.finish(ffmpeg=str(slow))))
        th.start()
        wait_for(lambda: any(x.suffix == ".ogg" and x.read_bytes() == b"HALF" for x in (d / "s").glob("*.ogg")))
        t0 = time.monotonic()
        k.abort.set()
        th.join(60)
        assert not th.is_alive() and time.monotonic() - t0 < 25, "did not wait for the 30 s conversion"
        path, n = out["r"]
        assert path.endswith(".wav") and Path(path).exists() and n == 1
        assert not Path(path).with_suffix(".ogg").exists(), "the half ogg is removed"
        # a conversion that fails also keeps the wav
        k2 = cr.SoundKeeper(d / "s2", True, time.time())
        k2.append(np.full(16000, 300, dtype="<i2"))
        bad = d / "bad-ffmpeg"
        bad.write_bytes(b'#!/bin/sh\nfor a; do last="$a"; done\nprintf X > "$last"\nexit 1\n')
        bad.chmod(0o755)
        p2, _ = k2.finish(ffmpeg=str(bad))
        assert p2.endswith(".wav") and Path(p2).exists() and not Path(p2).with_suffix(".ogg").exists()
        # convert=False (bye / link lost): the wav as it is, even with ffmpeg on PATH
        k3 = cr.SoundKeeper(d / "s3", True, time.time())
        k3.append(np.full(16000, 300, dtype="<i2"))
        assert k3.finish(ffmpeg=str(slow), convert=False)[0].endswith(".wav")
    finally:
        shutil.rmtree(d, ignore_errors=True)


@test(needs="library")
def bye_during_a_call_hands_over_then_left_with_the_wav():
    async def go():
        d = tmpdir()
        try:
            W = FakeGuildWorld()
            room = cr.Room(cr.Options(engine=None, key=d / "k", log=d / "l.log", port=1, secret="s"), None)
            sent = []
            room.link = NS(send=lambda m: sent.append(m) or True, unknown=lambda t: None, connected=True)
            room.apply_config({"user_id": W.KEEPER, "guild_id": 2, "tmp_dir": str(d / "tmp"), "sound_dir": str(d / "s"),
                               "keep_sound": True})
            room.client = NS(get_guild=lambda gid: W.guild if gid == 2 else None, user=NS(id=W.BOT))
            room.cleanup_timeout = 0.5
            b, a = W.move(W.KEEPER, 10)
            await room.on_voice_change(W.members[W.KEEPER], b, a)
            room.on_link_message({"t": "join", "ok": True})
            await until(lambda: room.phase == "in")
            ts, t = 0, time.time()
            for fr in tone_frames(1.0):
                room.call.on_frame(fr, False, ts, t)
                ts, t = ts + 960, t + 0.02
            room.call.tick(t + 1.1)
            await until(lambda: of(sent, "heard"))  # one handed over already ...
            t += 2.0
            for fr in tone_frames(0.6):  # ... and the keeper is still talking when the bridge stops
                room.call.on_frame(fr, False, ts, t)
                ts, t = ts + 960, t + 0.02
            room.on_link_message({"t": "bye"})
            await until(lambda: room.exit_code is not None)
            kinds = [m["t"] for m in sent]
            assert kinds[-3:] == ["speech", "heard", "left"] and kinds.count("heard") == 2, kinds
            left = sent[-1]
            assert left["why"] == "asked" and left["sound"].endswith(".wav") and Path(left["sound"]).exists(), left
            assert left["parts"] == 1 and room.exit_code == cr.EXIT_OK
            room.synth.shutdown()
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def link_refused_three_times_gives_up_at_once_timeouts_keep_the_window():
    async def go():
        s0 = socket.socket()
        s0.bind(("127.0.0.1", 0))
        port = s0.getsockname()[1]
        s0.close()  # nothing listens there now
        link = cr.Link(port, FAKE_SECRET, lambda m: None)
        t0 = time.monotonic()
        assert await link.open_within(60.0, 0.1, refused_limit=3) is None
        assert time.monotonic() - t0 < 40, "refused three times: out before the 60 s window"
        # a bridge that accepts but never answers: not "refused", the window holds
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(8)
        link2 = cr.Link(srv.getsockname()[1], FAKE_SECRET, lambda m: None, timeout=0.2)
        t0 = time.monotonic()
        assert await link2.open_within(1.2, 0.1, refused_limit=3) is None
        assert time.monotonic() - t0 >= 1.0, "timeouts do not count as refusals"
        srv.close()

    run(go())


@test
def redaction_everywhere_even_when_logging_fails():
    d = tmpdir()
    saved = (sys.stdout, sys.stderr, sys.excepthook, logging.raiseExceptions)
    try:
        buf_out, buf_err = io.StringIO(), io.StringIO()
        sys.stdout, sys.stderr = buf_out, buf_err
        cr.install_redaction()
        assert logging.raiseExceptions is False
        logs = cr.setup_logging(d / "c.log")
        cr.add_secret(FAKE_KEY)
        cr.add_secret(FAKE_SECRET)
        assert any(isinstance(f, cr.RedactFilter) for f in logs.file_handler.filters)
        assert any(isinstance(f, cr.RedactFilter) for f in logs.patch_counter.filters)
        lg = logging.getLogger("discord.client")
        lg.warning("token %s and secret %s", FAKE_KEY, FAKE_SECRET)
        lg.warning("bad format %d", FAKE_KEY)  # a formatting error carrying the key
        try:
            raise ValueError(f"boom {FAKE_KEY}")
        except ValueError:
            lg.exception("failed with %s", FAKE_SECRET)
        # the handler itself fails (rotation refused / disk full)
        with mock.patch.object(logs.file_handler, "shouldRollover", side_effect=PermissionError("in use")):
            lg.error("during rotation %s", FAKE_KEY)
        print(f"console {FAKE_KEY}")
        sys.stderr.write(f"stderr {FAKE_SECRET}\n")
        try:
            raise RuntimeError(f"uncaught {FAKE_KEY}")
        except RuntimeError:
            sys.excepthook(*sys.exc_info())
        logs.file_handler.flush()
        text = (d / "c.log").read_text(encoding="utf-8")
        for blob in (text, buf_out.getvalue(), buf_err.getvalue()):
            assert FAKE_KEY not in blob and FAKE_SECRET not in blob and FAKE_KEY[:16] not in blob, blob[-500:]
        assert "token [REDACTED] and secret [REDACTED]" in text and "boom [REDACTED]" in text
        assert "console [REDACTED]" in buf_out.getvalue() and "stderr [REDACTED]" in buf_err.getvalue()
        assert "RuntimeError: uncaught [REDACTED]" in buf_err.getvalue()
    finally:
        sys.stdout, sys.stderr, sys.excepthook, logging.raiseExceptions = saved
        detach_room_logging()
        cr._SECRETS[:] = [x for x in cr._SECRETS if x not in (FAKE_KEY, FAKE_SECRET)]
        shutil.rmtree(d, ignore_errors=True)


@test(needs="library")
def no_discord_library_is_exit_6_with_a_note():
    d = tmpdir()
    try:
        keyfile = d / "k.txt"
        keyfile.write_text(FAKE_KEY)
        for case in ("missing", "build"):
            br = FakeBridge(config={"user_id": 1, "guild_id": 2})
            env = {"ANIMA_CALL_PORT": str(br.port), "ANIMA_CALL_SECRET": FAKE_SECRET}
            patches = [mock.patch.dict(os.environ, env)]
            if case == "missing":
                patches += [mock.patch.object(cr, "discord", None),
                            mock.patch.object(cr, "_DISCORD_IMPORT_ERROR", ModuleNotFoundError("No module named 'discord'"))]
            else:
                patches += [mock.patch.object(cr.Room, "build_client", side_effect=AttributeError("Intents"))]
            with contextlib.ExitStack() as st, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                for pt in patches:
                    st.enter_context(pt)
                rc = cr.main(["--key", str(keyfile), "--log", str(d / "c.log")])
            wait_for(lambda: any(m.get("t") == "note" for m in br.lines))
            br.close()
            notes = [m["msg"] for m in br.lines if m["t"] == "note"]
            assert rc == cr.EXIT_LIBRARY, (case, rc)
            assert notes and notes[0].startswith("Voice library:"), (case, notes)
            if case == "missing":
                assert "py-cord is not installed" in notes[0]
            detach_room_logging()
    finally:
        detach_room_logging()
        shutil.rmtree(d, ignore_errors=True)


# =============================================================================== the echo guard 
def speech_like(seconds, seed, rms=0.06, rate=48000):
    """Noise shaped by a syllable-rate envelope, each syllable with its own two 'formants'; word pauses."""
    rng = np.random.default_rng(seed)
    out = np.zeros(int(seconds * rate))
    t, n_syl = rng.uniform(0, 0.1), 0
    while t < seconds - 0.1:
        d = rng.uniform(0.12, 0.3)
        m, st = int(d * rate), int(t * rate)
        if st + m > out.size:
            break
        x = np.fft.rfft(rng.standard_normal(m))
        f = np.fft.rfftfreq(m, 1 / rate)
        f1, f2 = rng.uniform(300, 900), rng.uniform(900, 2800)
        shape = np.exp(-((f - f1) / 150) ** 2) + 0.6 * np.exp(-((f - f2) / 300) ** 2) + 0.03
        out[st:st + m] += np.fft.irfft(x * shape, m) * np.hanning(m) * 10 ** (rng.uniform(-6, 6) / 20)
        n_syl += 1
        t += d + rng.uniform(0.04, 0.2)
        if n_syl % rng.integers(3, 7) == 0:
            t += rng.uniform(0.3, 0.7)
    v = out[np.abs(out) > 0]
    return out * (rms / (np.sqrt(np.mean(v ** 2)) + 1e-12))


def _bandpass(lo=300.0, hi=3400.0, taps=201, rate=48000):
    n = np.arange(taps) - (taps - 1) / 2
    h = (2 * hi / rate) * np.sinc(2 * hi / rate * n) - (2 * lo / rate) * np.sinc(2 * lo / rate * n)
    return h * np.blackman(taps)


_BP = _bandpass()


def as_frames(x):
    n = x.size // 960
    y = np.clip(np.round(x[:n * 960] * 32767), -32768, 32767).astype("<i2")
    return [np.repeat(y[k * 960:(k + 1) * 960], 2).tobytes() for k in range(n)]


class SpeechSynth(FakeSynth):
    """Each sentence is speech-like sound (the friend's voice)."""

    def __init__(self, seconds=2.5, seed=1):
        super().__init__()
        self.seconds, self.seed = seconds, seed

    def resolve(self, fut, text):
        if not fut.done():
            self.seed += 1
            pcm = b"".join(as_frames(speech_like(self.seconds, self.seed, rms=0.08)))
            fut.set_result(cr.SynthResult(pcm, 42, self.seconds))


class World:
    """20 ms steps: the room plays a frame of the friend's; the keeper's microphone hears the echo of what was played
    (delay, gain, band-limit 300-3400 Hz, +-1 % clock stretch, noise) plus, maybe, the keeper's own speech;
    the keeper's client sends only frames above a voice-activity level; the call gets them (with RTP
    timestamps and a little network jitter) and ticks."""

    def __init__(self, tmp, *, delay=0.3, gain_db=-6.0, stretch=0.0, echo=True, kv=None, keeper_at=None, keeper_db=0.0,
                 vad_rms=0.01, seed=7, sentence_s=2.5, **cfg):
        self.clock = FakeClock(50_000.0)
        self.t0 = self.clock.t
        self.sent = []
        self.synth = SpeechSynth(sentence_s, seed * 100)
        c = cr.make_config({"tmp_dir": str(tmp / "tmp"), "sound_dir": "", "keep_sound": False, **cfg})
        self.call = cr.Call(c, self.sent.append, self.synth, clock=self.clock)
        self.call.player.sleep = self.sleep  # the pause between sentences passes in world steps
        self.src = None
        self.fut = None
        self.played = {}           # step -> float frame (what was handed to Discord)
        self.delay, self.gain, self.stretch, self.echo = delay, 10 ** (gain_db / 20), stretch, echo
        self.heard = kv             # float array of the keeper's own speech, starting at his_at (seconds after t0)
        self.keeper_at, self.keeper_gain = keeper_at, 10 ** (keeper_db / 20)
        self.vad = vad_rms
        self.rng = np.random.default_rng(seed)
        self.step = 0
        self.ts = 12345
        self.cuts_at = []
        world = self

        class Out:
            def connected(self):
                return True

            async def play(self, src, seconds):
                world.src = src
                world.fut = asyncio.get_running_loop().create_future()
                await world.fut
                return True

        self.out = Out()

    async def sleep(self, d):
        target = self.clock.t + d
        while self.clock.t < target - 1e-9:
            await asyncio.sleep(0)

    def begin(self):
        self.call.begin(self.out, channel="General", alone=True, dave=True)

    def _played_signal(self, a, b):
        """The friend's played sound between steps-times a..b (seconds after t0), zeros where nothing played."""
        n0, n1 = int(np.floor(a / 0.02)), int(np.ceil(b / 0.02))
        sig = np.concatenate([self.played.get(k, np.zeros(960)) for k in range(n0, n1 + 1)])
        return sig, n0 * 0.02

    def _mic(self, t):
        """The keeper's microphone for the 20 ms starting at t (seconds after t0)."""
        out = np.zeros(960)
        if self.echo and self.played:
            taps = (_BP.size - 1) // 2
            src_t = (t - self.delay) * (1 - self.stretch)
            span = 0.02 * (1 - self.stretch)
            sig, base = self._played_signal(src_t - 0.01, src_t + span + 0.01)
            pos = (src_t - base) * 48000 + np.arange(-taps, 960 + taps) * (1 - self.stretch)
            chunk = np.interp(pos, np.arange(sig.size), sig, left=0, right=0)
            out += self.gain * np.convolve(chunk, _BP, mode="valid")[:960]
        if self.heard is not None:
            k = int(round((t - self.keeper_at) * 48000))
            if 0 <= k < self.heard.size:
                seg = self.heard[k:k + 960]
                out[:seg.size] += self.keeper_gain * seg
        return out + self.rng.standard_normal(960) * 10 ** (-50 / 20)

    async def run(self, seconds):
        for _ in range(int(round(seconds / 0.02))):
            t = self.step * 0.02
            if self.src is not None:
                fr = self.src.read()
                if fr:
                    self.played[self.step] = np.frombuffer(fr, dtype="<i2").reshape(-1, 2)[:, 0] / 32768.0
                else:
                    self.src = None
                    self.fut.set_result(None)
            self.clock.t += 0.02
            self.step += 1
            mic = self._mic(t)
            n_cuts = len(of(self.sent, "cut"))
            if np.sqrt(np.mean(mic ** 2)) >= self.vad:
                fr = np.repeat(np.clip(np.round(mic * 32767), -32768, 32767).astype("<i2"), 2).tobytes()
                self.call.on_frame(fr, False, self.ts, self.clock() + abs(self.rng.normal(0, 0.01)))
            self.ts = (self.ts + 960) & 0xFFFFFFFF
            self.call.tick(self.clock())
            if len(of(self.sent, "cut")) > n_cuts:
                self.cuts_at.append(t)
            for _ in range(3):
                await asyncio.sleep(0)

    def say(self, turn, n):
        for i in range(n):
            self.call.handle({"t": "say", "turn": turn, "i": i, "text": f"s{i}", "voice": "af_heart", "speed": 1.0})
        self.call.handle({"t": "turn_end", "turn": turn})


async def _world(tmp, *, sentences=3, seconds=None, turn=1, **kw):
    w = World(tmp, **kw)
    w.begin()
    w.say(turn, sentences)
    await w.run(seconds or (sentences * 2.7 + 3.0))
    await until(lambda: not w.call.pending)  # clips being written
    return w


def _summary(w):
    return {k: len(of(w.sent, k)) for k in ("cut", "heard", "speech", "echo", "spoken")}


@test
def echo_guard_the_friends_own_voice_coming_back_is_not_the_keeper():
    """Echo of what the friend plays: delays 120/300/700/1100 ms, attenuated -3/-12 dB, band-limited, noise, VAD
    gaps, +-1 % clock stretch -> no cut, no clip, no speech; `echo` at most once per sentence."""
    async def go():
        d = tmpdir()
        corrs = []
        try:
            k = 0
            for delay in (0.12, 0.3, 0.7, 1.1):
                for gain in (-3.0, -12.0):
                    for stretch in (0.0, 0.01, -0.01):
                        k += 1
                        w = await _world(d, delay=delay, gain_db=gain, stretch=stretch, seed=k)
                        sm = _summary(w)
                        assert sm["cut"] == 0 and sm["heard"] == 0 and sm["speech"] == 0, (delay, gain, stretch, sm)
                        assert sm["spoken"] == 3, sm
                        echoes = of(w.sent, "echo")
                        assert len(echoes) <= 3 and len({e["turn"] for e in echoes}) <= 1
                        corrs += [e["corr"] for e in echoes]
                        if echoes:
                            assert abs(echoes[0]["lag_ms"] - delay * 1000) <= 60, (delay, echoes[0])
            RESULTS.append(("echo corr (sent in `echo`)", f"{min(corrs):.2f}..{max(corrs):.2f} median {np.median(corrs):.2f}", ""))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def echo_guard_the_keeper_still_speaks_over_the_friend():
    """A different speech-like voice at the same level during the friend's speech -> cut within the decision
    window (1.0 s); also with the friend's echo underneath (mixed, the keeper's voice louder)."""
    async def go():
        d = tmpdir()
        corrs = []
        try:
            for k, (echo, delay) in enumerate([(False, 0.3)] * 4 + [(True, dl) for dl in (0.12, 0.3, 0.7, 1.1)] * 2):
                kv = speech_like(3.0, 900 + k, rms=0.06)
                w = await _world(d, echo=echo, delay=delay, gain_db=-12.0, kv=kv, keeper_at=0.6, seed=40 + k, sentences=2)
                cuts = of(w.sent, "cut")
                assert len(cuts) == 1 and cuts[0]["why"] == "barge", (k, _summary(w))
                lv = np.array([np.sqrt(np.mean(kv[i * 960:(i + 1) * 960] ** 2)) for i in range(kv.size // 960)]) >= 0.01  # what the keeper's client sends (the world's voice gate)
                first = 0.6 + np.flatnonzero(lv)[0] * 0.02
                half_s = 0.6 + np.flatnonzero(np.cumsum(lv) >= 25)[0] * 0.02  # 0.5 s of the keeper's voice (barge_min_s)
                assert w.cuts_at[0] <= max(first + 1.0, half_s) + 0.1, ("cut later than the decision window", w.cuts_at, first, half_s)
                assert "echo_corr" in cuts[0] and "echo_lag_ms" in cuts[0]
                corrs.append(cuts[0]["echo_corr"])
                h = of(w.sent, "heard")
                assert h and h[0]["over_voice"] is True and "echo_corr" in h[0], h
                assert of(w.sent, "speech"), "speech is sent once the guard decided it is the keeper"
            RESULTS.append(("independent/mixed corr (in `cut`)", f"{min(corrs):.2f}..{max(corrs):.2f} median {np.median(corrs):.2f}", ""))
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def echo_guard_tail_after_the_friends_last_sentence():
    async def go():
        d = tmpdir()
        try:
            # echo that lands after the friend's (only) sentence ended: dropped, with an `echo`
            w = await _world(d, delay=1.1, gain_db=-6.0, sentences=1, sentence_s=1.6, seconds=6.0, seed=3)
            sm = _summary(w)
            assert sm["heard"] == 0 and sm["cut"] == 0 and sm["echo"] >= 1, sm
            # real speech in the tail (0.5 s after the friend's sentence ended), no echo: handed over, over_voice true
            kv = speech_like(1.5, 77, rms=0.06)
            w = await _world(d, echo=False, kv=kv, keeper_at=1.6 + 0.12 + 0.5, sentences=1, sentence_s=1.6, seconds=7.0, seed=4)
            h = of(w.sent, "heard")
            assert len(h) == 1 and h[0]["over_voice"] is True, h
            assert ("echo_corr" in h[0] and h[0]["echo_corr"] < 0.5) or h[0].get("by") == "frame", h
            assert not of(w.sent, "cut") and not of(w.sent, "echo")
            # speech well after the tail: over_voice false, no figures, as before
            # (the guarded tail is now 2.0 s, the largest delay searched, + 0.6 s)
            w = await _world(d, echo=False, kv=kv, keeper_at=1.6 + 3.5, sentences=1, sentence_s=1.6, seconds=9.0, seed=5)
            h = of(w.sent, "heard")
            assert len(h) == 1 and h[0]["over_voice"] is False and "echo_corr" not in h[0], h
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def echo_guard_off_is_todays_behaviour():
    async def go():
        d = tmpdir()
        try:
            w = await _world(d, delay=0.3, gain_db=-3.0, echo_guard=False, seed=11)
            cuts = of(w.sent, "cut")
            assert len(cuts) == 1 and "echo_corr" not in cuts[0], cuts  # the first-call mistake, as it was
            assert w.cuts_at[0] <= 0.3 + 1.5, ("barge after 0.5 s voiced, as before", w.cuts_at)
            h = of(w.sent, "heard")
            assert h and h[0]["over_voice"] is True and "echo_corr" not in h[0] and not of(w.sent, "echo")
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def echo_guard_learns_the_lag_and_reuses_it():
    async def go():
        d = tmpdir()
        try:
            w = await _world(d, delay=0.42, gain_db=-6.0, sentences=4, seed=21)
            g = w.call.guard
            assert g.learned_lag is not None and abs(g.learned_lag * 20 - 420) <= 60, g.learned_lag
            # the next comparison prefers it: a candidate during sentence 4 reports a result at the learned lag
            r = g.compare(w.call._keeper_now - 1.0, w.call._keeper_now)
            assert r.pref_corr is not None and r.pref_corr >= 0.5 and g.is_echo(r, 0.5, 0.35), r
            assert _summary(w)["cut"] == 0
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def echo_guard_history_is_bounded():
    g = cr.EchoGuard()
    fr = b"".join(tone_frames(0.02, 0.2, 500))
    for k in range(3000):  # 60 s
        g.note_played(1000 + k * 0.02, fr)
        g.note_heard(1000 + k * 0.02 + 0.3, 960 * k, fr, False)
    assert len(g.played) <= g.history_bins + 51 and len(g.heard) <= g.history_bins + 51, (len(g.played), len(g.heard))
    assert len(g.heard_rms) <= g.history_bins + 51 and len(g._offsets) <= 501
    assert g.history_bins * cr.ECHO_BIN_S <= 6.0, "about 5.5 s for a 2.0 s delay search"


@test
def echo_guard_config_from_welcome():
    c = cr.make_config({})
    assert c["echo_guard"] is True and c["echo_corr_min"] == 0.5 and c["echo_tail_s"] == 0.6
    assert c["echo_lag_max_s"] == 2.0 and c["echo_keeper_run_s"] == 0.5 and c["echo_keeper_within_s"] == 0.5
    assert c["echo_keeper_strong_s"] == 0.5 and c["echo_keeper_corr_max"] == 0.35
    assert c["echo_window_s"] == 1.0 and c["echo_excess_max"] == 0.35
    c = cr.make_config({"echo_guard": False, "echo_corr_min": 0.7, "echo_tail_s": 1.0, "echo_window_s": 9})
    assert c["echo_guard"] is False and c["echo_corr_min"] == 0.7 and c["echo_tail_s"] == 1.0 and c["echo_window_s"] == 2.0


@test
def stand_in_delivers_its_lines_in_order_with_one_timer():
    """The say lines and turn_end go out on ONE timer, in order: on Windows timers set in
    a row can fire in any order. A loop that fires same-time timers in REVERSE order must still give
    say 0, say 1, turn_end."""
    delivered = []
    timers = []

    class Loop:
        def call_later(self, delay, fn, *args):
            timers.append((delay, fn, args))

    si = cr.StandIn(delivered.append, pause_s=2.0)
    with mock.patch.object(cr.asyncio, "get_running_loop", return_value=Loop()), \
            contextlib.redirect_stdout(io.StringIO()):
        si.send({"t": "heard", "id": 1, "wav": "", "seconds": 3.0, "speech_end_at": 1.0, "closed_at": 2.0})
    later = [t for t in timers if t[0] == 2.0]
    assert len(later) == 1, "one timer for the say lines and turn_end"
    for delay, fn, args in sorted(timers, key=lambda x: x[0], reverse=True):  # worst case order
        fn(*args)
    kinds = [(m["t"], m.get("i")) for m in delivered if m["t"] != "wait"]
    assert kinds == [("say", 0), ("say", 1), ("turn_end", None)], kinds


# =============================================================================== the echo guard, more
@test
def segmenter_restart_from_keeps_pre_roll_and_recounts():
    seg, got = make_seg()
    f = Feeder(seg)
    f.frames(tone_frames(0.6, 0.03, 300))          # "the friend's echo"
    t_keeper = f.t
    kv = tone_frames(0.5, 0.08, 180, phase0=999)
    f.frames(kv)
    assert seg.restart_from(t_keeper)
    pre = 10 * cr.FRAME_BYTES
    assert len(seg.buf) == pre + len(b"".join(kv)), "the keeper's frames + 0.2 s pre-roll, nothing earlier"
    assert bytes(seg.buf[pre:pre + cr.FRAME_BYTES]) == kv[0]
    approx(seg.start_at, t_keeper, 1e-9)
    approx(seg.voiced_s, 0.5, 1e-6)
    assert seg.confirmed
    f.nothing(1.5)
    approx(got.utts[-1].seconds, 0.2 + 0.5, 0.001)
    assert not seg.restart_from(t_keeper), "nothing in progress any more"


@test
def frame_rule_basics():
    g = cr.EchoGuard()
    loud = b"".join(tone_frames(0.02, 0.2, 700))
    for k in range(200):
        g.note_played(1000 + k * 0.02, loud if (k // 10) % 2 == 0 else b"".join(tone_frames(0.02, 0.01, 700)))
    assert g.frame_is_keepers(1003.0, cr.echo_features(loud)) is None, "nothing learned yet"
    g.learned_lag, g.gain = 15, np.full(6, -6.0)
    t = 1000 + 2.0 + 0.3                                   # the friend's frame at 2.0 s comes back 0.3 s later
    f_echo = cr.echo_features(loud) - 6.0
    assert g.frame_is_keepers(t, f_echo) == 0, "exactly what the friend's echo would be"
    assert g.frame_is_keepers(t, f_echo + 12.0) == 2, "12 dB louder in every band: clearly the keeper"
    f_two = f_echo.copy()
    f_two[:2] += 12.0
    assert g.frame_is_keepers(t, f_two) == 1, "louder in 2 of 6 bands: a weak 'the keeper's'"
    assert g.frame_is_keepers(1000 + 30.0, f_echo) == 2, "the friend played nothing that could come back then"
    g.lag_history = [300, 380, 300, 380, 300]
    assert g.slack_bins == cr.ECHO_SLACK_BINS + 2, "a wandering delay widens the allowance"


@test
def echo_guard_short_word_over_loud_echo_is_cut_and_starts_at_the_keepers_first_frame():
    """Once the delay and level are learned: a short word over the friend's loud echo -> cut within ~0.3 s by the
    per-frame rule (not after a 1 s window), and the clip begins at the keeper's word, not at the echo before it."""
    async def go():
        d = tmpdir()
        try:
            hits = 0
            for k in range(6):
                word = speech_like(0.6, 3000 + k, rms=0.09)
                # the per-frame rule at its tightest (the defaults, 0.5 / 0.5, ask more before they cut)
                w = await _world(d, delay=0.3, gain_db=-6.0, kv=word, keeper_at=4.0, seed=60 + k, sentences=3,
                                 echo_keeper_run_s=0.2, echo_keeper_strong_s=0.08)
                cuts = of(w.sent, "cut")
                if not cuts:
                    continue
                hits += 1
                assert cuts[0].get("by") == "frame" and "echo_lag_ms" in cuts[0], cuts[0]
                assert 4.0 < w.cuts_at[0] <= 4.0 + 0.6, ("cut late", w.cuts_at)
                h = of(w.sent, "heard")
                assert h and h[0]["over_voice"] is True and h[0]["seconds"] <= 0.2 + 0.6 + 0.3 + 0.1, h
            assert hits >= 5, f"the per-frame rule caught {hits}/6 short words"
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def echo_guard_long_delay_1_4_s_is_still_the_friend():
    async def go():
        d = tmpdir()
        try:
            for delay in (1.4, 1.9):
                w = await _world(d, delay=delay, gain_db=-6.0, seed=70, sentences=3, seconds=12.0)
                sm = _summary(w)
                assert sm["cut"] == 0 and sm["heard"] == 0, (delay, sm)
                e = of(w.sent, "echo")
                assert e and abs(e[0]["lag_ms"] - delay * 1000) <= 60, (delay, e)
            assert cr.make_config({})["echo_lag_max_s"] == 2.0
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def echo_first_message_prompt_with_level_and_summary_line():
    async def go():
        d = tmpdir()
        try:
            with captured_log() as buf:
                w = await _world(d, delay=0.3, gain_db=-6.0, seed=80, sentences=3)
                await w.call.end("asked")
            e = of(w.sent, "echo")
            assert e, "echoes were heard"
            first = e[0]
            assert first["at"] - 50_000.0 <= 0.3 + 1.0 + 0.5, "the first echo goes out at the first decision"
            assert isinstance(first["level_db"], float) and -60 < first["level_db"] < 0, first
            assert len({m["turn"] for m in e}) == len(e) or len(e) <= 3
            text = buf.getvalue()
            line = [l for l in text.splitlines() if "echo guard summary" in l]
            assert len(line) == 1, text[-2000:]
            for part in ("echoes ignored", "cuts (spoken over) 0", "learned delay min", "echo level median",
                         "per-frame rule 0 / by the window 0"):
                assert part in line[0], (part, line[0])
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


@test
def echo_compare_cost_is_bounded():
    g = cr.EchoGuard()
    rng = np.random.default_rng(5)
    for k in range(400):
        fr = np.repeat(np.round(rng.standard_normal(960) * 3000).astype("<i2"), 2).tobytes()
        g.note_played(1000 + k * 0.02, fr)
        g.note_heard(1000 + k * 0.02 + 0.5, 960 * k, fr, False)
    t0 = time.perf_counter()
    for _ in range(20):
        r = g.compare(1006.0, 1008.0)
    per = (time.perf_counter() - t0) / 20 * 1000
    print(f"  measured: compare() per decision, timed here: {per:.1f} ms")
    assert r.measured and per < 2000.0, per  # a very loose ceiling only (it is about 1 ms): never a speed check
    RESULTS.append(("compare() per decision, 2.0 s delay search", f"{per:.1f} ms", ""))

# =============================================================================== the library (py-cord 2.8.1 + davey 0.1.7)
def _aead_packet(key, payload, seq, ssrc, ext_len_words):
    import nacl.secret

    first = 0x90 if ext_len_words is not None else 0x80
    header = bytes([first, 0x78]) + struct.pack(">HII", seq & 0xFFFF, (seq * 960) & 0xFFFFFFFF, ssrc)
    plain = payload
    if ext_len_words is not None:
        header += b"\xbe\xde" + struct.pack(">H", ext_len_words)
        plain = bytes([0x10, 0x7F]) + bytes(4 * ext_len_words - 2) + payload
    nonce4 = struct.pack(">I", seq)
    ct = nacl.secret.Aead(key).encrypt(plain, header, nonce4 + bytes(20)).ciphertext
    return header + ct + nonce4


class FakeDave:
    """Like real DAVE it authenticates the frame (a checksum trailer), and it records whose frames it decrypted."""

    def __init__(self, ready=True):
        self.ready = ready
        self.uids = []

    @staticmethod
    def protect(content):
        return content + struct.pack(">I", zlib.crc32(content)) + b"DV"

    def decrypt(self, uid, media_type, data):
        self.uids.append(uid)
        data = bytes(data)
        content, tag, magic = data[:-6], data[-6:-2], data[-2:]
        if magic != b"DV" or struct.pack(">I", zlib.crc32(content)) != tag:
            raise ValueError("DAVE frame failed authentication")
        return content

    def can_passthrough(self, uid):
        return False


def fake_vc(key, dave, users=None):
    users = users or {4242: 7, 5555: 8}
    members = {7: NS(id=7, name="robin", display_name="Robin"), 8: NS(id=8, name="anna", display_name="Anna")}
    conn = NS(dave_session=dave, ssrc_user_map=dict(users), add_socket_listener=lambda cb: None,
              remove_socket_listener=lambda cb: None, socket=NS(sendto=lambda *a: None), endpoint_ip="127.0.0.1", voice_port=9)
    return NS(mode="aead_xchacha20_poly1305_rtpsize", secret_key=list(key), _connection=conn, _ssrc_to_id=dict(users),
              guild=NS(get_member=members.get), client=NS(get_user=lambda i: None), _dispatch_sink=lambda *a, **k: None,
              wait_until_connected=lambda *a, **k: True, is_connected=lambda: True, stop_recording=lambda: None)


@test(needs="library")
def library_check_detects_a_changed_receiver():
    from discord.voice.receive import reader as R

    PD = R.PacketDecryptor
    saved = {n: PD.__dict__[n] for n in cr.STOCK_SOURCE_SHA1}
    marker = PD.__dict__.get("_callroom_patched")
    try:
        for n, f in _STOCK.items():
            setattr(PD, n, f)
        if "_callroom_patched" in PD.__dict__:
            del PD._callroom_patched
        assert cr.check_library() == [], cr.check_library()

        def decrypt_rtp(self, packet):  # "a newer py-cord"
            return None

        PD.decrypt_rtp = decrypt_rtp
        probs = cr.check_library()
        assert len(probs) == 1 and "decrypt_rtp" in probs[0] and "changed" in probs[0], probs
        PD.decrypt_rtp = _STOCK["decrypt_rtp"]
        with mock.patch.object(cr.discord, "__version__", "2.9.0"):
            assert any("2.9.0" in p for p in cr.check_library())
        with mock.patch.object(cr, "_dist_version", lambda n: "0.2.0" if n == "davey" else None):
            assert any("too new" in p for p in cr.check_library())
    finally:
        for n, f in saved.items():
            setattr(PD, n, f)
        if marker:
            PD._callroom_patched = True


@test(needs="library")
def mends_apply_and_decrypt_right():
    from discord.voice.packets.rtp import decode
    from discord.voice.receive.reader import PacketDecryptor

    lines = cr.apply_mends()
    assert lines and cr.mends_in_place()
    assert cr.check_library() == []
    assert cr.apply_mends() == ["(mends already applied)"]
    key = bytes(range(32))
    opus = bytes([0x78]) + bytes(range(1, 60))
    framed = FakeDave.protect(opus)

    def dec(raw, dave):
        return PacketDecryptor("aead_xchacha20_poly1305_rtpsize", key, fake_vc(key, dave)).decrypt_rtp(decode(raw))

    assert dec(_aead_packet(key, opus, 1, 4242, 2), None) == opus
    assert dec(_aead_packet(key, opus, 2, 4242, None), None) == opus
    for ext in (None, 1, 2, 3):
        assert dec(_aead_packet(key, framed, 3, 4242, ext), FakeDave()) == opus, ext
    assert dec(_aead_packet(key, framed, 4, 4242, 2), FakeDave(ready=False)) is None
    assert dec(_aead_packet(key, framed, 5, 9999, 2), FakeDave()) is None
    assert dec(_aead_packet(key, opus, 6, 4242, 2), FakeDave()) == cr.OPUS_SILENCE


@test(needs="library")
def client_builds_in_the_loop_with_minimal_intents():
    import discord

    async def go():
        d = tmpdir()
        opts = cr.Options(engine=None, key=d / "k", log=d / "l", port=1, secret="s")
        room = cr.Room(opts, None)
        c = room.build_client()
        assert isinstance(c, discord.Client) and room.check_loop()
        i = c.intents
        assert i.guilds and i.voice_states
        assert not (i.members or i.presences or i.message_content or i.messages or i.guild_messages)
        await c.close()
        room.synth.shutdown()
        shutil.rmtree(d, ignore_errors=True)

    run(go())
    try:
        cr.Room(cr.Options(engine=None, key=Path("k"), log=Path("l")), None)
        raise AssertionError("built outside the loop")
    except RuntimeError as e:
        assert "event loop" in str(e)


@test(needs="opus")
def end_to_end_through_the_real_receiver():
    """The keeper's packets and someone else's, through the gate and py-cord 2.8.1's real reader/router/
    decoder threads (mended) into the room's sink and the segmenter: one utterance of the keeper's 440 Hz
    tone; the other person's packets never decrypted."""
    import discord
    from discord.voice.receive.reader import AudioReader

    cr.apply_mends()
    key = bytes(range(100, 132))
    dave = FakeDave()
    vc = fake_vc(key, dave)
    frames = []
    sink = cr.room_sink_class()(vc, 7, lambda pcm, sil, ts, now: frames.append((ts, pcm, sil)))
    assert isinstance(sink, discord.sinks.Sink)
    reader = AudioReader(sink, vc, after=lambda e: None)
    gate = cr.PacketGate(vc, 7, reader.callback)
    reader.start()
    enc = discord.opus.Encoder()
    kv = b"".join(tone_frames(1.0, 0.3, 440))
    fvs = b"".join(tone_frames(1.0, 0.3, 880))
    try:
        for k in range(50):
            sl = slice(k * cr.FRAME_BYTES, (k + 1) * cr.FRAME_BYTES)
            gate(_aead_packet(key, FakeDave.protect(enc.encode(kv[sl], 960)), 100 + k, 4242, 2))
            gate(_aead_packet(key, FakeDave.protect(enc.encode(fvs[sl], 960)), 900 + k, 5555, 2))
            gate(_aead_packet(key, FakeDave.protect(enc.encode(fvs[sl], 960)), 300 + k, 7777, 2))  # unknown ssrc
            time.sleep(0.002)  # a little spacing, as packets arrive; the count is waited for below, not assumed
        wait_for(lambda: len(frames) >= 45)
    finally:
        reader.stop()
    st = gate.take()
    assert st["keeper_packets"] == 50 and st["others_dropped"] == 50 and st["unknown_dropped"] == 50, st
    assert set(dave.uids) == {7}, "only the keeper's frames were ever decrypted"
    assert sink.others == 0
    assert len(frames) >= 45, len(frames)
    seg, got = make_seg()
    t = 0.0
    for ts, pcm, sil in sorted(frames, key=lambda x: x[0]):
        seg.feed(pcm, sil, ts, t)
        t += 0.02
        seg.tick(t)
    seg.tick(t + 1.1)
    assert len(got.utts) == 1
    y = cr.to_16k_mono(got.utts[0].pcm)
    approx(dominant_freq(y[1600:-1600], 16000), 440, 2.0)


# =============================================================================== stand-in (--standalone)
@test
def standalone_stand_in_answers():
    async def go():
        d = tmpdir()
        try:
            delivered = []
            si = cr.StandIn(delivered.append, pause_s=0.05)
            wav = d / "heard-1.wav"
            wav.write_bytes(b"RIFF")
            out = io.StringIO()
            old = cr._CONSOLE
            cr._CONSOLE = True
            try:
                with contextlib.redirect_stdout(out):
                    si.send({"t": "may_join", "channel": "General", "alone": True})
                    t0 = time.time()
                    si.send({"t": "heard", "id": 1, "wav": str(wav), "seconds": 4.2, "speech_end_at": t0 - 1.0, "closed_at": t0})
                    await until(lambda: [m["t"] for m in delivered][-1:] == ["turn_end"])  # its timer has fired
                    si.send({"t": "spoken", "turn": 1, "i": 0, "tts_ms": 300, "started_at": t0 + 2.0, "ended_at": t0 + 3.0})
                    si.send({"t": "cut", "turn": 1, "last_i": 0, "at": t0 + 3.1, "why": "barge"})
            finally:
                cr._CONSOLE = old
            assert delivered[0] == {"t": "join", "ok": True}, "joins without asking"
            assert not wav.exists(), "the clip is removed, as the bridge would"
            kinds = [m["t"] for m in delivered[1:]]
            assert kinds == ["wait", "say", "say", "turn_end"], kinds
            says = [m for m in delivered if m["t"] == "say"]
            assert says[0]["text"] == "I heard you for 4 seconds." and says[1]["text"] == "This is a test of the call room, not your friend."
            assert all(m["voice"] == "am_michael" and m["voice"][:3] not in ("af_", "bf_") for m in says)
            text = out.getvalue()
            assert re.search(r"clip written 1\.0\d s", text) and "first sound 3.00 s" in text and "synthesis 300 ms" in text, text
            assert "spoke over me" in text
            assert "(silently)" in text and "quiet tone" not in text
        finally:
            shutil.rmtree(d, ignore_errors=True)

    run(go())


# =============================================================================== the file itself
@test
def no_posix_only_calls():
    src = Path(cr.__file__).read_text(encoding="utf-8")
    for bad in ("os.fork", "os.kill(", "signal.SIGKILL", "import fcntl", "import termios", "os.getuid", "add_signal_handler",
                "/dev/null", "os.setsid", "import pwd"):
        assert bad not in src, bad
    compile(src, "callroom.py", "exec")


@test
def standalone_takes_the_ids_and_the_key_file_from_config():
    """The test from the set-up (engine/setup_call.py --test): ids and the key file's PATH from the engine's config.py;
    none set and none given: a plain line and no start."""
    d = tmpdir()
    old = sys.modules.pop("config", None)
    try:
        eng = d / "engine"
        eng.mkdir()
        (eng / "config.py").write_bytes(b"CALL_USER_ID = 31\nCALL_GUILD_ID = 32\nCALL_KEY_FILE = 'k.txt'\n")
        got = cr.config_ids(eng)
        assert got == {"user_id": 31, "guild_id": 32, "key": "k.txt"}, got
        sys.modules.pop("config", None)
        (eng / "config.py").write_bytes(b"CALL_USER_ID = 0\nCALL_GUILD_ID = 0\nCALL_KEY_FILE = ''\n")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = cr.main(["--standalone", "--engine", str(eng), "--log", str(d / "c.log")])
        assert rc == cr.EXIT_KEY and "No key file" in out.getvalue(), (rc, out.getvalue())
    finally:
        sys.modules.pop("config", None)
        if old is not None:
            sys.modules["config"] = old
        if str((d / "engine").resolve()) in sys.path:
            sys.path.remove(str((d / "engine").resolve()))
        detach_room_logging()
        shutil.rmtree(d, ignore_errors=True)


# ------------------------------------------------------------------------------- runner
def main() -> int:
    have_lib = HAVE_DISCORD
    try:
        import davey  # noqa: F401
        import nacl.secret  # noqa: F401
    except Exception:
        have_lib = False
    have_opus = have_lib and cr.ensure_opus()[0]
    passed = failed = skipped = 0
    names = []
    logging.getLogger().addHandler(logging.NullHandler())
    for f in TESTS:
        need = getattr(f, "_needs", None)
        if (need == "library" and not have_lib) or (need == "opus" and not have_opus):
            print(f"skipped  {f.__name__}  [{need} not available]")
            skipped += 1
            continue
        t0 = time.perf_counter()
        try:
            f()
        except Skip as e:
            skipped += 1
            print(f"skipped  {f.__name__}  [{e}]")
            continue
        except Exception as e:
            failed += 1
            print(f"FAILED   {f.__name__}: {e.__class__.__name__}: {e}")
            traceback.print_exc()
            names.append(f.__name__)
            run_page.failed(f.__name__, run_page.said_of(e))
        else:
            passed += 1
            print(f"passed   {f.__name__}  ({time.perf_counter() - t0:.2f} s)")
    for name, val, _ in RESULTS:
        print(f"  measured: {name}: {val}")
    run_page.closing(passed, passed + failed, names, skipped=skipped)
    print(f"\n{passed} passed, {failed} failed, {skipped} skipped  "
          f"(python {sys.version.split()[0]}, py-cord {getattr(cr.discord, '__version__', 'none')}, "
          f"davey {cr._dist_version('davey')}, opus {'yes' if have_opus else 'no'})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
