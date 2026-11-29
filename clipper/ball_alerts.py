"""Phone alerts for Dropvolve, through the ntfy app -- ONLY when videos stop
going out (Dean, 29 Nov 2026: "if the YouTube channel [is] broken or Insta
... notify me on the ntfy app, but don't tell me anything else on that").

Set ``NTFY_TOPIC`` (the topic Dean subscribed to in the ntfy app; optional
``NTFY_SERVER``, default https://ntfy.sh). Without it nothing is sent. Each
problem (``key``) alerts at most once per ``REPEAT_H`` hours, so a broken
login doesn't buzz his phone every 10 minutes."""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Optional

REPEAT_H = 12
_lock = threading.Lock()


def enabled() -> bool:
    return bool((os.environ.get("NTFY_TOPIC") or "").strip())


def send(state_file: Path, key: str, title: str, message: str, now: Optional[float] = None) -> bool:
    """Send one alert unless the same ``key`` went out in the last REPEAT_H
    hours. Returns True when it was sent. Never raises."""
    topic = (os.environ.get("NTFY_TOPIC") or "").strip()
    if not topic:
        return False
    now = time.time() if now is None else now
    with _lock:
        try:
            state = json.loads(state_file.read_text())
        except (OSError, ValueError):
            state = {}
        if now - float(state.get(key) or 0) < REPEAT_H * 3600:
            return False
        server = (os.environ.get("NTFY_SERVER") or "https://ntfy.sh").rstrip("/")
        try:
            import requests

            r = requests.post(f"{server}/{topic}", data=message.encode("utf-8"), timeout=15,
                              headers={"Title": title.encode("utf-8"), "Priority": "high", "Tags": "warning"})
            r.raise_for_status()
        except Exception as e:      # an alert must never break the autopilot
            print(f"[alert] ntfy failed ({key}): {e}", flush=True)
            return False
        state[key] = now
        state = {k: t for k, t in state.items() if now - float(t) < 7 * 86400}
        try:
            state_file.parent.mkdir(parents=True, exist_ok=True)
            state_file.write_text(json.dumps(state))
        except OSError:
            pass
        print(f"[alert] sent: {title}", flush=True)
        return True
