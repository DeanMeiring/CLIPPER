"""Melody bounce (14 Dec 2026): every bounce plays the next note of a
public-domain tune on a real xylophone.

The niche's flagship audio format (research 14 Dec): a known melody note by
note from the hits, so viewers recognise the song.  The notes are CC0
recordings (VCSL, see assets/sounds/xylophone/CREDITS.txt), pitched to the
tune by resampling from the nearest recorded note; the melodies are written
out note by note in ball_merge.TUNES (all long out of copyright), so nothing
here can be claimed.

A recipe opts in with recipe["melody"] = tune name; recipes without it sound
exactly as before.
"""
from __future__ import annotations

import os
import wave

import numpy as np

from clipper import ball_merge
from clipper.ball_evolution import SR

DIR = os.path.join(os.path.dirname(__file__), "assets", "sounds", "xylophone")
NOTE_GAP = 0.11            # at most ~9 notes a second; faster bounces skip a note
LOW, HIGH = 70, 96         # where the xylophone sounds best

# Korobeiniki (Russian folk song, 1861): the melody only, not any game's arrangement.
ball_merge.TUNES.setdefault("korobeiniki", ball_merge._m(
    "E5 B4 C5 D5 C5 B4 A4 A4 C5 E5 D5 C5 B4 C5 D5 E5 C5 A4 A4 "
    "D5 F5 A5 G5 F5 E5 C5 E5 D5 C5 B4 B4 C5 D5 E5 C5 A4 A4"))
TUNES = ["mountain_king", "fur_elise", "ode_to_joy", "korobeiniki", "turkish_march", "jingle_bells"]
NAMES = {"mountain_king": "In the Hall of the Mountain King", "fur_elise": "Für Elise",
         "ode_to_joy": "Ode to Joy", "korobeiniki": "Korobeiniki", "turkish_march": "Turkish March",
         "jingle_bells": "Jingle Bells", "twinkle": "Twinkle Twinkle Little Star"}

_bank: dict = {}
_cache: dict = {}


def _load() -> dict:
    if not _bank:
        for f in os.listdir(DIR):
            if f.endswith(".wav"):
                with wave.open(os.path.join(DIR, f)) as w:
                    x = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
                _bank[int(f[:-4])] = x
    return _bank


def note(midi: int) -> np.ndarray:
    if midi not in _cache:
        bank = _load()
        src = min(bank, key=lambda m: abs(m - midi))
        x = bank[src]
        ratio = 2 ** ((midi - src) / 12)          # >1 = higher = shorter
        pos = np.arange(0, len(x) - 1, ratio)
        _cache[midi] = np.interp(pos, np.arange(len(x)), x).astype(np.float32)
    return _cache[midi]


def fit(notes: list) -> list:
    """Shift the tune by whole octaves into the xylophone's sweet spot."""
    lo, hi = min(notes), max(notes)
    shift = 0
    while lo + shift < LOW:
        shift += 12
    while hi + shift > HIGH + 6 and lo + shift - 12 >= LOW - 6:
        shift -= 12
    return [n + shift for n in notes]


def pick(seed: int, avoid: str | None = None) -> str:
    import random
    opts = [t for t in TUNES if t != avoid] or TUNES
    return random.Random(f"melody-{seed}").choice(opts)


def track(times: list, tune: str, n: int, gain: float = 0.55) -> np.ndarray:
    """One note of the tune per bounce time (sorted seconds), looping the tune."""
    notes = fit(ball_merge.TUNES.get(tune) or ball_merge.TUNES["mountain_king"])
    mix = np.zeros(n, np.float32)
    last, i = -1.0, 0
    for t in times:
        if t - last < NOTE_GAP:
            continue
        a0 = int(t * SR)
        if a0 >= n:
            break
        last = t
        w = note(notes[i % len(notes)]) * gain
        i += 1
        seg = mix[a0:a0 + len(w)]
        seg += w[:len(seg)]
    return mix
