"""The bot's own daily check and weekly summary (11 Dec 2026).

Until now a long Claude Code session woke every evening at 21:10 SA to read
the Railway logs and answer: did every planned Dropvolve slot post, did
today's Ranked Earth map go up on YouTube and Instagram, did anything break
out or keep flopping, and does the channel look soft-locked? Each wake
re-read that session's whole history, so the check cost far more than the
answer. The app already has every number it needs (its video store, the
plan, ``_balls/report.json`` from the daily learning run), so it now works
the answer out itself:

* ``daily_check`` -> one ``[selfcheck] {json}`` log line a day, saved to
  ``_balls/selfcheck.json`` (``GET /api/balls/selfcheck``).
* ``weekly_summary`` -> one ``[weekly-summary] {json}`` log line a week
  (Sunday evening), saved to ``_balls/weekly.json``
  (``GET /api/balls/weekly``).

A reader (Dean, or a short fresh Claude run) needs that one line, not the
logs. Only a planned slot that got no video at all is new to the ntfy
alerts: the other "a video didn't go out" cases already alert (see
ball_alerts), and nothing else may go to ntfy (Dean, 29 Nov). Breakouts,
flops and the soft-lock signal are reported, never applied: the plan stays
a judgment call (the opt-in ``BALLS_AUTO_PAUSE`` in webapp/main.py is the
one exception, off by default).

Everything here is pure: plain dicts in, a dict out, no I/O."""

from __future__ import annotations

import datetime
import os
import statistics
from typing import Dict, Iterable, List, Optional

SELFCHECK_TAG = "[selfcheck]"
WEEKLY_TAG = "[weekly-summary]"

DUE_AFTER_MIN = 60          # a slot counts as missed this long after its time
BREAKOUT_MIN_AGE_H = 6      # too early to tell before this
BREAKOUT_MAX_AGE_H = 72
BREAKOUT_X = 3.0            # views per hour vs the recent median
BREAKOUT_MIN_VIEWS = 5000
FLOP_RUN = 3                # this many in a row of one kind ...
FLOP_SHARE = 0.25           # ... each under this share of the recent median
FLOP_MIN_AGE_H = 48
SOFTLOCK_MIN_AGE_H = 6
SOFTLOCK_MAX_AGE_H = 48
SOFTLOCK_NEWEST = 2         # the newest this many videos 6-48 h old ...
SOFTLOCK_VIEWS = 300        # ... all stuck under this ...
SOFTLOCK_DAY_SHARE = 0.4    # ... and the last day's views under this share of the week's average
RECENT_DAYS = 14


def _goal() -> tuple:
    subs = int(os.environ.get("BALLS_SUB_GOAL") or 1000)
    by = os.environ.get("BALLS_SUB_GOAL_DATE") or "2026-12-31"
    return subs, datetime.date.fromisoformat(by)


def _row_time(r: dict) -> datetime.datetime:
    return datetime.datetime.strptime(r["posted"], "%Y-%m-%d %H:%M").replace(tzinfo=datetime.timezone.utc)


def _per_hour(r: dict) -> float:
    return r.get("views", 0) / max(1.0, float(r.get("age_h") or 0))


def _short(r: dict) -> dict:
    out = {"title": r.get("title"), "kind": r.get("kind"), "views": r.get("views"), "age_h": r.get("age_h")}
    if r.get("variant"):
        out["variant"] = r["variant"]
    if "stayed_pct" in r:
        out["stayed_pct"] = r["stayed_pct"]
    return out


# ---- posting ----------------------------------------------------------------

def slot_status(slots: Iterable[str], videos: List[dict], now: datetime.datetime,
                tz: datetime.tzinfo, paused_until: float = 0.0) -> List[dict]:
    """``slots``: the day's slot keys ("YYYY-MM-DDTHH:MM" SA). Each comes
    back with a status: posted, waiting (not its time yet, or under
    DUE_AFTER_MIN late), paused (the autopilot was paused at its time),
    failed (a video exists but isn't on YouTube) or no_video (nothing was
    ever made for it)."""
    by_slot: Dict[str, List[dict]] = {}
    for v in videos:
        slot = (v.get("options") or {}).get("slot")
        if slot:
            by_slot.setdefault(slot, []).append(v)
    out = []
    for key in sorted(set(slots)):
        dt = datetime.datetime.strptime(key, "%Y-%m-%dT%H:%M").replace(tzinfo=tz)
        vs = [v for v in by_slot.get(key, []) if not v.get("hidden")]
        yt = next(((v.get("youtube") or {}) for v in vs
                   if (v.get("youtube") or {}).get("video_id") and not v["youtube"].get("removed")), None)
        row = {"slot": key}
        if yt:
            row["status"] = "posted"
            row["video_id"] = yt.get("video_id")
            ig = next((v["instagram"] for v in vs if v.get("instagram")), None)
            if ig:
                row["instagram"] = ig.get("status")
                if ig.get("status") == "posting" and now.timestamp() - (ig.get("started_at") or 0) > 1800:
                    row["instagram"] = "stuck"      # a restart cut it off; the autopilot tries again
        elif now < dt + datetime.timedelta(minutes=DUE_AFTER_MIN):
            row["status"] = "waiting"
        elif paused_until and dt.timestamp() < paused_until:
            row["status"] = "paused"
        elif vs:
            row["status"] = "failed"
            row["video_status"] = vs[0].get("status")
            if vs[0].get("error"):
                row["error"] = str(vs[0]["error"])[:200]
        else:
            row["status"] = "no_video"
        out.append(row)
    return out


def earth_status(videos: List[dict], day: datetime.date, now: datetime.datetime, autopilot: bool,
                 instagram_on: bool) -> dict:
    """Ranked Earth's day: was the map made, on YouTube, and posted as a
    Reel? (Its own ntfy alerts already fire when one of these fails.)"""
    if not autopilot:
        return {"status": "off"}
    v = next((v for v in videos if str(v.get("slot") or "")[:10] == day.isoformat()), None)
    if not v:
        return {"status": "no_video"}
    out = {"status": "posted" if (v.get("youtube") or {}).get("video_id") else "not_posted",
           "slot": v.get("slot"), "title": (v.get("title") or "")[:90]}
    if v.get("status") == "error" or v.get("error"):
        out["error"] = str(v.get("error") or v.get("status"))[:200]
    if instagram_on:
        out["instagram"] = (v.get("instagram") or {}).get("status") or "not_posted"
    try:
        slot = datetime.datetime.fromisoformat(v["slot"])
        if out["status"] != "posted" and now < slot + datetime.timedelta(minutes=DUE_AFTER_MIN):
            out["status"] = "waiting"
    except (KeyError, TypeError, ValueError):
        pass
    return out


# ---- numbers (report.json rows) ---------------------------------------------

def _recent(rows: List[dict], now: datetime.datetime, days: int = RECENT_DAYS) -> List[dict]:
    since = now - datetime.timedelta(days=days)
    return [r for r in rows if _row_time(r) >= since]


def breakouts(rows: List[dict], now: datetime.datetime) -> List[dict]:
    """Videos 6-72 h old getting views at BREAKOUT_X times the recent median
    rate: candidates for a follow-up of the same idea."""
    recent = [r for r in _recent(rows, now) if r.get("age_h", 0) >= BREAKOUT_MIN_AGE_H]
    if len(recent) < 4:
        return []
    med = statistics.median(_per_hour(r) for r in recent) or 1.0
    out = []
    for r in recent:
        if r["age_h"] <= BREAKOUT_MAX_AGE_H and r.get("views", 0) >= BREAKOUT_MIN_VIEWS \
                and _per_hour(r) >= BREAKOUT_X * med:
            out.append(dict(_short(r), per_hour=round(_per_hour(r)), x_median=round(_per_hour(r) / med, 1)))
    return sorted(out, key=lambda x: -x["per_hour"])


def flops(rows: List[dict], now: datetime.datetime) -> List[dict]:
    """Kinds whose last FLOP_RUN videos (each 48 h+ old) all got under
    FLOP_SHARE of the recent median views: candidates to drop."""
    old = [r for r in _recent(rows, now) if r.get("age_h", 0) >= FLOP_MIN_AGE_H]
    if len(old) < 6:
        return []
    med = statistics.median(r["views"] for r in old) or 1
    by_kind: Dict[str, List[dict]] = {}
    for r in sorted(old, key=_row_time, reverse=True):
        by_kind.setdefault(r.get("kind") or "?", []).append(r)
    out = []
    for kind, rs in by_kind.items():
        last = rs[:FLOP_RUN]
        if len(last) == FLOP_RUN and all(r["views"] < FLOP_SHARE * med for r in last):
            out.append({"kind": kind, "views": [r["views"] for r in last], "median": round(med)})
    return out


def softlock(rows: List[dict], daily: List[dict], now: datetime.datetime) -> dict:
    """The soft-lock signal (29 Nov: "new videos stuck at a few views for
    hours, older hits flat too"): the newest 2 videos 6-48 h old are all
    under SOFTLOCK_VIEWS AND the channel's last day of views is under
    SOFTLOCK_DAY_SHARE of the week's average. Both parts are given as
    evidence; ``suspected`` only when both hold."""
    fresh = sorted((r for r in rows if SOFTLOCK_MIN_AGE_H <= r.get("age_h", 0) <= SOFTLOCK_MAX_AGE_H),
                   key=lambda r: r["age_h"])[:SOFTLOCK_NEWEST]
    stuck = len(fresh) == SOFTLOCK_NEWEST and all(r["views"] < SOFTLOCK_VIEWS for r in fresh)
    days = [d for d in daily if isinstance(d.get("views"), (int, float))]
    flat, last_day, week_avg = False, None, None
    if len(days) >= 4:
        last_day = days[-1]["views"]
        week = days[-8:-1] or days[:-1]
        week_avg = sum(d["views"] for d in week) / len(week)
        flat = week_avg > 0 and last_day < SOFTLOCK_DAY_SHARE * week_avg
    return {"suspected": bool(stuck and flat), "new_videos_stuck": stuck,
            "new_videos": [{"title": r.get("title"), "views": r["views"], "age_h": r["age_h"]} for r in fresh],
            "channel_flat": flat, "last_day_views": last_day,
            "week_avg_views": round(week_avg) if week_avg is not None else None}


def report_age_h(report: Optional[dict], now: datetime.datetime) -> Optional[float]:
    if not report or not report.get("at"):
        return None
    return round((now.timestamp() - float(report["at"])) / 3600, 1)


def daily_check(day: datetime.date, slots: Iterable[str], videos: List[dict], earth: dict,
                report: Optional[dict], now: datetime.datetime, tz: datetime.tzinfo,
                paused_until: float = 0.0) -> dict:
    """The whole day in one dict. ``ok`` is False when a slot failed or got
    no video, Ranked Earth didn't post, or a soft lock is suspected."""
    posts = slot_status(slots, videos, now, tz, paused_until)
    rows = (report or {}).get("videos") or []
    daily = ((report or {}).get("audience") or {}).get("daily") or []
    out = {"day": day.isoformat(), "at": now.isoformat(timespec="minutes"),
           "dropvolve": posts, "earth": earth,
           "report_age_h": report_age_h(report, now)}
    if paused_until and paused_until > now.timestamp():
        out["paused_until"] = datetime.datetime.fromtimestamp(paused_until, tz).isoformat(timespec="minutes")
    if rows:
        out["breakouts"] = breakouts(rows, now)
        out["flops"] = flops(rows, now)
        out["softlock"] = softlock(rows, daily, now)
    problems = [p["slot"] for p in posts if p["status"] in ("failed", "no_video")]
    if earth.get("status") in ("no_video", "not_posted") or earth.get("instagram") in ("error",):
        problems.append("earth")
    problems += [f"{p['slot']} reel" for p in posts if p.get("instagram") in ("stuck", "error")]
    if (out.get("softlock") or {}).get("suspected"):
        problems.append("softlock")
    out["problems"] = problems
    out["ok"] = not problems
    n_posted = sum(1 for p in posts if p["status"] == "posted")
    out["headline"] = (f"{n_posted}/{len(posts)} Dropvolve posted, Ranked Earth {earth.get('status')}"
                       + (f"; problems: {', '.join(problems)}" if problems else "")
                       + (f"; {len(out.get('breakouts') or [])} breakout(s)" if out.get("breakouts") else ""))
    return out


# ---- the week ---------------------------------------------------------------

def weekly_summary(report: dict, now: datetime.datetime, days: int = 7) -> dict:
    """What the Mon/Thu reports opened with, from the latest report.json:
    subscribers now vs the goal and the pace it needs, net subs and views
    this week vs the week before, videos posted, best 3 and flops, and the
    biggest video so far vs 1M (the side goal)."""
    rows = report.get("videos") or []
    aud = report.get("audience") or {}
    daily = [d for d in (aud.get("daily") or []) if isinstance(d.get("views"), (int, float))]
    subs_now = (aud.get("channel_now") or {}).get("subscribers")
    goal, by = _goal()
    today = now.date()
    out: dict = {"week_to": today.isoformat(), "report_age_h": report_age_h(report, now)}
    this_w, last_w = daily[-days:], daily[-2 * days:-days]
    if this_w:
        out["views"] = sum(d["views"] for d in this_w)
        out["net_subs"] = sum(d.get("subs") or 0 for d in this_w)
        out["days"] = f"{this_w[0]['day']} to {this_w[-1]['day']}"
    if last_w:
        out["views_week_before"] = sum(d["views"] for d in last_w)
        out["net_subs_week_before"] = sum(d.get("subs") or 0 for d in last_w)
    if subs_now is not None:
        days_left = max(1, (by - today).days)
        out["subscribers"] = subs_now
        out["goal"] = {"subs": goal, "by": by.isoformat(), "to_go": max(0, goal - int(subs_now)),
                       "per_day_needed": round(max(0, goal - int(subs_now)) / days_left, 1)}
        if "net_subs" in out:
            out["goal"]["per_day_now"] = round(out["net_subs"] / max(1, len(this_w)), 1)
    week = [r for r in rows if r.get("age_h", 10 ** 9) <= days * 24]
    out["videos_posted"] = len(week)
    out["best"] = [_short(r) for r in sorted(week, key=lambda r: -r.get("views", 0))[:3]]
    settled = [r for r in week if r.get("age_h", 0) >= FLOP_MIN_AGE_H]
    out["worst"] = [_short(r) for r in sorted(settled, key=lambda r: r.get("views", 0))[:3]]
    if rows:
        top = max(rows, key=lambda r: r.get("views", 0))
        out["biggest"] = dict(_short(top), vs_1m_pct=round(100 * top.get("views", 0) / 1_000_000, 1))
    kinds: Dict[str, List[int]] = {}
    for r in week:
        kinds.setdefault(r.get("kind") or "?", []).append(r.get("views", 0))
    out["kinds"] = {k: {"videos": len(v), "median_views": round(statistics.median(v))}
                    for k, v in sorted(kinds.items(), key=lambda kv: -statistics.median(kv[1]))}
    bits = []
    if subs_now is not None:
        bits.append(f"{subs_now} subs" + (f" ({out['net_subs']:+d} this week, need "
                                           f"{out['goal']['per_day_needed']}/day)" if "net_subs" in out else ""))
    if "views" in out:
        bits.append(f"{out['views']:,} views" + (f" vs {out['views_week_before']:,}" if "views_week_before" in out else ""))
    if out["best"]:
        bits.append(f"best: {out['best'][0]['title']} {out['best'][0]['views']:,}")
    out["headline"] = "Dropvolve week: " + ", ".join(bits)
    return out
