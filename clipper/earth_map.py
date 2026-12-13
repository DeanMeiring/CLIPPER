"""Ranked Earth: draws one "every country ranked" map Short.

The map fills in country by country from last place to #4 (the camera
follows each one), then the top 3 are revealed one at a time over the
whole world, #1 last in gold. The spec comes from clipper/earth_topics.py;
nothing here decides a ranking.

CLI (the app runs it as a subprocess, like the ball videos):
    python -m clipper.earth_map spec.json out.mp4 [--progress]

The world map is Natural Earth 1:50m (public domain), bundled as
assets/earth/world50.json (coordinates rounded to 0.01°, islands under
0.02 sq° dropped, Crimea drawn as part of Ukraine). Countries too small for
that map are drawn as dots at their capital.

Look (1 Dec, Dean found the first version "rough": a jumpy camera and a
blocky map): the map is drawn at 4x and scaled down with filtering every
frame, on a sub-pixel camera box, so edges are smooth and moves don't
step. The camera no longer chases each new country (8-10 a second): it
drifts slowly over the whole world while the map fills, the newest
countries light up with a fading white outline instead, then it eases to
each of the top 3 and back to the opening view, so the Short loops.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ASSETS = Path(__file__).parent / "assets"
WORLD = ASSETS / "earth" / "world50.json"
FONTS = ASSETS / "fonts"
FFMPEG = "ffmpeg"

W, H, FPS, SR = 1080, 1920, 30, 44100
S = 4                                   # the map is drawn at 4x and filtered down per frame
MAP_W = W
BOX_Y, BOX_H = 560, 760                 # where the map sits on the frame
PAD = 300 * S                           # sea above / below so the camera never crops past the layer
FILL_ZOOM = 1.12                        # slow push-in while the map fills
TOP_ZOOM = 2.0                          # on each of the top 3
GLOW_S = 0.6                            # a new country's white outline fades over this long
BG = (11, 16, 28)
LAND = (52, 60, 78)
EDGE = (20, 26, 40)
TXT = (240, 236, 226)
MUTED = (150, 158, 176)
GOLD = (255, 205, 80)
RAMP = [(40, 90, 160), (40, 150, 170), (70, 190, 140), (190, 210, 80), (250, 170, 50), (240, 90, 60)]
DOT_R = 4                               # map px (x S) for a country drawn as a dot

HOOK = 0.6                              # question only
FILL = 19.0                             # all but the top 3, easing
TOP3 = [24.0, 28.0, 32.0]               # #3, #2, #1 (each: globe dive, then its photo)
END = 36.5

A1, A2, A3, A4 = 1.340264, -0.081106, 0.000893, 0.003796
M = math.sqrt(3) / 2


def equal_earth(lon, lat):
    lam, phi = math.radians(lon), math.radians(lat)
    th = math.asin(M * math.sin(phi))
    t2 = th * th
    t6 = t2 * t2 * t2
    x = 2 * math.sqrt(3) * lam * math.cos(th) / (3 * (9 * A4 * t6 * t2 + 7 * A3 * t6 + 3 * A2 * t2 + A1))
    y = th * (A4 * t6 * t2 + A3 * t6 + A2 * t2 + A1)
    return x, y


XMAX = equal_earth(180, 0)[0]
YMAX = equal_earth(0, 84)[1]
YMIN = equal_earth(0, -57)[1]
SCALE = MAP_W / (2 * XMAX)
MAP_H = int((YMAX - YMIN) * SCALE) + 2


def to_px(lon, lat):
    x, y = equal_earth(lon, lat)
    return ((x + XMAX) * SCALE * S, (YMAX - y) * SCALE * S + PAD)


def ramp(t):
    t = max(0.0, min(1.0, t)) * (len(RAMP) - 1)
    a = int(t)
    b = min(a + 1, len(RAMP) - 1)
    f = t - a
    return tuple(int(RAMP[a][i] + (RAMP[b][i] - RAMP[a][i]) * f) for i in range(3))


def font(name, size):
    return ImageFont.truetype(str(FONTS / name), size)


def fit_font(text, name, size, width):
    f = font(name, size)
    while size > 40 and f.getlength(text) > width:
        size -= 4
        f = font(name, size)
    return f


def load_world(lonlat: bool = False):
    """[(iso, name, [polygon px lists])] -- outer rings only; with
    ``lonlat`` the rings stay in degrees (for the globe)."""
    out = []
    for o in json.loads(WORLD.read_text()):
        rings = o["r"] if lonlat else [[to_px(lon, lat) for lon, lat in r] for r in o["r"]]
        out.append((o["iso"], o["n"], rings))
    return out


def _centre(polys):
    big = max(polys, key=len)
    return sum(x for x, _ in big) / len(big), sum(y for _, y in big) / len(big)


def plan(spec):
    """Rows in fill order with their shapes / dots, colours and times."""
    # Some codes cover several shapes (AUS: Australia + Ashmore and Cartier +
    # Indian Ocean Ter.). Use the country's own (largest) shape; the small
    # territories stay grey. A plain dict let the last tiny island win, so
    # Australia's mainland was never drawn at all.
    def main_shapes(items):
        best = {}
        for iso, name, polys in items:
            if iso and (iso not in best or sum(map(len, polys)) > sum(map(len, best[iso][1]))):
                best[iso] = (name, polys)
        return best

    world = main_shapes(load_world())
    world_ll = {iso: rings for iso, (name, rings) in main_shapes(load_world(lonlat=True)).items()}
    rows = []
    for r in spec["rows"]:
        polys = world.get(r["iso"], (None, None))[1]
        dot = None
        ll = (spec.get("dots") or {}).get(r["iso"])
        r = dict(r, ll=world_ll.get(r["iso"]), dot_ll=tuple(ll) if ll and ll[0] is not None else None)
        if not polys:
            ll = (spec.get("dots") or {}).get(r["iso"])
            if not ll or ll[0] is None:
                continue                        # nowhere to draw it: leave it out of the video
            dot = to_px(ll[0], ll[1])
        rows.append(dict(r, polys=polys, dot=dot, cxy=_centre(polys) if polys else dot))
    n = len(rows)
    for i, r in enumerate(rows):
        r["c"] = ramp(i / max(1, n - 1))
        r["rank"] = n - i
    fill_n = n - 3
    times = [HOOK + 0.4 + ((i / max(1, fill_n - 1)) ** 0.75) * FILL for i in range(fill_n)] + TOP3
    for r, t in zip(rows, times):
        r["t"] = t
    drawn = {r["iso"] for r in rows}
    others = [polys for iso, name, polys in load_world()
              if iso not in drawn or polys != world[iso][1]]
    return rows, others


LABEL_MIN = 0.22                        # the label under the map changes at most this often


def _ease(u):
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def camera_keys(rows, lw, lh):
    """(time, x, y, zoom) keyframes: the whole world, a slow push-in while
    it fills, each of the top 3, then back to the opening view (loop)."""
    n = len(rows)
    cx, cy = lw / 2, lh / 2
    keys = [(0.0, cx, cy, 1.0), (HOOK + 0.4, cx, cy, 1.0), (TOP3[0] - 1.6, cx, cy, FILL_ZOOM)]
    for i, t in zip(range(n - 3, n), TOP3):
        x, y = rows[i]["cxy"]            # under the globe / photo; shows as they fade
        keys += [(t - 0.2, x, y, TOP_ZOOM), (t + 2.4, x, y, TOP_ZOOM)]
    keys += [(END - 1.6, cx, cy, 1.0), (END, cx, cy, 1.0)]
    return keys


def camera_at(keys, t):
    for (t0, x0, y0, z0), (t1, x1, y1, z1) in zip(keys, keys[1:]):
        if t <= t1:
            u = _ease((t - t0) / max(1e-6, t1 - t0))
            # zoom moves in log space, so in and out feel the same speed
            z = math.exp(math.log(z0) + (math.log(z1) - math.log(z0)) * u)
            return x0 + (x1 - x0) * u, y0 + (y1 - y0) * u, z
    return keys[-1][1:]


def silhouette(r, box):
    im = Image.new("RGBA", (box * 2, box * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    if not r["polys"]:                          # a dot country: a disc in its colour
        m = box * 0.28
        d.ellipse([box - m, box - m, box + m, box + m], fill=r["c"] + (255,), outline=(255, 255, 255, 255), width=8)
        return im.resize((box, box), Image.LANCZOS)
    xs = [x for p in r["polys"] for x, _ in p]
    ys = [y for p in r["polys"] for _, y in p]
    x0, y0, x1, y1 = min(xs), min(ys), max(xs), max(ys)
    k = min(box / max(1, x1 - x0), box / max(1, y1 - y0)) * 2
    ox = (box * 2 - (x1 - x0) * k) / 2
    oy = (box * 2 - (y1 - y0) * k) / 2
    for p in r["polys"]:
        if len(p) > 2:
            d.polygon([((x - x0) * k + ox, (y - y0) * k + oy) for x, y in p], fill=r["c"] + (255,),
                      outline=(255, 255, 255, 255), width=4)
    return im.resize((box, box), Image.LANCZOS)


def sound(events, seconds):
    n = int(seconds * SR)
    mix = np.zeros(n, np.float32)
    g = np.random.default_rng(7)
    for et, kind, v in events:
        a = int(et * SR)
        if kind == "dive":
            ts = np.arange(int(SR * (DIVE_LEAD - DIVE_LAND))) / SR
            env = (ts / ts[-1]) ** 2
            nz = g.normal(0, 1, len(ts))
            k_ = 1 + (40 * (1 - ts / ts[-1])).astype(int)      # gets brighter as it falls
            sm = np.cumsum(nz)
            lo = np.array([(sm[j] - sm[max(0, j - k_[j])]) / k_[j] for j in range(len(ts))])
            w = lo * env * 0.5
        elif kind == "tick":
            ts = np.arange(int(SR * 0.06)) / SR
            w = np.sin(2 * np.pi * (500 + 900 * v) * ts) * np.exp(-ts * 70) * 0.18
        else:
            ts = np.arange(int(SR * 1.2)) / SR
            f = 90 * np.exp(-ts * 3) + 40
            boom = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-ts * 3.5)
            noise = np.convolve(g.normal(0, 1, len(ts)), np.ones(30) / 30, "same") * np.exp(-ts * 6)
            w = (boom * 0.7 + noise * 0.5) * (0.6 + 0.2 * (4 - v))
        seg = mix[a:a + len(w)]
        seg += w[:len(seg)].astype(np.float32)
    fade = int(0.35 * SR)                       # no cut-off sound when the Short loops
    mix[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)
    mix /= max(1.0, float(np.abs(mix).max()) / 0.9)
    return (mix * 32767).astype(np.int16).tobytes()


FLAGS = ASSETS / "earth" / "flags"     # flag-icons (MIT), 1x1, one per UN member, by ISO3
CARD = (30, 520, 1020, 780)             # x, y, w, h of the rounded map card
OCEAN = (17, 27, 48)
GRID = (30, 44, 72)
PODIUM = {1: (255, 205, 80), 2: (206, 214, 226), 3: (222, 150, 90)}   # gold, silver, bronze


def flag_disc(iso, size, ring=(255, 255, 255), ring_w=6):
    """The country's flag as a round sticker (RGBA), or None."""
    p = FLAGS / f"{iso}.webp"
    if not p.is_file():
        return None
    k = 3
    big = size * k
    im = Image.open(p).convert("RGB").resize((big, big), Image.LANCZOS)
    mask = Image.new("L", (big, big), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, big - 1, big - 1], fill=255)
    out = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    out.paste(im, (0, 0), mask)
    ImageDraw.Draw(out).ellipse([ring_w * k // 2, ring_w * k // 2, big - 1 - ring_w * k // 2, big - 1 - ring_w * k // 2],
                                outline=ring + (255,), width=ring_w * k)
    return out.resize((size, size), Image.LANCZOS)


def _backdrop():
    """The frame behind everything: a deep vertical gradient + a soft glow
    behind the map card. Drawn once."""
    from PIL import ImageFilter
    y = np.linspace(0, 1, H)[:, None]
    top, bot = np.array([14, 22, 42]), np.array([5, 8, 16])
    grad = (top + (bot - top) * y[..., None]).repeat(W, axis=1).astype(np.uint8)
    im = Image.fromarray(grad, "RGB")
    glow = Image.new("L", (W, H), 0)
    x, yy, w, h = CARD
    ImageDraw.Draw(glow).rounded_rectangle([x + 40, yy + 60, x + w - 40, yy + h - 20], 60, fill=120)
    glow = glow.filter(ImageFilter.GaussianBlur(70))
    return Image.composite(Image.new("RGB", (W, H), (40, 70, 130)), im, glow.point(lambda v: v // 2))


def _card_mask():
    x, y, w, h = CARD
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w - 1, h - 1], 34, fill=255)
    return m


def _base_layer(rows, others):
    """Ocean with a faint lat/long grid, soft land shadow, every country grey."""
    from PIL import ImageFilter
    layer = Image.new("RGB", (MAP_W * S, MAP_H * S + 2 * PAD), OCEAN)
    ld = ImageDraw.Draw(layer)
    for lon in range(-180, 181, 30):
        ld.line([to_px(lon, lat) for lat in range(-57, 85, 3)], fill=GRID, width=S)
    for lat in range(-45, 85, 15):
        ld.line([to_px(lon, lat) for lon in range(-180, 181, 5)], fill=GRID, width=S)
    shadow = Image.new("L", layer.size, 0)
    sd = ImageDraw.Draw(shadow)
    polys = [p for ps in others + [r["polys"] for r in rows if r["polys"]] for p in ps if len(p) > 2]
    for poly in polys:
        sd.polygon([(x + 6 * S, y + 10 * S) for x, y in poly], fill=255)
    small = shadow.resize((shadow.width // 8, shadow.height // 8), Image.BILINEAR).filter(ImageFilter.GaussianBlur(3))
    shadow = small.resize(layer.size, Image.BILINEAR).point(lambda v: int(v * 0.55))
    layer = Image.composite(Image.new("RGB", layer.size, (4, 7, 14)), layer, shadow)
    ld = ImageDraw.Draw(layer)
    for poly in polys:
        ld.polygon(poly, fill=LAND, outline=EDGE)
    return layer


def _confetti(t, t0, seed=7):
    """Gold confetti from the top of the podium after #1 (deterministic)."""
    if t < t0:
        return []
    rng = np.random.default_rng(seed)
    n = 90
    a = rng.uniform(-2.6, -0.5, n)
    v = rng.uniform(500, 1100, n)
    col = [PODIUM[1], (255, 255, 255), (255, 150, 70), (120, 200, 255)]
    dt = t - t0
    out = []
    for i in range(n):
        x = W / 2 + math.cos(a[i]) * v[i] * dt
        y = 1350 + math.sin(a[i]) * v[i] * dt + 900 * dt * dt
        if y < H:
            out.append((x, y, col[i % 4], int(rng.integers(6, 13)), a[i] + dt * 9))
    return out


PHOTO_IN, PHOTO_FADE = 0.6, 0.3         # a top-3 photo comes in this long after its reveal, fading this long
DIVE_LEAD, DIVE_LAND = 1.4, 0.1         # the globe comes in this long before a reveal and lands this long before
GLOBE_FADE = 0.35
MAX_R = 2600                            # deepest zoom (globe radius, px): ~3x the texture's own detail


def _photo_windows(rows, spec):
    """[(row index, Image cover-cropped to the card + 12%, t_in, t_out)] for
    the top 3 that have a photo."""
    by_iso = {p["iso"]: p["path"] for p in spec.get("photos") or [] if Path(p.get("path", "")).is_file()}
    n = len(rows)
    ends = {n - 3: TOP3[1] - DIVE_LEAD + GLOBE_FADE, n - 2: TOP3[2] - DIVE_LEAD + GLOBE_FADE, n - 1: END - 1.8}
    CW, CH = CARD[2], CARD[3]
    tw, th = int(CW * 1.12), int(CH * 1.12)
    out = []
    for i in range(n - 3, n):
        path = by_iso.get(rows[i]["iso"])
        if not path:
            continue
        try:
            im = Image.open(path).convert("RGB")
        except Exception:
            continue
        k = max(tw / im.width, th / im.height)
        im = im.resize((max(tw, int(im.width * k + 0.5)), max(th, int(im.height * k + 0.5))), Image.LANCZOS)
        l, tp = (im.width - tw) // 2, (im.height - th) // 2
        out.append((i, im.crop((l, tp, l + tw, tp + th)), rows[i]["t"] + PHOTO_IN, ends[i]))
    return out


def _globe_windows(rows, photos):
    """[(row index, start (lon, lat), goal (lon, lat, extent), t0, t_land, t_end)]
    for the top 3: the globe dives onto each just before its reveal, then
    stays until its photo is fully in (or the next dive / the loop back)."""
    from clipper import earth_globe as eg
    n = len(rows)
    with_photo = {i: t_in for i, _im, t_in, _out in photos}
    out = []
    prev = None
    for k, i in enumerate(range(n - 3, n)):
        t = rows[i]["t"]
        goal = eg.target(rows[i].get("ll"), rows[i].get("dot_ll"))
        start = prev or ((goal[0] - 70 + 180) % 360 - 180, 12.0)
        if i in with_photo:
            t_end = with_photo[i] + PHOTO_FADE
        elif k < 2:
            t_end = TOP3[k + 1] - DIVE_LEAD + GLOBE_FADE
        else:
            t_end = END - 1.8
        out.append((i, start, goal, t - DIVE_LEAD, t - DIVE_LAND, t_end))
        prev = goal[:2]
    return out


def _photo_alpha(t, t_in, t_out):
    if t < t_in or t > t_out:
        return 0.0
    return min(1.0, (t - t_in) / PHOTO_FADE, (t_out - t) / PHOTO_FADE)


def render(spec, out_path, progress=None):
    out_path = str(out_path)
    rows, others = plan(spec)
    N = len(rows)
    if N < 20:
        raise ValueError(f"only {N} countries to draw")
    photos = _photo_windows(rows, spec)
    globes = _globe_windows(rows, photos)
    from clipper import earth_globe as eg
    globe = eg.Globe(CARD[2], CARD[3])
    layer = _base_layer(rows, others)
    ld = ImageDraw.Draw(layer)

    def fill(r, colour):
        if r["polys"]:
            for poly in r["polys"]:
                if len(poly) > 2:
                    ld.polygon(poly, fill=colour, outline=EDGE, width=S)
        else:
            x, y = r["dot"]
            ld.ellipse([x - DOT_R * S, y - DOT_R * S, x + DOT_R * S, y + DOT_R * S], fill=colour, outline=TXT, width=S)

    back = _backdrop()
    cmask = _card_mask()
    CX, CY, CW, CH = CARD
    f_brand = font("Inter-Bold.ttf", 28)
    f_q1 = fit_font(spec["q1"], "Anton.ttf", 92, W - 90)
    f_q2 = fit_font(spec["q2"], "Anton.ttf", 112, W - 90)
    f_rank = font("Anton.ttf", 84)
    f_name = font("Inter-Black.ttf", 46)
    f_val = font("Inter-Bold.ttf", 38)
    f_small = font("Inter-Regular.ttf", 28)
    f_pod_rank = font("Anton.ttf", 64)
    sub = f"Every country ranked by {spec['sub']}"
    f_sub = fit_font(sub, "Inter-Regular.ttf", 32, W - 90)
    y0_, y1_ = spec.get("years") or ["", ""]
    source = f"Data: World Bank ({y0_}–{y1_})" if y0_ != y1_ else f"Data: World Bank ({y0_})"
    ends = spec.get("ends") or ["lower", "higher"]
    flags = {}

    def flag(iso, size, ring=(255, 255, 255)):
        key = (iso, size, ring)
        if key not in flags:
            flags[key] = flag_disc(iso, size, ring)
        return flags[key]

    def centered(d, y, text, f, fill, stroke=0, sfill=(0, 0, 0)):
        d.text((W // 2, y), text, font=f, fill=fill, anchor="mm", stroke_width=stroke, stroke_fill=sfill)

    ff = subprocess.Popen([FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                           "-pix_fmt", "yuv420p", out_path + ".v.mp4"], stdin=subprocess.PIPE)
    events = [(g0, "dive", 0) for _i, _s, _g, g0, _l, _e in globes]
    keys = camera_keys(rows, layer.width, layer.height)
    filled = 0
    total = int(END * FPS)
    shown_label = [None, -1.0]
    for fr in range(total):
        t = fr / FPS
        while filled < N and rows[filled]["t"] <= t:
            r = rows[filled]
            if filled >= N - 3:
                fill(r, PODIUM[N - filled])
                events.append((r["t"], "reveal", N - filled))
            else:
                fill(r, r["c"])
                events.append((r["t"], "tick", filled / N))
            filled += 1
        frame = back.copy()
        cx, cy, z = camera_at(keys, t)
        vw = layer.width / z
        vh = vw * CH / CW
        x0 = min(max(cx - vw / 2, 0), layer.width - vw)
        y0 = cy - vh / 2
        view = layer.resize((CW, CH), Image.BILINEAR, box=(x0, y0, x0 + vw, y0 + vh), reducing_gap=2.0)
        frame.paste(view, (CX, CY), cmask)
        shown_globe = None
        for i, start, goal, g0, g_land, g_end in globes:
            a = _photo_alpha(t, g0, g_end) if t <= g0 + GLOBE_FADE else min(1.0, (g_end - t) / PHOTO_FADE)
            if a <= 0 or t > g_end:
                continue
            gr, glon, glat = eg.dive(t, g0, g_land, start, goal, CH, MAX_R)
            region = frame.crop((CX, CY, CX + CW, CY + CH))
            frame.paste(Image.blend(region, globe.frame(gr, glon, glat), a), (CX, CY), cmask)
            shown_globe = (i, a, gr, glon, glat)
        shown_photo = None
        for i, im, t_in, t_out in photos:
            a = _photo_alpha(t, t_in, t_out)
            if a <= 0:
                continue
            u = (t - t_in) / max(0.1, t_out - t_in)            # slow push-in across its time on screen
            zk = 1.0 + 0.10 * u
            bw_, bh_ = im.width / zk, im.height / zk
            ph = im.resize((CW, CH), Image.BILINEAR,
                           box=((im.width - bw_) / 2, (im.height - bh_) / 2, (im.width + bw_) / 2, (im.height + bh_) / 2))
            region = frame.crop((CX, CY, CX + CW, CY + CH))
            frame.paste(Image.blend(region, ph, a), (CX, CY), cmask)
            shown_photo = (i, a)
        sx, sy = CW / vw, CH / vh

        def scr(x, y):
            return (CX + (x - x0) * sx, CY + (y - y0) * sy)
        d = ImageDraw.Draw(frame)
        for i in range(max(0, filled - 6), min(filled, N - 3)):      # the newest countries light up
            age = t - rows[i]["t"]
            if age >= GLOW_S:
                continue
            k = 1 - age / GLOW_S
            col = tuple(int(rows[i]["c"][j] + (255 - rows[i]["c"][j]) * k) for j in range(3))
            if rows[i]["polys"]:
                for poly in rows[i]["polys"]:
                    if len(poly) > 2:
                        pts = [scr(x, y) for x, y in poly]
                        d.line(pts + [pts[0]], fill=col, width=3, joint="curve")
            else:
                mx, my = scr(*rows[i]["dot"])
                rr = 6 + 14 * (1 - k)
                d.ellipse([mx - rr, my - rr, mx + rr, my + rr], outline=col, width=3)
        covered = (shown_photo and shown_photo[1] >= 0.5) or (shown_globe and shown_globe[1] >= 0.5)
        if shown_globe and shown_globe[1] > 0.5 and not (shown_photo and shown_photo[1] > 0.5):
            gi, _a, gr, glon, glat = shown_globe
            since = t - (rows[gi]["t"] - 0.45)
            if since >= 0 and rows[gi].get("ll"):            # the border lights up as it lands
                col = PODIUM[N - gi]
                wid = 7 if since > 0.25 else int(7 + 10 * (1 - since / 0.25))
                for ring in rows[gi]["ll"]:
                    for part in globe.project(ring, gr, glon, glat):
                        pts = [(CX + x, CY + y) for x, y in part]
                        d.line(pts, fill=col, width=wid, joint="curve")
                        d.line(pts, fill=(255, 255, 255), width=2)
            elif since >= 0 and rows[gi].get("dot_ll"):
                pts = globe.project([rows[gi]["dot_ll"]] * 2, gr, glon, glat)
                if pts:
                    mx, my = CX + pts[0][0][0], CY + pts[0][0][1]
                    rr = 18 + 10 * (1 + math.sin(since * 6))
                    d.ellipse([mx - rr, my - rr, mx + rr, my + rr], outline=PODIUM[N - gi], width=6)
        if not covered:
            for i in [i for i in range(N - 3, N) if rows[i]["t"] <= t]:     # pulse rings on the top 3
                age = t - rows[i]["t"]
                mx, my = scr(*rows[i]["cxy"])
                rr = 16 + 12 * (1 + math.sin(age * 6))
                d.ellipse([mx - rr, my - rr, mx + rr, my + rr], outline=PODIUM[N - i], width=5)
        cap_row = None
        if shown_photo and shown_photo[1] > 0.6:
            cap_row = shown_photo[0]
        elif shown_globe and shown_globe[1] > 0.6 and t >= rows[shown_globe[0]]["t"] - 0.1:
            cap_row = shown_globe[0]
        if cap_row is not None:                                # caption: flag, place, name
            i = cap_row
            place = N - i
            cap = f"#{place}  {rows[i]['name']}"
            f_c = fit_font(cap, "Inter-Black.ttf", 44, CW - 160)
            tw_ = d.textlength(cap, font=f_c)
            bx0, by0 = CX + 24, CY + CH - 104
            d.rounded_rectangle([bx0, by0, bx0 + tw_ + 120, by0 + 76], 38, fill=(8, 12, 22), outline=PODIUM[place], width=4)
            fl = flag(rows[i]["iso"], 60, PODIUM[place])
            if fl:
                frame.paste(fl, (bx0 + 10, by0 + 8), fl)
            d.text((bx0 + 86, by0 + 38), cap, font=f_c, fill=TXT, anchor="lm")
        d.rounded_rectangle([CX, CY, CX + CW - 1, CY + CH - 1], 34, outline=(48, 66, 104), width=2)
        # colour key along the bottom of the card (not over a photo)
        kx, ky, kw = CX + 260, CY + CH - 46, CW - 520
        for k in (range(kw) if not covered else []):
            d.line([(kx + k, ky), (kx + k, ky + 10)], fill=ramp(k / (kw - 1)))
        if not covered:
            d.text((kx - 14, ky + 5), ends[0], font=f_small, fill=MUTED, anchor="rm")
            d.text((kx + kw + 14, ky + 5), ends[1], font=f_small, fill=MUTED, anchor="lm")
        # header
        bw = d.textlength("RANKED EARTH", font=f_brand) + 56
        d.rounded_rectangle([W / 2 - bw / 2, 150, W / 2 + bw / 2, 196], 23, fill=(28, 44, 78))
        d.ellipse([W / 2 - bw / 2 + 18, 166, W / 2 - bw / 2 + 32, 180], fill=PODIUM[1])
        d.text((W / 2 + 10, 173), "RANKED EARTH", font=f_brand, fill=TXT, anchor="mm")
        centered(d, 278, spec["q1"], f_q1, TXT, 4, (6, 10, 20))
        centered(d, 392, spec["q2"], f_q2, PODIUM[1], 5, (60, 36, 0))
        centered(d, 476, sub, f_sub, MUTED)
        # now ranking (fill phase)
        newest = filled - 1
        if 0 <= newest < N - 3 and shown_label[0] != newest and t - shown_label[1] >= LABEL_MIN:
            shown_label[:] = [newest, t]
        cur = shown_label[0] if shown_label[0] is not None and filled <= N - 3 else -1
        py = CY + CH + 40
        if 0 <= cur < N - 3:
            r = rows[cur]
            d.rounded_rectangle([CX, py, CX + CW, py + 150], 30, fill=(20, 32, 58), outline=r["c"], width=4)
            fl = flag(r["iso"], 104)
            if fl:
                frame.paste(fl, (CX + 26, py + 23), fl)
            d.text((CX + 152, py + 76), f"#{r['rank']}", font=f_rank, fill=r["c"], anchor="lm")
            rx = CX + 152 + d.textlength(f"#{r['rank']}", font=f_rank) + 26
            f_n = fit_font(r["name"], "Inter-Black.ttf", 46, CX + CW - 30 - rx)
            d.text((rx, py + 56), r["name"], font=f_n, fill=TXT, anchor="lm")
            d.text((rx, py + 108), r["label"], font=f_val, fill=(196, 206, 224), anchor="lm")
            # how far down the list: last place .. #4
            done = (cur + 1) / max(1, N - 3)
            bx, by, bwid = CX + 10, py + 178, CW - 20
            d.rounded_rectangle([bx, by, bx + bwid, by + 12], 6, fill=(28, 40, 66))
            d.rounded_rectangle([bx, by, bx + max(12, bwid * done), by + 12], 6, fill=r["c"])
            d.text((bx, by + 40), f"{N - 4 - cur} to go before the top 3" if cur < N - 4 else "Now the top 3...",
                   font=f_small, fill=MUTED, anchor="lm")
        elif filled > N - 3 or (filled == N - 3 and t >= TOP3[0] - 1.0):
            # the podium: #2 left, #1 middle (raised), #3 right
            for place, (bx, top) in {2: (CX, py + 60), 1: (CX + CW // 3 + 10, py + 10), 3: (CX + 2 * CW // 3 + 20, py + 90)}.items():
                i = N - place
                cw_ = CW // 3 - 20
                col = PODIUM[place]
                if rows[i]["t"] > t:
                    d.rounded_rectangle([bx, top, bx + cw_, py + 270], 26, outline=(48, 66, 104), width=3)
                    d.text((bx + cw_ / 2, (top + py + 270) / 2), f"#{place}", font=f_pod_rank, fill=(60, 78, 116), anchor="mm")
                    continue
                age = t - rows[i]["t"]
                pop = min(1.0, age / 0.3)
                back_ = 1 + 0.18 * math.sin(math.pi * pop) if pop < 1 else 1.0
                d.rounded_rectangle([bx, top, bx + cw_, py + 270], 26, fill=(22, 34, 62), outline=col, width=5)
                size = int((150 if place == 1 else 120) * back_ * (0.4 + 0.6 * pop))
                fl = flag(rows[i]["iso"], max(20, size), col)
                if fl:
                    frame.paste(fl, (int(bx + cw_ / 2 - fl.width / 2), int(top - fl.height * 0.62)), fl)
                d.text((bx + cw_ / 2, top + (105 if place == 1 else 80)), f"#{place}", font=f_pod_rank, fill=col, anchor="mm")
                f_n = fit_font(rows[i]["name"], "Inter-Black.ttf", 36, cw_ - 24)
                d.text((bx + cw_ / 2, top + (160 if place == 1 else 128)), rows[i]["name"], font=f_n, fill=TXT, anchor="mm")
                d.text((bx + cw_ / 2, top + (200 if place == 1 else 164)), rows[i]["label"], font=f_small,
                       fill=(196, 206, 224), anchor="mm")
        for x, y, col, sz, ang in _confetti(t, TOP3[2]):
            dx, dy = math.cos(ang) * sz, math.sin(ang) * sz * 0.5
            d.polygon([(x - dx, y - dy), (x + dy, y - dx), (x + dx, y + dy), (x - dy, y + dx)], fill=col)
        credit = source + "  ·  NASA  ·  Natural Earth" + ("  ·  Pixabay" if photos else "")
        d.text((W // 2, 1660), credit, font=fit_font(credit, "Inter-Regular.ttf", 28, W - 60), fill=(84, 96, 122), anchor="mm")
        ff.stdin.write(frame.tobytes())
        if progress and fr % 30 == 0:
            progress(fr / total)
    ff.stdin.close()
    if ff.wait() != 0:
        raise RuntimeError("ffmpeg failed while encoding the map")
    subprocess.run([FFMPEG, "-v", "error", "-y", "-i", out_path + ".v.mp4", "-f", "s16le", "-ar", str(SR), "-ac",
                    "1", "-i", "-", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", out_path],
                   input=sound(events, END), check=True)
    Path(out_path + ".v.mp4").unlink(missing_ok=True)
    return {"countries": N, "globe": True, "top3": [rows[i]["name"] for i in range(N - 1, N - 4, -1)], "seconds": END}


def main(argv):
    spec = json.loads(Path(argv[0]).read_text())
    prog = (lambda p: print(f"PROGRESS {p:.3f}", flush=True)) if "--progress" in argv else None
    info = render(spec, argv[1], prog)
    print("RESULT " + json.dumps(info), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
