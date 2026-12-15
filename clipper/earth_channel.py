"""Ranked Earth: the channel's store and its autopilot.

Kept apart from the ball autopilot on purpose: its own folder
(``BASE_DIR/_earth``), its own lock and thread, its own YouTube token. A
failure here never touches Dropvolve.

One map a day at ``settings["slot"]`` (SA time). Each tick:
  1. deletes mp4s of videos public for KEEP_DAYS,
  2. makes the next video when the next free slot has none (World Bank
     fetch + render in a subprocess, ~1 min),
  3. with ``autopilot`` on, uploads a made video private with ``publishAt``
     = its slot once the slot is under AHEAD_H away (YouTube publishes it
     even while the app sleeps), or public right away when the slot passed
     less than LATE_H ago.
A refused upload that looks like the shared daily quota just waits for a
later tick. ntfy alerts only for a disconnected channel or a real upload
error (Dean: "if youtube channel broken ... notify me").
"""
from __future__ import annotations

import datetime
import json
import os
import secrets
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Callable, List, Optional

from clipper import ball_alerts, earth_photos, earth_topics, instagram, youtube_upload

TZ = "Africa/Johannesburg"
KEEP_DAYS = 3
AHEAD_H = 30            # upload (scheduled) once the slot is this close
# Bump when a fix changes how maps look: made-but-not-uploaded maps of an
# older version are set aside and made again (13 Dec: Australia was missing).
MAP_VERSION = "2026-12-13 australia"
LATE_H = 3              # a slot that passed less than this ago still posts, public at once
MAKE_TIMEOUT = 15 * 60
ALERT_KEY = "earth-youtube"
IG_ALERT_KEY = "earth-instagram"
REPORT_EVERY_H = 20     # the daily stats report ([earth-report] log lines + report.json)
REPORT_RETRY_H = 3
REPORT_DAYS = 60
IG_WINDOW_H = 12        # a map public on YouTube this recently still goes to Instagram
IG_LATE_H = 2.5         # ...and not on Instagram this long after = ntfy (the 20:05 wake-up is 3 h after 17:00)


def _tz():
    from zoneinfo import ZoneInfo
    return ZoneInfo(TZ)


class Earth:
    def __init__(self, root: Path, token_store, other_token_stores: Callable[[], list], log=print,
                 ig_token: Optional[Callable] = None, ig_connected: Optional[Callable] = None,
                 ig_url: Optional[Callable] = None):
        self.root = Path(root)
        self.vdir = self.root / "videos"
        self.token_store = token_store
        self.other_token_stores = other_token_stores      # to refuse posting to another channel's account
        self.alert_file = self.root / "alerts.json"
        self.log = log
        self._lock = threading.Lock()          # the store's json files
        self._tick = threading.Lock()          # one tick at a time
        self.making: Optional[dict] = None     # {"id", "topic", "progress"}
        self.ig_token = ig_token or (lambda: None)          # the valid Instagram token, or None
        self.ig_connected = ig_connected or (lambda: False)
        self.ig_url = ig_url                                # path -> a public one-off link for Instagram

    # ---- store ------------------------------------------------------------
    def _read(self, p: Path, default):
        try:
            return json.loads(p.read_text())
        except Exception:
            return default

    def _write(self, p: Path, data) -> None:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False))
        tmp.replace(p)

    def settings(self) -> dict:
        s = {"autopilot": False, "slot": "17:00", "instagram": True}
        s.update(self._read(self.root / "settings.json", {}))
        return s

    def save_settings(self, patch: dict) -> dict:
        with self._lock:
            s = self.settings()
            if "autopilot" in patch:
                s["autopilot"] = bool(patch["autopilot"])
            if "instagram" in patch:
                s["instagram"] = bool(patch["instagram"])
            if "slot" in patch:
                hh, mm = str(patch["slot"]).split(":")
                s["slot"] = f"{int(hh):02d}:{int(mm):02d}"
            self._write(self.root / "settings.json", s)
            return s

    def state(self) -> dict:
        return self._read(self.root / "state.json", {"failed": {}})

    def _set_state(self, fn) -> None:
        with self._lock:
            st = self.state()
            fn(st)
            self._write(self.root / "state.json", st)

    def videos(self) -> List[dict]:
        out = []
        if self.vdir.is_dir():
            for d in self.vdir.iterdir():
                v = self._read(d / "video.json", None)
                if v:
                    out.append(v)
        return sorted(out, key=lambda v: v.get("slot") or "", reverse=True)

    def load(self, vid: str) -> Optional[dict]:
        return self._read(self.vdir / vid / "video.json", None)

    def update(self, vid: str, fn) -> dict:
        with self._lock:
            v = self._read(self.vdir / vid / "video.json", None)
            if v is None:
                raise KeyError(vid)
            fn(v)
            self._write(self.vdir / vid / "video.json", v)
            return v

    def mp4(self, vid: str) -> Path:
        return self.vdir / vid / "video.mp4"

    # ---- slots ------------------------------------------------------------
    def _slot_dt(self, day: datetime.date) -> datetime.datetime:
        hh, mm = (int(x) for x in self.settings()["slot"].split(":"))
        return datetime.datetime(day.year, day.month, day.day, hh, mm, tzinfo=_tz())

    def taken(self) -> set:
        return {v["slot"] for v in self.videos() if v.get("slot") and v.get("status") != "error"
                and not (v.get("hidden") and not (v.get("youtube") or {}).get("video_id"))
                and not (v.get("youtube") or {}).get("removed")}

    def next_free_slot(self, now: Optional[datetime.datetime] = None) -> datetime.datetime:
        now = now or datetime.datetime.now(_tz())
        taken = self.taken()
        day = now.date()
        for _ in range(60):
            dt = self._slot_dt(day)
            if dt > now + datetime.timedelta(minutes=20) and dt.isoformat() not in taken:
                return dt
            day += datetime.timedelta(days=1)
        raise RuntimeError("no free slot in 60 days")

    # ---- making -----------------------------------------------------------
    def make(self, topic_id: Optional[str] = None, slot: Optional[datetime.datetime] = None) -> dict:
        """Fetch + render one video for ``slot`` (the next free one by
        default). Tries other topics when one has too little data."""
        import requests
        tried = []
        while True:
            vids = self.videos()
            st = self.state()
            if topic_id:
                topic = earth_topics.BY_ID[topic_id]
            else:
                failed = dict(st.get("failed") or {})
                failed.update({t: time.time() for t in tried})
                topic = earth_topics.pick([{"topic": v["topic"], "made": v.get("made", 0)} for v in vids], failed)
                if topic is None:
                    raise RuntimeError("no topic left to try")
            try:
                spec = earth_topics.fetch(topic, requests, cache_dir=self.root, log=self.log)
                break
            except earth_topics.TopicError as e:
                self.log(f"[earth] skipped {topic['id']}: {e}")
                self._set_state(lambda s: s.setdefault("failed", {}).__setitem__(topic["id"], time.time()))
                if topic_id or len(tried) >= 6:
                    raise
                tried.append(topic["id"])
        slot = slot or self.next_free_slot()
        vid = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(2)
        d = self.vdir / vid
        d.mkdir(parents=True, exist_ok=True)
        try:            # real photos of the top 3 (none without a key / a good match)
            names = earth_topics.countries(requests, self.root / "wb_countries2.json")
            spec["photos"] = earth_photos.for_top3(spec, d, requests, names, self.log)
        except Exception as e:
            self.log(f"[earth] photos skipped: {e}")
        (d / "spec.json").write_text(json.dumps(spec, ensure_ascii=False))
        text = earth_topics.publish_text(spec)
        video = {"id": vid, "topic": topic["id"], "slot": slot.isoformat(), "status": "making", "made": time.time(),
                 "map_version": MAP_VERSION,
                 "title": text["title"], "description": text["description"], "years": spec["years"],
                 "countries": len(spec["rows"]),
                 "top3": [r["name"] + " " + r["label"] for r in reversed(spec["rows"][-3:])]}
        self._write(d / "video.json", video)
        self.making = {"id": vid, "topic": topic["id"], "progress": 0.0}
        try:
            proc = subprocess.Popen([sys.executable, "-m", "clipper.earth_map", str(d / "spec.json"),
                                     str(d / "video.mp4"), "--progress"], stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True, cwd=str(Path(__file__).parent.parent))
            info = {}
            for line in proc.stdout:
                if line.startswith("PROGRESS "):
                    self.making["progress"] = float(line.split()[1])
                elif line.startswith("RESULT "):
                    info = json.loads(line[7:])
            err = proc.stderr.read()
            if proc.wait(timeout=MAKE_TIMEOUT) != 0 or not (d / "video.mp4").is_file():
                raise RuntimeError(f"render failed: {err[-500:]}")
            return self.update(vid, lambda v: v.update(status="ready", info=info))
        except Exception as e:
            self.update(vid, lambda v: v.update(status="error", error=str(e)[:500]))
            raise
        finally:
            self.making = None

    # ---- posting ----------------------------------------------------------
    def _check_channel(self) -> None:
        tok = self.token_store.load() or {}
        mine = (tok.get("channel") or {}).get("id")
        if not mine:
            return
        for other in self.other_token_stores():
            o = ((other.load() or {}).get("channel") or {}).get("id")
            if o and o == mine:
                raise RuntimeError("The Ranked Earth login is the same YouTube channel as another channel here. "
                                   "Reconnect it with the Ranked Earth channel picked.")

    def upload(self, vid: str, scheduled: bool = True) -> dict:
        v = self.load(vid)
        if not v or v.get("status") != "ready" or not self.mp4(vid).is_file():
            raise ValueError("That video isn't ready to post.")
        token = self.token_store.get_valid_access_token()
        if not token:
            raise PermissionError("Connect the Ranked Earth YouTube channel first.")
        self._check_channel()
        slot = datetime.datetime.fromisoformat(v["slot"])
        now = datetime.datetime.now(_tz())
        publish_at = None
        if scheduled and slot > now + datetime.timedelta(minutes=10):
            publish_at = slot.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self.update(vid, lambda x: x.update(status="uploading"))
        try:
            yid = youtube_upload.upload_video(token, self.mp4(vid), title=v["title"], description=v["description"],
                                              privacy_status="public", is_short=True, publish_at=publish_at,
                                              category_id="27")     # Education
        except Exception:
            self.update(vid, lambda x: x.update(status="ready"))
            raise
        when = slot if publish_at else now
        yt = {"video_id": yid, "url": f"https://youtube.com/shorts/{yid}", "uploaded_at": time.time(),
              "public_at": when.timestamp()}
        self.log(f"[earth] uploaded {vid} ({v['topic']}) as {yid}, public {when.isoformat()}")
        return self.update(vid, lambda x: x.update(status="scheduled" if publish_at else "posted", youtube=yt,
                                                   slot=when.isoformat() if not publish_at else x["slot"]))

    def _check_removed(self) -> None:
        """Scheduled, not yet public maps that are gone from YouTube (deleted in
        Studio, e.g. a map with wrong data) are hidden and marked removed, so
        their slot is free and the next make fills it."""
        waiting = [v for v in self.videos() if v.get("status") == "scheduled" and not v.get("hidden")
                   and (v.get("youtube") or {}).get("video_id")
                   and (v["youtube"].get("public_at") or 0) > time.time()]
        if not waiting or time.time() - getattr(self, "_removed_checked", 0) < 3600:
            return
        self._removed_checked = time.time()
        token = self.token_store.get_valid_access_token()
        if not token:
            return
        import requests
        ids = [v["youtube"]["video_id"] for v in waiting]
        try:
            resp = requests.get("https://www.googleapis.com/youtube/v3/videos",
                                params={"part": "id", "id": ",".join(ids)},
                                headers={"Authorization": f"Bearer {token}"}, timeout=15)
            resp.raise_for_status()
            there = {item["id"] for item in resp.json().get("items") or []}
        except Exception as e:
            self.log(f"[earth] couldn't check scheduled maps on YouTube: {e}")
            return
        for v in waiting:
            if v["youtube"]["video_id"] not in there:
                self.update(v["id"], lambda x: x.update(hidden=True, youtube=dict(x["youtube"], removed=True)))
                self.log(f"[earth] {v['id']} ({v.get('topic')}) was deleted on YouTube; its slot "
                         f"{v['slot']} is free again")

    def _alert(self, title: str, msg: str, key: str = ALERT_KEY) -> None:
        ball_alerts.send(self.alert_file, key, title, msg)

    def _check_missed(self, now: datetime.datetime, s: dict) -> None:
        """Dean (1 Dec): notify when this channel couldn't post. Today's
        slot 1-6 h gone with nothing public on YouTube near it, or a map
        public for over IG_LATE_H that isn't on Instagram yet."""
        slot = self._slot_dt(now.date())
        late = now - slot
        if datetime.timedelta(hours=1) <= late <= datetime.timedelta(hours=6):
            near = [v for v in self.videos() if (v.get("youtube") or {}).get("public_at")
                    and abs(v["youtube"]["public_at"] - slot.timestamp()) < 3 * 3600]
            if not near:
                self._alert("Ranked Earth didn't post on YouTube",
                            f"Nothing went up for the {slot:%H:%M} slot today. Check /ranked-earth.",
                            f"earth-missed-{slot:%Y%m%d}")
        if s.get("instagram", True) and self.ig_url:
            for v in self.videos():
                pub = (v.get("youtube") or {}).get("public_at") or 0
                if IG_LATE_H * 3600 < time.time() - pub < 24 * 3600 and (v.get("instagram") or {}).get("status") != "posted":
                    why = (v.get("instagram") or {}).get("error") or "it hasn't been posted"
                    self._alert("Ranked Earth didn't post on Instagram",
                                f"\"{v['title']}\" is on YouTube but not on Instagram: {why[:200]}",
                                f"earth-ig-missed-{v['id']}")

    def post_instagram(self, vid: str) -> None:
        """Post one map as a Reel (blocks while Instagram processes it, up
        to ~10 min). The result lands in the video's ``instagram`` field."""
        v = self.load(vid)
        token = self.ig_token()
        if not v or not token or not self.ig_url or not self.mp4(vid).is_file():
            return
        if (v.get("instagram") or {}).get("status") in ("posting", "posted"):
            return
        self.update(vid, lambda x: x.update(instagram={"status": "posting", "started_at": time.time()}))
        try:
            res = instagram.publish_reel(token, self.ig_url(self.mp4(vid)),
                                         instagram.caption_for(v["title"], v["description"]))
            self.update(vid, lambda x: x.update(instagram={"status": "posted", "posted_at": time.time(), **res}))
            self.log(f"[earth] {vid} posted to Instagram")
        except Exception as e:
            msg = str(e)[:300]
            self.update(vid, lambda x: x.update(instagram={"status": "error", "error": msg, "at": time.time()}))
            self.log(f"[earth] Instagram post of {vid} failed: {msg}")
            self._alert("Ranked Earth: Instagram post failed", msg, IG_ALERT_KEY)

    # ---- the daily stats report --------------------------------------------
    def report(self, http=None) -> dict:
        """Ranked Earth's own numbers, kept apart from Dropvolve's report:
        per map (views, stayed to watch, average % watched, likes, comments,
        shares), per topic, and the channel's totals. Printed as
        ``[earth-report] {json}`` lines (all with the same ``run``) and saved
        to ``_earth/report.json``. Claude's weekly check-in reads it."""
        import requests
        import statistics
        from clipper import ball_learn, youtube_analytics
        http = http or requests
        token = self.token_store.get_valid_access_token()
        if not token:
            raise PermissionError("Ranked Earth's YouTube isn't connected")
        own = youtube_analytics.get_own_channel(token) or {}
        if not own.get("id"):
            raise RuntimeError("no channel on the Ranked Earth login")
        stats = ball_learn.fetch_stats(token, own["id"], days=REPORT_DAYS, http=http)
        run = datetime.datetime.now(_tz()).strftime("%Y-%m-%dT%H:%M")
        now = time.time()
        lines = []
        for v in self.videos():
            yt = v.get("youtube") or {}
            if not yt.get("video_id") or (yt.get("public_at") or 0) > now:
                continue
            st = stats.get(yt["video_id"]) or {}
            views = st.get("views", 0.0)
            lines.append({"type": "video", "run": run, "id": v["id"], "video_id": yt["video_id"], "topic": v["topic"],
                          "title": v.get("title"), "posted": datetime.datetime.fromtimestamp(yt["public_at"], _tz())
                          .strftime("%Y-%m-%d %H:%M"), "age_h": round((now - yt["public_at"]) / 3600, 1),
                          "views": int(views), "stayed_pct": round(100 * st["engaged_views"] / views, 1)
                          if views and "engaged_views" in st else None,
                          "avg_pct_watched": round(st.get("avg_pct", 0), 1) if st else None,
                          "likes": int(st.get("likes", 0)), "comments": int(st.get("comments", 0)),
                          "shares": int(st.get("shares", 0)), "top3": v.get("top3"),
                          "instagram": (v.get("instagram") or {}).get("status")})
        lines.sort(key=lambda x: x["posted"])
        topics = {}
        for x in lines:
            topics.setdefault(x["topic"], []).append(x["views"])
        topic_lines = [{"type": "topic", "run": run, "topic": t, "videos": len(vs), "median_views": int(statistics.median(vs))}
                       for t, vs in sorted(topics.items(), key=lambda kv: -statistics.median(kv[1]))]
        views = [x["views"] for x in lines if x["age_h"] >= 48]
        best = max(lines, key=lambda x: x["views"]) if lines else None
        summary = {"type": "summary", "run": run, "channel": {k: own.get(k) for k in ("title", "subscribers", "total_views", "videos")},
                   "maps_posted": len(lines), "median_views_48h_plus": int(statistics.median(views)) if views else None,
                   "best": {"title": best["title"], "views": best["views"]} if best else None,
                   "made_ahead": [v["topic"] for v in self.videos() if v.get("status") in ("ready", "scheduled") and not v.get("hidden")],
                   "skipped_topics": sorted((self.state().get("failed") or {}).keys())}
        out = [summary] + topic_lines + lines + [{"type": "end", "run": run}]
        for x in out:
            print("[earth-report] " + json.dumps(x, ensure_ascii=False), flush=True)
        self._write(self.root / "report.json", {"run": run, "lines": out})
        return {"run": run, "lines": out}

    def _report_due(self) -> bool:
        st = self.state()
        last, tried = st.get("report_at", 0), st.get("report_try", 0)
        return time.time() - last > REPORT_EVERY_H * 3600 and time.time() - tried > REPORT_RETRY_H * 3600

    # ---- the tick ---------------------------------------------------------
    def tick(self, reason: str = "loop") -> None:
        if PAUSED:          # 15 Dec: Dean paused the channel to save Railway; nothing runs
            return
        if not self._tick.acquire(blocking=False):
            return
        try:
            self._tick_inner(reason)
        except Exception:
            traceback.print_exc()
        try:            # the daily stats report (needs only the YouTube login)
            if self.token_store.is_connected() and self._report_due():
                self._set_state(lambda st: st.update(report_try=time.time()))
                self.report()
                self._set_state(lambda st: st.update(report_at=time.time()))
        except Exception as e:
            self.log(f"[earth] report failed: {str(e)[:200]}")
        try:            # after posting, so a map that just went up doesn't count as missed
            s = self.settings()
            if s.get("autopilot"):
                self._check_missed(datetime.datetime.now(_tz()), s)
        except Exception:
            traceback.print_exc()
        finally:
            self._tick.release()

    def _tick_inner(self, reason: str) -> None:
        now = datetime.datetime.now(_tz())
        s = self.settings()
        # 1. old mp4s
        for v in self.videos():
            yt = v.get("youtube") or {}
            if yt.get("public_at") and time.time() - yt["public_at"] > KEEP_DAYS * 86400 and self.mp4(v["id"]).is_file():
                self.mp4(v["id"]).unlink()
        # a video whose slot passed too long ago without posting moves to the next free slot
        for v in self.videos():
            if v.get("status") == "ready" and not v.get("hidden"):
                slot = datetime.datetime.fromisoformat(v["slot"])
                if now - slot > datetime.timedelta(hours=LATE_H):
                    new = self.next_free_slot(now)
                    self.update(v["id"], lambda x: x.update(slot=new.isoformat()))
                    self.log(f"[earth] {v['id']} missed {slot:%d %b %H:%M}, moved to {new:%d %b %H:%M}")
        # a scheduled map deleted in YouTube Studio gives its slot back (checked hourly, 1 unit)
        self._check_removed()
        # a made map from before a look fix is set aside, so it's made again
        for v in self.videos():
            if v.get("status") == "ready" and not v.get("hidden") and v.get("map_version") != MAP_VERSION:
                self.update(v["id"], lambda x: x.update(hidden=True, hidden_reason="old map version"))
                self.log(f"[earth] {v['id']} ({v.get('topic')}) set aside: made before {MAP_VERSION}")
        # 2. make the next one
        waiting = [v for v in self.videos() if v.get("status") in ("ready", "making") and not v.get("hidden")]
        if not waiting:             # even with posting off: one made video waits to be checked
            try:
                self.make()
            except Exception as e:
                self.log(f"[earth] make failed: {e}")
                return
        if not s.get("autopilot"):
            return
        # 3. Instagram: maps that went public on YouTube in the last IG_WINDOW_H hours
        if s.get("instagram", True):
            due = [v for v in self.videos() if (v.get("youtube") or {}).get("public_at")
                   and 0 <= time.time() - v["youtube"]["public_at"] < IG_WINDOW_H * 3600
                   and not v.get("instagram") and self.mp4(v["id"]).is_file()]
            if due:
                if not self.ig_connected():
                    self._alert("Ranked Earth: Instagram disconnected",
                                "Today's map is on YouTube but can't go to Instagram until it's reconnected.",
                                IG_ALERT_KEY)
                elif self.ig_token():
                    self.post_instagram(due[0]["id"])
        # 4. YouTube
        for v in sorted(self.videos(), key=lambda v: v["slot"]):
            if v.get("status") != "ready" or v.get("hidden"):
                continue
            slot = datetime.datetime.fromisoformat(v["slot"])
            if slot - now > datetime.timedelta(hours=AHEAD_H):
                continue
            if not self.token_store.is_connected():
                self._alert("Ranked Earth: YouTube disconnected",
                            f"The {slot:%a %H:%M} map can't post until the channel is reconnected.")
                return
            try:
                self.upload(v["id"], scheduled=True)
            except youtube_upload.UploadError as e:
                msg = str(e)
                if "quota" in msg.lower():
                    self.log(f"[earth] {v['id']} waits: upload refused ({msg[:120]})")
                else:
                    self.log(f"[earth] upload of {v['id']} failed: {msg}")
                    self._alert("Ranked Earth: upload failed", msg[:300])
            except Exception as e:
                self.log(f"[earth] upload of {v['id']} failed: {e}")
                self._alert("Ranked Earth: upload failed", str(e)[:300])
            return          # one upload per tick


# Dean, 15 Dec 2026: stop the map videos for now to save Railway usage and
# focus on Dropvolve. While True the tick does nothing: no making, uploads,
# Reels, report or alerts. Set back to False to resume.
PAUSED = True


def start_loop(earth: Earth) -> threading.Thread:
    """Tick every 10 minutes while the app is awake."""
    def loop():
        time.sleep(30)
        while True:
            earth.tick("loop")
            time.sleep(600)
    t = threading.Thread(target=loop, name="earth-autopilot", daemon=True)
    t.start()
    return t
