"""It makes no sense until the last ball (Dean approved the sound, 23 Dec).

From a reel Dean sent ("Math Functions You Can Hear", 2M likes, 550K shares):
parts you hear one by one, then all together. Ours: five balls drop onto their
own pads one bar apart, each hopping to its own off-beat pattern, so it sounds
random and a bit annoying. The big pad in the middle stays empty. Then
everything freezes in mid-air for a beat, the small balls look up, the big
ball falls through the frozen scene, and from its landing on every hop fits
the beat it plays.

``format: "beat"``, a ``NO_PACK`` kind, plan slots only. The sound is exactly
the sample Dean said go to: the ring fill's tap and thump, no melody. Changing
``PARTS``, ``BPM`` or ``music_track`` changes it, so that needs his go again.
"""
from __future__ import annotations

import bisect
import math
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from .ball_evolution import FPS, H, SR, W, _font

BPM = 112
ST = 60 / BPM / 4                       # one step (a sixteenth)
BAR = 16 * ST
PAUSE = 6                               # after this many bars everything hangs for HANG steps
HANG = 4
BARS = 11
T_LAND = PAUSE * BAR + HANG * ST        # the big ball lands
T_END = BARS * BAR + HANG * ST          # they all land at once
END_HOLD = 1.8
# (tap depth 0..1, volume, steps of the bar it lands on); ball k joins in bar k
PARTS = [(0.0, .8, (3, 6, 10)), (.35, .75, (2, 6, 10, 14)), (.62, .85, (7, 9, 15)),
         (.12, .4, (1, 5, 9, 13)), (1.0, 1.5, (4, 12))]
G = 3400.0                              # px/s^2: a longer wait is a higher hop
FLOOR = 1330
BALLS = [(229, 46), (95, 58), (793, 64), (647, 52), (965, 78), (435, 130)]     # x, radius; the last is the big one
HOOKS = ["It makes no sense until the last ball", "Wait for the big one", "Sounds broken. Wait for the last ball",
         "Why is every ball off beat?"]
PALETTES = [
    [(255, 214, 64), (72, 209, 232), (255, 122, 92), (150, 230, 110), (190, 130, 255), (255, 70, 120)],
    [(130, 235, 255), (255, 190, 80), (120, 160, 255), (255, 130, 190), (110, 230, 170), (255, 236, 200)],
    [(255, 160, 70), (250, 240, 130), (110, 210, 190), (255, 110, 110), (240, 150, 210), (90, 140, 255)],
]


def beat_recipe(recipe: dict) -> dict:
    rng = random.Random(f"beat-recipe-{recipe['seed']}")
    recipe.update(hook=rng.choice(HOOKS), palette=rng.randrange(len(PALETTES)), bed="off", ending="NOW IT MAKES SENSE")
    return recipe


def publish_text(recipe: dict) -> dict:
    return {"title": (recipe.get("hook") or HOOKS[0])[:100],
            "description": ("Five balls, five rhythms that don't fit. Then the big one lands.\n\n"
                            "Which ball annoyed you the most before the drop? 👇"
                            "\n\n#satisfying #bouncingball #rhythm")}


def _hits() -> list:
    """When each ball lands, on the clock that stands still during the hang."""
    out = [[b * BAR + s * ST for b in range(k, BARS) for s in pat] + [BARS * BAR]
           for k, (_v, _vol, pat) in enumerate(PARTS)]
    out.append([b * BAR + s * ST for b in range(PAUSE, BARS) for s in (0, 4, 8, 12)] + [BARS * BAR])
    return out


class BeatSim:
    def __init__(self, recipe: dict):
        self.recipe = recipe
        self.t = 0.0
        self.hits = _hits()
        self.chain = [(None, f"ball {i + 1}") for i in range(len(BALLS))]
        self.events: list = []
        self.unlocked_at = {k: self.real(h[0]) for k, h in enumerate(self.hits)}
        self.max_gap = 0.0
        self.best = 0
        self.spawned = 1
        self.done_at = None
        self.ok = True

    @staticmethod
    def real(tau: float) -> float:
        return tau if tau < PAUSE * BAR else tau + HANG * ST

    def clock(self) -> float:
        p = PAUSE * BAR
        return self.t if self.t < p else max(p, self.t - HANG * ST)

    @property
    def frozen(self) -> bool:
        return PAUSE * BAR <= self.t < T_LAND

    @property
    def finished(self) -> bool:
        return self.done_at is not None and self.t - self.done_at > END_HOLD

    def step(self):
        self.t += 1 / FPS
        self.best = max(k for k in range(len(BALLS)) if k == 0 or self.t >= self.unlocked_at[k])
        self.spawned = self.best + 1
        if self.done_at is None and self.t >= T_END:
            self.done_at = self.t

    def height(self, k: int) -> tuple:
        """(px above its pad, seconds since its last landing)."""
        h, big = self.hits[k], k == len(BALLS) - 1
        if self.t >= T_END:                         # they all fly off together: the loop starts empty again
            a = self.t - T_END
            return 1500 * a + 500 * a * a, a
        # the big ball falls in real time, through the frozen scene
        now = self.t - HANG * ST if big else self.clock()
        i = bisect.bisect_right(h, now)
        if i == 0:                                  # still falling in
            return G * (h[0] - now) ** 2 / 2, 9.0
        a, b = h[i - 1], h[i]
        return G * (now - a) * (b - now) / 2, now - a

    def music_track(self, n: int) -> np.ndarray:
        """The approved sample, step for step."""
        g = np.random.default_rng(3)
        mix = np.zeros(max(n, int(SR * (T_END + 2))))

        def put(t, w):
            a = int(t * SR)
            seg = mix[a:a + len(w)]
            seg += w[:len(seg)]

        def tap(v, vol):
            f = 1400 * (1 - .75 * v) + 180
            t = np.arange(int(SR * .09)) / SR
            return (np.sin(2 * np.pi * f * t) * .6 + g.normal(0, 1, len(t)) * .25) * np.exp(-t * 55) * .52 * vol

        def thump(vol, d, k):
            t = np.arange(int(SR * d)) / SR
            f = 110 * np.exp(-t * 4) + 42
            return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * k) * .48 * vol

        for (v, vol, _p), h in zip(PARTS, self.hits):
            for tau in h[:-1]:
                put(self.real(tau), tap(v, vol))
        for tau in self.hits[-1][:-1]:
            put(self.real(tau), thump(1.05, .45, 9))
        put(T_END, thump(1.4, 1.6, 2.5))
        for v, vol, _p in PARTS:
            put(T_END, tap(v, vol))
        return (mix * .9 / np.abs(mix).max())[:n].astype(np.float32)


class BeatPainter:
    def __init__(self, recipe: dict):
        self.recipe = recipe
        self.pal = PALETTES[int(recipe.get("palette") or 0) % len(PALETTES)]
        hook = recipe.get("hook") or HOOKS[0]
        size = 64
        while _font(size).getlength(hook) > W - 80 and size > 36:
            size -= 2
        self.hook, self.f_hook = hook, _font(size)
        ending, size = recipe.get("ending") or "", 92
        while ending and _font(size).getlength(ending) > W - 90:
            size -= 2
        self.ending, self.f_end = ending, _font(size)
        self.f_q = _font(150)
        self.bg = Image.new("RGB", (W, H), (9, 9, 13))
        # the light that comes on when the big ball lands, and pulses with it
        c = self.pal[-1]
        glow = Image.new("L", (W // 8, H // 8), 0)
        ImageDraw.Draw(glow).ellipse((-30, FLOOR // 8 - 105, W // 8 + 30, FLOOR // 8 + 45), fill=255)
        glow = glow.filter(ImageFilter.GaussianBlur(26)).resize((W, H), Image.BICUBIC)
        self.lit = Image.composite(Image.new("RGB", (W, H), tuple(int(v * 0.62) for v in c)),
                                   Image.new("RGB", (W, H), tuple(int(v * 0.10) + 6 for v in c)), glow)

    def _ball(self, im, k: int, x: float, up: float, since: float, sim: BeatSim):
        r = BALLS[k][1]
        # squash for a moment as it lands
        q = 0.26 * (1 - since / 0.10) if since < 0.10 and up < r else 0.0
        rx, ry = r * (1 + q * 0.7), r * (1 - q)
        S, m = 3, 4
        wd, ht = int(2 * (rx + m)), int(2 * (ry + m))
        p = Image.new("RGBA", (wd * S, ht * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(p)
        cx, cy = wd * S / 2, ht * S / 2
        c = self.pal[k]
        d.ellipse([cx - rx * S, cy - ry * S, cx + rx * S, cy + ry * S], fill=c + (255,))
        happy = sim.t >= T_LAND
        big = k == len(BALLS) - 1
        ink = (18, 14, 22, 255)
        for s in (-1, 1):
            ex, ey, e = cx + s * 0.36 * rx * S, cy - 0.10 * ry * S, 0.25 * r * S
            if happy:
                d.arc([ex - e, ey - e * 0.8, ex + e, ey + e * 1.2], 190, 350, fill=ink, width=max(3, int(0.10 * r * S)))
                continue
            d.ellipse([ex - e, ey - e, ex + e, ey + e], fill=(255, 255, 255, 255))
            px, py = 0.0, (0.35 if big else 0.1) * e
            if sim.frozen and not big:                       # they all look up at it
                a = math.atan2(-700, BALLS[-1][0] - x)
                px, py = math.cos(a) * 0.45 * e, math.sin(a) * 0.45 * e
            pr = 0.5 * e
            d.ellipse([ex + px - pr, ey + py - pr, ex + px + pr, ey + py + pr], fill=ink)
            if not sim.frozen and not big:                   # an annoyed brow
                d.line([ex + s * e * 1.05, ey - e * 1.15, ex - s * e * 1.05, ey - e * 0.55],
                       fill=ink, width=max(3, int(0.11 * r * S)))
        if happy:
            q2 = 0.30 * r * S
            d.chord([cx - q2, cy + 0.12 * r * S, cx + q2, cy + 0.12 * r * S + 1.5 * q2], 0, 180, fill=ink)
        else:
            q2 = 0.16 * r * S
            d.line([cx - q2, cy + 0.42 * r * S, cx + q2, cy + 0.42 * r * S], fill=ink, width=max(3, int(0.09 * r * S)))
        p = p.resize((wd, ht), Image.LANCZOS)
        im.paste(p, (int(round(x - wd / 2)), int(round(FLOOR - up - ry - ht / 2))), p)

    def frame(self, sim: BeatSim) -> Image.Image:
        on = sim.t - T_LAND
        if on >= 0:
            _u, since = sim.height(len(BALLS) - 1)
            k = 0.55 + 0.45 * math.exp(-since * 6)
            if sim.done_at is not None:
                k *= max(0.0, 1 - (sim.t - T_END) / END_HOLD)          # dark again for the loop
            im = Image.blend(self.bg, self.lit, k)
        else:
            im = self.bg.copy()
        d = ImageDraw.Draw(im)
        pos = [sim.height(k) for k in range(len(BALLS))]
        for k, (x, r) in enumerate(BALLS):
            big, c = k == len(BALLS) - 1, self.pal[k]
            hit = math.exp(-pos[k][1] * 9)
            half = r + 8
            joined = sim.t >= sim.unlocked_at[k]
            base = 0.75 if joined else 0.28
            if big and not joined:                                      # the empty pad: something's missing
                base = 0.28 + 0.14 * math.sin(sim.t * 4.5)
            col = tuple(int(v * base + (255 - v * base) * 0.75 * hit) for v in c)
            y = FLOOR + 5 + 7 * hit
            d.rounded_rectangle([x - half, y, x + half, y + 20], 10, fill=col)
            if hit > 0.08 and joined:
                g = (1 - hit) * (150 if big else 60)
                d.rounded_rectangle([x - half - g, y + 34 + g * 0.25, x + half + g, y + 38 + g * 0.25], 2,
                                    fill=tuple(int(im.getpixel((int(x), 1500))[i] * (1 - hit) + c[i] * hit) for i in range(3)))
        if sim.t < T_LAND:                                              # who's missing: its outline waits on the pad
            x, r = BALLS[-1]
            v = 0.62 + 0.2 * math.cos(sim.t * 4.5)
            c = tuple(int(q * v) for q in self.pal[-1])
            box = [x - r, FLOOR - 2 * r, x + r, FLOOR]
            for a in range(0, 360, 24):
                d.arc(box, a + sim.t * 20, a + 14 + sim.t * 20, fill=c, width=6)
            d.text((x, FLOOR - r), "?", font=self.f_q, fill=c, anchor="mm")
        for k, (x, r) in enumerate(BALLS):
            up, since = pos[k]
            if up < FLOOR + 2 * r and (k < len(BALLS) - 1 or sim.t > T_LAND - 1.2):
                self._ball(im, k, x, up, since, sim)
        if 0 <= on < 0.35:                                              # the landing shakes the picture
            a = (1 - on / 0.35) * 16
            im = im.transform(im.size, Image.AFFINE, (1, 0, 0, 0, 1, a * math.cos(on * 70)), Image.BILINEAR)
        d = ImageDraw.Draw(im)
        d.text((W // 2, 300), self.hook, font=self.f_hook, fill=(245, 238, 225), anchor="mm")
        if sim.done_at is not None and self.ending:
            d.text((W // 2, 1465), self.ending, font=self.f_end, fill=(255, 255, 255), anchor="mm",
                   stroke_width=6, stroke_fill=(0, 0, 0))
        return im
