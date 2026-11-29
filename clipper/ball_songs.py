"""Helpers for the songs in Ball Evolution's song box: where a track drops
and how long it is. Moved here from the Rocket League and long-form code
when Dean cut the app down to the ball videos (29 Nov 2026); same maths."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import List, Optional

TZ = "Africa/Johannesburg"


def _ffmpeg() -> str:
    return os.environ.get("CLIPPER_FFMPEG", "ffmpeg")


def _envelope(path: Path, step: float = 0.1, lowpass: Optional[int] = None) -> List[float]:
    """RMS loudness per `step` seconds of the file's audio (mono, 8 kHz)."""
    import numpy as np

    af = f"lowpass=f={lowpass}," if lowpass else ""
    r = subprocess.run([_ffmpeg(), "-v", "error", "-i", str(path), "-vn", "-af", af + "aresample=8000",
                        "-ac", "1", "-f", "f32le", "-"], capture_output=True, timeout=300)
    pcm = np.frombuffer(r.stdout, dtype=np.float32)
    n = int(8000 * step)
    if len(pcm) < n:
        return []
    frames = pcm[: len(pcm) // n * n].reshape(-1, n)
    return [float(x) for x in np.sqrt((frames ** 2).mean(axis=1))]


def find_drop(path: Path) -> Optional[float]:
    """Where a track drops: the biggest jump in bass energy (the next 4 s
    against the 4 s before), at least 4 s in and 8 s before the end."""
    env = _envelope(path, step=0.1, lowpass=160)
    if len(env) < 140:
        return None
    best, best_t = 0.0, None
    for i in range(40, len(env) - 80):
        after = sum(env[i:i + 40]) / 40
        before = sum(env[i - 40:i]) / 40
        score = after / (before + 1e-4)
        if score > best:
            best, best_t = score, i * 0.1
    return round(best_t, 1) if best_t is not None else None


def audio_duration(path: Path) -> float:
    result = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True, timeout=30,
    )
    return float(result.stdout.strip())
