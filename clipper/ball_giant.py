"""Tiny against the giant (30 Dec, innovation run).

A giant ball comes down on a tiny one. There is no trick: the tiny one bounces
between him and the floor, every hit slows him a little, and in the end he
turns around. If he is exactly 100^n times heavier, the number of hits is
always the first digits of pi (Galperin's billiards): 31,415 for n = 4. When
the last hit is in, the comma goes and a point drops in: 3.1415. The video
never says what that number is; the viewer does.

``format: "giant"``, a ``NO_PACK`` kind, plan slots only. Keep ``digits`` at 4 (31,415):
with 3 or 5 the last hit comes seconds later, when he is almost gone.

The motion is the exact solution, not a step-by-step simulation (the hits come
millions a second at the turn): with both speeds scaled by the root of the
mass, the pair is one point flying straight past the tip of a wedge of angle
``atan(10^-n)``, and every wall of the wedge it crosses is a hit. The approach
and the way back play at one real speed; the turn itself is slowed down (and
says so). Sound: the ring fill's tap and thump, nothing new.
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw

from .ball_evolution import FPS, H, W, _font
from .ball_ringfill import RingFillSim

CX, FLOOR = 540, 1560
TINY_R, GIANT_R = 50, 640
X0 = 330.0                              # the tiny one waits this far above the floor (px)
GAP0 = 470.0                            # how far the giant is at the start
V = 175.0                               # his speed, px/s
QA = 4.0                                # closer than this the turn is slowed down
SLOW_S = 4.6
REVEAL = 0.75                           # after the last hit: the point drops in
HOLD = 2.3
HOOKS = ["He's about to get crushed", "How many hits to stop a giant?", "Watch the number, not the ball"]
PALETTES = [dict(bg=(10, 9, 16), giant=(226, 62, 66), dark=(150, 30, 46), tiny=(255, 224, 92)),
            dict(bg=(8, 11, 18), giant=(92, 88, 214), dark=(54, 48, 146), tiny=(120, 240, 170)),
            dict(bg=(8, 13, 13), giant=(28, 150, 140), dark=(12, 92, 90), tiny=(255, 170, 80))]
INK = (18, 14, 22)


def giant_recipe(recipe: dict) -> dict:
    rng = random.Random(f"giant-recipe-{recipe['seed']}")
    recipe.update(hook=rng.choice(HOOKS), palette=rng.randrange(len(PALETTES)), digits=4, bed="off", ending="", loop=True)
    return recipe


def publish_text(recipe: dict) -> dict:
    n = int(recipe.get("digits") or 4)
    return {"title": (recipe.get("hook") or HOOKS[0])[:100],
            "description": (f"He is {100 ** n:,} times heavier. The small one only hits back. No tricks: the count is the "
                            "real one.\n\nLook at the number it stops on. Where have you seen it before? 👇\n\n"
                            "#satisfying #physics #simulation")}


def total_hits(n: int) -> int:
    return math.ceil(math.pi / math.atan(10.0 ** -n)) - 1


class GiantSim:
    def __init__(self, recipe: dict):
        self.recipe = recipe
        self.n = int(recipe.get("digits") or 4)
        self.th = math.atan(10.0 ** -self.n)
        self.d = X0 * 10.0 ** -self.n           # the line's distance from the tip, in giant pixels
        self.total = total_hits(self.n)
        self.t = 0.0
        self.t1 = (GAP0 - QA) / V               # the slow part starts
        self.t2 = self.t1 + SLOW_S
        self.na = self._angle(-QA) / self.th
        self.rate = X0 * V / QA ** 2            # hits a second as the slow part starts
        self.hits = 0
        self.last_at = self.done_at = None
        self.sfx: list = []
        self.events: list = []
        self.chain = [(None, "giant")]
        self.unlocked_at = {0: 0.0}
        self.best, self.spawned = 0, 1
        self.max_gap, self._prev, self._tap = 0.0, 0.0, -9.0
        self._place()

    def _angle(self, q: float) -> float:
        return math.atan2(self.d, -q)

    @property
    def slow(self) -> float:
        """0..1, how far into the turn (0 before and after it)."""
        return max(0.0, min(1.0, (self.t - self.t1) / SLOW_S)) if self.t < self.t2 else 0.0

    def _place(self):
        t = self.t
        if t <= self.t1:
            a = self._angle(-GAP0 + V * t)
        elif t >= self.t2:
            a = self._angle(QA + V * (t - self.t2))
        else:                                   # the count runs smoothly through the turn
            u = (t - self.t1) / SLOW_S
            n0, n1 = self.na, math.pi / self.th - self.na
            m = min(self.rate, 2.6 * (n1 - n0) / SLOW_S) * SLOW_S
            h = (2 * u ** 3 - 3 * u ** 2 + 1) * n0 + (u ** 3 - 2 * u ** 2 + u) * m
            a = (h + (-2 * u ** 3 + 3 * u ** 2) * n1 + (u ** 3 - u ** 2) * m) * self.th
        k = int(a / self.th)
        f = a - k * self.th
        if k % 2:
            f = self.th - f
        r = self.d / math.sin(a)
        self.gap, self.y = r * math.cos(f), r * math.sin(f) * 10.0 ** self.n
        return min(k, self.total)

    @property
    def finished(self) -> bool:
        return self.done_at is not None and self.t - self.done_at > HOLD

    @property
    def ok(self) -> bool:
        return self.hits == self.total

    def step(self):
        self.t += 1 / FPS
        k = self._place()
        if k > self.hits:
            self.max_gap = max(self.max_gap, self.t - self._prev)
            self._prev = self.t
            few = k - self.hits <= 2
            if few or self.t - self._tap > 0.07:
                self._tap = self.t
                near = 1 - min(1.0, self.gap / X0)
                self.sfx.append((self.t, "tap", 0.25 + 0.5 * near))
            self.hits = k
            if k == self.total:
                self.last_at = self.t
        if self.last_at is not None and self.done_at is None and self.t - self.last_at >= REVEAL:
            self.done_at = self.t
            self.sfx.append((self.t, "end", 1))

    music_track = RingFillSim.music_track       # the ring fill's tap and thump, as they are


class GiantPainter:
    def __init__(self, recipe: dict):
        self.recipe = recipe
        self.c = PALETTES[int(recipe.get("palette") or 0) % len(PALETTES)]
        self.hook = recipe.get("hook") or HOOKS[0]
        size = 68
        while _font(size).getlength(self.hook) > W - 80 and size > 36:
            size -= 2
        self.f_hook, self.f_n, self.f_s, self.f_kg, self.f_end = _font(size), _font(190), _font(46), _font(58), _font(84)
        self.rng = random.Random(int(recipe.get("seed") or 0))
        self.sparks: list = []
        self.body = self._ball()
        self.floor = Image.new("RGB", (W, H), self.c["bg"])
        d = ImageDraw.Draw(self.floor)
        d.rectangle([0, FLOOR, W, H], fill=tuple(int(v * 0.5 + 24) for v in self.c["bg"]))
        d.rectangle([0, FLOOR, W, FLOOR + 6], fill=(150, 146, 168))

    def _ball(self) -> Image.Image:
        S, r = 2, GIANT_R
        im = Image.new("RGBA", (2 * r * S, 2 * r * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        a, b = self.c["dark"], self.c["giant"]
        d.ellipse([0, 0, 2 * r * S - 1, 2 * r * S - 1], fill=a + (255,))
        for i in range(24):                     # lit from above
            k = i / 23
            q = r * (0.985 - 0.40 * k)
            c = tuple(int(a[j] + (b[j] - a[j]) * min(1, 0.45 + 0.55 * k)) for j in range(3))
            cy = r * (0.985 - 0.10 * k)
            d.ellipse([(r - q) * S, (cy - q) * S, (r + q) * S, (cy + q) * S], fill=c + (255,))
        return im.reduce(S)

    def _mood(self, sim) -> str:
        if sim.last_at is not None or sim.t >= sim.t2:
            return "beaten"
        if sim.t < sim.t1 - 1.0:
            return "smug"
        return "push" if sim.slow < 0.5 else "shock"

    def _giant(self, im, sim, cy, sx):
        S, r = 2, GIANT_R
        im.paste(self.body, (int(round(CX + sx - r)), int(round(cy - r))), self.body)
        mood = self._mood(sim)
        w, h = 620, 420
        p = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(p)
        ink, white = INK + (255,), (255, 255, 255, 255)
        mx, ey = w * S / 2, 130 * S
        for s in (-1, 1):
            x = mx + s * 150 * S
            e = (78 if mood in ("smug", "push") else 96) * S
            d.ellipse([x - e, ey - e, x + e, ey + e], fill=white, outline=ink, width=6 * S)
            pr = (34 if mood in ("smug", "push") else 20) * S
            py = ey + 0.45 * e
            px = x - s * 18 * S
            if mood == "beaten":                # he looks at you
                py, px = ey, x
            d.ellipse([px - pr, py - pr, px + pr, py + pr], fill=ink)
            if mood == "smug":                  # half-closed lids
                d.pieslice([x - e - 3 * S, ey - e - 3 * S, x + e + 3 * S, ey + e + 3 * S], 180, 360, fill=self.c["dark"] + (255,))
                d.line([x - e, ey, x + e, ey], fill=ink, width=9 * S)
            elif mood == "push":
                d.line([x - s * 90 * S, ey - 40 * S, x + s * 90 * S, ey - 112 * S], fill=ink, width=22 * S)
            else:
                d.line([x - s * 70 * S, ey - 128 * S, x + s * 70 * S, ey - 104 * S], fill=ink, width=14 * S)
        y = 310 * S
        if mood == "smug":
            d.arc([mx - 100 * S, y - 90 * S, mx + 130 * S, y + 30 * S], 15, 150, fill=ink, width=14 * S)
        elif mood == "push":
            d.rounded_rectangle([mx - 110 * S, y - 32 * S, mx + 110 * S, y + 32 * S], 26 * S, fill=white, outline=ink, width=8 * S)
            for i in (-2, -1, 0, 1, 2):
                d.line([mx + i * 38 * S, y - 28 * S, mx + i * 38 * S, y + 28 * S], fill=ink, width=5 * S)
        elif mood == "shock":
            d.ellipse([mx - 46 * S, y - 40 * S, mx + 46 * S, y + 56 * S], fill=ink)
        else:
            q = [(mx + i * 26 * S, y + (12 if i % 2 else -12) * S) for i in range(-4, 5)]
            d.line(q, fill=ink, width=14 * S, joint="curve")
        p = p.reduce(S)
        im.paste(p, (int(CX + sx - w / 2), int(cy + 40)), p)
        d = ImageDraw.Draw(im)
        d.text((CX + sx, cy + 0.80 * r), f"{100 ** sim.n:,} kg", font=self.f_kg, fill=(255, 255, 255), anchor="mm",
               stroke_width=5, stroke_fill=INK)

    def _tiny(self, im, sim, y, sx):
        S, r = 3, TINY_R
        heat = math.sin(math.pi * sim.slow) if sim.slow else 0.0
        c = tuple(int(a + (b - a) * 0.75 * heat) for a, b in zip(self.c["tiny"], (255, 70, 40)))
        q = 0.10 * heat * math.sin(sim.t * 95)
        rx, ry = r * (1 + q), r * (1 - q)
        w = int(r * 2.6)
        p = Image.new("RGBA", (w * S, w * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(p)
        ink, m = INK + (255,), w * S / 2
        d.ellipse([m - rx * S, m - ry * S, m + rx * S, m + ry * S], fill=c + (255,), outline=ink, width=4 * S)
        won = sim.last_at is not None
        amazed = sim.done_at is not None
        for s in (-1, 1):
            x, ey = m + s * 19 * S, m - 9 * S
            if heat > 0.05:                     # > <
                d.line([x + s * 9 * S, ey - 9 * S, x - s * 7 * S, ey, x + s * 9 * S, ey + 9 * S], fill=ink, width=5 * S, joint="curve")
                continue
            e = (13 if not amazed else 15) * S
            d.ellipse([x - e, ey - e, x + e, ey + e], fill=(255, 255, 255, 255), outline=ink, width=2 * S)
            pr = (7 if not amazed else 5) * S
            py = ey + (6 if amazed else -5) * S     # up at him, at the end down at the number
            d.ellipse([x - pr, py - pr, x + pr, py + pr], fill=ink)
        y0 = m + 22 * S
        if heat > 0.05:
            d.rounded_rectangle([m - 17 * S, y0 - 6 * S, m + 17 * S, y0 + 7 * S], 5 * S, fill=(255, 255, 255, 255), outline=ink, width=3 * S)
        elif amazed:
            d.ellipse([m - 7 * S, y0 - 7 * S, m + 7 * S, y0 + 9 * S], fill=ink)
        elif won or sim.t >= sim.t2:
            d.chord([m - 18 * S, y0 - 20 * S, m + 18 * S, y0 + 13 * S], 0, 180, fill=ink)
        else:
            d.arc([m - 11 * S, y0 - 4 * S, m + 11 * S, y0 + 16 * S], 200, 340, fill=ink, width=4 * S)
        p = p.reduce(S)
        im.paste(p, (int(round(CX + sx - w / 2)), int(round(y - w / 2))), p)
        ImageDraw.Draw(im).text((CX + sx + r + 24, y), "1 kg", font=self.f_s, fill=(255, 255, 255), anchor="lm",
                                stroke_width=4, stroke_fill=INK)

    def _number(self, d, sim):
        """The count; at the end its comma goes and a point drops in after the 3."""
        s = f"{sim.hits:,}"
        if not sim.hits:
            return
        y = 400
        if sim.last_at is not None:             # after the last hit it falls into the empty space under the tiny one
            y += 960 * max(0.0, min(1.0, (sim.t - sim.last_at - 0.3) / (REVEAL - 0.3))) ** 2
        if sim.done_at is None:
            d.text((CX, y), s, font=self.f_n, fill=(255, 255, 255), anchor="mm", stroke_width=9, stroke_fill=INK)
            d.text((CX, y + 122), "hits" if sim.hits != 1 else "hit", font=self.f_s, fill=(255, 255, 255), anchor="mm",
                   stroke_width=4, stroke_fill=INK)
            return
        a = min(1.0, (sim.t - sim.done_at) / 0.16)
        digits, gold = str(sim.hits), (255, 222, 90)
        f = _font(int(190 + 34 * (1 - a) + 14))
        one, rest = digits[0], digits[1:]
        wd = [f.getlength(one), f.getlength("."), f.getlength(rest)]
        x = CX - sum(wd) / 2
        for txt, w0, dy in ((one, wd[0], 0), (".", wd[1], -260 * (1 - a) ** 2), (rest, wd[2], 0)):
            d.text((x, y + dy), txt, font=f, fill=gold, anchor="lm", stroke_width=9, stroke_fill=INK)
            x += w0

    def frame(self, sim: GiantSim) -> Image.Image:
        im = self.floor.copy()
        slow = sim.slow
        jolt = math.sin(math.pi * slow) if slow else 0.0
        sx = 5 * jolt * math.sin(sim.t * 71)
        ty = FLOOR - TINY_R - sim.y
        gy = FLOOR - 2 * TINY_R - sim.gap - GIANT_R
        d = ImageDraw.Draw(im)
        q = max(0.25, 1 - sim.y / 700)          # shadow
        d.ellipse([CX - 60 * q, FLOOR - 5, CX + 60 * q, FLOOR + 9], fill=(6, 5, 9))
        self._giant(im, sim, gy, sx)
        self._tiny(im, sim, ty, sx * 0.6)
        d = ImageDraw.Draw(im)
        if jolt > 0.05:
            for _ in range(3):
                a = self.rng.uniform(-0.5, 0.5) + (math.pi if self.rng.random() < 0.5 else 0)
                self.sparks.append((sim.t, CX, self.rng.choice((FLOOR, FLOOR - 2 * TINY_R)), a, self.rng.uniform(500, 1100)))
        self.sparks = [s for s in self.sparks if sim.t - s[0] < 0.3]
        for t, x, y, a, v in self.sparks:
            k = sim.t - t
            x0, y0 = x + math.cos(a) * (50 + v * k), y + math.sin(a) * v * k * 0.6
            d.line([x0, y0, x0 + math.cos(a) * 26, y0 + math.sin(a) * 16], fill=(255, int(230 - 400 * k), 90), width=5)
        ease = lambda v: v * v * (3 - 2 * v)
        z = 1 + 0.45 * (ease(min(1.0, max(0.0, (sim.t - sim.t1 + 0.9) / 1.3)))
                        * (1 - ease(min(1.0, max(0.0, (sim.t - sim.t2 + 0.5) / 1.0)))))
        if z > 1.002:                           # closer for the turn, the floor stays put
            fy = FLOOR
            im = im.transform(im.size, Image.AFFINE, (1 / z, 0, CX - CX / z, 0, 1 / z, fy - fy / z), Image.BILINEAR)
        d = ImageDraw.Draw(im)
        if sim.done_at is None:
            d.text((CX, 170), self.hook, font=self.f_hook, fill=(255, 255, 255), anchor="mm", stroke_width=6, stroke_fill=INK)
        self._number(d, sim)
        if slow:
            d.text((CX, FLOOR + 70), "SLOW MOTION", font=self.f_s, fill=(190, 186, 205), anchor="mm")
        if sim.done_at is not None and sim.t - sim.done_at > 0.45:
            d.text((CX, 1500), "wait...", font=self.f_end, fill=(255, 255, 255), anchor="mm", stroke_width=7, stroke_fill=INK)
        return im
