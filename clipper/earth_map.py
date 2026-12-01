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
TOP_ZOOM = 1.7                          # on each of the top 3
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
TOP3 = [24.0, 26.2, 28.4]               # #3, #2, #1
END = 32.0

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


def load_world():
    """[(iso, name, [polygon px lists])] -- outer rings only."""
    out = []
    for o in json.loads(WORLD.read_text()):
        out.append((o["iso"], o["n"], [[to_px(lon, lat) for lon, lat in r] for r in o["r"]]))
    return out


def _centre(polys):
    big = max(polys, key=len)
    return sum(x for x, _ in big) / len(big), sum(y for _, y in big) / len(big)


def plan(spec):
    """Rows in fill order with their shapes / dots, colours and times."""
    world = {iso: (name, polys) for iso, name, polys in load_world() if iso}
    rows = []
    for r in spec["rows"]:
        polys = world.get(r["iso"], (None, None))[1]
        dot = None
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
    others = [polys for iso, name, polys in load_world() if iso not in {r["iso"] for r in rows}]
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
    keys = [(0.0, cx, cy, 1.0), (HOOK + 0.4, cx, cy, 1.0), (TOP3[0] - 1.0, cx, cy, FILL_ZOOM)]
    for i, t in zip(range(n - 3, n), TOP3):
        x, y = rows[i]["cxy"]
        keys += [(t - 0.2, x, y, TOP_ZOOM), (t + 1.3, x, y, TOP_ZOOM)]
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
        if kind == "tick":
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


def render(spec, out_path, progress=None):
    out_path = str(out_path)
    rows, others = plan(spec)
    N = len(rows)
    if N < 20:
        raise ValueError(f"only {N} countries to draw")
    layer = Image.new("RGB", (MAP_W * S, MAP_H * S + 2 * PAD), BG)
    ld = ImageDraw.Draw(layer)
    for ps in others + [r["polys"] for r in rows if r["polys"]]:
        for poly in ps:
            if len(poly) > 2:
                ld.polygon(poly, fill=LAND, outline=EDGE)

    def fill(r, colour):
        if r["polys"]:
            for poly in r["polys"]:
                if len(poly) > 2:
                    ld.polygon(poly, fill=colour, outline=EDGE, width=S)
        else:
            x, y = r["dot"]
            ld.ellipse([x - DOT_R * S, y - DOT_R * S, x + DOT_R * S, y + DOT_R * S], fill=colour, outline=TXT, width=S)

    f_q1 = fit_font(spec["q1"], "Anton.ttf", 96, W - 80)
    f_q2 = fit_font(spec["q2"], "Anton.ttf", 96, W - 80)
    f_big = font("Anton.ttf", 150)
    f_lab = font("Inter-Bold.ttf", 44)
    f_small = font("Inter-Regular.ttf", 32)
    sub = f"Every country ranked by {spec['sub']}"
    f_sub = fit_font(sub, "Inter-Regular.ttf", 32, W - 80)
    y0_, y1_ = spec.get("years") or ["", ""]
    source = f"Data: World Bank ({y0_}–{y1_})" if y0_ != y1_ else f"Data: World Bank ({y0_})"
    ends = spec.get("ends") or ["lower", "higher"]

    def centered(d, y, text, f, fill, stroke=0):
        d.text((W // 2, y), text, font=f, fill=fill, anchor="mm", stroke_width=stroke, stroke_fill=(0, 0, 0))

    ff = subprocess.Popen([FFMPEG, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                           "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                           "-pix_fmt", "yuv420p", out_path + ".v.mp4"], stdin=subprocess.PIPE)
    events = []
    keys = camera_keys(rows, layer.width, layer.height)
    filled = 0
    total = int(END * FPS)
    sil_cache = {}
    shown_label = [None, -1.0]          # (row index, since): a label stays up >= LABEL_MIN s
    for fr in range(total):
        t = fr / FPS
        while filled < N and rows[filled]["t"] <= t:
            r = rows[filled]
            if filled >= N - 3:
                fill(r, GOLD if filled == N - 1 else r["c"])
                events.append((r["t"], "reveal", N - filled))
            else:
                fill(r, r["c"])
                events.append((r["t"], "tick", filled / N))
            filled += 1
        frame = Image.new("RGB", (W, H), BG)
        cx, cy, z = camera_at(keys, t)
        vw = layer.width / z
        vh = vw * BOX_H / W
        x0 = min(max(cx - vw / 2, 0), layer.width - vw)
        y0 = cy - vh / 2
        view = layer.resize((W, BOX_H), Image.BILINEAR, box=(x0, y0, x0 + vw, y0 + vh), reducing_gap=2.0)
        frame.paste(view, (0, BOX_Y))
        sx, sy = W / vw, BOX_H / vh

        def scr(x, y):
            return ((x - x0) * sx, BOX_Y + (y - y0) * sy)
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
        for i in [i for i in range(N - 3, N) if rows[i]["t"] <= t]:     # pulse rings on the top 3
            age = t - rows[i]["t"]
            mx, my = scr(*rows[i]["cxy"])
            rr = 14 + 10 * (1 + math.sin(age * 6))
            d.ellipse([mx - rr, my - rr, mx + rr, my + rr], outline=GOLD if i == N - 1 else TXT, width=5)
        centered(d, 250, spec["q1"], f_q1, TXT)
        centered(d, 360, spec["q2"], f_q2, GOLD)
        centered(d, 450, sub, f_sub, MUTED)
        newest = filled - 1
        if 0 <= newest < N - 3 and shown_label[0] != newest and t - shown_label[1] >= LABEL_MIN:
            shown_label[:] = [newest, t]
        cur = shown_label[0] if shown_label[0] is not None and filled <= N - 3 else -1
        if 0 <= cur < N - 3:
            r = rows[cur]
            label = f"#{r['rank']}  {r['name']}  {r['label']}"
            f_l = fit_font(label, "Inter-Bold.ttf", 44, W - 120)
            tw = d.textlength(label, font=f_l)
            y = BOX_Y + BOX_H + 80
            d.rounded_rectangle([W / 2 - tw / 2 - 28, y - 42, W / 2 + tw / 2 + 28, y + 42], 42, fill=r["c"])
            centered(d, y, label, f_l, (10, 12, 20))
            ky = y + 120
            for k in range(600):
                d.line([(240 + k, ky), (240 + k, ky + 16)], fill=ramp(k / 599))
            d.text((240, ky + 30), ends[0], font=f_small, fill=MUTED)
            d.text((840, ky + 30), ends[1], font=f_small, fill=MUTED, anchor="ra")
        for i in [i for i in range(N - 3, N) if rows[i]["t"] <= t]:
            r = rows[i]
            place = N - i
            slot = {3: 0, 2: 1, 1: 2}[place]
            cx = 190 + slot * 350
            cy = BOX_Y + BOX_H + 230
            pop = min(1.0, (t - r["t"]) / 0.25)
            sz = int(220 * (0.6 + 0.4 * pop))
            if (i, sz) not in sil_cache:
                sil_cache[(i, sz)] = silhouette(r, sz)
            sil = sil_cache[(i, sz)]
            frame.paste(sil, (cx - sz // 2, cy - sz // 2 - 40), sil)
            col = GOLD if place == 1 else TXT
            d.text((cx, cy + 110), f"#{place}", font=f_big if place == 1 else f_lab, fill=col, anchor="mm",
                   stroke_width=3 if place == 1 else 0, stroke_fill=(0, 0, 0))
            f_n = fit_font(r["name"], "Inter-Bold.ttf", 44, 330)
            d.text((cx, cy + (210 if place == 1 else 170)), r["name"], font=f_n, fill=TXT, anchor="mm")
            d.text((cx, cy + (262 if place == 1 else 222)), r["label"], font=f_small, fill=MUTED, anchor="mm")
        d.text((W - 24, H - 40), source, font=f_small, fill=(90, 98, 116), anchor="rs")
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
    return {"countries": N, "top3": [rows[i]["name"] for i in range(N - 1, N - 4, -1)], "seconds": END}


def main(argv):
    spec = json.loads(Path(argv[0]).read_text())
    prog = (lambda p: print(f"PROGRESS {p:.3f}", flush=True)) if "--progress" in argv else None
    info = render(spec, argv[1], prog)
    print("RESULT " + json.dumps(info), flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])
