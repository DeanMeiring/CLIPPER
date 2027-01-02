"""Ball Evolution / Dropvolve: the web app that makes, schedules and posts
the channel's physics Shorts (/ball-evolution, the autopilot, YouTube +
Instagram). On 29 Nov 2026 Dean cut the app down to just this; every other
feature (clip pipeline, long-form, Caught On Code, Rocket League, rankings,
voices...) is kept on the GitHub branch archive/full-app-2026-11-29.
"""
from __future__ import annotations

import base64
import datetime
import io
import json
import os
import random
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
from pathlib import Path
from typing import List, Optional, Tuple
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel


from clipper import ball_songs
from clipper import ball_alerts
from clipper import ball_selfcheck
from clipper import earth_channel
from clipper import earth_topics
from clipper import ball_channel
from clipper import ball_learn
from clipper import ball_crowd
from clipper import ball_anime_arenas
from clipper import ball_looks
from clipper import ball_league
from clipper import ball_duel
from clipper import ball_packs
from clipper import ball_review
from clipper import ball_starters
from clipper import ball_sortrace
from clipper import ball_ringfill
from clipper import ball_mazerace
from clipper import ball_cursed
from clipper import ball_photos
from clipper import ball_evolution
from clipper import ball_arenas
from clipper import ball_sounds
from clipper import ball_playlists
from clipper import ball_compilation
from clipper import instagram
from clipper import youtube_analytics
from clipper import youtube_oauth
from clipper import youtube_upload


BASE_DIR = Path(os.environ.get("CLIPPER_JOBS_DIR", "/tmp/clipper_jobs"))


BASE_DIR.mkdir(parents=True, exist_ok=True)


# A "channel profile" is one clip channel -- its tracked streamers, YouTube
# channel and on-clip branding. Only the main channel exists today (a
# Spanish channel was tried and removed); the plumbing stays so another
# channel can be added later. Adding one is just another entry here: a
# Twitch-logins env var, a display name to stamp on clips, an accent colour
# for the mascot so two channels' clips don't look identical, and its own
# YouTube OAuth token file so it can be connected independently.
CHANNEL_PROFILES: dict = {
    "main": {
        "label": "Main",
        "twitch_env": "TRENDING_TWITCH_LOGINS",
        "brand_name": os.environ.get("CLIPPER_BRAND_NAME", "Caught On Stream"),
        "mascot_accent": "00CCFF",
        # Under the name on card-style clips (captions.build_card_ass).
        "handle": os.environ.get("CLIPPER_BRAND_HANDLE", "@caughtonstream24"),
        "token_file": "_youtube_oauth_token.json",
        "page_path": "/",
        # Language Claude writes clip titles/hook text/descriptions in --
        # None leaves the selection prompt exactly as it always was.
        "output_language": None,
    },
}


DEFAULT_CHANNEL_PROFILE = "main"


def _profile_or_default(profile: Optional[str]) -> str:
    return profile if profile in CHANNEL_PROFILES else DEFAULT_CHANNEL_PROFILE


# Persists on the same volume job data lives on, so each connected YouTube
# account survives restarts/redeploys -- see clipper/youtube_oauth.py. One
# TokenStore per channel profile, each its own file, so connecting one
# channel's YouTube account never touches another's token.
_youtube_token_stores: dict = {
    profile: youtube_oauth.TokenStore(BASE_DIR / cfg["token_file"])
    for profile, cfg in CHANNEL_PROFILES.items()
}


EXTRA_YOUTUBE_ACCOUNTS: dict = {
    # Ball Evolution physics Shorts (clipper/ball_evolution.py), /ball-evolution
    "balls": {"label": "Ball Evolution", "token_file": "_youtube_oauth_token_balls.json",
              "page_path": "/ball-evolution"},
    # Ranked Earth map Shorts (clipper/earth_channel.py), /ranked-earth
    "earth": {"label": "Ranked Earth", "token_file": "_youtube_oauth_token_earth.json",
              "page_path": "/ranked-earth"},
}


for _acct, _cfg in EXTRA_YOUTUBE_ACCOUNTS.items():
    _youtube_token_stores[_acct] = youtube_oauth.TokenStore(BASE_DIR / _cfg["token_file"])


# Instagram accounts the app can post Reels to (clipper/instagram.py), each
# with its own token file and the page its Connect button returns to.
# A login picks the Facebook Page linked to the account's ``handle``; one
# without a handle (Dropvolve, connected before handles were checked) takes
# the first Page that isn't another account's handle, so two channels can
# never get each other's Instagram (1 Dec: Ranked Earth added).
INSTAGRAM_ACCOUNTS: dict = {
    "balls": {"label": "Ball Evolution", "page_path": "/ball-evolution"},
    "earth": {"label": "Ranked Earth", "page_path": "/ranked-earth", "handle": "rankedearth"},
}


_instagram_stores: dict = {acct: instagram.TokenStore(BASE_DIR / f"_instagram_token_{acct}.json")
                           for acct in INSTAGRAM_ACCOUNTS}


_instagram_oauth_states: dict = {}


def _oauth_account(profile: Optional[str]) -> str:
    """A channel profile or an extra YouTube account; anything else means
    the main channel."""
    return profile if profile in EXTRA_YOUTUBE_ACCOUNTS else _profile_or_default(profile)


# CSRF state for the OAuth login flow: state -> (issued_at, channel_profile).
# Short-lived and in-memory is fine -- a login round-trip through Google
# takes seconds, not something that needs to survive a restart.
_youtube_oauth_states: dict[str, tuple] = {}


security = HTTPBasic(auto_error=False)


def require_auth(credentials: Optional[HTTPBasicCredentials] = Depends(security)) -> None:
    """Gate every protected route behind APP_PASSWORD (any username works --
    only the password is checked). If APP_PASSWORD isn't set, auth is skipped
    entirely, so local dev works with no setup."""
    password = os.environ.get("APP_PASSWORD")
    if not password:
        return
    if credentials is None or not secrets.compare_digest(credentials.password, password):
        raise HTTPException(
            status_code=401,
            detail="Incorrect password",
            headers={"WWW-Authenticate": "Basic"},
        )


app = FastAPI(title="clipper")


protected = APIRouter(dependencies=[Depends(require_auth)])


def _keepalive_loop(stop_event: threading.Event) -> None:
    """Railway's sleepApplication only watches HTTP traffic to the service
    -- a background job running with nobody polling looks idle to it even
    while it's actively downloading/transcoding, so the container gets
    slept mid-job. Pinging our own public healthz endpoint counts as real
    activity (confirmed by Railway's own docs: "outbound polling ... will
    keep the service awake"), so this keeps the container up for exactly
    as long as a job is in flight -- no manual toggle, no redeploy (which
    a sleepApplication config change would require anyway, killing the
    very job it's meant to protect). Idle again within ~10 minutes of the
    last job finishing, same as if this never ran."""
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    if not domain:
        return
    import requests

    url = f"https://{domain}/healthz"
    while not stop_event.wait(240):  # well under Railway's ~10min idle window
        try:
            requests.get(url, timeout=10)
        except Exception:
            pass


def _youtube_redirect_uri() -> str:
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    if not domain:
        raise HTTPException(400, "RAILWAY_PUBLIC_DOMAIN isn't set -- can't build an OAuth redirect URI")
    return f"https://{domain}/auth/youtube/callback"


@protected.get("/auth/youtube/login")
def youtube_login(profile: str = DEFAULT_CHANNEL_PROFILE) -> RedirectResponse:
    """Kick off the OAuth flow for one channel profile's YouTube account
    (see clipper/youtube_oauth.py and CHANNEL_PROFILES) -- reads real
    Analytics data instead of just the public Data API's view counts. Both
    profiles share one registered Google OAuth client (just a different
    Google account consenting each time); which profile this login is for
    is carried through the round trip in _youtube_oauth_states, keyed by
    the CSRF state, since Google's redirect back doesn't let us pass our
    own query params through untouched."""
    profile = _oauth_account(profile)
    if not youtube_oauth.is_configured():
        raise HTTPException(
            400,
            "YOUTUBE_OAUTH_CLIENT_ID / YOUTUBE_OAUTH_CLIENT_SECRET aren't set -- "
            "see the README for how to create them in Google Cloud Console.",
        )
    redirect_uri = _youtube_redirect_uri()
    state = secrets.token_urlsafe(24)
    _youtube_oauth_states[state] = (time.time(), profile)
    # Prune old, abandoned login attempts instead of growing forever --
    # this dict only ever holds a handful of entries for a single-tenant
    # app, so a plain sweep on every login is plenty.
    cutoff = time.time() - 600
    for s, (issued_at, _profile) in list(_youtube_oauth_states.items()):
        if issued_at < cutoff:
            _youtube_oauth_states.pop(s, None)
    # the Ball Evolution channel also asks to manage playlists (ball_playlists)
    extra = (ball_playlists.SCOPE,) if profile == BALLS_PROFILE else ()
    return RedirectResponse(youtube_oauth.build_authorize_url(redirect_uri, state, extra))


@protected.get("/auth/youtube/callback")
def youtube_callback(code: str = "", state: str = "", error: str = "") -> RedirectResponse:
    if error:
        return RedirectResponse(f"/analytics?youtube_error={error}")
    issued = _youtube_oauth_states.pop(state, None)
    if issued is None or time.time() - issued[0] > 600:
        raise HTTPException(400, "invalid or expired OAuth login attempt -- try connecting again")
    profile = _oauth_account(issued[1])
    token = youtube_oauth.exchange_code(code, _youtube_redirect_uri())
    # Note which channel got connected (1 quota unit), so a page can show
    # it -- and say so when the Google account has no channel at all.
    try:
        own = youtube_analytics.get_own_channel(token["access_token"])
        token["channel"] = own or {"none": True}
    except Exception:
        pass
    _youtube_token_stores[profile].save(token)
    if profile in EXTRA_YOUTUBE_ACCOUNTS:
        return RedirectResponse(f"{EXTRA_YOUTUBE_ACCOUNTS[profile]['page_path']}?youtube_connected=1")
    # The main channel's connect flow also lives on the analytics page (it
    # reads real Analytics data there); every profile's own channel page
    # (see CHANNEL_PROFILES' page_path) shows connect status too, and is
    # where a second profile's connect button sends you from.
    if profile == DEFAULT_CHANNEL_PROFILE:
        return RedirectResponse("/analytics?youtube_connected=1")
    return RedirectResponse(f"{CHANNEL_PROFILES[profile]['page_path']}?youtube_connected=1")


@protected.post("/api/youtube/disconnect")
def youtube_disconnect(profile: str = DEFAULT_CHANNEL_PROFILE) -> dict:
    _youtube_token_stores[_oauth_account(profile)].clear()
    return {"ok": True}


def _instagram_redirect_uri() -> str:
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    if not domain:
        raise HTTPException(400, "RAILWAY_PUBLIC_DOMAIN isn't set -- can't build the Instagram redirect URL")
    return f"https://{domain}/auth/instagram/callback"


@protected.get("/auth/instagram/login")
def instagram_login(account: str) -> RedirectResponse:
    if account not in INSTAGRAM_ACCOUNTS:
        raise HTTPException(404, "unknown Instagram account")
    if not instagram.is_configured():
        raise HTTPException(400, "INSTAGRAM_APP_ID / INSTAGRAM_APP_SECRET aren't set on Railway yet.")
    state = secrets.token_urlsafe(24)
    cutoff = time.time() - 600
    for s_, (issued_at, _a) in list(_instagram_oauth_states.items()):
        if issued_at < cutoff:
            _instagram_oauth_states.pop(s_, None)
    _instagram_oauth_states[state] = (time.time(), account)
    return RedirectResponse(instagram.authorize_url(_instagram_redirect_uri(), state))


@protected.get("/auth/instagram/callback")
def instagram_callback(code: str = "", state: str = "", error: str = "",
                       error_description: str = "") -> RedirectResponse:
    issued = _instagram_oauth_states.pop(state, None)
    if issued is None or time.time() - issued[0] > 600:
        raise HTTPException(400, "invalid or expired Instagram login attempt -- try connecting again")
    page = INSTAGRAM_ACCOUNTS[issued[1]]["page_path"]
    if error or not code:
        return RedirectResponse(f"{page}?instagram_error={error or 'no_code'}")
    try:
        acct = INSTAGRAM_ACCOUNTS[issued[1]]
        others = [a.get("handle") for k, a in INSTAGRAM_ACCOUNTS.items() if k != issued[1] and a.get("handle")]
        token = instagram.exchange_code(code.split("#")[0], _instagram_redirect_uri(),
                                        want=acct.get("handle"), avoid=others)
    except Exception as e:
        print(f"[instagram] connect failed: {e}")
        why = str(e) if isinstance(e, instagram.InstagramError) else "exchange_failed"
        from urllib.parse import quote
        return RedirectResponse(f"{page}?instagram_error={quote(why[:300])}")
    _instagram_stores[issued[1]].save(token)
    return RedirectResponse(f"{page}?instagram_connected=1")


@protected.post("/api/instagram/disconnect")
def instagram_disconnect(account: str) -> dict:
    if account not in INSTAGRAM_ACCOUNTS:
        raise HTTPException(404, "unknown Instagram account")
    _instagram_stores[account].clear()
    return {"ok": True}


# Instagram downloads a Reel's video itself, from a public URL. Each post
# gets a random one-off link (no app password) that works for an hour.
_instagram_media_links: dict = {}   # token -> (path, expires_at)


def _instagram_public_url(path: Path) -> str:
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN")
    if not domain:
        raise HTTPException(400, "RAILWAY_PUBLIC_DOMAIN isn't set -- Instagram needs a public link to the video")
    now = time.time()
    for t, (_p, exp) in list(_instagram_media_links.items()):
        if exp < now:
            _instagram_media_links.pop(t, None)
    token = secrets.token_urlsafe(24)
    _instagram_media_links[token] = (path, now + 3600)
    return f"https://{domain}/ig-media/{token}.mp4"


@app.get("/ig-media/{token}.mp4")
def instagram_media(token: str) -> FileResponse:
    link = _instagram_media_links.get(token)
    if not link or link[1] < time.time() or not link[0].is_file():
        raise HTTPException(404, "not found")
    return FileResponse(link[0], media_type="video/mp4")


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@protected.get("/", response_class=HTMLResponse)
def index() -> RedirectResponse:
    # Dean cut the app down to Ball Evolution + the voice page (29 Nov 2026).
    return RedirectResponse("/ball-evolution")


@protected.get("/ball-evolution", response_class=HTMLResponse)
def ball_evolution_page() -> str:
    sounds = [[k, ball_sounds.LABELS[k]] for k in BALLS_MEME_SOUNDS]
    return (BALLS_HTML.replace("__NAV_LINKS__", _nav_links("/ball-evolution"))
            .replace("__SOUND_CHOICES__", json.dumps(sounds, ensure_ascii=False)))


RL_MAX_UPLOAD = 2 * 1024 ** 3


async def _rl_receive(request: Request, dest: Path) -> int:
    """Stream an upload to disk (clips can be hundreds of MB)."""
    from starlette.requests import ClientDisconnect

    size = 0
    try:
        with dest.open("wb") as f:
            async for chunk in request.stream():
                size += len(chunk)
                if size > RL_MAX_UPLOAD:
                    raise HTTPException(413, "that file is over 2 GB -- trim it first")
                f.write(chunk)
    except ClientDisconnect:
        # The phone left the page or lost signal mid-upload: nothing to keep,
        # and not an error worth a red traceback in the logs.
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "the upload was cut off -- try again and stay on the page until it's done")
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    if size < 1000:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "that file is empty")
    return size


# ---- Ball Evolution: physics Shorts for their own channel --------------------
# clipper/ball_evolution.py makes a video from a recipe (theme, course, jar,
# music key...); clipper/ball_channel.py keeps them in BASE_DIR/_balls/. Its
# own YouTube account ("balls", see EXTRA_YOUTUBE_ACCOUNTS) and page. Videos
# are made one at a time by a background worker that runs the generator as
# a separate process (`python -m clipper.ball_evolution --progress`), so a
# 3-5 minute render never holds the web server's GIL or threads.
_balls = ball_channel.Store(BASE_DIR / "_balls")


# Picture packs for the "merge into final form" videos (clipper/ball_packs.py)
_ball_packs = ball_packs.PackStore(BASE_DIR / "_balls" / "packs")


BALLS_PROFILE = "balls"


# The YouTube upload quota is shared with every other channel here. Two
# posts a day need 2; the third is catch-up room: a slot missed because the
# day's uploads were used (e.g. a manual post) goes up late, and without a
# spare upload every later 08:00 post would then stay a day behind. 4 since
# 12 Oct (Dean): a Remake re-uploads, and with 3 one Remake plus the
# autopilot used the day up. YouTube's budget is ~6 uploads a day for every
# channel together (1,600 of 10,000 units each), so on a day with 4 ball
# uploads, more than 2 clips + Rocket League uploads would be refused.
# 5 since 18 Dec (the push for 10M Shorts views in 90 days): Ranked Earth is
# paused and the clip channel is archived, so 5 x 1,600 units fit.
BALLS_UPLOADS_PER_DAY = 5


# a posted Short's video is kept this long, then deleted to save space; 8
# since 10 Nov so Sunday's weekly compilation still has the whole week
BALLS_KEEP_DAYS = 8


BALLS_MAX_QUEUE = 10


BALLS_TIMEOUT = 40 * 60     # a make that runs longer than this is stuck


_BALLS_MAKING = ("queued", "picking", "rendering")


_balls_worker: Optional[threading.Thread] = None


_balls_worker_lock = threading.Lock()


_balls_active: dict = {}    # video id -> the running generator process


_balls_making: set = set()  # the video the worker is on (also while it picks the pictures, before the process starts)


_balls_uploading: set = set()


_balls_cancelled: set = set()


def _balls_video(vid: str) -> dict:
    try:
        return _balls.load(vid)
    except (KeyError, OSError, ValueError):
        raise HTTPException(404, "video not found")


def _balls_start_worker() -> None:
    global _balls_worker
    with _balls_worker_lock:
        if _balls_worker is not None and _balls_worker.is_alive():
            return
        _balls_worker = threading.Thread(target=_balls_work, name="ball-evolution", daemon=True)
        _balls_worker.start()


def _balls_work() -> None:
    # Railway sleeps the app when no HTTP traffic arrives -- a batch of
    # renders with nobody on the page would be cut off without this.
    stop_keepalive = threading.Event()
    threading.Thread(target=_keepalive_loop, args=(stop_keepalive,), daemon=True).start()
    try:
        while True:
            queued = [v for v in _balls.videos() if v.get("status") == "queued"]
            if not queued:
                return
            _balls_making.add(queued[0]["id"])
            try:
                _balls_make(queued[0]["id"])
            except Exception:
                traceback.print_exc()
                try:
                    _balls.update(queued[0]["id"], lambda v: v.update(status="error", error="Something went wrong making this one."))
                except (KeyError, OSError, ValueError):
                    pass
            finally:
                _balls_making.discard(queued[0]["id"])
            if _balls.settings().get("autopilot"):
                threading.Thread(target=_balls_autopilot_tick, args=("made",), daemon=True).start()
    finally:
        stop_keepalive.set()


def _balls_last_anime_arena(exclude: str) -> Optional[str]:
    """The anime arena of the last comment fight made (ball_anime_arenas)."""
    made = [v for v in _balls.videos() if v["id"] != exclude and (v.get("recipe") or {}).get("anime_arena")]
    made.sort(key=lambda v: v.get("made_at") or v.get("started_at") or 0)
    return made[-1]["recipe"]["anime_arena"] if made else None


# The kinds whose hits lost viewers once the result showed (10 Nov): they
# end on the loop ending. The box already loops by itself.
BALLS_LOOP_KINDS = ("duel", "zen", "shrink", "escape", "spikes", "center", "jaws", "spiral")


def _balls_make(vid: str) -> None:
    video = _balls.load(vid)
    opts = video.get("options") or {}
    settings = _balls.settings()
    fmt = opts.get("format") or _balls_next_format(settings)
    if opts.get("callout"):
        fmt = "crowd"           # a call-out ("me vs levi"): always that 1v1
    elif opts.get("auto") and opts.get("slot"):
        # an autopilot video takes its slot's kind from the rotation as it is
        # *now*: a slot planned while Evolve was still in it (Dean dropped
        # Evolve on 11 Oct) must not come back as Evolve on a remake
        try:
            at = datetime.datetime.strptime(opts["slot"], "%Y-%m-%dT%H:%M").replace(tzinfo=_balls_tz())
            fmt = _balls_format_for(at, settings)
            if _balls_plan_entry(at):
                pass                # Claude's plan picked this kind on purpose
            elif not (_balls_crowd_slot(at, settings) or _balls_league_slot(at, settings)
                    or settings.get("drop", True)):   # those slots keep their kind
                fmt = _balls_debut_kind(_balls.videos()) or fmt
            elif settings.get("drop", True) and not (_balls_crowd_slot(at, settings)
                                                     or _balls_league_slot(at, settings)):
                # 18 Nov: the newest drop kinds go out first, not when the cycle gets to them
                fmt = _balls_debut_kind(_balls.videos(), BALLS_DROP_DEBUT, BALLS_DROP_DEBUT_SINCE) or fmt
        except ValueError:
            fmt = _balls_debut_kind(_balls.videos()) or fmt
    crowd = None
    if fmt == "crowd":
        # the commenters (ball_crowd): read the newest comments, then who's in
        _balls.update(vid, lambda v: v.update(status="picking", progress=0.0, tried=0, error=None,
                                              note="Reading the comments..."))
        crowd = _balls_callout_block(video) if opts.get("callout") else _balls_crowd_cast(video)
        if crowd is None:
            _balls.update(vid, lambda v: v.update(status="error", error="This call-out can't be made any more: "
                                                  "one of the two left, asked to be removed or was taken out."))
            return
    base = ball_crowd.base_format(crowd) if crowd else fmt
    recipe = ball_evolution.pick_recipe(secrets.randbelow(10 ** 6) + 1, _balls.history(),
                                        opts.get("theme"), opts.get("course"), opts.get("jar"), base)
    learned = _balls_learned() if settings.get("learn") else None
    looks = ((learned or {}).get("looks") or {}).get(fmt)
    if crowd:
        getattr(ball_duel, f"{base}_recipe")(recipe, force="colours")
        anime = crowd["look"] == "duel" and settings.get("crowd_anime", True)
        if anime:
            # Dean (6 Nov): each commenter as their own anime fighter, and the
            # anime cut (VS intro, kill-cam, K.O.: ball_anime)
            for m in crowd["cast"]:
                if m.get("channel"):
                    m["avatar"] = "fighter:" + m["channel"]
        ball_crowd.apply(recipe, crowd)
        if anime:
            recipe["cut"] = "anime"
            # no VS intro (18 Nov: the week's test kept 45% without it vs 37% with)
            recipe["intro"] = "none"
            # one of the anime arenas (Dean liked all six), never the last
            # fight's; the ring underneath is the neon one's
            recipe["arena"] = "neon"
            recipe["anime_arena"] = ball_anime_arenas.pick(_balls_last_anime_arena(vid), recipe["seed"])
            # the anime weapons (shuriken, energy slash, clones...) and the
            # special move on the special bar (Dean, 7 Nov); since 10 Nov the
            # newer set too (flash step, talismans, sword rain, frost nova,
            # thunder, gravity) and a special move of each fighter's own
            ball_duel.anime_arsenal2(recipe)
    elif looks and fmt in ball_learn.LOOKS:
        # the fights' look (colours / flags / 2 VS 2) by the learned mix too
        getattr(ball_duel, f"{fmt}_recipe")(recipe, force=ball_learn.pick(looks, f"look-{recipe['seed']}"))
    league_pick = None
    if fmt == "duel" and settings.get("league"):
        # every 1v1 duel is a Ball League fight (ball_league): the colours, the
        # champion against the next challenger, with their records
        ball_duel.duel_recipe(recipe, force="colours")
        league_pick = settings.get("league_next") or None
        match = ball_league.next_match(_balls_league_history(video), recipe["seed"], league_pick,
                                       colours=settings.get("league_colours", True))
        ball_league.apply(recipe, match)
        if match["cat"] == "colours":
            # 12 Nov: the colour duels that hit were on the dark neon ring; the
            # first colour-league fight drew the notebook arena and got 4 likes
            recipe["arena"] = "neon"
        if match["tag"] != "YOUR PICK":
            league_pick = None
    art = ball_looks.pick(recipe, _balls_last_art(vid), recipe["seed"])
    if opts.get("auto") and opts.get("slot") and settings.get("drop", True) and fmt in BALLS_DROP_CYCLE \
            and fmt in ball_looks.KINDS and not crowd:
        # the drop videos take turns between the two looks that did well
        last = _balls_last_art(vid)
        art = BALLS_DROP_ARTS[(BALLS_DROP_ARTS.index(last) + 1) % len(BALLS_DROP_ARTS)] \
            if last in BALLS_DROP_ARTS else BALLS_DROP_ARTS[0]
    if art:
        # the art look (ball_looks), never the one the last video had; the
        # paper / stripes looks swap the backdrop out and pixels turn a
        # nebula into blobs, so those get the plain one
        recipe["art"] = art
        if art in ("sticker", "notebook", "pixel", "comic"):
            recipe["backdrop"] = "black"
    if fmt in BALLS_LOOP_KINDS or (crowd and crowd["look"] == "duel"):
        # the loop ending (be.loop_phase): stop soon after the result and
        # blend into the first frame, so the replay carries on
        recipe["loop"] = True
    if (opts.get("auto") and opts.get("slot") and settings.get("drop", True) and fmt in BALLS_HOT_KINDS
            and random.Random(f"hot-start-{vid}").random() < BALLS_HOT_SHARE):
        recipe["hot_start"] = True
    if fmt == "mazerace":
        # 20 Nov (Dean): the racers are small AIs trained on the maze (ball_mazerace.ai_recipe)
        ball_mazerace.ai_recipe(recipe)
    # Dean (23 Nov): no sound effect every time it levels up (new picture)
    recipe["quiet_unlock"] = True
    if fmt == "box" and _balls_box_crash(vid, opts):
        # 20 Nov: "+3 every escape until it crashes" (ball_arenas, recipe["crash"])
        recipe["crash"] = True
        recipe["shape"] = "square"
        recipe["hook"] = ball_evolution.TITLE_TEMPLATES["boxcrash"][0]
    if fmt == "box" and not recipe.get("shape"):
        # Dean (9 Nov): other box shapes in the same look, taking turns
        recipe["shape"] = _balls_pick_shape(vid)
    if fmt == "box" and not recipe.get("crash"):
        # Dean (23 Nov): "let it break out of the box when it becomes too full"
        recipe["burst"] = True
        recipe["ending"] = random.Random(f"burst-end-{vid}").choice(("IT BURST!", "IT BROKE!", "TOO FULL!"))
    recipe["watermark"] = settings.get("watermark") or ""
    # every kind uses a picture pack now (Dean: the emoji are too generic)
    _balls.update(vid, lambda v: v.update(status="picking", progress=0.0, tried=0, error=None,
                                          note="Finding the pictures..."))
    if fmt not in ball_evolution.NO_PACK:          # duel / race: the balls are the contestants
        brands = (opts.get("auto") and opts.get("slot") and settings.get("drop", True) and fmt in BALLS_DROP_CYCLE
                  and random.Random(f"brand-pack-{vid}").random() >= BALLS_OTHER_PACK_SHARE)
        pack = _balls_pick_pack(vid, opts.get("pack"), brands=bool(brands))
        if pack:
            ball_evolution.apply_pack(recipe, _ball_packs.recipe_pack(pack))
    _balls_sound(recipe, fmt, opts.get("song"), vid)
    if fmt == "sortrace":
        # the picture: a public-domain painting / CC0 animal photo, the one used longest ago
        used = [((v.get("recipe") or {}).get("picture") or {}).get("name") for v in _balls.videos()
                if v["id"] != vid and (v.get("recipe") or {}).get("format") == "sortrace"]
        recipe["picture"] = ball_sortrace.picture_for(_balls.root / "pictures", [u for u in used if u])
        ball_sortrace.name_hook(recipe, avoid=_balls_recent_titles(vid))
    if fmt in ball_evolution.TITLE_TEMPLATES and recipe.get("hook"):
        # 16 Nov: never a title the channel used in its last BALLS_TITLE_MEMORY videos
        recipe["hook"] = ball_evolution.unique_hook("boxcrash" if recipe.get("crash") else fmt, recipe,
                                                    _balls_recent_titles(vid), recipe["seed"])
    elif fmt in BALLS_BEST_HOOKS and random.Random(f"best-hook-{vid}").random() < BALLS_BEST_HOOK_SHARE:
        # 12 Nov: the titles of the hits come back most of the time
        recipe["hook"] = BALLS_BEST_HOOKS[fmt][random.Random(f"best-hook-pick-{vid}").randrange(
            len(BALLS_BEST_HOOKS[fmt]))]
    elif fmt in ball_evolution.MORE_HOOKS and recipe.get("hook"):
        # the hook is the title: not the same words as the kind's last videos
        recipe["hook"] = ball_evolution.fresh_hook(fmt, recipe["hook"], _balls_recent_hooks(fmt, vid),
                                                   recipe["seed"])
    if fmt != "merge" and fmt not in ball_evolution.NO_PACK:
        recipe["bed"] = settings.get("bed") or "auto"
        if opts.get("auto"):
            recipe["bed"] = "off"   # 9 Dec: viewers heard the airy noise beds as breathing; taps only
    planned = _balls_plan().get(opts.get("slot") or "") if opts.get("auto") else None
    if planned and planned.get("format") == fmt:
        recipe.update(planned.get("recipe") or {})      # e.g. shape, style, crash
        if planned.get("hook"):
            recipe["hook"] = planned["hook"]
        recipe["plan"] = {k: planned[k] for k in ("why",) if planned.get(k)} or True
        print(f"[plan] {vid} for {opts.get('slot')}: {fmt}", flush=True)
    if fmt == "ringfill" and recipe.get("walls") and recipe.get("reveal") == "painting":
        # 18 Dec "Guess the painting": the cut-off parts show a public-domain painting
        used = [((v.get("recipe") or {}).get("reveal") or {}).get("name") for v in _balls.videos()
                if v["id"] != vid and isinstance((v.get("recipe") or {}).get("reveal"), dict)]
        pic = ball_sortrace.picture_for(_balls.root / "pictures", [u for u in used if u],
                                        pictures=ball_sortrace.PICTURES[:10])
        recipe["reveal"] = pic
        painting = any(pic.get("name") == p[0] for p in ball_sortrace.PICTURES[:10])
        if not recipe.get("hook") or not painting:
            recipe["hook"] = "Guess the picture before the last wall" if not painting else \
                ball_ringfill.REVEAL_HOOKS[recipe["seed"] % len(ball_ringfill.REVEAL_HOOKS)]
        recipe["ending"] = f"IT'S {pic.get('name', 'IT').upper()}!"
    out_dir = _balls.video_dir(vid)
    tmp = out_dir / "video.part.mp4"
    cmd = [sys.executable, "-m", "clipper.ball_evolution", str(tmp), "--recipe", json.dumps(recipe), "--progress"]
    proc = subprocess.Popen(cmd, cwd=str(Path(__file__).resolve().parent.parent), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True)
    _balls_active[vid] = proc
    try:
        _balls.update(vid, lambda v: v.update(status="picking", recipe=recipe, progress=0.0, tried=0,
                                              error=None, started_at=time.time()))
        killer = threading.Timer(BALLS_TIMEOUT, proc.kill)
        killer.start()
        tail: List[str] = []
        info = None
        last = 0.0
        try:
            for line in proc.stdout:
                line = line.strip()
                tail = (tail + [line])[-8:]
                if line.startswith("PROGRESS pick "):
                    n = int(line.split()[-1])
                    _balls.update(vid, lambda v: v.update(tried=n))
                elif line.startswith("PROGRESS render "):
                    f = float(line.split()[-1])
                    if f - last >= 0.02:
                        last = f
                        _balls.update(vid, lambda v: v.update(status="rendering", progress=f))
                elif line.startswith("RESULT "):
                    info = json.loads(line[len("RESULT "):])
            proc.wait()
        finally:
            killer.cancel()
        if vid in _balls_cancelled or not out_dir.is_dir():
            return          # deleted while it was being made
        if proc.returncode != 0 or not info or not tmp.is_file():
            print(f"[balls] make {vid} failed ({proc.returncode}):\n" + "\n".join(tail))
            why = next((t for t in reversed(tail) if t.startswith("RuntimeError")), "")
            msg = ("No run of that theme/course/jar reached the end at a good pace -- try again or pick Auto."
                   if "no good run" in why else "Making the video failed -- try again.")
            _balls.update(vid, lambda v: v.update(status="error", error=msg))
            tmp.unlink(missing_ok=True)
            return
        tmp.replace(out_dir / "video.mp4")
        text = ball_evolution.publish_text(info)
        if fmt != "crowd" and settings.get("crowd"):
            # every other video says you can get into a comment fight
            text["description"] = ball_crowd.invite(text["description"])
        verdict = _balls_review(vid, info, text["title"]) if recipe.get("pack") or fmt == "merge" else None
        if vid in _balls_cancelled or not out_dir.is_dir():
            return
        if verdict and _balls_redo(vid, recipe, verdict):
            (out_dir / "video.mp4").unlink(missing_ok=True)
            return

        def done(v: dict) -> None:
            v["recipe"] = {k: info.get(k) for k in recipe} | {"seed": info.get("seed"),
                                                             "expected_end": info.get("expected_end")}
            v.update(status="ready", progress=1.0, made_at=time.time(), seconds=info.get("seconds"),
                     unlocks=info.get("unlocks"), dropped=info.get("dropped"), checking=False, review=verdict)
            v["title"] = v.get("title") or text["title"]
            v["description"] = v.get("description") if v.get("description") is not None else text["description"]
        _balls.update(vid, done)
        if league_pick and _balls.settings().get("league_next") == league_pick:
            _balls.save_settings({"league_next": ""})       # Dean's pick has had its fight
    except (KeyError, OSError, ValueError):
        pass                # deleted mid-way
    finally:
        _balls_active.pop(vid, None)
        _balls_cancelled.discard(vid)
        if proc.poll() is None:
            proc.kill()


def _balls_review(vid: str, info: dict, title: str) -> Optional[dict]:
    """Claude's last look at a finished merge video (ball_review). None when
    there's no key or the check itself fails: a failed check never blocks."""
    if not ball_review.enabled():
        return None
    _balls.update(vid, lambda v: v.update(checking=True))
    try:
        verdict = ball_review.review(_balls.video_dir(vid) / "video.mp4", info, title,
                                     os.environ["ANTHROPIC_API_KEY"], log=lambda m: print(m, flush=True))
    except Exception as e:
        print(f"[balls] Claude's check of {vid} failed, letting it through: {e}", flush=True)
        return None
    print(f"[balls] Claude's check of {vid}: {verdict}", flush=True)
    return verdict


def _balls_redo(vid: str, recipe: dict, verdict: dict) -> bool:
    """After a "no" from Claude: queue the video again (True) or let it
    through with the note shown (False). At most two remakes: a "looks"
    problem gets a new run with the same pictures; a "pictures" problem on
    a GIPHY pack gets a new pack, then the theme's emoji. Dean's own
    uploaded pictures are never swapped -- he sees the note instead."""
    if verdict.get("ok"):
        return False
    before = len((_balls.load(vid).get("reviews") or []))
    if before >= 2:
        return False
    pack = recipe.get("pack") or {}
    change = None                       # keep the options as they are
    if verdict.get("problem") == "pictures" and pack:
        if pack.get("source") == "upload":
            return False
        try:
            _ball_packs.flag(pack["id"], verdict.get("notes") or "")
        except (KeyError, OSError, ValueError):
            pass
        change = "emoji" if before else "auto"
    elif before:
        return False                    # a second "looks" no: post it, note shown

    def requeue(v: dict) -> None:
        v.setdefault("reviews", []).append(verdict)
        if change == "auto":
            v.setdefault("options", {}).pop("pack", None)
        elif change:
            v.setdefault("options", {})["pack"] = change
        v.update(status="queued", progress=0.0, tried=0, recipe=None, checking=False, error=None)
    _balls.update(vid, requeue)
    print(f"[balls] {vid} made again after Claude's check ({verdict.get('problem')}, pictures: {change or 'same'})",
          flush=True)
    return True


# 11 Nov (the channel's numbers): every drop-video hit -- the boxes at 23.7k
# and 16.2k, the spike ring at 14.9k -- had a brand pack (apps, phones,
# gaming) and the same kinds with flag or cursed packs stayed at 1-1.7k.
# So autopilot drop videos take a brand pack, except this share, which
# keeps the usual order (flags, cursed...) so the channel doesn't become
# one template and the comparison stays readable.
BALLS_OTHER_PACK_SHARE = 0.5      # 12 Nov: was 0.2, but the 29.4k box and the 12.1k spike ring had flag packs


def _balls_pick_pack(vid: str, choice: Optional[str], brands: bool = False) -> Optional[dict]:
    """The pictures for a video: a chosen pack, else your oldest unused
    upload, else a pack of things people know (Dean, 19 Oct: phones,
    countries... not just emojis) -- the bundled logo and flag packs, an
    unused one first, then the one used longest ago. Only without those: the
    oldest unused other pack (GIPHY, cursed starters), else a new cursed pack
    the app makes itself -- from a free (CC0) photo (ball_photos, needs the
    Claude key), else from the bundled emoji (ball_cursed) -- else the pack
    used longest ago, else None = the theme's emoji. Packs Claude's check
    said no to are skipped."""
    if choice == "emoji":
        return None
    pack = None
    if choice and choice != "auto":
        try:
            pack = _ball_packs.load(choice)
        except (KeyError, OSError, ValueError):
            pack = None
    _balls_seed_starters()
    pack = pack or _ball_packs.next_upload()       # Dean's own uploads first, always
    if not pack and brands:
        pack = _ball_packs.next_brand()            # a drop video: a brand pack (BALLS_OTHER_PACK_SHARE)
    pack = pack or _ball_packs.next_known() or _ball_packs.next_unused()
    if pack is None and os.environ.get("ANTHROPIC_API_KEY"):
        try:
            pack = _balls_photo_pack()
        except Exception as e:
            print(f"[balls] photo pack failed, using the emoji ones: {e}", flush=True)
            pack = None
    if pack is None:
        try:
            pack = ball_cursed.new_pack(_ball_packs)
            print(f"[packs] made a cursed pack: {pack['title']}", flush=True)
        except Exception as e:
            print(f"[balls] making a cursed pack failed: {e}", flush=True)
            pack = None
    pack = pack or _ball_packs.least_used()
    if pack:
        _ball_packs.mark_used(pack["id"], vid)
        # a retry or a remake of this video keeps the same pictures
        _balls.update(vid, lambda v: v.setdefault("options", {}).update(pack=pack["id"]))
    return pack


def _balls_photo_pack() -> dict:
    return ball_photos.photo_pack(_ball_packs, os.environ["ANTHROPIC_API_KEY"], log=lambda m: print(m, flush=True))


_balls_seed_lock = threading.Lock()


def _balls_seed_starters() -> None:
    """Copy the bundled starter packs into the store once (~4 s the first
    time; the lock stops two requests copying them twice)."""
    try:
        with _balls_seed_lock:
            added = ball_starters.seed_bundled(_ball_packs)
        if added:
            print(f"[packs] starter packs added: {', '.join(added)}", flush=True)
    except Exception as e:
        print(f"[packs] starter packs couldn't be added: {e}", flush=True)


def _balls_pack_view(p: dict) -> dict:
    return {"id": p["id"], "title": p["title"], "source": p.get("source"), "used_by": p.get("used_by"),
            "created_at": p.get("created_at"), "hook": p.get("hook"), "flagged": p.get("flagged"),
            "items": [{"name": i["name"], "url": f"/api/balls/packs/{p['id']}/{i['file']}"} for i in p["items"]]}


def _balls_resume() -> None:
    """Start the worker for queued videos, and queue again from scratch any
    a restart (a deploy, Railway waking the app) cut off mid-way."""
    def cut_off(x: dict) -> bool:
        return (x.get("status") in ("picking", "rendering") and x["id"] not in _balls_active
                and x["id"] not in _balls_making)

    def requeue(x: dict) -> None:
        # checked again on the saved video: the list above can be seconds
        # old, and a video that finished in between was being made twice
        # (12 Oct: the page's polling requeued one just as it got ready)
        if cut_off(x):
            x.update(status="queued", progress=0.0, recipe=None, checking=False)

    resume = False
    for v in _balls.videos():
        if cut_off(v):
            v = _balls.update(v["id"], requeue)
        if v.get("status") == "queued":
            resume = True
    if resume:
        _balls_start_worker()


def _balls_view(v: dict) -> dict:
    c = dict(v)
    yt = c.get("youtube") or {}
    if c.get("status") == "scheduled" and yt.get("publish_at_ts") and yt["publish_at_ts"] <= time.time():
        c["status"] = "posted"
    if c.get("status") == "uploading" and c["id"] not in _balls_uploading:
        c["status"] = "ready"   # the server restarted mid-upload
    ig = c.get("instagram") or {}
    if ig.get("status") == "posting" and c["id"] not in _balls_instagram:
        c["instagram"] = {"status": "error", "error": "The server restarted while posting -- try again."}
    try:
        c["has_video"] = (_balls.video_dir(c["id"]) / "video.mp4").is_file()
    except KeyError:
        c["has_video"] = False
    r = c.get("recipe") or {}
    if r.get("format") in ball_evolution.NO_PACK:
        song = r.get("song") if r.get("bounce_sound") == "song" else None
        c["chips"] = [x for x in (BALLS_FORMAT_LABELS.get(r["format"]), r.get("hook"),
                                  song and f"🎵 {song.get('name') or 'song'}") if x]
    elif r.get("theme") in ball_evolution.THEMES:
        theme = ball_evolution.THEMES[r["theme"]]
        fmt = r.get("format") or "evolve"
        c["chips"] = [BALLS_FORMAT_LABELS.get(fmt, fmt), f"{ball_evolution.emoji_char(theme['chain'][0][0])} {r['theme']}"]
        if fmt == "evolve":
            c["chips"] += [r.get("course"), r.get("jar")]
        pack = r.get("pack") or {}
        if pack:
            c["chips"][1] = f"🖼 {pack['title']}"
        if fmt == "merge" or fmt in ball_evolution.ARENA_HOOKS:
            sound = ball_sounds.LABELS.get(r.get("bounce_sound") or "")
            if r.get("bounce_sound") == "song" and r.get("song"):
                sound = f"🎵 {r['song'].get('name') or 'song'}"
            c["chips"] = [c["chips"][0], c["chips"][1], sound or (r.get("tune") and f"🎹 {r['tune'].replace('_', ' ')}")]
            if r.get("shape"):
                c["chips"].append(ball_arenas.B_SHAPE_LABELS.get(r["shape"], r["shape"]))
            c["chips"] = [x for x in c["chips"] if x]
        elif r.get("bounce_sound") == "song" and r.get("song"):
            c["chips"] += [x for x in (r.get("skin"), f"🎵 {r['song'].get('name') or 'song'}") if x]
        elif r.get("bounce_sound") in ball_sounds.MEMES:
            c["chips"] += [x for x in (r.get("skin"), ball_sounds.LABELS[r["bounce_sound"]]) if x]
        else:
            c["chips"] += [x for x in (r.get("skin"), r.get("sound") and f"🔊 {r['sound']}") if x]
    if r.get("art"):
        c["chips"].append(f"🎨 {ball_looks.LABELS.get(r['art'], r['art'])}")
    if r.get("anime_arena"):
        c["chips"].append(f"⛩️ {ball_anime_arenas.LABELS.get(r['anime_arena'], r['anime_arena'])}")
    return c


def _balls_pick_shape(exclude: str) -> str:
    """The box shape (ball_arenas.B_SHAPES) used longest ago among the box
    videos made so far; one never used first. Older box videos have no
    shape: they count as the square."""
    made = [v for v in _balls.videos() if v["id"] != exclude and (v.get("recipe") or {}).get("format") == "box"]
    made.sort(key=lambda v: v.get("made_at") or v.get("created_at") or 0)
    last = {(v["recipe"].get("shape") or "square"): i for i, v in enumerate(made)}
    shapes = ball_arenas.B_SHAPES
    # 12 Nov: every box hit was the square, and the rotation kept it off the
    # channel for a week; now the square 3 in 4, the other shapes take turns
    # in the rest
    if random.Random(f"box-shape-{exclude}").random() < BALLS_SQUARE_SHARE:
        return "square"
    others = [k for k in shapes if k != "square"]
    return min(others, key=lambda k: (last.get(k, -1), shapes.index(k)))


BALLS_SQUARE_SHARE = 0.75


def _balls_box_crash(vid: str, opts: dict) -> bool:
    """Whether this box video is the crash box: the first BALLS_CRASH_FIRST
    box videos made since BALLS_CRASH_SINCE are, then BALLS_CRASH_SHARE of
    them (seeded by the video), so the plain fill-up box keeps going too."""
    if opts.get("crash") is not None:
        return bool(opts["crash"])
    made = sum(1 for v in _balls.videos() if v["id"] != vid and (v.get("recipe") or {}).get("crash")
               and v.get("status") != "error" and (v.get("started_at") or 0) >= BALLS_CRASH_SINCE)
    if made < BALLS_CRASH_FIRST:
        return True
    return random.Random(f"box-crash-{vid}").random() < BALLS_CRASH_SHARE


BALLS_CRASH_FIRST = 2


BALLS_CRASH_SHARE = 0.5


BALLS_CRASH_SINCE = 1795125600      # 20 Nov 2026, 00:00 SA time


# The hits' own titles (12 Nov): "How fast does it fill up?" was on three box
# hits in a row (22-29k) and "Every escape adds 3 balls" on the 23.9k one;
# "Only one makes it out" on both spike-ring hits. They're used 2 in 3, the
# rotation (fresh_hook) the rest, so titles still vary.
BALLS_BEST_HOOKS = {"box": ("How fast does it fill up?", "Every escape adds 3 balls"),
                    "zen": ("Only one makes it out",)}


BALLS_BEST_HOOK_SHARE = 0.67   # unused since 16 Nov: those kinds take be.unique_hook (below)


# 16 Nov: the channel's Shorts stopped being shown after a week of repeated
# titles on look-alike videos; a title now never repeats within this many
# of the channel's videos (box / zen / shrink / escape / spikes).
BALLS_TITLE_MEMORY = 40


def _balls_recent_titles(exclude: str, n: Optional[int] = None) -> List[str]:
    """The hooks (= titles) of the channel's last n made videos, any kind, oldest first."""
    made = [v for v in _balls.videos() if v["id"] != exclude and (v.get("recipe") or {}).get("hook")]
    made.sort(key=lambda v: v.get("made_at") or v.get("created_at") or 0)
    return [v["recipe"]["hook"] for v in made[-(n or BALLS_TITLE_MEMORY):]]


def _balls_recent_hooks(fmt: str, exclude: str, n: int = 6) -> List[str]:
    """The hooks (= titles) of the last n videos of this kind."""
    made = [v for v in _balls.videos() if v["id"] != exclude and (v.get("recipe") or {}).get("format") == fmt
            and (v.get("recipe") or {}).get("hook")]
    made.sort(key=lambda v: v.get("made_at") or v.get("created_at") or 0)
    return [v["recipe"]["hook"] for v in made[-n:]]


def _balls_last_art(exclude: str) -> Optional[str]:
    """The look of the most recently made video that had one."""
    made = [v for v in _balls.videos() if v["id"] != exclude and (v.get("recipe") or {}).get("art")]
    made.sort(key=lambda v: v.get("made_at") or v.get("created_at") or 0)
    return made[-1]["recipe"]["art"] if made else None


BALLS_FORMAT_ROTATION = ("evolve", "escape", "touch", "breakin", "merge", "center", "spikes", "shrink", "jaws",
                         "spiral", "rays", "box", "zen", "trail", "duel", "race", "tourney", "royale", "survivor",
                         "crowd", "ringfill", "sortrace", "territory", "mazerace", "overflow",
                         "press", "gears", "syringe", "beat", "strings", "giant", "smiles", "fit")


# Which kind each posting slot gets, in turn (slot by slot, not day by
# day). Dean's numbers (11 Oct): the gap ring (⭕ Escape) and 🧱 Break in
# do best, the peg/gumball 🧬 Evolve did badly (~200 views), so Evolve is
# out of the rotation (still in Make by hand). Then (11 Oct) he asked for
# four more music.bouncingball kinds, rotated in (clipper/ball_arenas.py).
# Then four more he sent with big numbers (spiral 809K likes, rays 570K,
# box +3 360K, spike jaw 106K, "every bounce it evolves" 150K). 22 slots:
# escape x3, breakin x2, spiral x2, center x2, rays x2, box x2, zen x2,
# trail x2, merge, spikes, shrink, jaws, touch.
# Then (19 Oct) the ball duel and "first to N" race (clipper/ball_duel.py):
# 25 slots, duel x2 and race x1 added. Then (25 Oct) the 16-ball
# tournament a viewer asked for under a duel. Same day, the channel's
# numbers (30 Shorts, 8-23 Oct): a duel went to 12k views with 3.5 likes per
# 100 views, the other duel 2.2, everything else ~1 and stuck at the
# 1-2k test audience; the growing ball (3k) next. Dean: more fights. 18
# slots, a third fights (duel x4 -- colours, flags or 2v2 --, tournament
# x2), the growing ball and escape x2, one each of center, zen, spiral,
# race, merge, jaws, box, spikes. Rays, break in, trail and touch are out
# (still in Make by hand). Then (26 Oct) Dean asked for "16 balls, one
# circle, 1v1v1": the battle royale, x2 -- 20 slots, 8 of them fights.
# Then (29 Oct) "N countries, 1 ring, 1 survivor" (clipper/ball_survivor.py,
# from the research: a 1.4M-view reel of that shape), x2 -- 22 slots. With
# learning on (🧠, the default), the mix comes from the channel's numbers
# instead and this is only the list of kinds it may use.
BALLS_FORMAT_CYCLE = ("duel", "escape", "shrink", "royale", "tourney", "center", "duel", "zen", "spiral", "duel",
                      "survivor", "race", "royale", "shrink", "escape", "tourney", "merge", "duel", "jaws", "box",
                      "spikes", "survivor")


# New kinds go first (Dean, 19 Oct: "the newest one added takes precedence"
# -- he didn't want to wait days for the rotation to reach them): until each
# has this many videos made since BALLS_DEBUT_SINCE, the autopilot's next
# video is the one furthest from its count. Merge is here for its new
# pictures (logos, flags) and cursed noises.
# The drop videos (Dean, 7 Nov: "Every escape adds 3 balls" in the sticker
# look kept 77% watching, box in other looks 64-69%, the channel's middle
# 69%): every autopilot slot that isn't a comment fight takes the next kind
# in this cycle, in the sticker / comic looks (BALLS_DROP_ARTS). Box 3 in 7 (an odd length, so with two
# drop slots a day it isn't always the morning one); jaws was tried and its
# trails turn into a tangle in that look.
# 30 Nov (Claude's first planning run): squish machines (median 1.2k) out,
# overflow 1; ring fill / box / zen / shrink are where every hit since
# 10 Nov came from. Only used on days the plan file doesn't cover.
BALLS_DROP_CYCLE = ("ringfill", "box", "zen", "shrink", "ringfill", "box", "zen", "overflow", "ringfill", "box",
                    "shrink", "zen", "ringfill", "box", "spikes", "zen", "ringfill", "box", "shrink", "zen")


# (27 Nov: ring fill 3 for 3 on hits -- 68.6k in 48 h, 34k, 15.9k -- so 5 of 20;
#  box 3, zen 3, overflow 2, press 2, shrink 2, gears / syringe / spikes 1)
# 23 Nov (Dean: "pivot more to satisfying videos"; the report: box median 16.3k,
# ring fill 14.9k, zen 10.6k, everything else 1.1-3.6k): 20 slots, 18 of them
# satisfying -- box 5, overflow bowl 4, zen 3, ring fill 3, growing ball 2,
# spikes 1 -- plus territory and the maze race once each. Duels and the
# sorting race are out.
# 20 Nov (the research: every 1M+ video in the niche asks one question with
# a moment of truth, and pick-a-side videos get the comments): 20 slots --
# box 4 (half of them the crash box), zen 3, territory 3, maze race 3, ring
# fill 2, duel 2, shrink, spikes, sortrace 1 (its two had ~1k).
# 17 Nov: two new kinds from reels Dean sent, 2 in 12 each -- the growing
# circle that locks in as a ring (ball_ringfill) and the sorting race on a
# painting or animal photo (ball_sortrace); escape made room.
# 16 Nov (the channel stopped being shown, likely for looking like one
# template): box 2 in 10 and never two in a row, spikes back in.
# 16 Nov (plan for 100k views): escape (9 videos, median 1.7k) gave its
# place to zen (median 13k); box 3, colour duel 3, zen 3, shrink 1 in 10.
# The hot start (be.hot_start_at: start just before the first new ball,
# the hook big over the first second) goes on BALLS_HOT_SHARE of these
# kinds' drop videos; the rest start as before, so the report's "variant"
# can compare them.
BALLS_HOT_KINDS = ("box", "zen", "shrink", "escape")


# 30 Nov: hot-start videos median 1.9k (5, none over 4k) vs 10.2k for the
# same kinds without it (18, 9 over 10k): it skips the "one ball, empty
# box" opening the question needs. Off; old recipes keep their field.
BALLS_HOT_SHARE = 0.0


# 10 Nov (the research on the channel's numbers): every hit was a fill-up
# box, a spike ring (zen), a colour duel or the growing ball, all 33-45 s,
# so the drop slots draw those (box 3, duel 3, zen 2, shrink 1, escape 1 in
# 10; 10 shares no factor with 3 drop slots a day, so every slot sees every
# kind). The duels are league fights (ball_league) in their own arenas: the
# art looks below only go on ball_looks.KINDS.
# the drop videos' two looks, taking turns (comic added 7 Nov: Dean asked for
# a second look like sticker, so the drop videos aren't all one template)
BALLS_DROP_ARTS = ("sticker", "comic")


BALLS_DEBUT = {"royale": 1, "tourney": 1, "duel": 3, "race": 2, "merge": 2, "survivor": 2}   # ties go to the first


BALLS_DEBUT_SINCE = 1792360800          # 19 Oct 2026, 00:00 SA time


# 18 Nov: Dean restarted after the pause and the ring fill / sorting race
# only came "later" in the cycle: each goes out once first, then the cycle
BALLS_DROP_DEBUT: dict = {}     # 30 Nov: nothing new jumps the queue (the plan file decides)


BALLS_DROP_DEBUT_SINCE = 1795442921     # 23 Nov 2026, 16:00 SA


BALLS_FORMAT_LABELS = {"evolve": "🧬 Evolve", "escape": "⭕ Escape the ring", "touch": "✨ Touch & multiply",
                       "breakin": "🧱 Break in", "merge": "🌀 Merge to final form",
                       "center": "🕳 Hold the center", "spikes": "🔺 Spikes will grow",
                       "shrink": "🔴 Ball grows every bounce", "jaws": "⏱ 4 seconds to escape",
                       "spiral": "🌀 Will the ball multiply?", "rays": "🌈 Rays in a parabola",
                       "box": "📦 +3 after each escape", "zen": "🦈 Reminds me of something",
                       "trail": "🌈 Every bounce, it evolves", "duel": "⚔️ Ball duel",
                       "race": "🏁 First to N wins", "tourney": "🏆 16-ball tournament",
                       "royale": "👑 16-ball battle royale", "survivor": "🌍 Countries, 1 ring, 1 survivor",
                       "crowd": "💬 Comment fight", "ringfill": "⭕ Will it fill the circle?",
                       "sortrace": "🖼 Sorting race", "territory": "🗺️ Which country owns the map?",
                       "mazerace": "🏁 Pick one: maze race", "overflow": "🫗 Will it overflow?",
                       "press": "🗜 Hydraulic press", "gears": "⚙️ Gear grinder", "syringe": "💉 Syringe",
                       "beat": "🥁 The last ball makes the beat",
                       "strings": "🪢 Hanging by a string",
                       "giant": "🗿 Tiny against the giant",
                       "smiles": "💛 He gives his smiles away",
                       "fit": "🧩 He doesn't fit anywhere"}


def _balls_tz():
    from zoneinfo import ZoneInfo
    return ZoneInfo(ball_songs.TZ)


# Dean (6 Nov): every comment fight is made just in time -- from 25 minutes
# before its slot to 2 hours after it (the waker comes 5 minutes after each
# slot) -- so the comments up to then, call-outs included, get in
BALLS_CROWD_SOON_MIN = 25


BALLS_CROWD_LATE_H = 2


BALLS_CROWD_FRESH_S = 20 * 60          # comments read this recently aren't read again for a make


_balls_crowd_lock = threading.Lock()


_balls_crowd_state = {"running": False}


def _balls_crowd_file() -> Path:
    return _balls.root / "crowd.json"


def _balls_crowd_load() -> dict:
    try:
        return json.loads(_balls_crowd_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"people": {}}


def _balls_when(v: dict) -> float:
    """When a video posts (or posted): its YouTube time, else its slot, else
    when it was made -- the order the comment fights' crown and the league's story pass in."""
    yt = v.get("youtube") or {}
    if yt.get("publish_at_ts") or yt.get("uploaded_at"):
        return float(yt.get("publish_at_ts") or yt.get("uploaded_at"))
    slot = (v.get("options") or {}).get("slot")
    if slot:
        try:
            return datetime.datetime.strptime(slot, "%Y-%m-%dT%H:%M").replace(tzinfo=_balls_tz()).timestamp()
        except ValueError:
            pass
    return float(v.get("made_at") or v.get("created_at") or time.time())


def _balls_slot_live(slot: Optional[str]) -> bool:
    """A posting slot that can still post: ahead, or passed less than the
    autopilot's 3 h late window ago. A video whose slot went by without it
    (another video took the slot) never posts by itself."""
    if not slot:
        return False
    try:
        dt = datetime.datetime.strptime(slot, "%Y-%m-%dT%H:%M").replace(tzinfo=_balls_tz())
    except ValueError:
        return False
    return dt >= datetime.datetime.now(_balls_tz()) - datetime.timedelta(hours=3)


def _balls_crowd_videos(exclude: Optional[str] = None) -> List[dict]:
    """Made comment-fight videos that count (not removed from YouTube, not
    taken off the list before they posted), oldest first. Only ones that
    are on YouTube or have a posting time that can still come: a fight made
    by hand and never posted, or one whose slot went by without it (6 Nov: a
    Remake turned one into a royale of 13 new commenters), mustn't hold
    people back from the fights that do post."""
    out = []
    for v in _balls.videos():
        yt = v.get("youtube") or {}
        if (not (v.get("recipe") or {}).get("crowd") or v["id"] == exclude or yt.get("removed")
                or (v.get("hidden") and not yt.get("video_id")) or v.get("status") == "error"):
            continue
        if not yt.get("video_id") and not _balls_slot_live((v.get("options") or {}).get("slot")):
            continue
        out.append(v)
    return sorted(out, key=_balls_when)


def _balls_crowd_used(exclude: Optional[str] = None) -> set:
    """Who has had their comment fight. A 16-ball royale doesn't count (Dean,
    7 Nov: restore the people from the royales, which are out of the comment
    fights now): they're waiting for a proper 1v1 again."""
    return {m["channel"] for v in _balls_crowd_videos(exclude) if v["recipe"]["crowd"].get("look") != "royale"
            for m in v["recipe"]["crowd"]["cast"] if m.get("channel")}


def _balls_crowd_champ(video: Optional[dict] = None) -> Optional[dict]:
    """Who won the last comment fight before this video (the crown)."""
    before = _balls_when(video) if video else float("inf")
    champ = None
    for v in _balls_crowd_videos(video["id"] if video else None):
        c = v["recipe"]["crowd"]
        if c.get("callout") and c.get("champ") is None:
            continue        # a call-out between two others: the crown stays where it is
        if _balls_when(v) < before and isinstance(c.get("winner"), int) and c["winner"] < len(c["cast"]):
            champ = c["cast"][c["winner"]]
    return champ


def _balls_crowd_refresh(force: bool = False) -> dict:
    """Read the newest comments on the channel's videos and check the new
    people (ball_crowd.fetch / update_people / moderate)."""
    with _balls_crowd_lock:
        st = _balls_crowd_load()
        if not force and time.time() - (st.get("fetched_at") or 0) < BALLS_CROWD_FRESH_S:
            return st
        store = _youtube_token_stores[BALLS_PROFILE]
        token = store.get_valid_access_token()
        st["fetched_at"] = time.time()
        if not token:
            st["error"] = "Connect the Ball Evolution YouTube channel to read its comments."
        else:
            try:
                channel = ((store.load() or {}).get("channel") or {}).get("id") or \
                    (youtube_analytics.get_own_channel(token) or {}).get("id")
                since = time.time() - ball_crowd.LOOKBACK_DAYS * 86400
                ids = []
                for v in _balls.videos():
                    yt = v.get("youtube") or {}
                    ts = yt.get("publish_at_ts") or yt.get("uploaded_at") or 0
                    if yt.get("video_id") and not yt.get("removed") and since <= ts <= time.time():
                        ids.append(yt["video_id"])
                log = lambda m: print(m, flush=True)
                got: dict = {}
                comments = ball_crowd.fetch(token, ids, channel, log=log,
                                            api_key=os.environ.get("YOUTUBE_API_KEY"), stats=got)
                if ids and got.get("refused") == len(ids):
                    # every read refused: not "nobody commented" -- show it on the page
                    raise RuntimeError(f"YouTube refused to share the comments ({(got.get('first') or [''])[0]})")
                new = ball_crowd.update_people(st, comments)
                checked = ball_crowd.moderate(st, os.environ.get("ANTHROPIC_API_KEY"), log=log)
                st["error"] = None
                st["last"] = {"comments": len(comments), "videos": len(ids), "new": new, "checked": checked}
                print(f"[crowd] {len(comments)} comments, {new} new or changed, {checked} checked", flush=True)
            except Exception as e:
                st["error"] = f"Couldn't read the comments: {str(e)[:200]}"
                print(f"[crowd] reading comments failed: {e}", flush=True)
        _balls_write_json(_balls_crowd_file(), st)
        return st


def _balls_crowd_cast(video: dict) -> dict:
    """Who's in this comment fight: the oldest call-out ("me vs X") waiting
    first, else the champion against the next one (ball_crowd.cast; the
    ones who asked for a fight first). Always a 1v1: Dean (7 Nov) found the
    16-ball royale "just too confusing" and took it out."""
    st = _balls_crowd_refresh()
    s = _balls.settings()
    blocked = set(s.get("crowd_blocked") or [])
    champ = _balls_crowd_champ(video)
    if s.get("crowd_callouts", True):
        slot = (video.get("options") or {}).get("slot")
        at = None
        if slot:
            try:
                at = datetime.datetime.strptime(slot, "%Y-%m-%dT%H:%M").replace(tzinfo=_balls_tz())
            except ValueError:
                at = None
        for co in _balls_callouts_waiting(st, s, at)[:1]:
            block = ball_crowd.callout_cast(st, co, blocked, champ)
            if block:
                print(f"[crowd] {video['id']}: call-out {block['cast'][0]['name']} VS {block['cast'][1]['name']}",
                      flush=True)
                return block
    block = ball_crowd.cast(st, _balls_crowd_used(video["id"]), blocked, champ, royale=False)
    print(f"[crowd] {video['id']}: {block['look']}, {block['fresh']} new, "
          f"{sum(1 for m in block['cast'] if not m.get('bot'))} people", flush=True)
    return block


# ---- call-outs (1 Nov, Dean): a comment like "me vs levi" gets that 1v1.
# The app reads the comments BALLS_CALLOUT_AFTER_H after the comment fight
# (20:00 SA), Claude spots the call-outs (ball_crowd.moderate), and if there
# is one it's made and posted at once -- one an evening, the oldest first;
# the rest wait for the next evenings. No call-out: nothing extra posts and
# the next 15:00 fight is king of the hill as before. Needs the Railway
# waker at 18:05 UTC (20:05 SA) too, or the sleeping app misses it.
BALLS_CALLOUT_AFTER_H = 5


BALLS_CALLOUT_WINDOW_H = 2          # still checked if the app wakes up to this late


_balls_callout_state = {"running": False}


def _balls_callout_time(day: datetime.date, s: dict) -> Optional[datetime.datetime]:
    """When the evening's call-out check is (the comment fight's slot + 5 h).
    None when that time is a comment fight of its own (since 6 Nov 20:00
    is): every comment fight takes the oldest call-out first then."""
    t = s.get("crowd_slot") or ""
    if not (s.get("crowd") and s.get("crowd_callouts", True) and t in _balls_slot_times(s)):
        return None
    hh, mm = (int(x) for x in t.split(":"))
    at = (datetime.datetime.combine(day, datetime.time(hh, mm), tzinfo=_balls_tz())
          + datetime.timedelta(hours=BALLS_CALLOUT_AFTER_H))
    # stands down when that time is a posting slot of its own (since 7 Nov
    # 20:00 is a drop video): the next comment fight takes the call-out first
    return None if _balls_crowd_slot(at, s) or at.strftime("%H:%M") in _balls_slot_times(s) else at


def _balls_callout_due(s: dict, now: datetime.datetime) -> Optional[datetime.datetime]:
    for d in (0, -1):
        at = _balls_callout_time(now.date() + datetime.timedelta(days=d), s)
        if at and at <= now < at + datetime.timedelta(hours=BALLS_CALLOUT_WINDOW_H):
            return at
    return None


def _balls_callouts_done() -> tuple:
    """The call-out comments already fought (or planned), and when each pair
    last had a call-out fight (ISO, like YouTube's comment times)."""
    done, fought = set(), {}
    for v in _balls_crowd_videos():
        co = v["recipe"]["crowd"].get("callout")
        if co:
            done.add(co.get("comment"))
            key = frozenset((co["by"], co["vs"]))
            when = datetime.datetime.fromtimestamp(_balls_when(v), datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            fought[key] = max(fought.get(key, ""), when)
    for v in _balls.videos():          # planned or made, not posted yet
        co = (v.get("options") or {}).get("callout")
        slot = (v.get("options") or {}).get("slot")
        if slot and not v.get("youtube") and not _balls_slot_live(slot):
            continue        # it missed its time and never posts: that call-out is still owed a fight
        if co and v.get("status") != "error" and not v.get("hidden"):
            done.add(co.get("comment"))
    return done, fought


def _balls_callouts_waiting(st: dict, s: dict, at: Optional[datetime.datetime] = None) -> List[dict]:
    done, fought = _balls_callouts_done()
    champ = _balls_crowd_champ({"id": "", "options": {"slot": _slot_key(at)}} if at else None)
    return ball_crowd.callouts(st, done, set(s.get("crowd_blocked") or []), champ, fought)


def _balls_callout_block(video: dict) -> Optional[dict]:
    """The call-out's 1v1 (ball_crowd.callout_cast), with who holds the crown now."""
    st = _balls_crowd_refresh()
    s = _balls.settings()
    block = ball_crowd.callout_cast(st, video["options"]["callout"], set(s.get("crowd_blocked") or []),
                                    _balls_crowd_champ(video))
    if block:
        print(f"[crowd] {video['id']}: call-out {block['cast'][0]['name']} VS {block['cast'][1]['name']}"
              f"{' (for the crown)' if block.get('champ') is not None else ''}", flush=True)
    return block


def _balls_callout_check(at: datetime.datetime) -> None:
    """The evening read: a call-out -> its video, made now and posted as soon
    as it's ready (its slot is this check's time)."""
    key = _slot_key(at)
    try:
        st = _balls_crowd_refresh(force=True)
        if st.get("error"):
            print(f"[crowd] call-out check at {key} couldn't read the comments; trying again soon", flush=True)
            return
        s = _balls.settings()
        made = None
        todo = [] if key in _balls_taken_slots(_balls.videos()) else _balls_callouts_waiting(st, s, at)
        if todo:
            co = todo[0]
            made = _balls.new_video({"format": "crowd", "slot": key, "auto": True, "callout": co})["id"]
            people = st.get("people") or {}
            print(f"[crowd] call-out at {key}: {people[co['by']]['name']} VS {people[co['vs']]['name']}"
                  f" ({len(todo) - 1} more waiting)", flush=True)
        else:
            print(f"[crowd] no call-outs at {key}: the next comment fight is king of the hill", flush=True)
        with _balls_crowd_lock:
            st2 = _balls_crowd_load()
            st2["callout_check"] = {"slot": key, "at": time.time(), "found": len(todo), "video": made}
            _balls_write_json(_balls_crowd_file(), st2)
        if made:
            _balls_start_worker()
    except Exception:
        traceback.print_exc()
    finally:
        _balls_callout_state["running"] = False


def _balls_crowd_view(s: dict) -> dict:
    st = _balls_crowd_load()
    blocked = set(s.get("crowd_blocked") or [])
    used = _balls_crowd_used()
    people = list((st.get("people") or {}).values())
    champ = _balls_crowd_champ()

    def row(p):
        return {"name": p["name"], "channel": p["channel"], "char": ball_crowd.character_for(p["channel"]),
                "quote": p.get("quote"), "text": (p.get("text") or "")[:120]}
    wait = ball_crowd.waiting(st, used, blocked)
    pp = st.get("people") or {}
    co_at = _balls_callout_time(datetime.date.today(), s)
    return {"on": bool(s.get("crowd")), "slot": s.get("crowd_slot") or "", "times": _balls_crowd_times(s),
            "fetched_at": st.get("fetched_at"),
            "error": st.get("error"), "last": st.get("last"), "running": _balls_crowd_state["running"],
            "people": len(people), "waiting": [row(p) for p in wait[:40]], "waiting_n": len(wait),
            "been_in": len(used), "champ": champ and {"name": champ["name"], "char": champ.get("char")},
            "left_out": [row(p) for p in people if p.get("checked") and (not p.get("name_ok") or p.get("opt_out"))][:20],
            "blocked": [row(p) for p in people if p["channel"] in blocked],
            "claude": bool(os.environ.get("ANTHROPIC_API_KEY")),
            "callouts_on": bool(s.get("crowd_callouts", True)),
            "anime": bool(s.get("crowd_anime", True)),
            "other_day": bool(s.get("crowd_other_day", True)),
            "every": _balls_crowd_every(s),
            "today": _balls_crowd_day(datetime.datetime.now(_balls_tz()), s),
            "callout_at": co_at.strftime("%H:%M") if co_at else None,
            "callout_check": st.get("callout_check"),
            "callouts": [{"by": (pp.get(c["by"]) or {}).get("name"), "vs": (pp.get(c["vs"]) or {}).get("name"),
                          "by_char": ball_crowd.character_for(c["by"]), "vs_char": ball_crowd.character_for(c["vs"]),
                          "by_ch": c["by"], "vs_ch": c["vs"],
                          "text": ((pp.get(c["by"]) or {}).get("text") or "")[:120]}
                         for c in _balls_callouts_waiting(st, s)][:10]}


def _balls_crowd_times(s: dict) -> List[str]:
    """The comment fights' times (SA): ``crowd_slots`` (08:00, 15:00, 20:00
    since 6 Nov), else the older single ``crowd_slot``."""
    times = s.get("crowd_slots")
    if times is None:
        times = [s.get("crowd_slot") or ""]
    return sorted({t for t in times if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t or "")})


def _balls_crowd_day(dt: datetime.datetime, s: dict) -> bool:
    """Whether dt's day has comment fights. 16 Nov (plan for 100k views):
    the comment fights sit at ~1.3k views and 42% stayed, the lowest kind
    still posted, while the drop videos make every hit, so with
    ``crowd_other_day`` (default on) they run every other day and the other
    days' fight slots become drop videos."""
    every = _balls_crowd_every(s)
    return every <= 1 or dt.astimezone(_balls_tz()).date().toordinal() % every == 0


def _balls_crowd_every(s: dict) -> int:
    """Comment fights every 1, 2 or 7 days. ``crowd_every`` (20 Nov: 0 of
    23 comment fights went past 3k, so once a week, on Sundays) wins over
    the older ``crowd_other_day`` toggle."""
    every = s.get("crowd_every")
    if every in (1, 2, 7):
        return every
    return 2 if s.get("crowd_other_day", True) else 1


def _balls_crowd_slot(dt: datetime.datetime, s: dict) -> bool:
    """A slot whose video is always a comment fight (ball_crowd), when
    comment fights are on (and it's a fight day)."""
    return (bool(s.get("crowd")) and dt.astimezone(_balls_tz()).strftime("%H:%M") in _balls_crowd_times(s)
            and _balls_crowd_day(dt, s))


def _balls_league_history(video: Optional[dict] = None) -> List[dict]:
    """The league fights before this video (all of them without one), in
    posting order: every made league video, minus ones removed from YouTube
    and ones taken off the list before they posted."""
    before = _balls_when(video) if video else float("inf")
    out = []
    for v in _balls.videos():
        lg = (v.get("recipe") or {}).get("league")
        yt = v.get("youtube") or {}
        if (not lg or not lg.get("winner") or (video and v["id"] == video["id"]) or yt.get("removed")
                or (v.get("hidden") and not yt.get("video_id"))):
            continue
        w = _balls_when(v)
        if w < before:
            out.append((w, lg))
    return [lg for _, lg in sorted(out, key=lambda x: x[0])]


def _balls_league_slot(dt: datetime.datetime, s: dict) -> bool:
    """The slot whose video is always the day's league fight, when the
    league is on and one is set (none by default since comment fights took
    15:00)."""
    t = s.get("league_slot") or ""
    # the comment fight's slot is the comment fight's (Dean, 31 Oct: the
    # afternoon video is just the comments one)
    return (bool(s.get("league")) and t in _balls_slot_times(s)
            and dt.astimezone(_balls_tz()).strftime("%H:%M") == t and not _balls_crowd_slot(dt, s))


BALLS_PLAN_FILE = Path(__file__).resolve().parent.parent / "clipper" / "ball_plan.json"


_balls_plan_cache: dict = {"mtime": None, "slots": {}}


def _balls_plan() -> dict:
    """Claude's posting plan (29 Nov: Dean asked Claude to plan the channel
    like a social media manager): ``clipper/ball_plan.json`` =
    {"made", "notes", "slots": [{"at": "YYYY-MM-DDTHH:MM" SA time, "format",
    "hook"?, "recipe"?: {extra recipe fields}, "why"?}]}. Returns slot key ->
    entry. A day with planned slots posts exactly those; a day without
    falls back to the settings' times and rotation."""
    try:
        m = BALLS_PLAN_FILE.stat().st_mtime
    except OSError:
        return {}
    if _balls_plan_cache["mtime"] != m:
        try:
            data = json.loads(BALLS_PLAN_FILE.read_text())
            slots = {}
            for e in data.get("slots") or []:
                at, fmt = str(e.get("at") or ""), e.get("format")
                if e.get("file"):       # a video Claude made itself, committed to the repo
                    e = dict(e, format=fmt or "custom")
                    fmt = e["format"]
                if re.fullmatch(r"\d{4}-\d\d-\d\dT([01]\d|2[0-3]):[0-5]\d", at) and (
                        e.get("file") or fmt in ball_evolution.FORMATS + ("crowd",)):
                    slots[at] = e
            pause = 0.0
            if re.fullmatch(r"\d{4}-\d\d-\d\dT([01]\d|2[0-3]):[0-5]\d", str(data.get("pause_until") or "")):
                pause = datetime.datetime.strptime(data["pause_until"], "%Y-%m-%dT%H:%M").replace(
                    tzinfo=_balls_tz()).timestamp()
            _balls_plan_cache.update(mtime=m, slots=slots, pause=pause)
        except (OSError, ValueError) as e:
            print(f"[plan] can't read {BALLS_PLAN_FILE.name}: {e}", flush=True)
            _balls_plan_cache.update(mtime=m, slots={}, pause=0.0)
    return _balls_plan_cache["slots"]


def _balls_plan_pause() -> float:
    """The plan's ``pause_until`` ("YYYY-MM-DDTHH:MM" SA) as a timestamp, 0
    without one. Claude sets it when the channel looks soft-locked (Dean, 29
    Nov: "if you see we soft locked then stop posting for a day")."""
    _balls_plan()
    return float(_balls_plan_cache.get("pause") or 0.0)


_balls_alert_file = BASE_DIR / "_balls" / "alerts.json"


def _balls_alert(key: str, title: str, message: str) -> None:
    """ntfy phone alert, only for videos not going out (ball_alerts)."""
    ball_alerts.send(_balls_alert_file, key, title, message)


def _balls_plan_entry(dt: datetime.datetime) -> Optional[dict]:
    return _balls_plan().get(_slot_key(dt))


def _balls_add_planned_file(dt: datetime.datetime, e: dict) -> bool:
    """A planned slot whose video Claude rendered itself (29 Nov, Dean allowed
    it): ``e["file"]`` is a repo path (e.g. clipper/planned/<name>.mp4); it
    becomes a ready video for that slot with the plan's title/description."""
    src = (BALLS_PLAN_FILE.parent.parent / str(e["file"])).resolve()
    root = BALLS_PLAN_FILE.parent.parent.resolve()
    if root not in src.parents or not src.is_file():
        print(f"[plan] {_slot_key(dt)}: file {e['file']} not found", flush=True)
        return False
    title = (e.get("title") or e.get("hook") or "").strip()[:100] or "Ball Evolution"
    v = _balls.new_video({"format": e["format"], "slot": _slot_key(dt), "auto": True, "planned_file": e["file"]})
    shutil.copyfile(src, _balls.video_dir(v["id"]) / "video.mp4")
    recipe = {"format": e["format"], "hook": title, "custom": True, "plan": {"why": e.get("why") or ""}}
    _balls.update(v["id"], lambda x: x.update(status="ready", recipe=recipe, title=title,
                                              description=(e.get("description") or "").strip(), progress=1.0,
                                              made_at=time.time()))
    print(f"[plan] {v['id']} for {_slot_key(dt)}: Claude's own video {e['file']}", flush=True)
    return True


def _balls_format_for(dt: datetime.datetime, s: Optional[dict] = None) -> str:
    """The kind of video for the posting slot at dt: by the mix learned from
    the channel's numbers when learning is on, else BALLS_FORMAT_CYCLE. The
    comment-fight slot is always a comment fight; the league's slot (when
    one is set) a league duel."""
    s = s or _balls.settings()
    planned = _balls_plan_entry(dt)
    if planned:
        return planned["format"]
    if _balls_crowd_slot(dt, s):
        return "crowd"
    if _balls_league_slot(dt, s):
        return "duel"
    if s.get("drop", True):
        return _balls_drop_kind(dt, s)
    times = _balls_slot_times(s)
    learned = _balls_learned() if s.get("learn") else None
    if learned and learned.get("weights"):
        return _balls_learned_kind(dt, times, learned, s)
    local = dt.astimezone(_balls_tz())
    hm = local.strftime("%H:%M")
    pos = times.index(hm) if hm in times else sum(1 for t in times if t < hm)
    i = local.date().toordinal() * len(times) + pos
    return BALLS_FORMAT_CYCLE[i % len(BALLS_FORMAT_CYCLE)]


def _balls_drop_kind(dt: datetime.datetime, s: dict) -> str:
    """The drop video's kind for the slot at dt: the next in BALLS_DROP_CYCLE,
    counted over the slots that aren't comment fights."""
    local = dt.astimezone(_balls_tz())
    hm = local.strftime("%H:%M")
    crowd = set(_balls_crowd_times(s)) if s.get("crowd") and _balls_crowd_day(dt, s) else set()
    times = [t for t in _balls_slot_times(s) if t not in crowd] or [hm]
    pos = times.index(hm) if hm in times else sum(1 for t in times if t < hm)
    # 17 Nov: counted slot by slot from a fixed day, so the cycle runs in order
    # across days with 2 or 3 drop videos (ordinal x len repeated a kind back to back)
    day, n = BALLS_DROP_EPOCH, 0
    all_times = _balls_slot_times(s)
    crowd_all = set(_balls_crowd_times(s)) if s.get("crowd") else set()
    while day < local.date():
        noon = datetime.datetime.combine(day, datetime.time(12, 0), tzinfo=_balls_tz())
        n += len([t for t in all_times if not (t in crowd_all and _balls_crowd_day(noon, s))]) or 1
        day += datetime.timedelta(days=1)
    return BALLS_DROP_CYCLE[(n + pos) % len(BALLS_DROP_CYCLE)]


BALLS_DROP_EPOCH = datetime.date(2026, 11, 1)


def _balls_drop_plan_once() -> None:
    """Dean's plans, each put in once on the live settings (the defaults only
    reach a fresh install); changing the times on the page afterwards sticks.
    7 Nov: one comment fight a day at 15:00, drop videos at 08:00 and 20:00.
    7 Nov (later): four a day -- comment fights at 12:00 and 20:00, drop
    videos at 08:00 and 15:00."""
    s = _balls.settings()
    if not s.get("no_crowd_22nov"):
        # 22 Nov (Dean): no more comment fights; their time posts a drop video
        times = sorted(set((s.get("slots") or []) + _balls_crowd_times(s)))
        _balls.save_settings({"crowd": False, "crowd_callouts": False, "slots": times or ["08:00", "15:00", "20:00"],
                              "no_crowd_22nov": True, "question_plan_20nov": True})
        print(f"[autopilot] comment fights off; drop videos at {', '.join(times)}", flush=True)
        s = _balls.settings()
    if not s.get("question_plan_20nov"):
        # 20 Nov (the research): comment fights once a week
        _balls.save_settings({"crowd_every": 7, "question_plan_20nov": True})
        print("[autopilot] comment fights once a week (Sundays)", flush=True)
        s = _balls.settings()
    if not s.get("four_a_day_7nov"):
        _balls.save_settings({"crowd_slots": ["12:00", "20:00"], "slots": ["08:00", "15:00"], "drop": True,
                              "drop_plan_7nov": True, "four_a_day_7nov": True})
        print("[autopilot] four a day: comment fights at 12:00 and 20:00, drop videos at 08:00 and 15:00",
              flush=True)
        s = _balls.settings()
    if s.get("research_plan_10nov"):
        if not s.get("three_a_day_16nov"):
            # 16 Nov: the channel's Shorts stopped being shown; back to 3 a
            # day -- drop videos at 08:00 and 20:00, 15:00 the comment fight
            # on fight days (every other day) and a drop video on the rest
            _balls.save_settings({"crowd_slots": ["15:00"], "slots": ["08:00", "20:00"], "three_a_day_16nov": True})
            print("[autopilot] three a day: drop videos at 08:00 and 20:00, 15:00 a comment fight every other day",
                  flush=True)
        return
    # 10 Nov, after the research: the comment fights reach the usual 1.5-2k
    # but none broke out (0 of 11) and their "stayed to watch" fell fight by
    # fight, while drop videos and colour duels made every hit. So one
    # comment fight a day (12:00) and three drop videos (08:00, 15:00,
    # 20:00) -- still four a day.
    _balls.save_settings({"crowd_slots": ["12:00"], "slots": ["08:00", "15:00", "20:00"], "drop": True,
                          "research_plan_10nov": True})
    print("[autopilot] research plan: comment fight at 12:00, drop videos at 08:00, 15:00 and 20:00", flush=True)


def _balls_learned_kind(dt: datetime.datetime, times: List[str], learned: dict, s: Optional[dict] = None) -> str:
    """A kind drawn by the learned mix for the slot at dt -- the same answer
    every time it's asked (seeded by the slot and when it learned), and
    never the kind the slot before got: the draws are chained slot by slot
    from a fixed start (a day before it learned), so every slot sees the
    same chain."""
    tz = _balls_tz()
    local = dt.astimezone(tz)
    at = int(learned.get("at") or 0)
    start = datetime.datetime.fromtimestamp(at, tz) - datetime.timedelta(days=1)
    slots = []
    day = min(start, local).date()
    while day <= local.date():
        for t in times:
            hh, mm = (int(x) for x in t.split(":"))
            x = datetime.datetime.combine(day, datetime.time(hh, mm), tzinfo=tz)
            if (start <= x or day == local.date()) and x < local:
                slots.append(x)
        day += datetime.timedelta(days=1)
    kind = None
    for x in slots + [local]:
        if s and _balls_crowd_slot(x, s):
            continue        # the comment fight's slot keeps its own kind; the draws around it go on
        # the league's slot is a duel, so the slot after it isn't one too
        kind = "duel" if s and _balls_league_slot(x, s) else \
            ball_learn.pick(learned["weights"], f"{_slot_key(x)}-{at}", avoid=kind)
    return kind or BALLS_FORMAT_CYCLE[0]


def _balls_debut_kind(videos: List[dict], debut: Optional[dict] = None, since: Optional[float] = None) -> Optional[str]:
    """The new kind the next autopilot video should be (BALLS_DEBUT, or the
    drop videos' BALLS_DROP_DEBUT), or None once each has had its videos."""
    debut = BALLS_DEBUT if debut is None else debut
    since = BALLS_DEBUT_SINCE if since is None else since
    made = {k: 0 for k in debut}
    for v in videos:
        fmt = (v.get("recipe") or {}).get("format")
        if fmt in made and v.get("status") != "error" and (v.get("started_at") or 0) >= since:
            made[fmt] += 1
    left = [k for k in debut if made[k] < debut[k]]
    return min(left, key=lambda k: made[k] / debut[k]) if left else None


def _balls_next_format(s: Optional[dict] = None) -> str:
    s = s or _balls.settings()
    ahead = _balls_slots_ahead(s, 2)
    return _balls_format_for(ahead[0], s) if ahead else BALLS_FORMAT_CYCLE[0]


def _balls_slot_times(s: dict) -> List[str]:
    times = [t for t in (s.get("slots") or []) if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t or "")]
    if s.get("crowd") and s.get("crowd_slots") is not None:
        times += _balls_crowd_times(s)      # the comment fights' times are posting times too
    return sorted(set(times)) or [s.get("post_time") or "17:00"]


def _slot_key(dt: datetime.datetime) -> str:
    return dt.astimezone(_balls_tz()).strftime("%Y-%m-%dT%H:%M")


def _balls_slots_ahead(s: dict, days: int, now: Optional[datetime.datetime] = None) -> List[datetime.datetime]:
    """Every posting slot from now through `days` days ahead (SA time)."""
    tz = _balls_tz()
    now = (now or datetime.datetime.now(tz)).astimezone(tz)
    out = []
    plan = _balls_plan()
    for d in range(days + 1):
        day = now.date() + datetime.timedelta(days=d)
        planned = sorted(k[11:] for k in plan if k[:10] == day.isoformat())
        for t in planned or _balls_slot_times(s):
            hh, mm = (int(x) for x in t.split(":"))
            dt = datetime.datetime.combine(day, datetime.time(hh, mm), tzinfo=tz)
            if dt > now:
                out.append(dt)
    return out


def _balls_taken_slots(videos: List[dict]) -> set:
    """Slots already used: by an upload's publish time or an autopilot plan."""
    out = set()
    for v in videos:
        ts = (v.get("youtube") or {}).get("publish_at_ts")
        if ts and not v["youtube"].get("removed"):
            out.add(_slot_key(datetime.datetime.fromtimestamp(ts, _balls_tz())))
        slot = (v.get("options") or {}).get("slot")
        # a video posted at once keeps its slot too (its upload time is a few
        # minutes after it), or the just-in-time comment fights would make a
        # second one for it; one removed from YouTube gives its slot back
        if slot and v.get("status") != "error" and not (v.get("youtube") or {}).get("removed"):
            out.add(slot)
    return out


def _balls_next_free_slot(videos: List[dict], s: dict, exclude: Optional[str] = None) -> datetime.datetime:
    """The next posting slot at least 30 minutes away that nothing uses yet
    (``exclude``: a video's own planned slot doesn't count as taken)."""
    taken = _balls_taken_slots(videos) - ({exclude} if exclude else set())
    soon = datetime.datetime.now(_balls_tz()) + datetime.timedelta(minutes=30)
    for dt in _balls_slots_ahead(s, 400):
        # the comment fight's slot is kept for it (it's planned only hours ahead)
        if dt >= soon and _slot_key(dt) not in taken and not _balls_crowd_slot(dt, s):
            return dt
    raise RuntimeError("no free slot in the next year")


def _balls_taken(videos: List[dict]) -> dict:
    """Local date -> how many videos are scheduled that day (the calendar)."""
    out: dict = {}
    for v in videos:
        ts = (v.get("youtube") or {}).get("publish_at_ts")
        if ts and not v["youtube"].get("removed"):
            day = datetime.datetime.fromtimestamp(ts, _balls_tz()).date().isoformat()
            out[day] = out.get(day, 0) + 1
    return out


def _balls_uploads_today(videos: List[dict]) -> int:
    """Uploads since YouTube's quota day began (midnight in California, 09:00
    or 10:00 SA time). Counted that way, not over the last 24 hours, the
    autopilot's two uploads a day never trip over yesterday's."""
    from zoneinfo import ZoneInfo
    start = datetime.datetime.now(ZoneInfo("America/Los_Angeles")).replace(
        hour=0, minute=0, second=0, microsecond=0).timestamp()
    return sum(1 for v in videos if (v.get("youtube") or {}).get("uploaded_at", 0) >= start)


@protected.get("/api/balls")
def balls_state() -> dict:
    _balls_drop_plan_once()
    for v in _balls.videos():
        yt = v.get("youtube") or {}
        if yt.get("publish_at_ts") and yt["publish_at_ts"] < time.time() - BALLS_KEEP_DAYS * 86400:
            (_balls.video_dir(v["id"]) / "video.mp4").unlink(missing_ok=True)
    _balls_resume()
    videos = _balls.videos()
    taken = _balls_taken(videos)
    s = _balls.settings()
    try:
        slot = _balls_next_free_slot(videos, s).isoformat()
    except Exception:
        slot = None
    if s.get("autopilot"):
        _balls_start_autopilot_loop()
    today = datetime.datetime.now(_balls_tz()).date()
    upcoming = []
    by_slot = {}
    for v in videos:
        if (v.get("youtube") or {}).get("removed"):
            continue
        key = (v.get("options") or {}).get("slot")
        ts = (v.get("youtube") or {}).get("publish_at_ts")
        if ts:
            key = _slot_key(datetime.datetime.fromtimestamp(ts, _balls_tz()))
        if key:
            by_slot[key] = v
    for dt in _balls_slots_ahead(s, max(1, int(s.get("ahead_days") or 2)))[:6]:
        v = by_slot.get(_slot_key(dt))
        upcoming.append({"at": dt.isoformat(),
                         "format": ((v or {}).get("recipe") or {}).get("format") or _balls_format_for(dt, s),
                         "video": v["id"] if v else None, "status": _balls_view(v)["status"] if v else None,
                         "title": (v or {}).get("title")})
    autopilot = {"on": bool(s.get("autopilot")), "slots": _balls_slot_times(s), "upcoming": upcoming,
                 "today": _balls_next_format(s),
                 "waker": bool(os.environ.get("AUTOPILOT_KEY")), "last_tick": _balls_last_tick}
    used = 0
    root = BASE_DIR / "_balls"
    if root.is_dir():
        used = sum(f.stat().st_size for f in root.rglob("*") if f.is_file())
    themes = [{"key": k, "label": f"{ball_evolution.emoji_char(t['chain'][0][0])} {k.capitalize()}"}
              for k, t in ball_evolution.THEMES.items()]
    return {"settings": s, "extras": _balls_extras_view(s),
            "videos": [_balls_view(v) for v in reversed(videos) if not v.get("hidden")],
            "schedule": taken,
            "next_slot": slot, "uploads_today": _balls_uploads_today(videos),
            "uploads_per_day": BALLS_UPLOADS_PER_DAY, "connected": _youtube_token_stores[BALLS_PROFILE].is_connected(),
            "youtube_channel": (_youtube_token_stores[BALLS_PROFILE].load() or {}).get("channel"),
            "storage_mb": round(used / 1e6),
            "instagram": {"configured": instagram.is_configured(), **_instagram_stores["balls"].status()},
            "autopilot": autopilot, "learn": _balls_learn_view(s), "crowd": _balls_crowd_view(s),
            "league": _balls_league_view(s),
            "options": {"themes": themes, "courses": ball_evolution.COURSES, "jars": ball_evolution.JARS,
                        "formats": [{"key": k, "label": BALLS_FORMAT_LABELS[k]} for k in BALLS_FORMAT_ROTATION]}}


class BallsMakeRequest(BaseModel):
    theme: Optional[str] = None
    course: Optional[str] = None
    jar: Optional[str] = None
    format: Optional[str] = None
    pack: Optional[str] = None      # merge: "auto" (default), "emoji" or a pack id
    song: Optional[str] = None      # "auto" (default: your songs in turn), "none" or a song id
    count: int = 1


@protected.post("/api/balls/make")
def balls_make(req: BallsMakeRequest) -> dict:
    if req.theme and req.theme not in ball_evolution.THEMES:
        raise HTTPException(400, "unknown theme")
    if req.course and req.course not in ball_evolution.COURSES:
        raise HTTPException(400, "unknown course")
    if req.jar and req.jar not in ball_evolution.JARS:
        raise HTTPException(400, "unknown jar")
    if req.format and req.format not in BALLS_FORMAT_ROTATION:
        raise HTTPException(400, "unknown format")
    if req.pack and req.pack not in ("auto", "emoji"):
        try:
            _ball_packs.load(req.pack)
        except (KeyError, OSError, ValueError):
            raise HTTPException(400, "that picture pack doesn't exist")
    if req.song and req.song.startswith("sfx:"):
        if req.song[4:] not in BALLS_MEME_SOUNDS:
            raise HTTPException(400, "unknown sound")
    elif req.song and req.song not in ("auto", "none") and not any(t["id"] == req.song for t in _balls.tracks()):
        raise HTTPException(400, "that song isn't there any more")
    waiting = sum(1 for v in _balls.videos() if v.get("status") in _BALLS_MAKING)
    count = max(1, min(int(req.count or 1), 7))
    if waiting + count > BALLS_MAX_QUEUE:
        raise HTTPException(409, f"{waiting} are already being made -- wait for some to finish first.")
    for _ in range(count):
        opts = {"theme": req.theme, "course": req.course, "jar": req.jar, "format": req.format}
        if req.pack and req.pack != "auto":
            opts["pack"] = req.pack
        if req.song and req.song != "auto":
            opts["song"] = req.song
        _balls.new_video(opts)
    _balls_start_worker()
    return balls_state()


class BallsPackItem(BaseModel):
    name: str = ""
    data: str                      # base64 (a data: URL is fine too)


class BallsPackUpload(BaseModel):
    title: str = ""
    items: List[BallsPackItem]


@protected.get("/api/balls/packs")
def balls_packs() -> dict:
    _balls_seed_starters()
    return {"packs": [_balls_pack_view(p) for p in reversed(_ball_packs.packs())],
            "photos": bool(os.environ.get("ANTHROPIC_API_KEY"))}


@protected.get("/api/balls/packs/{pid}/{name}")
def balls_pack_file(pid: str, name: str) -> FileResponse:
    if not re.fullmatch(r"\d{2}\.png", name):
        raise HTTPException(404, "not there")
    try:
        path = _ball_packs.dir(pid) / name
    except KeyError:
        raise HTTPException(404, "not there")
    if not path.is_file():
        raise HTTPException(404, "not there")
    return FileResponse(path, media_type="image/png")


@protected.post("/api/balls/packs")
def balls_pack_upload(req: BallsPackUpload) -> dict:
    """Dean's own pictures for one video, in order (the last is the final form)."""
    if not ball_packs.MIN_ITEMS <= len(req.items) <= ball_packs.MAX_ITEMS:
        raise HTTPException(400, f"Pick {ball_packs.MIN_ITEMS}-{ball_packs.MAX_ITEMS} pictures.")
    items = []
    for k, it in enumerate(req.items, 1):
        raw = it.data.split(",", 1)[1] if it.data.startswith("data:") else it.data
        try:
            items.append((it.name, ball_packs.normalize(base64.b64decode(raw))))
        except Exception:
            raise HTTPException(400, f"Picture {k} isn't an image the app can read.")
    pack = _ball_packs.save(req.title, items, "upload")
    return _balls_pack_view(pack)


@protected.post("/api/balls/packs/auto")
def balls_pack_auto() -> dict:
    """Make a cursed pack from a free photo now (Openverse CC0, Claude picks
    the photo and finds the face)."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        raise HTTPException(409, "Add ANTHROPIC_API_KEY on Railway first.")
    try:
        pack = _balls_photo_pack()
    except Exception as e:
        print(f"[balls] photo pack failed: {e}", flush=True)
        raise HTTPException(502, f"Couldn't make a pack this time ({e}) -- try again.")
    return _balls_pack_view(pack)


@protected.delete("/api/balls/packs/{pid}")
def balls_pack_delete(pid: str) -> dict:
    try:
        _ball_packs.load(pid)
    except (KeyError, OSError, ValueError):
        raise HTTPException(404, "not there")
    _ball_packs.delete(pid)
    return balls_packs()


_AUDIO_EXTS = (".mp3", ".m4a", ".wav", ".ogg", ".flac", ".aac", ".opus", ".webm", ".mp4")


def _balls_songs() -> dict:
    return {"songs": _balls.tracks()}


def _balls_song_info(path: Path) -> dict:
    drop = ball_songs.find_drop(path)
    return {"start": drop if drop is not None else 0.0, "duration": round(ball_songs.audio_duration(path), 1)}


@protected.get("/api/balls/music")
def balls_songs() -> dict:
    return _balls_songs()


@protected.post("/api/balls/music")
async def balls_upload_song(request: Request) -> dict:
    name = Path(request.headers.get("x-filename") or "song.mp3").name[:120]
    ext = Path(name).suffix.lower()
    if ext not in _AUDIO_EXTS:
        raise HTTPException(400, "Upload an audio file (mp3, m4a, wav...).")
    tid = uuid.uuid4().hex[:8]
    dest = _balls.music_dir() / f"{tid}{ext}"
    await _rl_receive(request, dest)
    try:
        info = await run_in_threadpool(_balls_song_info, dest)
    except Exception:
        dest.unlink(missing_ok=True)
        raise HTTPException(400, "That file isn't audio the app can read.")
    track = {"id": tid, "file": dest.name, "name": Path(name).stem[:80], "credit": "", "added_at": time.time(),
             "start_auto": info["start"], **info}
    with _balls.lock:
        _balls.save_tracks(_balls.tracks() + [track])
    return _balls_songs()


class BallsSongEdit(BaseModel):
    name: Optional[str] = None
    credit: Optional[str] = None
    start: Optional[float] = None


@protected.put("/api/balls/music/{tid}")
def balls_edit_song(tid: str, req: BallsSongEdit) -> dict:
    with _balls.lock:
        tracks = _balls.tracks()
        t = next((x for x in tracks if x["id"] == tid), None)
        if t is None:
            raise HTTPException(404, "song not found")
        if req.name is not None:
            t["name"] = " ".join(req.name.split())[:80] or t["name"]
        if req.credit is not None:
            t["credit"] = req.credit.strip()[:600]
        if req.start is not None:
            t["start"] = round(max(0.0, min(float(req.start), float(t.get("duration") or 0))), 1)
        _balls.save_tracks(tracks)
    return _balls_songs()


@protected.delete("/api/balls/music/{tid}")
def balls_delete_song(tid: str) -> dict:
    with _balls.lock:
        tracks = _balls.tracks()
        t = next((x for x in tracks if x["id"] == tid), None)
        if t is None:
            raise HTTPException(404, "song not found")
        (_balls.music_dir() / t["file"]).unlink(missing_ok=True)
        _balls.save_tracks([x for x in tracks if x["id"] != tid])
    return _balls_songs()


@protected.get("/api/balls/music/{tid}/audio")
def balls_song_audio(tid: str) -> FileResponse:
    t = next((x for x in _balls.tracks() if x["id"] == tid), None)
    if t is None or not (_balls.music_dir() / t["file"]).is_file():
        raise HTTPException(404, "song not found")
    return FileResponse(_balls.music_dir() / t["file"])


# Dean (21 Oct): his songs only on the growing ball; every other kind plays
# just its ball sounds and cursed sounds. What the bounces play instead of a
# song, for the kinds that have a bounce sound (the rest -- escape, touch,
# break in, evolve -- play their own ball sounds already):
BALLS_SONG_KINDS = ("shrink",)


BALLS_NO_SONG_SOUND = {"merge": "knock",          # ball taps; the merges make the cursed noises
                       "duel": "none", "race": "none", "tourney": "none", "royale": "none",   # just the fights' / race's own sounds
                       "survivor": "none", "crowd": "none", "ringfill": "none", "sortrace": "none",
                       "territory": "none", "mazerace": "none", "overflow": "none",
                       "press": "none", "gears": "none", "syringe": "none", "beat": "none", "strings": "none",
                       "giant": "none",
                       "smiles": "none", "fit": "none",
                       **{k: "meow" for k in ("center", "spikes", "jaws", "spiral", "rays", "box", "zen",
                                              "trail", "shrink")}}   # the cursed meow, deeper every bounce


# Dean (9 Nov): the yellow box filling up with the meow going deeper brings
# in subs, so more sounds like it: these take turns on the kinds that had the
# cursed meow (+ Escape, which fills its ring), the one used longest ago next
# (ball_sounds.MEMES: each gets deeper as the video fills up).
BALLS_MEME_SOUNDS = ("meow",) + tuple(ball_sounds.MEMES) + ball_sounds.SATISFY


BALLS_MEME_KINDS = tuple(k for k, v in BALLS_NO_SONG_SOUND.items() if v == "meow")   # Escape out since 12 Nov


def _balls_pick_meme(exclude: str, fmt: str = "") -> str:
    """The cursed meow BALLS_MEOW_SHARE of the time, else the other meme
    sound used longest ago (never used first, in BALLS_MEME_SOUNDS order).
    Escape has no bounce track of its own, so it never gets the old meow."""
    # 23 Nov (Dean: "lose the meow sound and focus more on satisfying
    # sounds"): the satisfying hit sounds take turns instead, the one used
    # longest ago next; the meow and meme voices only when picked in Make
    pool = ball_sounds.SATISFY
    made = [v for v in _balls.videos() if v["id"] != exclude
            and (v.get("recipe") or {}).get("bounce_sound") in BALLS_MEME_SOUNDS]
    made.sort(key=lambda v: v.get("made_at") or v.get("created_at") or 0)
    last = {v["recipe"]["bounce_sound"]: i for i, v in enumerate(made)}
    return min(pool, key=lambda k: (last.get(k, -1), BALLS_MEME_SOUNDS.index(k)))


def _balls_sound(recipe: dict, fmt: str, choice: Optional[str] = None, vid: str = "") -> None:
    """A song on the growing ball (or any kind, when a Make picked one song
    by hand to test it); everything else gets BALLS_NO_SONG_SOUND, and the
    meow kinds a meme sound in turn. A Make can pick a sound by hand
    ("sfx:<kind>")."""
    if choice and choice.startswith("sfx:"):
        if (fmt in BALLS_MEME_KINDS or fmt == "merge") and not (fmt == "escape" and choice == "sfx:meow"):
            recipe["bounce_sound"] = choice[4:]
            recipe.pop("song", None)
            return
        choice = None
    if choice not in (None, "", "auto", "none") or (fmt in BALLS_SONG_KINDS and choice != "none"):
        _balls_pick_song(recipe, choice)
    if recipe.get("bounce_sound") != "song" and fmt in BALLS_NO_SONG_SOUND:
        recipe["bounce_sound"] = BALLS_NO_SONG_SOUND[fmt]
    if recipe.get("bounce_sound") != "song" and fmt in BALLS_MEME_KINDS:
        recipe["bounce_sound"] = _balls_pick_meme(vid, fmt)


def _balls_pick_song(recipe: dict, choice: Optional[str] = None) -> None:
    """Every video plays one of Dean's songs, when he has added any, in
    rotation (the least used one). Dean (12 Oct): always his songs, not the
    piano tune, the cursed meow or the built-in phonk riff; (14 Oct) on every
    kind, the ball-sound ones (Escape, Touch, Break in, Evolve) too -- a song
    video did very well. Without songs each kind keeps its own sounds. A
    Make can pick one song (`choice` = its id) to test it, or "none" for the
    built-in sounds."""
    if choice == "none":
        return
    t = _balls.next_track(choice)
    if not t:
        return
    start = t.get("start") if t.get("start") is not None else t.get("start_auto") or 0.0
    recipe["bounce_sound"] = "song"
    recipe["song"] = {"id": t["id"], "name": t.get("name") or "", "credit": t.get("credit") or "",
                      "path": str((_balls.music_dir() / t["file"]).resolve()), "start": float(start)}


class BallsEdit(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None


@protected.put("/api/balls/videos/{vid}")
def balls_edit(vid: str, req: BallsEdit) -> dict:
    _balls_video(vid)

    def edit(v: dict) -> None:
        if req.title is not None:
            v["title"] = " ".join(req.title.split())[:100]
        if req.description is not None:
            v["description"] = req.description[:4500]
    return _balls_view(_balls.update(vid, edit))


@protected.post("/api/balls/videos/{vid}/retry")
def balls_retry(vid: str) -> dict:
    v = _balls_video(vid)
    if v.get("status") != "error":
        raise HTTPException(409, "only a failed video can be made again")
    _balls.update(vid, lambda x: x.update(status="queued", progress=0.0, recipe=None, error=None,
                                          checking=False, reviews=[], review=None))
    _balls_start_worker()
    return balls_state()


@protected.get("/api/balls/videos/{vid}/video")
def balls_video_file(vid: str, download: bool = False) -> FileResponse:
    _balls_video(vid)
    path = _balls.video_dir(vid) / "video.mp4"
    if not path.is_file():
        raise HTTPException(404, "not there")
    return FileResponse(path, media_type="video/mp4", filename=f"ball-evolution-{vid}.mp4" if download else None)


class BallsScheduleRequest(BaseModel):
    now: bool = False


def _balls_upload(vid: str, slot: Optional[datetime.datetime]) -> dict:
    """Upload to the Ball Evolution channel: private with ``publishAt`` =
    slot (YouTube makes it public then, even while this app sleeps), or
    public now when slot is None."""
    video = _balls_video(vid)
    path = _balls.video_dir(vid) / "video.mp4"
    if _balls_view(video)["status"] != "ready" or not path.is_file():
        raise HTTPException(409, "That video isn't ready to post.")
    videos = _balls.videos()
    if _balls_uploads_today(videos) >= BALLS_UPLOADS_PER_DAY:
        raise HTTPException(409, f"That's {BALLS_UPLOADS_PER_DAY} uploads today -- YouTube's daily upload limit is "
                                 "shared with your other channels. Schedule the next one tomorrow.")
    token = _youtube_token_stores[BALLS_PROFILE].get_valid_access_token()
    if not token:
        raise HTTPException(409, "Connect the Ball Evolution YouTube channel first (top of this page).")
    s = _balls.settings()
    desc = (video.get("description") or "").strip()
    if (s.get("description") or "").strip():
        desc = (desc + "\n\n" + s["description"].strip()).strip()
    title = (video.get("title") or "").strip() or "Ball Evolution"
    _balls_uploading.add(vid)
    _balls.update(vid, lambda v: v.update(status="uploading"))
    try:
        video_id = youtube_upload.upload_video(
            token, path, title=title[:100], description=desc, privacy_status="public", is_short=True,
            publish_at=slot.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if slot else None,
            category_id="24")
    except (youtube_upload.UploadError, ValueError) as e:
        _balls.update(vid, lambda v: v.update(status="ready"))
        raise HTTPException(502, str(e)) from e
    finally:
        _balls_uploading.discard(vid)
    yt = {"video_id": video_id, "url": f"https://youtube.com/shorts/{video_id}", "uploaded_at": time.time(),
          "publish_at": slot.isoformat() if slot else None, "publish_at_ts": slot.timestamp() if slot else time.time()}
    # its playlist comes later (_balls_playlist_sync): right after the upload
    # YouTube answers 409 while it's still processing the video
    return _balls_view(_balls.update(vid, lambda v: v.update(status="scheduled" if slot else "posted", youtube=yt)))


# Playlists are filed from the tick, not at upload: a video added seconds
# after its upload came back 409 (still processing). Each run files posted
# videos at least BALLS_PLAYLIST_AFTER s old, oldest first, up to
# BALLS_PLAYLIST_PER_DAY a day (50 quota units each, shared with uploads),
# so the channel's older videos go in over a few days too. A video that
# fails BALLS_PLAYLIST_TRIES times is left out.
BALLS_PLAYLIST_AFTER = 15 * 60


BALLS_PLAYLIST_PER_DAY = 8


BALLS_PLAYLIST_TRIES = 3


_balls_playlist_state: dict = {"running": False}


def _balls_playlist_todo(now: float) -> List[tuple]:
    """(kind, video id on YouTube, setter) for every posted video and
    compilation not in a playlist yet, oldest first."""
    out = []
    for v in _balls.videos():
        yt = v.get("youtube") or {}
        if (not yt.get("video_id") or yt.get("removed") or yt.get("playlist")
                or (yt.get("playlist_fails") or 0) >= BALLS_PLAYLIST_TRIES
                or (yt.get("playlist_tried") or 0) > now - 3600       # a failure waits an hour
                or (yt.get("publish_at_ts") or 0) > now - BALLS_PLAYLIST_AFTER):
            continue
        out.append((yt.get("publish_at_ts") or 0, (v.get("recipe") or {}).get("format") or "", yt["video_id"],
                    ("video", v["id"])))
    for c in _balls_compilations():
        if (c.get("status") == "posted" and c.get("video_id") and not c.get("playlist")
                and (c.get("playlist_fails") or 0) < BALLS_PLAYLIST_TRIES and (c.get("playlist_tried") or 0) < now - 3600
                and (c.get("at") or 0) < now - BALLS_PLAYLIST_AFTER):
            out.append((c.get("at") or 0, "compilation", c["video_id"], ("compilation", c["week"])))
    return [x[1:] for x in sorted(out)]


def _balls_playlist_mark(where: tuple, series: Optional[str]) -> None:
    def put(d: dict) -> None:
        if series:
            d["playlist"] = series
        else:
            d["playlist_fails"] = (d.get("playlist_fails") or 0) + 1
            d["playlist_tried"] = time.time()
    if where[0] == "video":
        _balls.update(where[1], lambda v: put(v.setdefault("youtube", {})))
    else:
        entry = next((c for c in _balls_compilations() if c.get("week") == where[1]), None)
        if entry:
            put(entry)
            _balls_save_compilation(entry)


def _balls_playlist_sync() -> None:
    """File the videos not in a playlist yet (see above). Runs in a thread."""
    st = _balls_playlist_state
    try:
        store = _youtube_token_stores[BALLS_PROFILE]
        if not ball_playlists.can_use(store.load()):
            return
        s = _balls.settings()
        day = datetime.datetime.now(_balls_tz()).date().isoformat()
        done = s.get("playlist_day") or {}
        n = done.get("n", 0) if done.get("day") == day else 0
        todo = _balls_playlist_todo(time.time())[:max(0, BALLS_PLAYLIST_PER_DAY - n)]
        if not todo:
            return
        token = store.get_valid_access_token()
        ids = dict(s.get("playlists") or {})
        added = 0
        for kind, video_id, where in todo:
            try:
                series, _ = ball_playlists.file_video(token, ids, kind, video_id)
                _balls_playlist_mark(where, series)
                added += 1
            except Exception as e:
                _balls_playlist_mark(where, None)
                print(f"[playlists] {video_id} not added: {e}", flush=True)
            _balls.save_settings({"playlists": ids})      # a playlist made before a failed add is kept
            n += 1
        _balls.save_settings({"playlist_day": {"day": day, "n": n}})
        print(f"[playlists] filed {added} of {len(todo)} videos ({n} today)", flush=True)
    except Exception as e:
        print(f"[playlists] sync failed: {e}", flush=True)
    finally:
        st["running"] = False


# ---- the weekly compilation (ball_compilation) --------------------------------
# Sunday evening, after the last post, the week's videos go up as one long
# video with a chapter each: long-form watch hours are the realistic way into
# the Partner Program (10 Nov research). One extra upload a week, on top of
# BALLS_UPLOADS_PER_DAY.
# Sunday (Monday = 0) from 20:01 SA: the 20:05 wake-up posts the 20:00 video,
# then the same tick makes the compilation with it in
BALLS_COMPILE_DAY, BALLS_COMPILE_AFTER = 6, "20:01"


_balls_compile_state: dict = {"running": False, "error": None}


def _balls_compilations_file() -> Path:
    return _balls.root / "compilations.json"


def _balls_compilations() -> List[dict]:
    try:
        return json.loads(_balls_compilations_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _balls_save_compilation(entry: dict) -> None:
    items = [c for c in _balls_compilations() if c.get("week") != entry["week"]] + [entry]
    _balls_compilations_file().write_text(json.dumps(items[-20:], indent=1), encoding="utf-8")


def _balls_week_key(now: datetime.datetime) -> str:
    y, w, _ = now.isocalendar()
    return f"{y}-W{w:02d}"


def _balls_compile_items(now: datetime.datetime) -> List[dict]:
    """The week's posted videos whose mp4 is still here, oldest first."""
    since = now.timestamp() - 7 * 86400
    out = []
    for v in _balls.videos():
        yt = v.get("youtube") or {}
        ts = yt.get("publish_at_ts") or 0
        path = _balls.video_dir(v["id"]) / "video.mp4"
        if (not yt.get("video_id") or yt.get("removed") or not (since <= ts <= now.timestamp())
                or not path.is_file() or not v.get("seconds")):
            continue
        out.append({"path": path, "title": v.get("title") or "", "seconds": float(v["seconds"]), "posted": ts})
    return sorted(out, key=lambda x: x["posted"])


def _balls_compilation_due(s: dict, now: datetime.datetime) -> bool:
    if not s.get("compilation", True) or _balls_compile_state["running"]:
        return False
    if now.weekday() != BALLS_COMPILE_DAY or now.strftime("%H:%M") < BALLS_COMPILE_AFTER:
        return False
    done = next((c for c in _balls_compilations() if c.get("week") == _balls_week_key(now)), None)
    return not done or (done.get("status") == "error" and time.time() - (done.get("at") or 0) > 3 * 3600)


def _balls_compile(now: datetime.datetime) -> None:
    """Join the week's videos and upload them as one regular video."""
    st = _balls_compile_state
    week = _balls_week_key(now)
    entry = {"week": week, "status": "making", "at": time.time()}
    stop_keepalive = threading.Event()
    threading.Thread(target=_keepalive_loop, args=(stop_keepalive,), daemon=True).start()
    out = _balls.root / f"compilation-{week}.mp4"
    try:
        items = ball_compilation.pick(_balls_compile_items(now))
        if len(items) < ball_compilation.MIN_VIDEOS:
            raise RuntimeError(f"only {len(items)} videos this week (it needs {ball_compilation.MIN_VIDEOS})")
        if sum(i["seconds"] for i in items) < ball_compilation.MIN_S:
            raise RuntimeError("under 3 minutes of videos this week: YouTube would count it as a Short")
        _balls_save_compilation(entry)
        ball_compilation.build(ball_evolution._ffmpeg(), [it["path"] for it in items], out)
        start = datetime.datetime.fromtimestamp(items[0]["posted"], _balls_tz()).date()
        text = ball_compilation.text(items, start, now.date())
        token = _youtube_token_stores[BALLS_PROFILE].get_valid_access_token()
        if not token:
            raise RuntimeError("the Ball Evolution YouTube channel isn't connected")
        video_id = youtube_upload.upload_video(token, out, title=text["title"], description=text["description"],
                                               privacy_status="public", is_short=False, category_id="24")
        entry.update(status="posted", video_id=video_id, url=f"https://youtube.com/watch?v={video_id}",
                     title=text["title"], videos=len(items), seconds=round(sum(i["seconds"] for i in items)))
        print(f"[compilation] {week}: {len(items)} videos, {entry['seconds']} s -> {video_id}", flush=True)
    except Exception as e:
        entry.update(status="error", error=str(e)[:300])
        print(f"[compilation] {week} failed: {e}", flush=True)
    finally:
        entry["at"] = time.time()
        _balls_save_compilation(entry)
        out.unlink(missing_ok=True)
        stop_keepalive.set()
        st["running"] = False


@protected.post("/api/balls/videos/{vid}/schedule")
def balls_schedule(vid: str, req: BallsScheduleRequest) -> dict:
    """Upload for the next free posting slot, or public now."""
    video = _balls_video(vid)
    slot = None
    if not req.now:
        slot = _balls_next_free_slot(_balls.videos(), _balls.settings(),
                                     exclude=(video.get("options") or {}).get("slot"))
    return _balls_upload(vid, slot)


@protected.post("/api/balls/videos/{vid}/post-both")
def balls_post_both(vid: str) -> dict:
    """Public on YouTube now, then the same video to Instagram."""
    view = _balls_upload(vid, None)
    token = _instagram_stores["balls"].get_valid()
    if token and vid not in _balls_instagram:
        _balls_instagram.add(vid)
        _balls.update(vid, lambda v: v.update(instagram={"status": "posting", "started_at": time.time()}))
        threading.Thread(target=_balls_post_instagram, args=(vid, token), daemon=True).start()
        view = _balls_view(_balls.load(vid))
    return view


# ---- learning: the mix of kinds follows the channel's own numbers -------------
# Dean (29 Oct): "it sees which video gets a lot of views ... and then it
# decides which videos to make based on that". Once a day (from the autopilot
# tick, or "🧠 Learn now"): YouTube Analytics per video, summed up per kind,
# Claude sets the mix (clipper/ball_learn.py); _balls_format_for draws each
# slot's kind from it. New kinds (BALLS_DEBUT) still go first.
BALLS_LEARN_EVERY = 20 * 3600


_balls_learn_state: dict = {"running": False, "tried": 0.0, "error": None}


def _balls_learn_file() -> Path:
    return _balls.root / "learn.json"


def _balls_learned() -> Optional[dict]:
    try:
        return json.loads(_balls_learn_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _balls_learn() -> dict:
    store = _youtube_token_stores[BALLS_PROFILE]
    token = store.get_valid_access_token()
    if not token:
        raise RuntimeError("Connect the Ball Evolution YouTube channel first (top of this page).")
    channel = ((store.load() or {}).get("channel") or {}).get("id") or \
        (youtube_analytics.get_own_channel(token) or {}).get("id")
    if not channel:
        raise RuntimeError("The connected Google account has no YouTube channel.")
    import requests
    try:
        stats = ball_learn.fetch_stats(token, channel)
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else 0
        if code in (401, 403):
            raise RuntimeError("YouTube didn't share the channel's numbers: reconnect the channel (top of this "
                               "page) and allow everything it asks for.") from e
        raise
    videos = _balls.videos()
    tab = ball_learn.table(videos, stats)
    if not tab["videos"] and ((_balls_learned() or {}).get("table") or {}).get("videos"):
        # an empty answer from YouTube must not wipe the learned mix (31 Oct:
        # every kind went to an even 7%); the next try is in 3 hours
        raise RuntimeError(f"YouTube sent no numbers for the posted videos ({len(stats)} rows); "
                           "kept the last mix.")
    # only the kinds in the rotation: Dean took rays, break in, trail and
    # touch out on 25 Oct, and Claude brought them back on the first run
    rotation = list(dict.fromkeys(BALLS_FORMAT_CYCLE))
    out = ball_learn.plan(tab, rotation, rotation, BALLS_FORMAT_LABELS,
                          os.environ.get("ANTHROPIC_API_KEY"), log=lambda m: print(m, flush=True))
    data = {"at": time.time(), "table": tab, **out}
    _balls_write_json(_balls_learn_file(), data)
    # the full report, per video, for a Claude Code session to read from the
    # logs (ball_learn.log_report) or for Dean to download
    rows = ball_learn.video_rows(videos, stats)
    curves = {}
    picks = {r["yt"]: r for r in ball_learn.curve_picks(rows) + ball_learn.recent_curve_picks(rows)}
    for r in picks.values():
        try:
            curves[r["yt"]] = ball_learn.short_curve(
                youtube_analytics.get_retention_curve(token, channel, r["yt"], r["posted"][:10]))
        except Exception as e:      # a curve is a bonus: YouTube has none for some videos
            print(f"[balls-learn] no retention curve for {r['yt']}: {e}", flush=True)
    report = {"at": data["at"], "source": out["source"], "notes": out["notes"], "weights": out["weights"],
              "looks": out["looks"], "channel": tab["channel"], "kinds": tab["kinds"], "videos": rows,
              "curves": curves}
    try:        # who watches / how they find the channel (29 Nov: Dean asked for in-depth weekly stats)
        report["audience"] = youtube_analytics.get_audience(token, channel)
        own = youtube_analytics.get_own_channel(token) or {}
        report["audience"]["channel_now"] = {k: own.get(k) for k in ("subscribers", "total_views", "videos")}
    except Exception as e:      # noqa: BLE001 -- a bonus; the report stands without it
        print(f"[balls-learn] no audience report: {e}", flush=True)
    _balls_write_json(_balls.root / "report.json", report)
    ball_learn.log_report(report, log=lambda m: print(m, flush=True))
    return data


def _balls_write_json(f: Path, data: dict) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".part")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(f)


def _balls_learn_bg(reason: str, claimed: bool = False) -> None:
    st = _balls_learn_state
    if st["running"] and not claimed:
        return
    st.update(running=True, tried=time.time())
    try:
        data = _balls_learn()
        st["error"] = None
        top = ", ".join(f"{k} {v:g}%" for k, v in list(data["weights"].items())[:5])
        print(f"[balls-learn] {reason}: {data['table']['videos']} videos, mix by {data['source']}: {top}", flush=True)
    except Exception as e:
        st["error"] = str(e)[:300] or "Learning failed."
        print(f"[balls-learn] {reason} failed: {e}", flush=True)
    finally:
        st["running"] = False


# ---- the bot's own daily check + weekly summary (11 Dec 2026) ---------------
# These used to be a Claude Code session's 21:10 wake-up, which re-read its
# whole history every evening. The app now works out the same answer from
# its own store, plan and report.json (clipper/ball_selfcheck.py) and prints
# one "[selfcheck]" line a day and one "[weekly-summary]" line a week.
BALLS_SELFCHECK_AT = os.environ.get("BALLS_SELFCHECK_AT") or "21:00"     # SA time
BALLS_WEEKLY_AT = (6, 18)       # Sunday 18:00 SA
_balls_selfcheck_file = BASE_DIR / "_balls" / "selfcheck.json"
_balls_weekly_file = BASE_DIR / "_balls" / "weekly.json"
_balls_selfcheck_state_file = BASE_DIR / "_balls" / "selfcheck_state.json"
_balls_auto_pause_file = BASE_DIR / "_balls" / "auto_pause.json"


def _balls_read_json(f: Path) -> Optional[dict]:
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _balls_auto_pause() -> float:
    """The self-check's own pause (only with BALLS_AUTO_PAUSE=1), as a
    timestamp; 0 without one."""
    return float((_balls_read_json(_balls_auto_pause_file) or {}).get("until") or 0.0)


def _balls_day_slots(s: dict, day: datetime.date) -> List[str]:
    """The day's posting slots: the plan's when the plan has that day, else
    the settings' times (the same rule _balls_slots_ahead uses)."""
    plan = _balls_plan()
    times = sorted(k[11:] for k in plan if k[:10] == day.isoformat()) or _balls_slot_times(s)
    return [f"{day.isoformat()}T{t}" for t in times]


def _balls_selfcheck_run(day: datetime.date, now: datetime.datetime) -> dict:
    s = _balls.settings()
    tz = _balls_tz()
    es = _earth.settings()
    pause = max(BALLS_PAUSE_UNTIL, _balls_plan_pause(), _balls_auto_pause())
    out = ball_selfcheck.daily_check(
        day, _balls_day_slots(s, day), _balls.videos(),
        ball_selfcheck.earth_status(_earth.videos(), day, now, bool(es.get("autopilot")) and not earth_channel.PAUSED,
                                    bool(es.get("instagram", True))),
        _balls_read_json(_balls.root / "report.json"), now, tz, pause)
    # ntfy, only for what Dean allowed there (a video that didn't go out):
    # a slot that never got a video at all. Failed uploads and missed Ranked
    # Earth posts already alert from the tick.
    for p in out["dropvolve"]:
        if p["status"] == "no_video":
            _balls_alert(f"novideo-{p['slot']}", "Dropvolve: a video didn't go out",
                         f"The {p['slot']} slot never got a video (nothing was made for it).")
    if (out.get("softlock") or {}).get("suspected") and os.environ.get("BALLS_AUTO_PAUSE") == "1" \
            and _balls_auto_pause() < time.time():
        until = time.time() + 24 * 3600
        _balls_write_json(_balls_auto_pause_file, {"until": until, "set_at": time.time(), "why": out["softlock"]})
        out["auto_paused_until"] = datetime.datetime.fromtimestamp(until, tz).isoformat(timespec="minutes")
    _balls_write_json(_balls_selfcheck_file, out)
    print(f"{ball_selfcheck.SELFCHECK_TAG} " + json.dumps(out, ensure_ascii=False, separators=(",", ":")),
          flush=True)
    return out


def _balls_weekly_run(now: datetime.datetime) -> Optional[dict]:
    report = _balls_read_json(_balls.root / "report.json")
    if not report:
        return None
    out = ball_selfcheck.weekly_summary(report, now)
    _balls_write_json(_balls_weekly_file, out)
    print(f"{ball_selfcheck.WEEKLY_TAG} " + json.dumps(out, ensure_ascii=False, separators=(",", ":")), flush=True)
    return out


def _balls_selfcheck_maybe(now: datetime.datetime) -> None:
    """From the tick: today's check once it's past BALLS_SELFCHECK_AT, or a
    missed day's check at the next wake-up (the app sleeps between slots);
    the weekly summary once per Sunday evening (or the next wake after it).
    Never raises: a check must not break posting."""
    try:
        st = _balls_read_json(_balls_selfcheck_state_file) or {}
        today = now.date()
        hh, mm = (int(x) for x in BALLS_SELFCHECK_AT.split(":"))
        day = None
        if now.time() >= datetime.time(hh, mm) and st.get("daily") != today.isoformat():
            day = today
        elif (st.get("daily") or "") < (today - datetime.timedelta(days=1)).isoformat():
            day = today - datetime.timedelta(days=1)
        if day:
            st["daily"] = day.isoformat()
            _balls_write_json(_balls_selfcheck_state_file, st)
            _balls_selfcheck_run(day, now)
        wd, wh = BALLS_WEEKLY_AT
        sunday = today - datetime.timedelta(days=(today.weekday() - wd) % 7)
        due = datetime.datetime.combine(sunday, datetime.time(wh, 0), tzinfo=now.tzinfo)
        if now >= due and st.get("weekly") != sunday.isoformat():
            st["weekly"] = sunday.isoformat()
            _balls_write_json(_balls_selfcheck_state_file, st)
            _balls_weekly_run(now)
    except Exception:
        traceback.print_exc()


def _balls_learn_due(s: dict) -> bool:
    if not s.get("learn") or _balls_learn_state["running"] or time.time() - _balls_learn_state["tried"] < 3 * 3600:
        return False
    learned = _balls_learned()
    return not learned or time.time() - (learned.get("at") or 0) > BALLS_LEARN_EVERY


def _balls_league_view(s: dict) -> dict:
    hist = _balls_league_history()
    nxt = ball_league.next_match(hist, "preview", s.get("league_next") or None,
                                 colours=s.get("league_colours", True))
    return {"on": bool(s.get("league")), "colours_on": s.get("league_colours", True), "slot": s.get("league_slot") or "", "pick": s.get("league_next") or "",
            "fights": nxt["no"] - 1, "table": ball_league.table(hist),
            "next": {"names": nxt["names"], "tag": nxt["tag"], "cat": nxt.get("cat")},
            "last": [{"no": f.get("no"), "names": f["names"], "winner": f["winner"], "tag": f.get("tag")}
                     for f in [f for f in hist if f.get("cat")][-5:]][::-1],
            "colours": list(ball_league.BY_NAME)}


def _balls_learn_view(s: dict) -> dict:
    learned = _balls_learned() or {}
    tab = learned.get("table") or {}
    return {"on": bool(s.get("learn")), "running": _balls_learn_state["running"], "error": _balls_learn_state["error"],
            "at": learned.get("at"), "source": learned.get("source"), "notes": learned.get("notes") or [],
            "weights": learned.get("weights") or {}, "looks": learned.get("looks") or {},
            "kinds": tab.get("kinds") or {}, "channel": tab.get("channel"), "videos": tab.get("videos") or 0,
            "claude": bool(os.environ.get("ANTHROPIC_API_KEY")),
            "report": (_balls.root / "report.json").is_file()}


class BallsCrowdBlockRequest(BaseModel):
    channel: str
    blocked: bool = True


@protected.post("/api/balls/crowd/refresh")
def balls_crowd_refresh() -> dict:
    """Read the comments now (the page's button); the page polls for the result."""
    st = _balls_crowd_state
    if not st["running"]:
        st["running"] = True

        def run():
            try:
                _balls_crowd_refresh(force=True)
            finally:
                st["running"] = False
        threading.Thread(target=run, daemon=True).start()
    return balls_state()


@protected.get("/api/balls/crowd/avatar/{channel}.png")
def balls_crowd_avatar(channel: str) -> Response:
    """A commenter's anime fighter (ball_anime), for the page."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{6,64}", channel):
        raise HTTPException(404, "not found")
    from clipper import ball_anime
    buf = io.BytesIO()
    ball_anime.face(channel, 96).save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "max-age=86400"})


@protected.post("/api/balls/crowd/block")
def balls_crowd_block(req: BallsCrowdBlockRequest) -> dict:
    """Keep someone out of the comment fights (or let them back in)."""
    blocked = [c for c in (_balls.settings().get("crowd_blocked") or []) if c != req.channel]
    if req.blocked:
        blocked.append(req.channel)
    _balls.save_settings({"crowd_blocked": blocked})
    return balls_state()


@protected.post("/api/balls/compilation")
def balls_compile_now() -> dict:
    """Make and post the compilation of the last 7 days now."""
    if not _youtube_token_stores[BALLS_PROFILE].is_connected():
        raise HTTPException(409, "Connect the Ball Evolution YouTube channel first (top of this page).")
    if _balls_compile_state["running"]:
        raise HTTPException(409, "A compilation is being made already.")
    now = datetime.datetime.now(_balls_tz())
    picked = ball_compilation.pick(_balls_compile_items(now))
    n = len(picked)
    if n >= ball_compilation.MIN_VIDEOS and sum(i["seconds"] for i in picked) < ball_compilation.MIN_S:
        raise HTTPException(409, "The posted videos still here add up to under 3 minutes: YouTube would count "
                                 "the compilation as a Short. Try again later in the week.")
    if n < ball_compilation.MIN_VIDEOS:
        raise HTTPException(409, f"Only {n} posted videos from the last 7 days are still here; it needs "
                                 f"{ball_compilation.MIN_VIDEOS}.")
    _balls_compile_state["running"] = True
    threading.Thread(target=_balls_compile, args=(now,), daemon=True).start()
    return balls_state()


def _balls_extras_view(s: dict) -> dict:
    """The weekly compilation and the playlists, for the Posting tab."""
    ids = s.get("playlists") or {}
    return {"compilation": {"on": s.get("compilation", True), "running": _balls_compile_state["running"],
                            "last": _balls_compilations()[-3:][::-1]},
            "playlists": {"on": ball_playlists.can_use(_youtube_token_stores[BALLS_PROFILE].load()),
                          "lists": [{"name": ball_playlists.SERIES[k][0],
                                     "url": f"https://www.youtube.com/playlist?list={v}"}
                                    for k, v in ids.items() if k in ball_playlists.SERIES]}}


@protected.get("/api/balls/report")
def balls_report() -> FileResponse:
    f = _balls.root / "report.json"
    if not f.is_file():
        raise HTTPException(404, "No report yet: press 🧠 Learn now.")
    return FileResponse(f, media_type="application/json", filename="dropvolve-report.json")


@protected.get("/api/balls/selfcheck")
def balls_selfcheck() -> dict:
    """The latest daily self-check (ball_selfcheck.daily_check)."""
    out = _balls_read_json(_balls_selfcheck_file)
    if not out:
        raise HTTPException(404, "No self-check yet: it runs once a day after "
                                 f"{BALLS_SELFCHECK_AT} SA, or POST here to run it now.")
    return out


@protected.post("/api/balls/selfcheck")
def balls_selfcheck_now() -> dict:
    now = datetime.datetime.now(_balls_tz())
    return _balls_selfcheck_run(now.date(), now)


@protected.get("/api/balls/weekly")
def balls_weekly() -> dict:
    """The latest weekly summary (ball_selfcheck.weekly_summary)."""
    out = _balls_read_json(_balls_weekly_file)
    if not out:
        raise HTTPException(404, "No weekly summary yet: it runs on Sunday evenings, or POST here.")
    return out


@protected.post("/api/balls/weekly")
def balls_weekly_now() -> dict:
    out = _balls_weekly_run(datetime.datetime.now(_balls_tz()))
    if not out:
        raise HTTPException(409, "No report.json yet: press 🧠 Learn now first.")
    return out


@protected.post("/api/balls/learn")
def balls_learn_now() -> dict:
    if not _youtube_token_stores[BALLS_PROFILE].is_connected():
        raise HTTPException(409, "Connect the Ball Evolution YouTube channel first (top of this page).")
    if not _balls_learn_state["running"]:
        _balls_learn_state["running"] = True     # claimed here, so the page shows it at once
        threading.Thread(target=_balls_learn_bg, args=("by hand", True), daemon=True).start()
    return balls_state()


# ---- autopilot: two videos a day, made ahead, posted at the slots -------------
# A Railway cron service ("ball-autopilot-waker") calls /autopilot/tick at the
# slot times: that wakes the sleeping app, which makes the coming days' videos,
# schedules them on YouTube for their slots, and posts each one to Instagram
# once it's public. While the app is awake a background loop ticks too.
_balls_tick_lock = threading.Lock()


_balls_last_tick: dict = {}


_balls_autopilot_thread: Optional[threading.Thread] = None


BALLS_PAUSE_UNTIL = 1795989600     # Mon 30 Nov 2026 00:00 SA: autopilot paused until then


def _balls_autopilot_tick(reason: str = "loop") -> dict:
    global _balls_last_tick
    if not _balls_tick_lock.acquire(blocking=False):
        return {"busy": True}
    try:
        _balls_drop_plan_once()
        s = _balls.settings()
        if not s.get("autopilot"):
            return {"autopilot": False}
        _balls_selfcheck_maybe(datetime.datetime.now(_balls_tz()))
        pause = max(BALLS_PAUSE_UNTIL, _balls_plan_pause(), _balls_auto_pause())
        if time.time() < pause:
            # Dean (28 Nov): the channel looked soft-locked again, so no
            # posting or making until Monday; the daily numbers still come in.
            # Since 29 Nov the plan's pause_until does the same (Claude's call).
            if _balls_learn_due(s) and _youtube_token_stores[BALLS_PROFILE].is_connected():
                threading.Thread(target=_balls_learn_bg, args=("daily",), daemon=True).start()
            return {"paused_until": pause}
        _balls_auto_remake()
        _balls_resume()
        if _balls_learn_due(s) and _youtube_token_stores[BALLS_PROFILE].is_connected():
            threading.Thread(target=_balls_learn_bg, args=("daily",), daemon=True).start()
        tz = _balls_tz()
        now = datetime.datetime.now(tz)
        out = {"reason": reason, "at": now.isoformat(), "planned": 0, "scheduled": 0, "instagram": 0, "errors": []}
        videos = _balls.videos()
        # 1. one video per coming slot (made by the worker)
        taken = _balls_taken_slots(videos)
        making = sum(1 for v in videos if v.get("status") in _BALLS_MAKING)
        for dt in _balls_slots_ahead(s, max(1, min(int(s.get("ahead_days") or 2), 3)), now):
            if dt < now + datetime.timedelta(minutes=20) or _slot_key(dt) in taken or making >= BALLS_MAX_QUEUE:
                continue
            if _balls_crowd_slot(dt, s):
                continue        # comment fights are made just in time (below)
            planned = _balls_plan_entry(dt)
            if planned and planned.get("file"):
                if _balls_add_planned_file(dt, planned):
                    taken.add(_slot_key(dt))
                    out["planned"] += 1
                continue
            _balls.new_video({"format": _balls_format_for(dt, s), "slot": _slot_key(dt), "auto": True})
            taken.add(_slot_key(dt))
            making += 1
            out["planned"] += 1
        # 1a. the comment fights, just in time: from BALLS_CROWD_SOON_MIN before
        # their slot to BALLS_CROWD_LATE_H after it (made and posted right away),
        # so every comment up to then gets in
        for day in (now.date() - datetime.timedelta(days=1), now.date()):
            for t in (_balls_crowd_times(s) if s.get("crowd") else []):
                hh, mm = (int(x) for x in t.split(":"))
                dt = datetime.datetime.combine(day, datetime.time(hh, mm), tzinfo=tz)
                if not _balls_crowd_day(dt, s):
                    continue        # not a fight day: that slot is a drop video (step 1)
                if not (now - datetime.timedelta(hours=BALLS_CROWD_LATE_H) <= dt
                        <= now + datetime.timedelta(minutes=BALLS_CROWD_SOON_MIN)):
                    continue
                if _slot_key(dt) in taken or making >= BALLS_MAX_QUEUE:
                    continue
                _balls.new_video({"format": "crowd", "slot": _slot_key(dt), "auto": True})
                taken.add(_slot_key(dt))
                making += 1
                out["planned"] += 1
        if out["planned"]:
            _balls_start_worker()
        # 1b. the evening call-out check (20:00 SA): "me vs levi" -> that 1v1, now
        at = _balls_callout_due(s, now)
        if at and not _balls_callout_state["running"] and \
                (_balls_crowd_load().get("callout_check") or {}).get("slot") != _slot_key(at):
            _balls_callout_state["running"] = True
            threading.Thread(target=_balls_callout_check, args=(at,), daemon=True).start()
            out["callout_check"] = _slot_key(at)
        # 2. post finished ones once their slot has come (public right away,
        # like Instagram). Dean (12 Oct): they used to go up ahead, scheduled
        # with publishAt, so every Remake or change spent another of the
        # day's uploads; now a video costs an upload only when it posts. The
        # Railway waker wakes the app a few minutes after each slot.
        yt_ok = _youtube_token_stores[BALLS_PROFILE].is_connected()
        # only a video that should be posting right now (slot passed, under 3 h ago)
        due_from = _slot_key(now - datetime.timedelta(hours=3))
        if not yt_ok and any((v.get("options") or {}).get("slot") and not v.get("youtube") and not v.get("hidden")
                             and due_from <= (v.get("options") or {}).get("slot") <= _slot_key(now)
                             for v in _balls.videos()):
            _balls_alert("youtube-disconnected", "Dropvolve: YouTube is disconnected",
                         "Videos can't post. Open /ball-evolution and press Connect YouTube.")
        if yt_ok:
            for v in sorted(_balls.videos(), key=lambda v: (v.get("options") or {}).get("slot") or ""):
                slot = (v.get("options") or {}).get("slot")
                if not slot or v.get("youtube") or _balls_view(v)["status"] != "ready":
                    continue
                dt = datetime.datetime.strptime(slot, "%Y-%m-%dT%H:%M").replace(tzinfo=tz)
                if dt > now + datetime.timedelta(minutes=1):
                    continue        # not its time yet
                if now - dt > datetime.timedelta(hours=3):
                    continue        # long missed: leave it for a manual post
                plan = _balls_plan()
                if ((v.get("options") or {}).get("auto") and slot not in plan
                        and any(k[:10] == slot[:10] for k in plan)):
                    continue        # made before Claude's plan for that day, which has no such slot
                try:
                    _balls_upload(v["id"], None)
                    out["scheduled"] += 1
                    print(f"[autopilot] posted {v['id']} for the {slot} slot (public now)", flush=True)
                except HTTPException as e:
                    if e.status_code == 409 and "uploads today" in str(e.detail):
                        out["quota_wait"] = True    # normal: the rest go up after YouTube's day resets
                        out["waiting"] = slot
                        print(f"[autopilot] the {slot} video waits: {BALLS_UPLOADS_PER_DAY} uploads already in "
                              f"YouTube's day (it resets at midnight California time)", flush=True)
                        break
                    out["errors"].append(f"{slot}: {e.detail}")
                    _balls_alert("youtube-upload", "Dropvolve: a video didn't post to YouTube",
                                 f"The {slot} video failed: {e.detail}")
                except Exception as e:
                    out["errors"].append(f"{slot}: {e}")
                    _balls_alert("youtube-upload", "Dropvolve: a video didn't post to YouTube",
                                 f"The {slot} video failed: {e}")
        # 2a. a slot that passed over an hour ago with nothing on YouTube
        # (render failed, upload failed, app asleep...): tell Dean once
        if not out.get("quota_wait"):
            for v in _balls.videos():
                slot = (v.get("options") or {}).get("slot")
                if not slot or v.get("youtube") or v.get("hidden") or not (v.get("options") or {}).get("auto"):
                    continue
                plan = _balls_plan()
                if slot not in plan and any(k[:10] == slot[:10] for k in plan):
                    continue        # a planned day without this slot: not meant to post
                dt = datetime.datetime.strptime(slot, "%Y-%m-%dT%H:%M").replace(tzinfo=tz)
                if datetime.timedelta(hours=1) <= now - dt <= datetime.timedelta(hours=6):
                    _balls_alert(f"missed-{slot}", "Dropvolve: a video didn't go out",
                                 f"The {slot} video isn't on YouTube (status: {_balls_view(v)['status']}).")
        # 3. Instagram, once the YouTube video is public
        ig = _instagram_stores["balls"].get_valid() if s.get("auto_instagram") else None
        if s.get("auto_instagram") and not ig and any(
                (v.get("youtube") or {}).get("publish_at_ts") and not v.get("instagram")
                and 0 < time.time() - (v.get("youtube") or {}).get("publish_at_ts", 0) < 12 * 3600
                for v in _balls.videos()):
            _balls_alert("instagram-disconnected", "Dropvolve: Instagram is disconnected",
                         "Reels can't post. Open /ball-evolution and reconnect Instagram.")
        if ig:
            for v in _balls.videos():
                yt = v.get("youtube") or {}
                ts = yt.get("publish_at_ts") or 0
                old = v.get("instagram") or {}
                cut_off = _balls_reel_cut_off(v)        # a restart stopped it halfway: try again
                if (not ts or ts > time.time() or time.time() - ts > (24 if cut_off else 12) * 3600
                        or (old and not cut_off) or yt.get("removed")
                        or v["id"] in _balls_instagram or not (_balls.video_dir(v["id"]) / "video.mp4").is_file()):
                    continue
                _balls_instagram.add(v["id"])
                state = {"status": "posting", "started_at": time.time()}
                if cut_off:
                    state.update(first_at=old.get("first_at") or old.get("started_at") or ts, tries=old.get("tries", 1) + 1)
                    print(f"[instagram] {v['id']} was cut off while posting; try {state['tries']}", flush=True)
                _balls.update(v["id"], lambda x, state=state: x.update(instagram=state))
                threading.Thread(target=_balls_post_instagram, args=(v["id"], ig), daemon=True).start()
                out["instagram"] += 1
        # 3b. playlists for posted videos (and the older ones, a few a day)
        if not _balls_playlist_state["running"]:
            _balls_playlist_state["running"] = True
            threading.Thread(target=_balls_playlist_sync, daemon=True).start()
        # 4. Sunday evening: the week's videos as one long video (ball_compilation)
        if _balls_compilation_due(s, now) and _youtube_token_stores[BALLS_PROFILE].is_connected():
            _balls_compile_state["running"] = True
            threading.Thread(target=_balls_compile, args=(now,), daemon=True).start()
            out["compilation"] = _balls_week_key(now)
        _balls_last_tick = out
        if out["errors"]:
            print(f"[autopilot] {out}")
        return out
    finally:
        _balls_tick_lock.release()


def _balls_start_autopilot_loop() -> None:
    """While the app is awake, tick every 10 minutes (cheap when idle)."""
    global _balls_autopilot_thread
    if _balls_autopilot_thread is not None and _balls_autopilot_thread.is_alive():
        return

    def loop():
        while True:
            try:
                _balls_autopilot_tick("loop")
            except Exception:
                traceback.print_exc()
            time.sleep(600)
    _balls_autopilot_thread = threading.Thread(target=loop, name="ball-autopilot", daemon=True)
    _balls_autopilot_thread.start()


def _balls_autopilot_on_start() -> None:
    """After a restart (a deploy, or Railway waking the app for any
    request) pick the autopilot back up without waiting for the page or
    the next wake-up call."""
    time.sleep(15)
    try:
        if _balls.settings().get("autopilot"):
            _balls_start_autopilot_loop()
    except Exception:
        traceback.print_exc()


threading.Thread(target=_balls_autopilot_on_start, name="ball-autopilot-start", daemon=True).start()


threading.Thread(target=_balls_seed_starters, name="ball-starter-packs", daemon=True).start()


# a one-time "alerts are set up" ntfy message per topic (ball_alerts.setup_test)
threading.Thread(target=ball_alerts.setup_test, args=(_balls_alert_file,), name="ntfy-test", daemon=True).start()


# ---- Ranked Earth (1 Dec 2026): "every country ranked" map Shorts --------
# Its own channel, store (BASE_DIR/_earth), lock and thread, so nothing here
# can hold up or break the ball autopilot. See clipper/earth_channel.py.
_earth = earth_channel.Earth(
    BASE_DIR / "_earth", _youtube_token_stores["earth"],
    lambda: [st for k, st in _youtube_token_stores.items() if k != "earth"],
    ig_token=lambda: _instagram_stores["earth"].get_valid(),
    ig_connected=lambda: _instagram_stores["earth"].status().get("connected", False),
    ig_url=lambda path: _instagram_public_url(path))


def _earth_tick_thread(reason: str) -> None:
    threading.Thread(target=_earth.tick, args=(reason,), name="earth-tick", daemon=True).start()


earth_channel.start_loop(_earth)


@protected.get("/ranked-earth", response_class=HTMLResponse)
def ranked_earth_page() -> str:
    return EARTH_HTML.replace("__NAV_LINKS__", _nav_links("/ranked-earth"))


@protected.get("/api/earth")
def earth_state() -> dict:
    tok = _youtube_token_stores["earth"].load() or {}
    vids = [v for v in _earth.videos() if not v.get("hidden")][:30]
    for v in vids:
        v["has_mp4"] = _earth.mp4(v["id"]).is_file()
    return {"connected": _youtube_token_stores["earth"].is_connected(), "channel": tok.get("channel"),
            "instagram": {"configured": instagram.is_configured(), **_instagram_stores["earth"].status()},
            "settings": _earth.settings(), "making": _earth.making, "videos": vids,
            "topics": [{"id": t["id"], "title": t["title"]} for t in earth_topics.TOPICS],
            "failed": _earth.state().get("failed") or {}}


@protected.post("/api/earth/settings")
def earth_settings(body: dict) -> dict:
    try:
        s = _earth.save_settings(body or {})
    except (ValueError, TypeError):
        raise HTTPException(400, "Time must look like 17:00.")
    _earth_tick_thread("settings")
    return s


@protected.post("/api/earth/make")
def earth_make(body: dict) -> dict:
    topic = (body or {}).get("topic") or None
    if topic and topic not in earth_topics.BY_ID:
        raise HTTPException(400, "unknown topic")
    if _earth.making:
        raise HTTPException(409, "A map is being made right now.")

    def run():
        try:
            _earth.make(topic)
        except Exception as e:
            print(f"[earth] make failed: {e}")
    threading.Thread(target=run, name="earth-make", daemon=True).start()
    return {"ok": True}


@protected.post("/api/earth/videos/{vid}/instagram")
def earth_instagram(vid: str) -> dict:
    v = _earth.load(vid)
    if not v or not (v.get("youtube") or {}).get("video_id") or not _earth.mp4(vid).is_file():
        raise HTTPException(409, "Only a map that's on YouTube and still has its video can go to Instagram.")
    if not _instagram_stores["earth"].get_valid():
        raise HTTPException(409, "Connect Ranked Earth's Instagram first.")
    threading.Thread(target=_earth.post_instagram, args=(vid,), name="earth-ig", daemon=True).start()
    return {"ok": True}


@protected.post("/api/earth/videos/{vid}/post")
def earth_post(vid: str, now: bool = False) -> dict:
    try:
        return _earth.upload(vid, scheduled=not now)
    except ValueError as e:
        raise HTTPException(409, str(e))
    except PermissionError as e:
        raise HTTPException(409, str(e))
    except (youtube_upload.UploadError, RuntimeError) as e:
        raise HTTPException(502, str(e))


@protected.delete("/api/earth/videos/{vid}")
def earth_delete(vid: str) -> dict:
    """Hides it (a posted one stays on YouTube); its mp4 goes."""
    try:
        _earth.update(vid, lambda v: v.update(hidden=True))
    except KeyError:
        raise HTTPException(404, "not found")
    _earth.mp4(vid).unlink(missing_ok=True)
    return {"ok": True}


@protected.get("/api/earth/report")
def earth_report_file() -> FileResponse:
    p = BASE_DIR / "_earth" / "report.json"
    if not p.is_file():
        raise HTTPException(404, "No report yet: it's made once a day while the channel is connected.")
    return FileResponse(p, media_type="application/json", filename="ranked_earth_report.json")


@protected.post("/api/earth/report")
def earth_report_now() -> dict:
    try:
        rep = _earth.report()
    except PermissionError as e:
        raise HTTPException(409, str(e))
    except Exception as e:
        raise HTTPException(502, f"The report failed: {str(e)[:200]}")
    _earth._set_state(lambda st: st.update(report_at=time.time()))
    return {"ok": True, "run": rep["run"], "lines": len(rep["lines"])}


@protected.get("/api/earth/videos/{vid}/video.mp4")
def earth_video(vid: str) -> FileResponse:
    if not re.fullmatch(r"[0-9a-f-]+", vid) or not _earth.mp4(vid).is_file():
        raise HTTPException(404, "not found")
    return FileResponse(_earth.mp4(vid), media_type="video/mp4")


# Public on purpose (no app password): the cron waker calls it. The key is
# the AUTOPILOT_KEY variable; without it set, this route doesn't exist.
@app.get("/autopilot/tick")
def autopilot_tick(key: str = "") -> dict:
    expected = os.environ.get("AUTOPILOT_KEY") or ""
    if not expected or not secrets.compare_digest(key, expected):
        raise HTTPException(404, "not found")
    _balls_start_autopilot_loop()
    threading.Thread(target=_balls_autopilot_tick, args=("waker",), daemon=True).start()
    _earth_tick_thread("waker")
    return {"ok": True}


_balls_instagram: set = set()     # videos being posted to Instagram right now


BALLS_REEL_TRIES = 3
BALLS_REEL_STALE = 15 * 60        # longer than a post can take (publish_reel gives up after 10 min)


def _balls_reel_cut_off(v: dict) -> bool:
    """A Reel left on "posting" by a restart, that may be tried again."""
    ig = v.get("instagram") or {}
    return (ig.get("status") == "posting" and v["id"] not in _balls_instagram
            and time.time() - (ig.get("started_at") or 0) > BALLS_REEL_STALE and ig.get("tries", 1) < BALLS_REEL_TRIES)


def _balls_post_instagram(vid: str, token: dict) -> None:
    try:
        video = _balls.load(vid)
        s = _balls.settings()
        desc = (video.get("description") or "").strip()
        if (s.get("description") or "").strip():
            desc = (desc + "\n\n" + s["description"].strip()).strip()
        caption = instagram.caption_for(video.get("title") or "", desc)
        first_at = (video.get("instagram") or {}).get("first_at")
        res = instagram.find_posted(token, caption, first_at) if first_at else None     # never twice
        if res:
            print(f"[instagram] {vid} was already up", flush=True)
        else:
            url = _instagram_public_url(_balls.video_dir(vid) / "video.mp4")
            res = instagram.publish_reel(token, url, caption)
            if first_at:
                print(f"[instagram] {vid} posted after all", flush=True)
        _balls.update(vid, lambda v: v.update(instagram={"status": "posted", "posted_at": time.time(), **res}))
    except Exception as e:
        msg = str(e) if isinstance(e, (instagram.InstagramError, HTTPException)) else "Posting to Instagram failed."
        if isinstance(e, HTTPException):
            msg = e.detail
        print(f"[instagram] post {vid} failed: {e}")
        _balls_alert("instagram-post", "Dropvolve: a Reel didn't post to Instagram", str(msg)[:300])
        try:
            _balls.update(vid, lambda v: v.update(instagram={"status": "error", "error": msg}))
        except (KeyError, OSError, ValueError):
            pass
    finally:
        _balls_instagram.discard(vid)


@protected.post("/api/balls/videos/{vid}/instagram")
def balls_instagram(vid: str) -> dict:
    """Post the video to the connected Instagram account as a Reel, now.
    Runs in the background: Instagram takes a minute or two to process it."""
    video = _balls_video(vid)
    if not (_balls.video_dir(vid) / "video.mp4").is_file():
        raise HTTPException(409, "That video's file is gone (deleted a few days after it went public).")
    if vid in _balls_instagram:
        raise HTTPException(409, "It's already being posted.")
    if (video.get("instagram") or {}).get("status") == "posted":
        raise HTTPException(409, "It's already on Instagram.")
    token = _instagram_stores["balls"].get_valid()
    if not token:
        raise HTTPException(409, "Connect Instagram first (top of this page).")
    _balls_instagram.add(vid)
    _balls.update(vid, lambda v: v.update(instagram={"status": "posting", "started_at": time.time()}))
    threading.Thread(target=_balls_post_instagram, args=(vid, token), daemon=True).start()
    return _balls_view(_balls.load(vid))


def _balls_on_youtube(token: str, video_ids: List[str]) -> Optional[set]:
    """Which of these videos are still on the channel (None: couldn't tell).
    The owner's token sees private and scheduled ones too."""
    import requests
    try:
        resp = requests.get("https://www.googleapis.com/youtube/v3/videos",
                            params={"part": "id", "id": ",".join(video_ids)},
                            headers={"Authorization": f"Bearer {token}"}, timeout=15)
        resp.raise_for_status()
        return {item["id"] for item in resp.json().get("items") or []}
    except (requests.RequestException, ValueError, KeyError):
        return None


def _balls_remake(vid: str) -> None:
    """Throw this video away (stopping its make if one runs) and queue it
    to be made again from scratch: new recipe, title and description."""
    proc = _balls_active.get(vid)
    if proc is not None and proc.poll() is None:
        _balls_cancelled.add(vid)
        proc.kill()
    (_balls.video_dir(vid) / "video.mp4").unlink(missing_ok=True)
    _balls.update(vid, lambda v: v.update(status="queued", progress=0.0, tried=0, recipe=None, error=None,
                                          title=None, description=None, made_at=None, seconds=None,
                                          unlocks=None, dropped=None, checking=False, reviews=[], review=None))


@protected.post("/api/balls/remake-upcoming")
def balls_remake_upcoming() -> dict:
    """Make every video that isn't public yet again with the current look
    (Dean: after a design fix, the ones queued for the next days still had
    the old one). A video already scheduled on YouTube can't be swapped
    from here -- the app may upload but not delete -- so it's listed with
    its YouTube Studio link; once Dean has deleted it there, pressing again
    frees its time and a new one is made for it."""
    return dict(balls_state(), remake=_balls_remake_upcoming())


# Bump this in a PR that changes what the videos are or look like (a new
# kind, a new rotation, a new look): the first tick after the deploy remakes
# every made video that hasn't posted yet, once (Dean, 20 Nov: "I don't have
# to go press a button because I forget"). Small fixes leave it alone, so
# the queued videos aren't made again for nothing.
BALLS_LOOK_VERSION = "2027-01-02, he doesn't fit anywhere"


def _balls_auto_remake() -> Optional[dict]:
    """Remake the upcoming videos once after a deploy that bumped
    BALLS_LOOK_VERSION; the version is saved first, so a crash or restart
    mid-way never makes it fire twice."""
    s = _balls.settings()
    if s.get("look_version") == BALLS_LOOK_VERSION:
        return None
    _balls.save_settings({"look_version": BALLS_LOOK_VERSION})
    try:
        out = _balls_remake_upcoming()
    except Exception as e:      # never stops the tick
        print(f"[autopilot] remake after the update failed: {e}", flush=True)
        return None
    print(f"[autopilot] new look ({BALLS_LOOK_VERSION}): remade {out['remade']} upcoming videos, "
          f"{out['past']} past their time left as they are, {len(out['on_youtube'])} already on YouTube",
          flush=True)
    return out


def _balls_remake_upcoming() -> dict:
    now = time.time()
    out = {"remade": 0, "replaced": 0, "on_youtube": [], "unchecked": False, "past": 0}
    videos = [v for v in _balls.videos() if not v.get("hidden")]
    for v in videos:
        made = v.get("recipe") or v.get("status") in ("picking", "rendering", "ready", "error")
        if v.get("youtube") or v["id"] in _balls_uploading or not made:
            continue        # on YouTube, uploading right now, or not made yet (it'll get the new look)
        if (v.get("options") or {}).get("planned_file"):
            continue        # Claude's own rendered video: nothing to remake
        slot = (v.get("options") or {}).get("slot")
        if slot and not _balls_slot_live(slot):
            # its posting time went by without it (7 Nov: a Remake re-made
            # leftovers from October, and their cards still said "uploads it
            # for Wed 21 Oct"); the autopilot never posts these, so don't
            # spend a make on them
            out["past"] += 1
            continue
        _balls_remake(v["id"])
        out["remade"] += 1
    # also the ones removed from the list with 🗑 (hidden): they're still
    # scheduled on YouTube and still hold their time until they're gone there
    scheduled = [v for v in _balls.videos() if (v.get("youtube") or {}).get("video_id")
                 and not v["youtube"].get("removed") and (v["youtube"].get("publish_at_ts") or 0) > now + 60]
    if scheduled:
        token = _youtube_token_stores[BALLS_PROFILE].get_valid_access_token()
        alive = _balls_on_youtube(token, [v["youtube"]["video_id"] for v in scheduled]) if token else None
        out["unchecked"] = alive is None
        for v in scheduled:
            yt = v["youtube"]
            if alive is not None and yt["video_id"] not in alive:
                # deleted in Studio: keep the record (it still counts toward
                # today's uploads) but give its time to a new video
                slot = _slot_key(datetime.datetime.fromtimestamp(yt["publish_at_ts"], _balls_tz()))
                (_balls.video_dir(v["id"]) / "video.mp4").unlink(missing_ok=True)
                _balls.update(v["id"], lambda x: x.update(hidden=True, youtube=dict(x["youtube"], removed=True)))
                fmt = (v.get("recipe") or {}).get("format") or (v.get("options") or {}).get("format")
                _balls.new_video(dict(v.get("options") or {}, slot=slot, format=fmt, auto=True))
                out["replaced"] += 1
            else:
                out["on_youtube"].append({"id": v["id"], "title": v.get("title"), "at": yt.get("publish_at"),
                                          "hidden": bool(v.get("hidden")),
                                          "studio": f"https://studio.youtube.com/video/{yt['video_id']}/edit"})
    if out["remade"] or out["replaced"]:
        _balls_start_worker()
    return out


@protected.delete("/api/balls/videos/{vid}")
def balls_delete(vid: str) -> dict:
    video = _balls_video(vid)
    proc = _balls_active.get(vid)
    if proc is not None and proc.poll() is None:
        _balls_cancelled.add(vid)
        proc.kill()
    if video.get("youtube"):
        # It's on YouTube: hide it but keep its record, so its slot stays
        # taken (the autopilot won't post a second video then) and it still
        # counts toward today's uploads.
        (_balls.video_dir(vid) / "video.mp4").unlink(missing_ok=True)
        _balls.update(vid, lambda v: v.update(hidden=True))
    else:
        _balls.delete(vid)
    return balls_state()


class BallsSettings(BaseModel):
    autopilot: Optional[bool] = None
    slots: Optional[List[str]] = None
    auto_instagram: Optional[bool] = None
    ahead_days: Optional[int] = None
    post_time: Optional[str] = None
    watermark: Optional[str] = None
    description: Optional[str] = None
    bed: Optional[str] = None
    learn: Optional[bool] = None
    crowd: Optional[bool] = None
    crowd_callouts: Optional[bool] = None
    crowd_anime: Optional[bool] = None
    crowd_other_day: Optional[bool] = None
    crowd_every: Optional[int] = None
    crowd_slots: Optional[List[str]] = None
    league: Optional[bool] = None
    league_slot: Optional[str] = None
    league_next: Optional[str] = None
    compilation: Optional[bool] = None
    league_colours: Optional[bool] = None


@protected.put("/api/balls/settings")
def balls_settings(req: BallsSettings) -> dict:
    data = {}
    if req.post_time is not None:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", req.post_time):
            raise HTTPException(400, "Use a time like 17:00.")
        data["post_time"] = req.post_time
    if req.watermark is not None:
        data["watermark"] = " ".join(req.watermark.split())[:40]
    if req.description is not None:
        data["description"] = req.description[:2000]
    if req.bed is not None:
        if req.bed not in ball_evolution.Voice.BED_OPTIONS:
            raise HTTPException(400, "unknown background sound")
        data["bed"] = req.bed
    if req.slots is not None:
        slots = [t for t in req.slots if t]
        if not slots or len(slots) > 4 or not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in slots):
            raise HTTPException(400, "Use 1-4 times like 08:00.")
        data["slots"] = sorted(set(slots))
    if req.autopilot is not None:
        data["autopilot"] = bool(req.autopilot)
    if req.auto_instagram is not None:
        data["auto_instagram"] = bool(req.auto_instagram)
    if req.learn is not None:
        data["learn"] = bool(req.learn)
    if req.crowd is not None:
        data["crowd"] = bool(req.crowd)
    if req.crowd_callouts is not None:
        data["crowd_callouts"] = bool(req.crowd_callouts)
    if req.crowd_anime is not None:
        data["crowd_anime"] = bool(req.crowd_anime)
    if req.crowd_other_day is not None:
        data["crowd_other_day"] = bool(req.crowd_other_day)
    if req.crowd_every is not None:
        if req.crowd_every not in (1, 2, 7):
            raise HTTPException(400, "every 1, 2 or 7 days")
        data["crowd_every"] = req.crowd_every
    if req.crowd_slots is not None:
        times = [t for t in req.crowd_slots if t]
        if len(times) > 4 or not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in times):
            raise HTTPException(400, "Use up to 4 times like 08:00.")
        data["crowd_slots"] = sorted(set(times))
    if req.league is not None:
        data["league"] = bool(req.league)
    if req.league_slot is not None:
        if req.league_slot and not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", req.league_slot):
            raise HTTPException(400, "Use a time like 15:00.")
        data["league_slot"] = req.league_slot
    if req.compilation is not None:
        data["compilation"] = bool(req.compilation)
    if req.league_colours is not None:
        data["league_colours"] = bool(req.league_colours)
    if req.league_next is not None:
        if req.league_next and req.league_next not in ball_league.BY_NAME:
            raise HTTPException(400, "unknown colour")
        data["league_next"] = req.league_next
    if req.ahead_days is not None:
        data["ahead_days"] = max(1, min(int(req.ahead_days), 3))
    out = _balls.save_settings(data)
    if out.get("autopilot"):
        _balls_start_autopilot_loop()
        threading.Thread(target=_balls_autopilot_tick, args=("settings",), daemon=True).start()
    return out


app.include_router(protected)


def _nav_links(active_path: str) -> str:
    """The shared topnav, repeated on every page -- active_path marks which
    link (by href) gets the highlighted style."""
    links = [("Ball Evolution", "/ball-evolution"), ("Ranked Earth", "/ranked-earth")]

    def _link(label: str, href: str) -> str:
        active_attr = ' class="active"' if href == active_path else ""
        return f'<a href="{href}"{active_attr}>{label}</a>'

    rows = "\n  ".join(_link(label, href) for label, href in links)
    return f'<div class="topnav">\n  {rows}\n</div>'


_SIMPLE_PAGE_CSS = """
  :root {
    color-scheme: light dark;
    --bg: #f2f3f7; --card: #ffffff; --text: #1a1b1f; --muted: #6b7280; --border: #e5e7eb;
    --accent: #6d28d9; --accent2: #ec4899; --accent-text: #ffffff; --danger: #dc2626;
    --ok: #15803d; --warn: #b45309;
    --shadow: 0 1px 2px rgba(16,24,40,0.04), 0 8px 24px rgba(16,24,40,0.06);
  }
  @media (prefers-color-scheme: dark) {
    :root { --bg: #0f1115; --card: #1a1c23; --text: #f2f3f7; --muted: #9aa0ac; --border: #2b2e37;
      --ok: #4ade80; --warn: #fbbf24; --shadow: 0 1px 2px rgba(0,0,0,0.3), 0 8px 24px rgba(0,0,0,0.4); }
  }
  * { box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif; background: var(--bg);
    color: var(--text); margin: 0; padding: 40px 16px; }
  .page { max-width: 760px; margin: 0 auto; }
  .topnav { display: flex; flex-wrap: wrap; gap: 4px; background: var(--card); border: 1px solid var(--border);
    border-radius: 12px; padding: 4px; margin-bottom: 16px; box-shadow: var(--shadow); }
  .topnav a { flex: 1 1 auto; text-align: center; padding: 9px 10px; border-radius: 9px; font-size: 0.84rem;
    font-weight: 600; color: var(--muted); text-decoration: none; }
  .topnav a:hover { color: var(--text); }
  .topnav a.active { background: linear-gradient(135deg, var(--accent), var(--accent2)); color: var(--accent-text); }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 16px; box-shadow: var(--shadow);
    padding: 28px 28px 32px; }
  .brand { display: flex; align-items: center; gap: 10px; margin-bottom: 4px; }
  .brand .logo { font-size: 1.3rem; line-height: 1; display: inline-flex; align-items: center; justify-content: center;
    width: 34px; height: 34px; border-radius: 10px; background: linear-gradient(135deg, var(--accent), var(--accent2)); }
  h1 { font-size: 1.3rem; margin: 0; letter-spacing: -0.01em; }
  h3 { font-size: 1.02rem; margin: 0 0 4px; }
  .subtitle { color: var(--muted); font-size: 0.9rem; margin: 4px 0 20px; }
  label { display: block; margin-top: 14px; font-size: 0.82rem; font-weight: 600; color: var(--muted); }
  input, select, textarea { width: 100%; padding: 10px 12px; margin-top: 6px; font-size: 0.95rem; background: var(--bg);
    color: var(--text); font-family: inherit; border: 1px solid var(--border); border-radius: 10px; }
  input:focus, select:focus, textarea:focus { outline: none; border-color: var(--accent); }
  input[type=checkbox] { width: auto; margin: 0; }
  button { margin-top: 14px; padding: 10px 18px; font-size: 0.92rem; font-weight: 600; cursor: pointer; border: none;
    border-radius: 10px; background: linear-gradient(135deg, var(--accent), var(--accent2)); color: var(--accent-text); }
  button.secondary { background: transparent; color: var(--text); border: 1px solid var(--border); }
  button.danger-link { background: none; border: none; color: var(--danger); padding: 0; font-weight: 600; font-size: 0.85rem; }
  button:disabled { opacity: 0.45; cursor: default; }
  button.recording { background: var(--danger); }
  .hint { font-size: 0.8rem; color: var(--muted); margin-top: 6px; line-height: 1.45; }
  .section { margin-top: 24px; padding-top: 18px; border-top: 1px solid var(--border); }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  .actions button { margin-top: 10px; }
  .status { border-radius: 10px; padding: 10px 12px; font-size: 0.86rem; margin-top: 10px; background: var(--bg);
    border: 1px solid var(--border); }
  .status.ok { border-color: color-mix(in srgb, var(--ok) 45%, var(--border)); }
  .status.bad { border-color: color-mix(in srgb, var(--danger) 45%, var(--border)); }
  .tick { display: flex; gap: 10px; align-items: flex-start; margin-top: 14px; font-size: 0.88rem; font-weight: 500;
    color: var(--text); }
  .tick input { margin-top: 3px; }
  a { color: var(--accent); }
"""


BALLS_HTML = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>clipper — Ball Evolution</title>
<style>
__CSS__
  .row3 { display: flex; gap: 10px; margin: 8px 0; }
  .row3 > div { flex: 1; min-width: 0; }
  .row3 select { width: 100%; }
  .row2 { display: flex; gap: 10px; flex-wrap: wrap; }
  .row2 > div { flex: 1 1 150px; }
  .days { display: flex; gap: 6px; overflow-x: auto; padding: 4px 0 8px; margin-top: 8px; }
  .day { flex: none; width: 74px; border: 1px solid var(--border); border-radius: 10px; padding: 6px; text-align: center; font-size: 0.74rem; color: var(--muted); }
  .day b { display: block; font-size: 0.86rem; color: var(--text); }
  .day.on { border-color: var(--ok); color: var(--ok); }
  .day.free { border-style: dashed; }
  .bar { height: 6px; background: var(--bg); border-radius: 3px; overflow: hidden; margin-top: 8px; }
  .bar > div { height: 100%; background: linear-gradient(90deg, var(--accent), var(--accent2)); width: 0; transition: width 0.4s; }
  .tabs { display: flex; gap: 6px; margin-top: 12px; flex-wrap: wrap; }
  .tabs button { margin-top: 0; padding: 7px 14px; }
  .tabs button.on { background: linear-gradient(135deg, var(--accent), var(--accent2)); color: #fff; border: none; }
  .vcard { border: 1px solid var(--border); border-radius: 14px; padding: 12px; margin-top: 12px; display: flex; gap: 14px; }
  .vcard .vid { flex: none; width: 170px; }
  .vcard video { width: 100%; border-radius: 10px; background: #000; display: block; max-height: 300px; }
  .vcard .ph { width: 100%; aspect-ratio: 9 / 16; border-radius: 10px; background: var(--bg); display: flex; align-items: center;
    justify-content: center; font-size: 2.2rem; }
  .vcard .form { flex: 1; min-width: 0; }
  .vcard .form label:first-child { margin-top: 0; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; margin-top: 8px; }
  .chip { font-size: 0.74rem; border: 1px solid var(--border); border-radius: 999px; padding: 2px 9px; color: var(--muted); }
  .st { font-size: 0.84rem; margin-top: 8px; }
  .st.ok { color: var(--ok); } .st.bad { color: var(--danger); } .st.wait { color: var(--warn); }
  .toggle { display: flex; gap: 10px; align-items: center; margin-top: 10px; font-weight: 600; }
  .toggle input { width: auto; margin: 0; transform: scale(1.3); }
  .check { display: flex; gap: 8px; align-items: center; margin-top: 10px; font-size: 0.9rem; }
  .check input { width: auto; margin: 0; }
  .plan { margin-top: 10px; border: 1px solid var(--border); border-radius: 12px; overflow: hidden; }
  .plan div { display: flex; gap: 10px; padding: 8px 12px; font-size: 0.84rem; border-top: 1px solid var(--border); align-items: baseline; }
  .plan div:first-child { border-top: none; }
  .plan .when { flex: none; width: 104px; font-weight: 600; }
  .plan .what { flex: 1; min-width: 0; color: var(--muted); overflow-wrap: anywhere; }
  .day.half { border-color: var(--warn); color: var(--warn); }
  .ln-notes { margin: 10px 0 0; padding-left: 20px; font-size: 0.9rem; }
  .ln-notes li { margin-top: 4px; }
  .ln-wrap { overflow-x: auto; margin-top: 10px; }
  .ln { width: 100%; border-collapse: collapse; font-size: 0.8rem; }
  .ln th, .ln td { padding: 6px 8px; border-top: 1px solid var(--border); text-align: right; white-space: nowrap; }
  .ln th { color: var(--muted); font-weight: 600; border-top: none; }
  .ln th:first-child, .ln td:first-child { text-align: left; white-space: normal; min-width: 130px; }
  .ln td.share { font-weight: 700; }
  .cr-list { list-style: none; padding: 0; margin: 8px 0 0; }
  .cr-list li { display: flex; gap: 10px; align-items: flex-start; padding: 8px 0; border-top: 1px solid var(--border); }
  .cr-list .ch { font-size: 1.6rem; line-height: 1; }
  .cr-list .who { flex: 1; min-width: 0; }
  .cr-list img.av { width: 40px; height: 40px; border-radius: 50%; background: var(--border); flex: none; }
  .cr-list .nm { font-weight: 700; }
  .cr-list .tx { color: var(--muted); font-size: 0.82rem; overflow-wrap: anywhere; }
  .cr-list button { padding: 4px 10px; font-size: 0.8rem; }
  .cr-champ { margin: 10px 0 4px; font-weight: 600; }
  .lg-dot { display: inline-block; width: 12px; height: 12px; border-radius: 50%; margin-right: 6px; vertical-align: -1px; }
  .lg-next { margin: 10px 0 4px; font-weight: 600; font-size: 0.95rem; }
  .lg-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
  .ln .sub td:first-child { padding-left: 22px; color: var(--muted); }
  .ln .none td { color: var(--muted); }
  .pk { margin-top: 12px; border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; }
  .pk-head { display: flex; gap: 8px; align-items: baseline; }
  .pk-head b { flex: 1; min-width: 0; overflow-wrap: anywhere; }
  .pk-tag { font-size: 0.78rem; color: var(--muted); white-space: nowrap; }
  .pk-strip { display: flex; gap: 6px; overflow-x: auto; margin-top: 8px; padding-bottom: 4px; }
  .pk-strip figure { margin: 0; flex: none; width: 64px; text-align: center; }
  .pk-strip img { width: 64px; height: 64px; object-fit: contain; background: #000; border-radius: 10px; }
  .pk-strip figcaption { font-size: 0.68rem; color: var(--muted); line-height: 1.2; margin-top: 2px; overflow-wrap: anywhere; }
  .pk-up { display: flex; gap: 8px; align-items: center; margin-top: 6px; }
  .pk-up img { width: 52px; height: 52px; object-fit: contain; background: #000; border-radius: 8px; flex: none; }
  .pk-up input { flex: 1; min-width: 0; }
  .pk-up button { flex: none; padding: 6px 9px; }
  .track { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; border: 1px solid var(--border); border-radius: 10px; padding: 8px 10px; margin-top: 8px; }
  .track input { margin-top: 0; }
  .track .nm { flex: 2 1 160px; }
  .track .dp { width: 84px; flex: none; }
  .track .cr { flex: 3 1 220px; font-size: 0.8rem; }
  .track button { margin-top: 0; padding: 7px 12px; }
  .music-links { margin-top: 10px; border: 1px solid var(--border); border-radius: 12px; padding: 10px 12px; }
  .music-links a { display: block; font-weight: 700; margin-top: 8px; text-decoration: none; }
  .music-links .hint { margin-top: 2px; }
  .ptabs { position: sticky; top: 0; z-index: 5; display: grid; grid-template-columns: repeat(5, 1fr); gap: 5px;
    margin: 16px -4px 0; padding: 8px 4px; background: var(--card); }
  .ptabs button { margin: 0; padding: 6px 2px; border-radius: 12px; font-size: 0.78rem; line-height: 1.2; min-width: 0;
    display: flex; flex-direction: column; align-items: center; gap: 2px;
    background: transparent; color: var(--muted); border: 1px solid var(--border); }
  .ptabs button span { font-size: 1.15rem; }
  .ptabs button.on { background: var(--accent); color: var(--accent-text); border-color: transparent; }
  .section[data-tab].off { display: none; }
  details.more { margin-top: 8px; }
  details.more > summary { cursor: pointer; color: var(--muted); font-size: 0.88rem; }
  @media (max-width: 560px) { .card { padding: 20px 14px 24px; } .vcard { flex-direction: column; } .vcard .vid { width: 100%; }
    .vcard video { max-height: 460px; } .vcard .ph { max-height: 260px; aspect-ratio: auto; height: 160px; } }
</style>
</head>
<body>
<div class="page">
__NAV_LINKS__
<div class="card">
  <div class="brand"><span class="logo">🫧</span><h1>Ball Evolution</h1></div>
  <p class="subtitle">Satisfying physics Shorts for their own channel: made, posted and learned from on autopilot.</p>
  <div id="conn" class="status"></div>
  <div id="igconn" class="status" style="margin-top:8px"></div>
  <nav class="ptabs" id="ptabs">
    <button type="button" data-t="videos"><span>🎞</span>Videos</button>
    <button type="button" data-t="fights"><span>💬</span>Fights</button>
    <button type="button" data-t="posting"><span>📅</span>Posting</button>
    <button type="button" data-t="packs"><span>🖼</span>Packs</button>
    <button type="button" data-t="numbers"><span>🧠</span>Stats</button>
  </nav>

  <div class="section" data-tab="videos">
    <h3>🎬 Make videos</h3>
    <div class="row2">
      <div><label for="m-format">Kind</label><select id="m-format"></select></div>
      <div><label for="m-theme">Theme</label><select id="m-theme"></select></div>
      <div class="evolve-only"><label for="m-course">Course</label><select id="m-course"></select></div>
      <div class="evolve-only"><label for="m-jar">Jar</label><select id="m-jar"></select></div>
      <div class="pack-pick"><label for="m-pack">Pictures</label><select id="m-pack"></select></div>
      <div class="song-pick"><label for="m-song">Song</label><select id="m-song"></select></div>
      <div><label for="m-count">How many</label><select id="m-count"><option value="1">1</option><option value="3">3</option><option value="7">7 (a week)</option></select></div>
      <div><label for="s-bed">Background sound</label><select id="s-bed"><option value="auto">🔀 Auto (rain, air or hush)</option><option value="rain">🌧 Rain</option><option value="air">🌬 Air</option><option value="hush">🤫 Hush</option><option value="off">🔇 Off: only the balls</option></select></div>
    </div>
    <button id="make" type="button">🎬 Make</button>
    <details class="more"><summary>ℹ️ How it works</summary><div class="hint">Leave them on Auto for something you haven't posted lately. Each video takes about 3–5 minutes; you can leave this page while they're made. The background sound is remembered and used for every video made after you change it. Song: pick one of yours to test it.</div></details>
  </div>

  <div class="section" data-tab="videos">
    <h3>🎞 Your videos</h3>
    <div class="tabs" id="tabs"></div>
    <div class="actions"><button id="sched-all" type="button" class="secondary" style="display:none"></button></div>
    <div id="videos"></div>
  </div>
  <div class="section" data-tab="packs">
    <h3>🖼 Picture packs</h3>
    <details class="more"><summary>ℹ️ How it works</summary><div class="hint">The pictures for every video, in order from normal to the most cursed: the last one is the final form. Each video takes a pack nobody has used yet: your own first, then the GIPHY and starter packs. When they're all used, the app makes a new cursed pack itself: it finds a free photo (public domain, from Openverse), Claude picks one with an animal looking at the camera, and the app edits it (Cool → Buff → Sigma or Chad → Cursed → Deep Fried → God). Without a photo it does the same with the bundled emoji, so there's always a fresh pack. Nothing is taken from Google or meme pages.</div></details>
    <div class="actions"><button id="pk-auto" type="button" class="secondary">📷 Make a photo pack now</button><button id="pk-new" type="button" class="secondary">📤 Upload your own</button></div>
    <div id="pk-form" style="display:none">
      <label for="pk-title">Pack name</label><input id="pk-title" maxlength="60" placeholder="e.g. Cursed cats">
      <label for="pk-files">Pictures (6–9)</label><input id="pk-files" type="file" accept="image/*" multiple>
      <div class="hint">Put them in order with ↑ ↓: the first is the normal one, the last is the final form. The names show in the video ("NEW: Buff cat!").</div>
      <div id="pk-list"></div>
      <div class="actions"><button id="pk-save" type="button">💾 Save pack</button></div>
    </div>
    <div id="pk-packs"></div>
  </div>

  <div class="section" data-tab="packs">
    <h3>🎵 Songs for the bounces</h3>
    <details class="more"><summary>ℹ️ How it works</summary><div class="hint">Your songs play on the 🔴 Ball grows every bounce videos only. Each bounce lets the song play on for a moment, so it only moves while the ball bounces. Every video takes the song used least, starting at its drop (the app finds it; ▶ plays from there and you can change the second). The other kinds play no music, just their ball sounds and cursed sounds: a meme sound on the bounces that gets deeper as the video fills up (the cursed meow, demon meow, deep quack, huh?, bruh, goat, bonk, boing -- they take turns, the one used longest ago next), cursed noises on Merge's merges, hits and shots in the duel. To test a song or one sound on a video, pick it in Make.</div>
    <div class="music-links">
      <b>Where to get free songs</b>
      <a href="https://www.youtube.com/audiolibrary" target="_blank" rel="noopener">🎧 YouTube Audio Library →</a>
      <div class="hint">YouTube's own free music: never claimed, so the safest. Some songs ask for a credit: paste it into the song's credit box.</div>
      <a href="https://ncs.io/" target="_blank" rel="noopener">🎧 NCS (NoCopyrightSounds) →</a>
      <div class="hint">Free with a credit: copy it from the song's page into the credit box here and it's added to every description.</div>
      <a href="https://pixabay.com/music/" target="_blank" rel="noopener">🎧 Pixabay Music →</a>
      <div class="hint">Free, no credit needed. Download the license certificate with the song: if one ever gets claimed, it's your proof.</div>
    </div>
    </details>
    <div id="tracks"></div>
    <div class="actions"><button id="add-music" type="button" class="secondary">⬆ Add songs</button></div>
    <input type="file" id="music-files" accept="audio/*,.mp3,.m4a,.wav,.ogg,.flac" multiple style="display:none">
    <div class="hint" id="music-up" style="display:none"></div>
    <audio id="player" preload="none"></audio>
  </div>

  <div class="section" data-tab="posting">
    <h3>📅 Posting</h3>
    <label class="toggle"><input id="ap-on" type="checkbox"> 🤖 Autopilot: make and post them on its own</label>
    <div class="hint" id="ap-hint"></div>
    <div class="row2">
      <div><label for="ap-t1">Drop videos at (SA time)</label><input id="ap-t1" type="time"></div>
      <div><label for="ap-t2">and at</label><input id="ap-t2" type="time"></div>
      <div><label for="ap-t3">and at</label><input id="ap-t3" type="time"></div>
      <div><label for="s-mark">Name on the videos</label><input id="s-mark" maxlength="40" placeholder="@yourchannel"></div>
    </div>
    <label class="check"><input id="ap-ig" type="checkbox"> 📸 Also post each one to Instagram when it goes public</label>
    <div class="plan" id="ap-plan"></div>
    <div class="status bad" id="ap-warn" style="display:none;margin-top:10px"></div>
    <button id="remake" type="button" class="secondary">♻️ Remake upcoming videos with the newest look</button>
    <div class="hint">After a design change: every video that isn’t public yet is made again from scratch, for the same times. Big updates do this by themselves once.</div>
    <div class="status ok" id="remake-out" style="display:none;margin-top:10px"></div>
    <details><summary>Added under every description</summary><textarea id="s-desc" rows="3" placeholder="e.g. New one every day!"></textarea></details>
    <div class="days" id="days"></div>
    <div class="hint" id="quota"></div>
  </div>

  <div class="section" data-tab="posting">
    <h3>📼 Weekly compilation + playlists</h3>
    <label class="toggle"><input id="cp-on" type="checkbox"> Every Sunday after the last post, put the week’s videos up as one long video</label>
    <div class="hint">One chapter per video, under 14 minutes. Long videos count toward the Partner Program’s 4,000 watch hours; Shorts views don’t. It costs one extra upload a week.</div>
    <ul class="ln-notes" id="cp-last"></ul>
    <button id="cp-now" type="button" class="secondary">📼 Make one from the last 7 days now</button>
    <div class="hint" id="pl-hint" style="margin-top:12px"></div>
    <ul class="ln-notes" id="pl-lists"></ul>
  </div>

  <div class="section" data-tab="numbers">
    <h3>🧠 Learning from your numbers</h3>
    <label class="toggle"><input id="ln-on" type="checkbox"> Pick the kinds by what does well on the channel</label>
    <div class="hint" id="ln-hint"></div>
    <div class="status" id="ln-status" style="display:none;margin-top:10px"></div>
    <ul class="ln-notes" id="ln-notes"></ul>
    <div class="ln-wrap"><table class="ln" id="ln-table"></table></div>
    <button id="ln-now" type="button" class="secondary">🧠 Learn now</button>
    <div class="hint" id="ln-report" style="display:none">Every run also writes a full report (each video: kind, pictures, sound, length, views, kept watching, likes, and where viewers drop off on the best and worst ones) to the app’s logs, where Claude Code can read it to improve the videos themselves. <a href="/api/balls/report">⬇ Download it</a></div>
  </div>

  <div class="section" data-tab="fights">
    <h3>💬 Comment fights</h3>
    <label class="toggle"><input id="cr-on" type="checkbox"> Post 1v1 comment fights every day at these times</label>
    <div class="row3">
      <div><label for="cr-t1">Morning</label><select id="cr-t1"></select></div>
      <div><label for="cr-t2">Afternoon</label><select id="cr-t2"></select></div>
      <div><label for="cr-t3">Evening</label><select id="cr-t3"></select></div>
    </div>
    <details class="more"><summary>ℹ️ How it works</summary><div class="hint">The people who comment on the channel’s videos become the balls, with their name and their own fighter. Every fight is a 1v1: a “me vs X” call-out first (oldest first), else the champion against the next person waiting — people who asked for a fight (“put me in”, “1v1 me”) go first. Empty spots are filled with people who were in before, then bots. The winner keeps the crown and defends it next time. It runs by itself: each fight is made just after its time with the comments up to then (Claude checks every name and comment, and “remove me” takes someone out) and posted straight away. The Railway waker has to call at those times (now 08:05, 15:05, 20:05). You only need this box to take someone out by hand.</div></details>
    <div class="status" id="cr-status" style="display:none;margin-top:10px"></div>
    <div class="cr-champ" id="cr-champ"></div>
    <label>📆 How often <select id="cr-every"><option value="1">every day</option><option value="2">every other day</option><option value="7">once a week (Sundays)</option></select> <span id="cr-od-today" style="opacity:.7"></span></label>
    <div class="hint">The other days' fight times post a drop video instead.</div>
    <label class="toggle"><input id="cr-an" type="checkbox"> 🎬 Anime cut: VS intro, slow-mo kill-cam and K.O., and everyone gets their own anime fighter (1v1s)</label>
    <label class="toggle"><input id="cr-co" type="checkbox"> ⚔️ Call-outs: a comment like “me vs levi” gets that 1v1 in the next fight</label>
    <div class="hint" id="cr-co-h"></div>
    <ul class="cr-list" id="cr-co-list"></ul>
    <div class="hint" id="cr-wait-h"></div>
    <ul class="cr-list" id="cr-wait"></ul>
    <details id="cr-out-d" style="display:none"><summary id="cr-out-s"></summary><ul class="cr-list" id="cr-out"></ul></details>
    <button id="cr-now" type="button" class="secondary">💬 Read the comments now</button>
  </div>

  <div class="section" data-tab="fights">
    <h3>🏆 Ball League</h3>
    <label class="toggle"><input id="lg-on" type="checkbox"> Make every 1v1 duel a league fight</label>
    <label class="toggle"><input id="lg-colours" type="checkbox"> The colour characters (Royal Purple, Cherry Red...) take turns with the brands</label>
    <details class="more"><summary>ℹ️ How it works</summary><div class="hint">The 1v1 duels are one running series of brand fights: Apple VS Samsung, BMW VS Audi, TikTok VS Instagram, PlayStation VS Steam, Nike VS Adidas, with the brands’ logos as the balls. The category changes every fight, each has its own champion, both records are on screen, a close loss gets a rematch and new brands step up. Pick a brand people ask for in the comments and it gets the next fight in its category.</div></details>
    <div class="lg-next" id="lg-next"></div>
    <div class="lg-row"><label for="lg-pick">Next challenger (from the comments):</label>
      <select id="lg-pick"></select></div>
    <div class="ln-wrap"><table class="ln" id="lg-table"></table></div>
    <ul class="ln-notes" id="lg-last"></ul>
  </div>
</div>
</div>
<script>
const $ = (id) => document.getElementById(id);
async function api(path, opts) {
  const r = await fetch(path, opts);
  const out = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(out.detail || `Request failed (${r.status})`);
  return out;
}
const jsonOpts = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }
const TZ = 'Africa/Johannesburg';
const sa = (d, o) => new Date(d).toLocaleString(undefined, { timeZone: TZ, ...o });
const MAKING = ['queued', 'picking', 'rendering'];
const GROUPS = { todo: ['queued', 'picking', 'rendering', 'ready', 'uploading', 'error'], scheduled: ['scheduled'], posted: ['posted'] };
let S = null, tab = 'todo', poll = null, filled = false;
const fmtLabel = (k) => ((S.options.formats || []).find(f => f.key === k) || { label: k }).label;
const slotText = (iso) => sa(iso, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false });
// a posting time more than 3 h ago: the autopilot never posts it any more (_balls_slot_live)
const slotGone = (slot) => Date.now() - new Date(slot + ':00+02:00').getTime() > 3 * 3600 * 1000;
// the page's tabs (Dean, 7 Nov: too much scrolling): one group of sections at a time,
// remembered in the address (#fights) and on this phone
const PTABS = ['videos', 'fights', 'posting', 'packs', 'numbers'];
function showTab(t) {
  if (!PTABS.includes(t)) t = 'videos';
  document.querySelectorAll('.section[data-tab]').forEach(s => s.classList.toggle('off', s.dataset.tab !== t));
  document.querySelectorAll('#ptabs button').forEach(b => b.classList.toggle('on', b.dataset.t === t));
  try { localStorage.setItem('balls-tab', t); } catch (e) {}
  if (location.hash.slice(1) !== t) history.replaceState(null, '', '#' + t);
}
document.querySelectorAll('#ptabs button').forEach(b => b.onclick = () => {
  showTab(b.dataset.t);
  const top = $('igconn').getBoundingClientRect().bottom + window.scrollY;
  if (window.scrollY > top) window.scrollTo({ top });
});
window.addEventListener('hashchange', () => showTab(location.hash.slice(1)));
(() => { let t = location.hash.slice(1); if (!t) { try { t = localStorage.getItem('balls-tab'); } catch (e) {} } showTab(t || 'videos'); })();

async function load() {
  S = await api('/api/balls');
  render();
  clearTimeout(poll);
  if (S.videos.some(v => MAKING.includes(v.status) || (v.instagram || {}).status === 'posting') || (S.learn || {}).running)
    poll = setTimeout(() => load().catch(() => {}), 3000);
}
function fillOptions() {
  if (filled) return;
  filled = true;
  const opt = (sel, v, t) => { const o = el('option', '', t); o.value = v; sel.appendChild(o); };
  opt($('m-format'), '', `📆 Next slot's kind (${fmtLabel(S.autopilot.today)})`);
  for (const f of S.options.formats) opt($('m-format'), f.key, f.label);
  opt($('m-theme'), '', '🔀 Auto');
  for (const t of S.options.themes) opt($('m-theme'), t.key, t.label);
  opt($('m-course'), '', '🔀 Auto');
  for (const c of S.options.courses) opt($('m-course'), c, c);
  opt($('m-jar'), '', '🔀 Auto');
  for (const j of S.options.jars) opt($('m-jar'), j, j);
  $('m-format').dispatchEvent(new Event('change'));
}
function render() {
  fillOptions();
  const conn = $('conn');
  conn.innerHTML = '';
  const ytLinks = () => {
    conn.appendChild(document.createTextNode(' '));
    const r = el('a', '', '🔄 Reconnect'); r.href = '/auth/youtube/login?profile=balls'; r.target = '_blank'; conn.appendChild(r);
    conn.appendChild(document.createTextNode(' · '));
    const d = el('a', '', 'Disconnect'); d.href = '#';
    d.onclick = async (e) => { e.preventDefault(); if (!confirm('Disconnect this YouTube channel?')) return;
      try { await api('/api/youtube/disconnect?profile=balls', { method: 'POST' }); } catch (err) { alert(err.message); } load(); };
    conn.appendChild(d);
  };
  const ch = S.youtube_channel || {};
  if (S.connected && ch.none) {
    conn.className = 'status';
    conn.appendChild(document.createTextNode('⚠️ YouTube is connected to a Google account that has no YouTube channel, so uploads fail. Reconnect and pick the account (or the channel’s brand account) that owns the channel.'));
    ytLinks();
  } else if (S.connected) {
    conn.className = 'status ok';
    conn.appendChild(document.createTextNode(ch.title ? `✅ YouTube connected to “${ch.title}”: videos upload there.` : '✅ The Ball Evolution YouTube channel is connected: videos upload there.'));
    ytLinks();
  }
  else {
    conn.className = 'status';
    conn.appendChild(document.createTextNode('Connect the Ball Evolution channel so the app can upload to it. Sign in with the Google account that owns it (and pick the channel if Google asks). '));
    const a = el('a', '', '🔗 Connect it'); a.href = '/auth/youtube/login?profile=balls'; a.target = '_blank'; conn.appendChild(a);
    conn.appendChild(el('div', 'hint', 'If Google says the app is blocked or not verified, add that Google account as a test user in Google Cloud (OAuth consent screen → Test users), like your other accounts.'));
  }
  renderInstagram();
  const st = S.settings;
  renderAutopilot();
  renderLearn();
  renderCrowd();
  renderLeague();
  renderExtras();
  if (document.activeElement !== $('s-mark')) $('s-mark').value = st.watermark;
  if (document.activeElement !== $('s-desc')) $('s-desc').value = st.description;
  $('s-bed').value = st.bed || 'auto';
  const days = $('days'); days.innerHTML = '';
  const today = new Date();
  for (let i = 0; i < 14; i++) {
    const d = new Date(today.getTime() + i * 86400000);
    const iso = d.toLocaleDateString('en-CA', { timeZone: TZ });
    const n = S.schedule[iso] || 0, want = S.autopilot.slots.length;
    const box = el('div', 'day' + (n >= want ? ' on' : n ? ' half' : ' free'));
    box.appendChild(el('b', '', sa(d, { weekday: 'short' })));
    box.appendChild(document.createTextNode(sa(d, { day: 'numeric', month: 'short' })));
    box.appendChild(el('div', '', n ? `${n >= want ? '✅' : '◐'} ${n}/${want}` : '—'));
    days.appendChild(box);
  }
  const left = Math.max(0, S.uploads_per_day - S.uploads_today);
  $('quota').textContent = (S.next_slot ? `Next free time: ${sa(S.next_slot, { weekday: 'long', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false })}. ` : '')
    + `You can upload ${left} more today (YouTube's upload limit is shared with your other channels; its day starts at 09:00 or 10:00 SA time). The name goes on videos made from now on. Storage used: ${S.storage_mb} MB.`;
  renderVideos();
}
async function saveSettings(body) {
  try { S.settings = await api('/api/balls/settings', jsonOpts('PUT', body)); } catch (e) { alert(e.message); }
  load().catch(() => {});
}
for (const [id, key] of [['s-mark', 'watermark'], ['s-desc', 'description'], ['s-bed', 'bed']])
  $(id).addEventListener('change', () => saveSettings({ [key]: $(id).value }));
for (const id of ['ap-t1', 'ap-t2', 'ap-t3'])
  $(id).addEventListener('change', () => saveSettings({ slots: ['ap-t1', 'ap-t2', 'ap-t3'].map(x => $(x).value).filter(Boolean) }));
$('ap-ig').addEventListener('change', () => saveSettings({ auto_instagram: $('ap-ig').checked }));
$('ap-on').addEventListener('change', () => {
  const on = $('ap-on').checked;
  if (on && !S.connected) { alert('Connect the YouTube channel first (top of this page).'); $('ap-on').checked = false; return; }
  saveSettings({ autopilot: on });
});
const NO_BOUNCE_MUSIC = [];   // every kind plays your songs now (14 Oct)
const SOUND_CHOICES = __SOUND_CHOICES__;
function songPickState() {
  const kind = $('m-format').value || (S && S.autopilot.today), sel = $('m-song');
  const off = NO_BOUNCE_MUSIC.includes(kind);
  sel.disabled = off;
  sel.title = off ? 'This kind plays ball sounds, not a song. Pick Merge or a circle kind to test a song.' : '';
}
$('m-format').addEventListener('change', () => {
  const kind = $('m-format').value || S.autopilot.today;
  for (const e of document.querySelectorAll('.evolve-only')) e.style.display = kind === 'evolve' ? '' : 'none';
  // the duel, the race and the tournament have no pictures: the balls are the contestants
  for (const e of document.querySelectorAll('.pack-pick')) e.style.display = ['duel', 'race', 'tourney', 'royale', 'survivor', 'crowd', 'ringfill', 'sortrace', 'territory', 'mazerace', 'overflow', 'press', 'gears', 'syringe', 'beat', 'strings', 'giant', 'smiles', 'fit'].includes(kind) ? 'none' : '';
  songPickState();
});
function renderAutopilot() {
  const ap = S.autopilot, st = S.settings;
  $('ap-on').checked = ap.on;
  // the drop videos' own times (settings.slots); the comment fights' times are in the Fights tab
  const own = st.slots || ap.slots;
  ['ap-t1', 'ap-t2', 'ap-t3'].forEach((id, i) => {
    if (document.activeElement !== $(id)) $(id).value = own[i] || '';
  });
  $('ap-ig').checked = st.auto_instagram !== false;
  const mix = st.drop !== false
    ? 'Every time that isn’t a comment fight is a drop video: box (“every escape adds 3”), escape and zen take turns, box most often, in two looks that take turns too (yellow sticker stripes and blue comic dots).'
    : S.learn.on ? 'The kinds follow what does well on the channel (🧠 below).' : 'The kinds take turns in a fixed order.';
  $('ap-hint').textContent = ap.on
    ? `It makes the next ${st.ahead_days || 2} days' videos ahead and posts each one to YouTube (public) and Instagram a few minutes after its time. Nothing goes to YouTube before then, so Remake and changes don't use up the day's uploads. ${mix} You can still change titles, delete one (another is made for that time) or post your own.`
    : `Off: you make and post videos yourself. Turned on, it posts one at each time below, every day. ${mix}`;
  const plan = $('ap-plan'); plan.innerHTML = '';
  plan.style.display = ap.on ? '' : 'none';
  const word = { queued: '⏳ waiting to be made', picking: '🧪 being made', rendering: '🎬 being made', ready: '✅ made, uploads soon',
    uploading: '⏳ uploading', scheduled: '📅 scheduled on YouTube', posted: '✅ posted', error: '⚠️ failed' };
  for (const u of ap.upcoming) {
    const row = el('div');
    row.appendChild(el('span', 'when', slotText(u.at)));
    row.appendChild(el('span', 'what', `${fmtLabel(u.format)} · ${u.video ? (word[u.status] || u.status) + (u.title ? ' · ' + u.title : '') : 'planned'}`));
    plan.appendChild(row);
  }
  const warn = $('ap-warn');
  const msgs = [];
  if (ap.on && !S.connected) msgs.push('⚠️ The YouTube channel isn’t connected, so nothing can be uploaded.');
  if (ap.on && !ap.waker) msgs.push('⚠️ The wake-up timer isn’t set up yet (AUTOPILOT_KEY on Railway), so the autopilot only runs while this app is awake.');
  if (ap.on && st.auto_instagram !== false && !(S.instagram || {}).connected) msgs.push('📸 Instagram isn’t connected, so videos go to YouTube only.');
  for (const e of ((ap.last_tick || {}).errors || [])) msgs.push('⚠️ ' + e);
  warn.style.display = msgs.length ? '' : 'none';
  warn.textContent = msgs.join(' ');
}
const LOOK_WORD = { colours: '🎨 colours', flags: '🏳️ flags', teams: '👥 2 VS 2' };
function renderCrowd() {
  const C = S.crowd;
  if (!C) return;
  $('cr-on').checked = C.on;
  ['cr-t1', 'cr-t2', 'cr-t3'].forEach((id, i) => {
    const sel = $(id), want = (C.times || [])[i] || '';
    if (!sel.options.length || ![...sel.options].some(o => o.value === want)) {
      sel.innerHTML = '';
      sel.appendChild(new Option('— none —', ''));
      for (let m = 0; m < 24 * 60; m += 30) {
        const t = String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0');
        sel.appendChild(new Option(t, t));
      }
      if (want && ![...sel.options].some(o => o.value === want)) sel.appendChild(new Option(want, want));
    }
    if (document.activeElement !== sel) sel.value = want;
  });
  const ch = (code) => String.fromCodePoint(parseInt(code, 16));
  const pic = (char, channel) => {
    if (!C.anime || !channel) return el('span', 'ch', ch(char));
    const img = el('img', 'av'); img.src = `/api/balls/crowd/avatar/${channel}.png`; img.alt = ''; return img;
  };
  const st = $('cr-status');
  st.style.display = '';
  if (C.running) { st.className = 'status'; st.textContent = '💬 Reading the comments…'; }
  else if (C.error) { st.className = 'status bad'; st.textContent = '⚠️ ' + C.error; }
  else if (C.fetched_at) {
    st.className = 'status ok';
    st.textContent = `Read ${sa(C.fetched_at * 1000, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false })}: ${C.people} ${C.people === 1 ? 'person has' : 'people have'} commented, ${C.been_in} ${C.been_in === 1 ? 'has' : 'have'} been in a fight` + (C.claude ? '.' : ' (no Claude key: names checked by a word list, no trash-talk lines).');
  } else st.style.display = 'none';
  $('cr-champ').textContent = C.champ ? `👑 Holding the crown: ${ch(C.champ.char)} ${C.champ.name}` : '👑 Nobody holds the crown yet.';
  $('cr-co').checked = C.callouts_on;
  $('cr-an').checked = C.anime;
  $('cr-every').value = String(C.every || 1);
  $('cr-od-today').textContent = (C.every || 1) > 1 ? (C.today ? '· a fight day today' : '· no fight today') : '';
  const cc = C.callout_check;
  const last = cc ? ` Last check ${sa(cc.at * 1000, { weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false })}: ` + (cc.video ? 'made a call-out fight.' : 'no call-outs, so nothing extra posted.') : '';
  $('cr-co-h').textContent = !C.callouts_on ? 'Off: “me vs” comments are just comments.' :
    (C.callout_at ? `Every day at ${C.callout_at} the app reads the comments again. A call-out there is made and posted right away (one an evening, oldest first); with none, nothing extra posts and the 15:00 fight stays king of the hill.` : C.on ? 'Every comment fight takes the oldest call-out first; with none waiting, the champion defends the crown.' : 'Needs the comment fights on.') + (C.callout_at ? last : '') +
    (C.callouts.length ? ` Waiting (${C.callouts.length}):` : '');
  const cl = $('cr-co-list'); cl.innerHTML = '';
  for (const c of C.callouts) {
    const li = el('li');
    li.appendChild(pic(c.by_char, c.by_ch)); li.appendChild(el('span', 'ch', '⚔️')); li.appendChild(pic(c.vs_char, c.vs_ch));
    const who = el('div', 'who');
    who.appendChild(el('div', 'nm', `${c.by} VS ${c.vs}`));
    who.appendChild(el('div', 'tx', `“${c.text}”`));
    li.appendChild(who);
    cl.appendChild(li);
  }
  $('cr-wait-h').textContent = C.waiting_n ? `Waiting for their first fight (${C.waiting_n}), oldest first:` : 'Nobody new is waiting: the next fight fills up with people who were in before, then bots.';
  const row = (p, label, blocked) => {
    const li = el('li');
    li.appendChild(pic(p.char, p.channel));
    const who = el('div', 'who');
    who.appendChild(el('div', 'nm', p.name));
    who.appendChild(el('div', 'tx', p.quote ? `Trash talk: “${p.quote}”` : (p.text || '')));
    li.appendChild(who);
    const b = el('button', 'secondary', label);
    b.onclick = async () => {
      b.disabled = true;
      try { S = await api('/api/balls/crowd/block', jsonOpts('POST', { channel: p.channel, blocked })); render(); }
      catch (e) { alert(e.message); b.disabled = false; }
    };
    li.appendChild(b);
    return li;
  };
  const wl = $('cr-wait'); wl.innerHTML = '';
  for (const p of C.waiting) wl.appendChild(row(p, 'Take out', true));
  const out = [...C.blocked.map(p => ({ ...p, by: 'you' })), ...C.left_out.filter(p => !C.blocked.some(b => b.channel === p.channel))];
  $('cr-out-d').style.display = out.length ? '' : 'none';
  $('cr-out-s').textContent = `Left out (${out.length}): taken out by you, asked to be removed, or a name that isn’t OK to show`;
  const ol = $('cr-out'); ol.innerHTML = '';
  for (const p of out) ol.appendChild(p.by === 'you' ? row(p, 'Let back in', false) : (() => { const li = el('li'); li.appendChild(el('span', 'ch', ch(p.char))); const who = el('div', 'who'); who.appendChild(el('div', 'nm', p.name)); who.appendChild(el('div', 'tx', p.text || '')); li.appendChild(who); return li; })());
}
$('cr-on').addEventListener('change', () => saveSettings({ crowd: $('cr-on').checked }));
for (const id of ['cr-t1', 'cr-t2', 'cr-t3'])
  $(id).addEventListener('change', () => saveSettings({ crowd_slots: ['cr-t1', 'cr-t2', 'cr-t3'].map(x => $(x).value).filter(Boolean) }));
$('cr-co').addEventListener('change', () => saveSettings({ crowd_callouts: $('cr-co').checked }));
$('cr-an').addEventListener('change', () => saveSettings({ crowd_anime: $('cr-an').checked }));
$('cr-every').addEventListener('change', () => saveSettings({ crowd_every: +$('cr-every').value }));
$('cr-now').onclick = async () => {
  const b = $('cr-now'); b.disabled = true;
  try { S = await api('/api/balls/crowd/refresh', { method: 'POST' }); render(); setTimeout(() => load().catch(() => {}), 4000); }
  catch (e) { alert(e.message); }
  b.disabled = false;
};

function renderExtras() {
  const X = S.extras;
  if (!X) return;
  $('cp-on').checked = X.compilation.on;
  const last = $('cp-last'); last.innerHTML = '';
  if (X.compilation.running) last.appendChild(el('li', '', '⏳ Making this week’s compilation...'));
  for (const c of X.compilation.last) {
    const li = el('li');
    if (c.status === 'posted') {
      const a = el('a', '', `${c.week}: ${c.videos} videos, ${Math.round(c.seconds / 60)} min`); a.href = c.url; a.target = '_blank';
      li.append('✅ ', a);
    } else if (c.status === 'error') li.textContent = `⚠️ ${c.week}: ${c.error}`;
    else li.textContent = `⏳ ${c.week}: being made`;
    last.appendChild(li);
  }
  $('cp-now').disabled = X.compilation.running;
  $('pl-hint').textContent = X.playlists.on
    ? '📂 Every upload goes into its series’ playlist (fill-up boxes, Ball League, comment fights, spike rings, the rest).'
    : '📂 Playlists per series are off: press 🔄 Reconnect at the top of the page once and allow “manage your YouTube account”, which playlists need.';
  const pl = $('pl-lists'); pl.innerHTML = '';
  for (const p of X.playlists.lists) {
    const li = el('li'), a = el('a', '', p.name); a.href = p.url; a.target = '_blank'; li.appendChild(a); pl.appendChild(li);
  }
}
$('cp-on').addEventListener('change', () => saveSettings({ compilation: $('cp-on').checked }));
$('cp-now').onclick = async () => {
  const b = $('cp-now'); b.disabled = true;
  try {
    const r = await fetch('/api/balls/compilation', { method: 'POST' });
    const d = await r.json();
    if (!r.ok) throw new Error(d.detail || 'Failed');
    S = d; render();
  } catch (e) { alert(e.message); }
  b.disabled = false;
};

function renderLeague() {
  const G = S.league;
  if (!G) return;
  $('lg-on').checked = G.on;
  $('lg-colours').checked = G.colours_on;
  const dot = (name) => {
    const r = G.table.find(x => x.name === name);
    const d = el('span', 'lg-dot'); d.style.background = r ? r.col : '#888'; return d;
  };
  const nx = $('lg-next'); nx.innerHTML = '';
  nx.append(`Next fight (#${G.fights + 1}, ${G.next.cat ? G.next.cat + ', ' : ''}${G.next.tag.toLowerCase()}): `, dot(G.next.names[0]), G.next.names[0], ' VS ', dot(G.next.names[1]), G.next.names[1]);
  const sel = $('lg-pick'); sel.innerHTML = '';
  sel.appendChild(new Option('Auto (rematch / new challenger)', ''));
  for (const c of G.colours) sel.appendChild(new Option(c, c));
  sel.value = G.pick || '';
  const t = $('lg-table'); t.innerHTML = '';
  const played = G.table.filter(r => r.w || r.l);
  t.style.display = played.length ? '' : 'none';
  if (played.length) {
    const head = el('tr');
    for (const h of ['Ball', 'Won', 'Lost']) head.appendChild(el('th', '', h));
    t.appendChild(head);
    for (const r of played) {
      const row = el('tr'), td = el('td');
      td.append(dot(r.name), (r.champ ? '👑 ' : '') + r.name + (r.streak >= 2 ? ` (${r.streak} in a row)` : ''));
      row.appendChild(td);
      row.appendChild(el('td', '', String(r.w)));
      row.appendChild(el('td', '', String(r.l)));
      t.appendChild(row);
    }
  }
  const last = $('lg-last'); last.innerHTML = '';
  for (const f of G.last) last.appendChild(el('li', '', `#${f.no}: ${f.names[0]} VS ${f.names[1]} — ${f.winner} won`));
}
$('lg-on').addEventListener('change', () => saveSettings({ league: $('lg-on').checked }));
$('lg-colours').addEventListener('change', () => saveSettings({ league_colours: $('lg-colours').checked }));
$('lg-pick').addEventListener('change', () => saveSettings({ league_next: $('lg-pick').value }));

function renderLearn() {
  const L = S.learn;
  $('ln-on').checked = L.on;
  $('ln-hint').textContent = L.on
    ? 'Once a day it reads the channel’s YouTube numbers (views, how many keep watching instead of swiping away, likes) for every video at least 5 days old, adds them up per kind, and ' + (L.claude ? 'Claude' : 'a formula') + ' sets the mix for the next videos: more of what does well. Every kind keeps at least 2% so it still gets tried, none goes over 34%, and new kinds still go first.'
    : 'Off: the autopilot’s kinds take turns in a fixed order.';
  if (S.settings.drop !== false) $('ln-hint').textContent += ' Right now the autopilot posts drop videos (box, escape, zen) and comment fights, so the mix is only shown here.';
  const st = $('ln-status');
  st.style.display = '';
  if (L.running) { st.className = 'status'; st.textContent = '🧠 Reading the channel’s numbers…'; }
  else if (L.error) { st.className = 'status bad'; st.textContent = '⚠️ ' + L.error; }
  else if (L.at) {
    st.className = 'status ok';
    st.textContent = `Learned ${sa(L.at * 1000, { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false })} from ${L.videos} videos`
      + (L.source === 'claude' ? ', mix set by Claude.' : ', mix set by a formula (Claude didn’t answer).');
  } else st.style.display = 'none';
  $('ln-report').style.display = L.report ? '' : 'none';
  const notes = $('ln-notes'); notes.innerHTML = '';
  for (const n of L.notes) notes.appendChild(el('li', '', n));
  const t = $('ln-table'); t.innerHTML = '';
  const fmts = [...new Set([...Object.keys(L.weights), ...Object.keys(L.kinds).map(k => k.split(':')[0])])];
  t.style.display = fmts.length ? '' : 'none';
  if (!fmts.length) return;
  const head = el('tr');
  for (const h of ['Kind', 'Next videos', 'Videos', 'Middle views', 'Kept watching', 'Likes / 100']) head.appendChild(el('th', '', h));
  t.appendChild(head);
  const pct = (v) => (v === undefined || v === null) ? '—' : `${v}%`;
  const nums = (row, r) => {
    for (const v of r ? [r.videos, r.median_views.toLocaleString(), pct(r.stayed_pct), r.likes_per_100] : ['0', '—', '—', '—'])
      row.appendChild(el('td', '', String(v)));
  };
  fmts.sort((a, b) => (L.weights[b] || 0) - (L.weights[a] || 0));
  for (const f of fmts) {
    const looks = [...new Set([...Object.keys(L.kinds).filter(k => k.startsWith(f + ':')),
      ...Object.keys((L.looks || {})[f] || {}).map(lk => `${f}:${lk}`)])].sort();
    const r = L.kinds[f];
    const row = el('tr', r || looks.length ? '' : 'none');
    row.appendChild(el('td', '', fmtLabel(f)));
    row.appendChild(el('td', 'share', L.weights[f] ? `${L.weights[f]}%` : '—'));
    if (looks.length) for (let i = 0; i < 4; i++) row.appendChild(el('td'));
    else nums(row, r);
    t.appendChild(row);
    for (const k of looks) {
      const lk = k.split(':')[1], sub = el('tr', 'sub');
      sub.appendChild(el('td', '', LOOK_WORD[lk] || lk));
      const share = ((L.looks || {})[f] || {})[lk];
      sub.appendChild(el('td', '', share ? `${share}% of them` : ''));
      nums(sub, L.kinds[k]);
      t.appendChild(sub);
    }
  }
  if (L.channel) {
    const row = el('tr');
    row.appendChild(el('td', '', 'Whole channel'));
    row.appendChild(el('td'));
    nums(row, L.channel);
    t.appendChild(row);
  }
}
$('ln-on').addEventListener('change', () => saveSettings({ learn: $('ln-on').checked }));
$('ln-now').onclick = async () => {
  const b = $('ln-now'); b.disabled = true;
  try { S = await api('/api/balls/learn', { method: 'POST' }); render(); setTimeout(() => load().catch(() => {}), 3000); }
  catch (e) { alert(e.message); }
  b.disabled = false;
};
$('remake').onclick = async () => {
  if (!confirm('Make every video that isn’t public yet again, with the newest look? Ones already scheduled on YouTube stay there until you delete them in YouTube Studio (the page lists them).')) return;
  const b = $('remake'); b.disabled = true;
  try {
    const out = await api('/api/balls/remake-upcoming', { method: 'POST' });
    showRemake(out.remake);
    await load();
  } catch (e) { alert(e.message); }
  b.disabled = false;
};
function showRemake(r) {
  const box = $('remake-out'); box.innerHTML = ''; box.style.display = '';
  const line = (t) => box.appendChild(el('div', '', t));
  if (r.remade) line(`♻️ ${r.remade} being made again with the newest look.`);
  if (r.replaced) line(`🗑 ${r.replaced} you deleted on YouTube: new ones are being made for their times.`);
  if (r.unchecked) line('⚠️ Couldn’t check YouTube just now. Try again in a minute.');
  if (r.past) line(`🕰 ${r.past} left as they are: their posting time has already passed, so the autopilot won’t post them. Post, schedule or delete those yourself.`);
  if (r.on_youtube.length) {
    line(`📅 ${r.on_youtube.length} already scheduled on YouTube. This app can upload but not delete there, so open each one, delete it (⋮ menu → Delete forever), then press the button again: a new one is made for the same time.`);
    for (const v of r.on_youtube) {
      const a = el('a', '', `${v.at ? slotText(v.at) : ''} · ${v.title || 'video'}${v.hidden ? ' (removed from this list, still on YouTube)' : ''} ↗`);
      a.href = v.studio; a.target = '_blank'; a.rel = 'noopener';
      box.appendChild(el('div')).appendChild(a);
    }
  }
  if (!box.childNodes.length) line('Nothing to remake: no video is waiting to be posted.');
}
$('make').onclick = async () => {
  const b = $('make'); b.disabled = true;
  try {
    const ev = !$('m-format').value ? S.autopilot.today === 'evolve' : $('m-format').value === 'evolve';
    await api('/api/balls/make', jsonOpts('POST', { format: $('m-format').value || null, theme: $('m-theme').value || null,
      course: ev ? $('m-course').value || null : null, jar: ev ? $('m-jar').value || null : null,
      pack: $('m-pack').value || null, song: $('m-song').value || null, count: parseInt($('m-count').value, 10) }));
    tab = 'todo';
    await load();
  } catch (e) { alert(e.message); }
  b.disabled = false;
};
document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') load().catch(() => {}); });

function renderInstagram() {
  const box = $('igconn'), ig = S.instagram || {};
  box.innerHTML = '';
  if (ig.connected) {
    box.className = 'status ok';
    box.appendChild(document.createTextNode(`📸 Instagram connected${ig.username ? ' (@' + ig.username + ')' : ''}: videos can be posted there as Reels. `));
    const d = el('a', '', 'Disconnect'); d.href = '#';
    d.onclick = async (e) => { e.preventDefault(); if (!confirm('Disconnect Instagram?')) return;
      try { await api('/api/instagram/disconnect?account=balls', { method: 'POST' }); } catch (err) { alert(err.message); } load(); };
    box.appendChild(d);
  } else if (!ig.configured) {
    box.className = 'status';
    box.textContent = '📸 Instagram isn’t set up yet: add INSTAGRAM_APP_ID and INSTAGRAM_APP_SECRET on Railway (see the setup steps), then a Connect button shows here.';
  } else {
    box.className = 'status';
    box.appendChild(document.createTextNode(ig.expired ? '📸 The Instagram connection expired (it lasts 60 days unless used). ' : '📸 Connect the channel’s Instagram (a professional account) to post videos there as Reels. '));
    const a = el('a', '', '🔗 Connect Instagram'); a.href = '/auth/instagram/login?account=balls'; a.target = '_blank'; box.appendChild(a);
  }
}
function renderVideos() {
  const tabs = $('tabs'); tabs.innerHTML = '';
  for (const [k, label] of [['todo', 'To post'], ['scheduled', 'Scheduled'], ['posted', 'Posted']]) {
    const n = S.videos.filter(v => GROUPS[k].includes(v.status)).length;
    const b = el('button', 'secondary' + (tab === k ? ' on' : ''), `${label} (${n})`); b.type = 'button';
    b.onclick = () => { tab = k; renderVideos(); };
    tabs.appendChild(b);
  }
  const ready = S.videos.filter(v => v.status === 'ready');
  const left = Math.max(0, S.uploads_per_day - S.uploads_today);
  const n = Math.min(ready.length, left);
  const sb = $('sched-all');
  sb.style.display = tab === 'todo' && ready.length > 1 && S.connected ? 'inline-block' : 'none';
  sb.textContent = `📅 Schedule ${n} ready video${n === 1 ? '' : 's'} (next free times)`;
  sb.disabled = !n;
  const box = $('videos'); box.innerHTML = '';
  const list = S.videos.filter(v => GROUPS[tab].includes(v.status));
  if (tab !== 'todo') list.sort((a, b) => ((a.youtube || {}).publish_at_ts || 0) - ((b.youtube || {}).publish_at_ts || 0));
  if (!list.length) box.appendChild(el('div', 'hint', tab === 'todo' ? 'Nothing here yet. Tap 🎬 Make above.' : 'Nothing yet.'));
  for (const v of list) box.appendChild(card(v));
}
function card(v) {
  const c = el('div', 'vcard');
  const making = MAKING.includes(v.status), onYT = ['scheduled', 'posted'].includes(v.status);
  const vid = el('div', 'vid');
  if (v.has_video) {
    const p = el('video'); p.controls = true; p.playsInline = true; p.preload = 'metadata';
    p.src = `/api/balls/videos/${v.id}/video?t=${v.made_at || v.created_at}`;
    vid.appendChild(p);
  } else {
    vid.appendChild(el('div', 'ph', making ? '⏳' : v.status === 'error' ? '⚠️' : '🫧'));
  }
  c.appendChild(vid);
  const f = el('div', 'form');
  const save = async (body) => { try { await api('/api/balls/videos/' + v.id, jsonOpts('PUT', body)); } catch (e) { alert(e.message); } load(); };
  if (v.status === 'ready' || onYT || v.status === 'uploading') {
    f.appendChild(el('label', '', 'YouTube title'));
    const t = el('input'); t.maxLength = 100; t.value = v.title || ''; t.disabled = onYT || v.status === 'uploading';
    t.onchange = () => save({ title: t.value }); f.appendChild(t);
    if (!onYT) {
      const det = el('details'); det.appendChild(el('summary', '', 'Description'));
      const ds = el('textarea'); ds.rows = 4; ds.value = v.description || '';
      ds.onchange = () => save({ description: ds.value }); det.appendChild(ds); f.appendChild(det);
    }
  }
  if (v.chips) {
    const ch = el('div', 'chips');
    for (const x of v.chips) ch.appendChild(el('span', 'chip', x));
    if (v.seconds) ch.appendChild(el('span', 'chip', `${Math.round(v.seconds)} s`));
    f.appendChild(ch);
  }
  const yt = v.youtube || {};
  let msg;
  if (v.status === 'queued') msg = ['wait', '⏳ Waiting its turn…'];
  else if (v.status === 'picking') msg = ['wait', `🧪 Testing runs for one that reaches the end at a good pace… (${v.tried || 0} tried)`];
  else if (v.status === 'rendering' && v.checking) msg = ['wait', '👀 Claude is checking the ending…'];
  else if (v.status === 'rendering') msg = ['wait', `🎬 Making the video… ${Math.round((v.progress || 0) * 100)}%`];
  else if (v.status === 'uploading') msg = ['wait', '⏳ Uploading…'];
  else if (v.status === 'ready' && (v.options || {}).slot && S.autopilot.on && slotGone((v.options || {}).slot)) msg = ['ok', `✅ Ready. Its posting time (${slotText((v.options || {}).slot + ':00+02:00')}) has passed, so the autopilot won't post it. Post it now, schedule it, or delete it.`];
  else if (v.status === 'ready' && (v.options || {}).slot && S.autopilot.on) msg = ['ok', `✅ Ready. 🤖 The autopilot uploads it for ${slotText((v.options || {}).slot + ':00+02:00')}.`];
  else if (v.status === 'ready') msg = ['ok', `✅ Ready. Schedule it for ${S.next_slot ? slotText(S.next_slot) : 'the next free time'}.`];
  else if (v.status === 'scheduled') msg = ['ok', `📅 Goes public ${sa(yt.publish_at, { weekday: 'long', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false })}.`];
  else if (v.status === 'posted') msg = ['ok', '✅ Posted.'];
  else msg = ['bad', '⚠️ ' + (v.error || 'Something went wrong.')];
  const sl = el('div', 'st ' + msg[0], msg[1]);
  if (yt.url) { sl.appendChild(document.createTextNode(' ')); const a = el('a', '', 'Open on YouTube'); a.href = yt.url; a.target = '_blank'; sl.appendChild(a); }
  f.appendChild(sl);
  const rv = v.review, past = v.reviews || [], sent = t => (t && !/[.!?]$/.test(t) ? t + '.' : t);
  if (making && past.length) {
    const last = past[past.length - 1];
    f.appendChild(el('div', 'st wait', `👀 Claude said no to the last try${last.notes ? ': ' + sent(last.notes) : '.'} Making it again${last.problem === 'pictures' ? ' with other pictures' : ''}.`));
  } else if (rv && !making && v.status !== 'error') {
    f.appendChild(el('div', 'st ' + (rv.ok ? 'ok' : 'bad'), rv.ok ? '👀 Claude checked the ending: looks good.' : `⚠️ Claude's check: ${sent(rv.notes) || 'something looks off.'} Watch it before it posts.`));
  }
  const ig = v.instagram || {};
  if (ig.status) {
    const im = ig.status === 'posting' ? ['wait', '📸 Posting to Instagram… (Instagram takes a minute or two)']
      : ig.status === 'posted' ? ['ok', '📸 On Instagram.'] : ['bad', '📸 Instagram: ' + (ig.error || 'failed')];
    const il = el('div', 'st ' + im[0], im[1]);
    if (ig.permalink) { il.appendChild(document.createTextNode(' ')); const a = el('a', '', 'Open on Instagram'); a.href = ig.permalink; a.target = '_blank'; il.appendChild(a); }
    f.appendChild(il);
  }
  if (making) {
    const bar = el('div', 'bar'), fill = el('div');
    fill.style.width = (v.status === 'rendering' ? Math.round((v.progress || 0) * 100) : v.status === 'picking' ? 3 : 0) + '%';
    bar.appendChild(fill); f.appendChild(bar);
  }
  const acts = el('div', 'actions');
  const btn = (label, cls, fn, dis) => { const b = el('button', cls, label); b.type = 'button'; b.disabled = !!dis; b.onclick = fn; acts.appendChild(b); return b; };
  if (v.status === 'ready') {
    btn('📅 Schedule', '', () => schedule(v, false), !S.connected);
    if ((S.instagram || {}).connected && !ig.status)
      btn('🚀 Post now to YouTube + Instagram', 'secondary', async () => {
        if (!confirm('Post it publicly on YouTube and Instagram right now?')) return;
        try { await api(`/api/balls/videos/${v.id}/post-both`, { method: 'POST' }); } catch (e) { alert(e.message); }
        load();
      }, !S.connected);
    else btn('🚀 Post now', 'secondary', () => { if (confirm('Post it publicly right now instead of on its day?')) schedule(v, true); }, !S.connected);
  }
  if (v.status === 'error') btn('↻ Try again', '', async () => { try { await api(`/api/balls/videos/${v.id}/retry`, { method: 'POST' }); } catch (e) { alert(e.message); } load(); });
  if (v.has_video && !making && (S.instagram || {}).connected && !['posting', 'posted'].includes(ig.status))
    btn(ig.status === 'error' ? '📸 Try Instagram again' : '📸 Post to Instagram', 'secondary', async () => {
      if (!confirm('Post this to Instagram as a Reel now?')) return;
      try { await api(`/api/balls/videos/${v.id}/instagram`, { method: 'POST' }); } catch (e) { alert(e.message); }
      load();
    });
  if (v.has_video) btn('⬇ Download', 'secondary', () => { location.href = `/api/balls/videos/${v.id}/video?download=true`; });
  const del = btn(making ? '✖ Cancel' : '🗑 Delete', 'danger-link', async () => {
    if (!confirm(onYT ? 'Remove it from this list? It stays on YouTube and still posts at its time. To replace it, delete it in YouTube Studio, then press ♻️ Remake upcoming: a new one is made for that time.' : making ? 'Stop making this one?' : 'Delete this video?')) return;
    try { await api('/api/balls/videos/' + v.id, { method: 'DELETE' }); } catch (e) { alert(e.message); }
    load();
  }, v.status === 'uploading');
  del.style.marginLeft = 'auto';
  f.appendChild(acts);
  c.appendChild(f);
  return c;
}
async function schedule(v, now) {
  try { await api(`/api/balls/videos/${v.id}/schedule`, jsonOpts('POST', { now })); }
  catch (e) { alert(e.message); }
  load();
}
$('sched-all').onclick = async () => {
  const b = $('sched-all'); b.disabled = true;
  const left = Math.max(0, S.uploads_per_day - S.uploads_today);
  const ready = S.videos.filter(v => v.status === 'ready').reverse().slice(0, left);
  for (const v of ready) {
    b.textContent = '⏳ Uploading “' + (v.title || 'video') + '”…';
    try { await api(`/api/balls/videos/${v.id}/schedule`, jsonOpts('POST', { now: false })); }
    catch (e) { alert(e.message); break; }
  }
  load();
};
const params = new URLSearchParams(location.search);
if (params.has('instagram_error')) alert('Connecting Instagram didn’t work: ' + params.get('instagram_error'));
if (params.has('youtube_connected') || params.has('instagram_connected') || params.has('instagram_error')) history.replaceState(null, '', '/ball-evolution');
// ---- picture packs ----
let PK = { packs: [], giphy: false }, upl = [];
async function loadPacks() { PK = await api('/api/balls/packs'); renderPacks(); }
function renderPacks() {
  const sel = $('m-pack'), cur = sel.value;
  sel.innerHTML = '';
  const opt = (v, t) => { const o = el('option', '', t); o.value = v; sel.appendChild(o); };
  opt('auto', '🔀 Auto: next unused pack, else a new cursed one');
  opt('emoji', '😀 Emoji, no pictures');
  for (const p of PK.packs) if (!p.flagged) opt(p.id, `🖼 ${p.title}${p.used_by ? ' (used)' : ''}`);
  sel.value = [...sel.options].some(o => o.value === cur) ? cur : 'auto';
  $('pk-auto').disabled = !PK.photos;
  $('pk-auto').title = PK.photos ? '' : 'Add ANTHROPIC_API_KEY on Railway first';
  const box = $('pk-packs');
  box.innerHTML = '';
  if (!PK.packs.length) box.appendChild(el('div', 'hint', 'No packs yet.'));
  for (const p of PK.packs) {
    const row = el('div', 'pk'), head = el('div', 'pk-head');
    head.appendChild(el('b', '', p.title));
    head.appendChild(el('span', 'pk-tag', (p.source === 'giphy' ? 'GIPHY' : p.source === 'starter' ? 'starter' : p.source === 'cursed' ? 'made by the app' : p.source === 'photo' ? 'free photo' : 'yours') + (p.flagged ? ' · 👀 Claude said no: ' + p.flagged : p.used_by ? ' · used' : ' · not used yet')));
    const del = el('button', 'danger-link', '🗑');
    del.type = 'button';
    del.onclick = async () => {
      if (!confirm('Delete this pack?')) return;
      try { PK = await api('/api/balls/packs/' + p.id, { method: 'DELETE' }); renderPacks(); } catch (e) { alert(e.message); }
    };
    head.appendChild(del);
    row.appendChild(head);
    const strip = el('div', 'pk-strip');
    p.items.forEach((it, i) => {
      const f = el('figure'), im = el('img');
      im.src = it.url; im.alt = it.name; im.loading = 'lazy';
      f.appendChild(im);
      f.appendChild(el('figcaption', '', (i === p.items.length - 1 ? '👑 ' : '') + it.name));
      strip.appendChild(f);
    });
    row.appendChild(strip);
    box.appendChild(row);
  }
}
// pictures are shrunk in the browser (max 512 px; PNG keeps see-through backgrounds)
function shrink(file) {
  return new Promise((ok, bad) => {
    const url = URL.createObjectURL(file), im = new Image();
    im.onload = () => {
      const k = Math.min(1, 512 / Math.max(im.width, im.height));
      const c = document.createElement('canvas');
      c.width = Math.max(1, Math.round(im.width * k)); c.height = Math.max(1, Math.round(im.height * k));
      c.getContext('2d').drawImage(im, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      ok(c.toDataURL('image/png'));
    };
    im.onerror = () => { URL.revokeObjectURL(url); bad(new Error(file.name + ' is not a picture the browser can open.')); };
    im.src = url;
  });
}
function renderUpl() {
  const box = $('pk-list');
  box.innerHTML = '';
  upl.forEach((u, i) => {
    const row = el('div', 'pk-up'), im = el('img'), name = el('input');
    im.src = u.data; im.alt = '';
    name.value = u.name; name.maxLength = 30; name.placeholder = `Level ${i + 1}`;
    name.oninput = () => { u.name = name.value; };
    row.appendChild(el('span', 'pk-tag', i === upl.length - 1 ? '👑' : String(i + 1)));
    row.appendChild(im); row.appendChild(name);
    const b = (t, fn, dis) => { const x = el('button', 'secondary', t); x.type = 'button'; x.disabled = !!dis; x.onclick = fn; row.appendChild(x); };
    b('↑', () => { [upl[i - 1], upl[i]] = [upl[i], upl[i - 1]]; renderUpl(); }, i === 0);
    b('↓', () => { [upl[i + 1], upl[i]] = [upl[i], upl[i + 1]]; renderUpl(); }, i === upl.length - 1);
    b('✕', () => { upl.splice(i, 1); renderUpl(); });
    box.appendChild(row);
  });
  $('pk-save').disabled = upl.length < 6 || upl.length > 9;
  $('pk-save').textContent = upl.length < 6 ? `💾 Save pack (${upl.length} of at least 6)` : '💾 Save pack';
}
$('pk-new').onclick = () => { const f = $('pk-form'); f.style.display = f.style.display === 'none' ? '' : 'none'; renderUpl(); };
$('pk-files').onchange = async () => {
  try {
    for (const f of $('pk-files').files) {
      if (upl.length >= 9) break;
      upl.push({ name: f.name.replace(/[.][^.]+$/, '').replace(/[_-]+/g, ' ').slice(0, 30), data: await shrink(f) });
    }
  } catch (e) { alert(e.message); }
  $('pk-files').value = '';
  renderUpl();
};
$('pk-save').onclick = async () => {
  const b = $('pk-save'); b.disabled = true; b.textContent = '💾 Saving…';
  try {
    await api('/api/balls/packs', jsonOpts('POST', { title: $('pk-title').value, items: upl.map(u => ({ name: u.name, data: u.data })) }));
    upl = []; $('pk-title').value = ''; $('pk-form').style.display = 'none';
    await loadPacks();
  } catch (e) { alert(e.message); }
  renderUpl();
};
$('pk-auto').onclick = async () => {
  const b = $('pk-auto'); b.disabled = true; b.textContent = '📷 Finding a photo… (about a minute)';
  try { await api('/api/balls/packs/auto', { method: 'POST' }); await loadPacks(); } catch (e) { alert(e.message); }
  b.textContent = '📷 Make a photo pack now'; b.disabled = !PK.photos;
};

// ---- songs for the bounces ----
let SG = { songs: [] };
async function loadSongs() { SG = await api('/api/balls/music'); renderTracks(); }
function renderTracks() {
  const box = $('tracks'); box.innerHTML = '';
  if (!SG.songs.length) box.appendChild(el('div', 'hint', 'No songs yet: the bounces play a piano tune.'));
  for (const t of SG.songs) {
    const r = el('div', 'track');
    const nm = el('input', 'nm'); nm.value = t.name; nm.onchange = () => editSong(t.id, { name: nm.value });
    const dp = el('input', 'dp'); dp.type = 'number'; dp.step = '0.1'; dp.min = '0'; dp.value = t.start ?? t.start_auto ?? 0; dp.title = 'Start at (seconds)';
    dp.onchange = () => editSong(t.id, { start: parseFloat(dp.value) || 0 });
    const pl = el('button', 'secondary', '▶'); pl.type = 'button'; pl.title = 'Play from the start second';
    pl.onclick = () => { const a = $('player'); if (!a.paused && a.dataset.t === t.id) { a.pause(); return; } a.src = `/api/balls/music/${t.id}/audio`; a.dataset.t = t.id; a.currentTime = parseFloat(dp.value) || 0; a.play(); };
    const cr = el('input', 'cr'); cr.placeholder = 'Credit (paste from the song’s page, if it asks for one)'; cr.value = t.credit || '';
    cr.onchange = () => editSong(t.id, { credit: cr.value });
    const del = el('button', 'danger-link', 'Remove'); del.type = 'button';
    del.onclick = async () => { if (confirm(`Remove “${t.name}”?`)) { try { SG = await api('/api/balls/music/' + t.id, { method: 'DELETE' }); renderTracks(); } catch (e) { alert(e.message); } } };
    r.appendChild(nm); r.appendChild(el('span', 'hint', 'start at (s)')); r.appendChild(dp); r.appendChild(pl); r.appendChild(cr); r.appendChild(del);
    if (t.uses) r.appendChild(el('span', 'hint', `used in ${t.uses} video${t.uses === 1 ? '' : 's'}`));
    box.appendChild(r);
  }
  // the Make box's song choice (to test one song)
  const sel = $('m-song'), cur = sel.value;
  sel.innerHTML = '';
  const opt = (v, t) => { const o = el('option', '', t); o.value = v; sel.appendChild(o); };
  opt('auto', SG.songs.length ? '🔀 Auto: your songs on 🔴 Ball grows, ball + cursed sounds on the rest' : '🔊 Auto (no songs yet)');
  for (const t of SG.songs) opt(t.id, `🎵 ${t.name}`);
  opt('none', '🔊 No song: ball + cursed sounds');
  // a meme sound by hand (deeper as it fills up) on the meow kinds, Escape and Merge
  for (const [k, label] of SOUND_CHOICES) opt('sfx:' + k, `${label}: on every bounce`);
  sel.value = [...sel.options].some(o => o.value === cur) ? cur : 'auto';
  if (typeof S !== 'undefined' && S) songPickState();
}
async function editSong(id, body) { try { SG = await api('/api/balls/music/' + id, jsonOpts('PUT', body)); renderTracks(); } catch (e) { alert(e.message); } }
$('add-music').onclick = () => $('music-files').click();
$('music-files').onchange = async () => {
  const files = [...$('music-files').files]; $('music-files').value = '';
  const up = $('music-up'); up.style.display = '';
  for (const [i, f] of files.entries()) {
    up.textContent = `Uploading ${f.name} (${i + 1} of ${files.length})… stay on this page.`;
    try { SG = await api('/api/balls/music', { method: 'POST', headers: { 'Content-Type': f.type || 'application/octet-stream', 'X-Filename': f.name }, body: f }); renderTracks(); }
    catch (e) { alert(`${f.name}: ${e.message}`); }
  }
  up.style.display = 'none';
};

load().catch(e => alert(e.message));
loadPacks().catch(() => {});
loadSongs().catch(() => {});
</script>
</body>
</html>
""".replace("__CSS__", _SIMPLE_PAGE_CSS)



EARTH_HTML = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>clipper — Ranked Earth</title>
<style>
__CSS__
  .vid { border: 1px solid var(--border); border-radius: 12px; padding: 12px; margin-top: 10px; }
  .vid video { width: 100%; max-width: 240px; border-radius: 10px; display: block; margin-top: 8px; background: #000; }
  .vid .meta { font-size: 0.82rem; color: var(--muted); margin-top: 4px; line-height: 1.5; }
  .chip { display: inline-block; font-size: 0.74rem; font-weight: 700; padding: 2px 8px; border-radius: 999px;
    border: 1px solid var(--border); margin-right: 4px; }
  .chip.ok { color: var(--ok); border-color: var(--ok); }
  .chip.warn { color: var(--warn); border-color: var(--warn); }
  .bar { height: 6px; background: var(--bg); border-radius: 3px; overflow: hidden; margin-top: 8px; }
  .bar > div { height: 100%; background: linear-gradient(90deg, var(--accent), var(--accent2)); width: 0; }
  .row2 { display: flex; gap: 10px; flex-wrap: wrap; } .row2 > div { flex: 1 1 160px; }
</style>
</head>
<body>
<div class="page">
__NAV_LINKS__
<div class="card">
  <div class="brand"><span class="logo">🌍</span><h1>Ranked Earth</h1></div>
  <p class="subtitle">One "every country ranked" map Short a day, from World Bank data.</p>

  <div class="section" style="margin-top:0;border:0;padding-top:0">
    <h3>YouTube</h3>
    <div id="conn" class="status">Loading…</div>
    <h3 style="margin-top:14px">Instagram</h3>
    <div id="igconn" class="status">Loading…</div>
  </div>

  <div class="section">
    <h3>Autopilot</h3>
    <label class="tick"><input type="checkbox" id="auto"> <span>Post one map a day by itself</span></label>
    <label class="tick"><input type="checkbox" id="autoig"> <span>Also post each map to Instagram once it's public on YouTube</span></label>
    <div class="row2">
      <div><label for="slot">Posting time (SA)</label><input id="slot" type="text" inputmode="numeric" placeholder="17:00"></div>
    </div>
    <div class="actions"><button class="secondary" id="saveBtn">Save time</button></div>
    <p class="hint">The next map is made ahead of time. About a day before its time it's uploaded to YouTube as
      scheduled, so YouTube posts it even while this app sleeps.</p>
  </div>

  <div class="section">
    <h3>Make a map now</h3>
    <select id="topic"><option value="">Auto (the topic made longest ago)</option></select>
    <div class="actions"><button id="makeBtn">🌍 Make it</button></div>
    <div id="making"></div>
  </div>

  <div class="section">
    <h3>Maps</h3>
    <div id="vids"></div>
  </div>
  <div class="section">
    <h3>Daily stats report</h3>
    <p class="hint">Made once a day from this channel's own YouTube numbers (kept apart from Dropvolve's).</p>
    <div class="actions"><button class="secondary" id="repBtn">📊 Make it now</button>
      <a href="/api/earth/report" target="_blank">⬇ Download the latest</a></div>
  </div>
  <p class="hint">Data: World Bank World Development Indicators (CC BY 4.0). Map: Natural Earth (public domain).
    Ranked: UN member states with over 500,000 people.</p>
</div>
</div>
<script>
const $ = (id) => document.getElementById(id);
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
async function api(url, opts) {
  const r = await fetch(url, opts);
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || ('Error ' + r.status));
  return j;
}
let topicsShown = false;
function when(iso) {
  const d = new Date(iso);
  return d.toLocaleString(undefined, {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false});
}
function render(s) {
  const conn = $('conn'); conn.textContent = '';
  if (s.connected) {
    conn.className = 'status ok';
    const ch = s.channel || {};
    conn.appendChild(el('span', '', ch.none ? '⚠️ Connected, but that Google account has no YouTube channel. ' :
      ('✅ Connected: ' + (ch.title || 'channel') + ' ')));
    const a = el('a', '', '🔄 Reconnect'); a.href = '/auth/youtube/login?profile=earth'; a.target = '_blank'; conn.appendChild(a);
  } else {
    conn.className = 'status bad';
    conn.appendChild(el('span', '', 'Not connected. '));
    const a = el('a', '', '🔗 Connect the Ranked Earth channel'); a.href = '/auth/youtube/login?profile=earth'; a.target = '_blank';
    conn.appendChild(a);
  }
  const ig = $('igconn'); ig.textContent = ''; const I = s.instagram || {};
  if (!I.configured) { ig.className = 'status bad'; ig.textContent = 'Instagram isn’t set up on the server.'; }
  else if (I.connected) {
    ig.className = 'status ok'; ig.appendChild(el('span', '', '✅ Connected: @' + (I.username || '?') + ' '));
    const a = el('a', '', '🔄 Reconnect'); a.href = '/auth/instagram/login?account=earth'; a.target = '_blank'; ig.appendChild(a);
  } else {
    ig.className = 'status bad'; ig.appendChild(el('span', '', 'Not connected. '));
    const a = el('a', '', '🔗 Connect @rankedearth'); a.href = '/auth/instagram/login?account=earth'; a.target = '_blank'; ig.appendChild(a);
  }
  $('autoig').checked = s.settings.instagram !== false;
  if (document.activeElement !== $('slot')) $('slot').value = s.settings.slot;
  $('auto').checked = !!s.settings.autopilot;
  if (!topicsShown) {
    for (const t of s.topics) { const o = el('option', '', t.title); o.value = t.id; $('topic').appendChild(o); }
    topicsShown = true;
  }
  const mk = $('making'); mk.textContent = '';
  $('makeBtn').disabled = !!s.making;
  if (s.making) {
    mk.appendChild(el('div', 'hint', 'Making ' + s.making.topic + '…'));
    const b = el('div', 'bar'); const f = el('div'); f.style.width = Math.round((s.making.progress || 0) * 100) + '%';
    b.appendChild(f); mk.appendChild(b);
  }
  const box = $('vids'); box.textContent = '';
  if (!s.videos.length) box.appendChild(el('p', 'hint', 'No maps yet.'));
  for (const v of s.videos) {
    const c = el('div', 'vid');
    const st = {making: ['warn', 'making'], ready: ['', 'ready'], uploading: ['warn', 'uploading'],
      scheduled: ['ok', 'scheduled'], posted: ['ok', 'posted'], error: ['warn', 'error']}[v.status] || ['', v.status];
    const head = el('div'); head.appendChild(el('span', 'chip ' + st[0], st[1])); head.appendChild(el('b', '', v.title));
    c.appendChild(head);
    c.appendChild(el('div', 'meta', 'For ' + when(v.slot) + (v.countries ? ' · ' + v.countries + ' countries' : '') +
      (v.years ? ' · data ' + v.years.join('–') : '') + (v.top3 ? ' · top 3: ' + v.top3.join(', ') : '')));
    if (v.error) c.appendChild(el('div', 'meta', '⚠️ ' + v.error));
    if (v.youtube && v.youtube.url) { const a = el('a', '', '▶ On YouTube'); a.href = v.youtube.url; a.target = '_blank'; c.appendChild(a); }
    const G = v.instagram || {};
    if (G.status === 'posted' && G.permalink) { c.appendChild(document.createTextNode(' · ')); const a = el('a', '', '📸 On Instagram'); a.href = G.permalink; a.target = '_blank'; c.appendChild(a); }
    else if (G.status === 'posting') c.appendChild(el('div', 'meta', '📸 Posting to Instagram…'));
    else if (G.status === 'error') c.appendChild(el('div', 'meta', '📸 Instagram failed: ' + (G.error || '')));
    if (v.has_mp4 && v.status !== 'making') {
      const vd = el('video'); vd.controls = true; vd.preload = 'none'; vd.src = '/api/earth/videos/' + v.id + '/video.mp4'; c.appendChild(vd);
    }
    const acts = el('div', 'actions');
    if (v.status === 'ready') {
      const b1 = el('button', '', '📅 Schedule for ' + when(v.slot));
      b1.onclick = () => act('/api/earth/videos/' + v.id + '/post', 'POST', b1);
      const b2 = el('button', 'secondary', '🚀 Post now');
      b2.onclick = () => { if (confirm('Post this map right now?')) act('/api/earth/videos/' + v.id + '/post?now=true', 'POST', b2); };
      acts.appendChild(b1); acts.appendChild(b2);
    }
    if (v.youtube && v.has_mp4 && (s.instagram || {}).connected && G.status !== 'posted' && G.status !== 'posting') {
      const b3 = el('button', 'secondary', '📸 Post to Instagram');
      b3.onclick = () => act('/api/earth/videos/' + v.id + '/instagram', 'POST', b3);
      acts.appendChild(b3);
    }
    if (v.status !== 'making' && v.status !== 'uploading') {
      const d = el('button', 'danger-link', '🗑 Remove');
      d.onclick = () => { if (confirm(v.youtube ? 'Remove from this list? It stays on YouTube.' : 'Delete this map?')) act('/api/earth/videos/' + v.id, 'DELETE', d); };
      acts.appendChild(d);
    }
    c.appendChild(acts);
    box.appendChild(c);
  }
}
async function act(url, method, btn, body) {
  if (btn) btn.disabled = true;
  try { await api(url, {method, headers: {'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined}); }
  catch (e) { alert(e.message); }
  if (btn) btn.disabled = false;
  load();
}
async function load() {
  try { render(await api('/api/earth')); } catch (e) { $('conn').textContent = e.message; }
}
$('saveBtn').onclick = () => act('/api/earth/settings', 'POST', $('saveBtn'), {autopilot: $('auto').checked, instagram: $('autoig').checked, slot: $('slot').value.trim()});
// the tick boxes save the moment they change: the page refreshes every 5 s,
// which used to put an unsaved tick back before Save was pressed
$('auto').onchange = () => act('/api/earth/settings', 'POST', null, {autopilot: $('auto').checked});
$('autoig').onchange = () => act('/api/earth/settings', 'POST', null, {instagram: $('autoig').checked});
$('makeBtn').onclick = () => act('/api/earth/make', 'POST', $('makeBtn'), {topic: $('topic').value});
$('repBtn').onclick = async () => {
  $('repBtn').disabled = true;
  try { const r = await api('/api/earth/report', {method: 'POST'}); alert('Report made (' + r.lines + ' lines).'); }
  catch (e) { alert(e.message); }
  $('repBtn').disabled = false;
};
load(); setInterval(load, 5000);
</script>
</body>
</html>
""".replace("__CSS__", _SIMPLE_PAGE_CSS)
