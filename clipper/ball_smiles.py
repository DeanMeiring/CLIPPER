"""He had 36 smiles to give away (31 Dec, planning run).

A room of grey, sad balls and one golden one who is smiling. Everyone he
bumps into gets colour and a smile, and it costs him one of his: he fades,
slows down, and after the last one he is the only grey ball in the room.
Everything stops and they all look at him. Then the last one he helped comes
back and bumps him.

``format: "smiles"``, a ``NO_PACK`` kind, plan slots only. He steers himself
(he's doing it on purpose), the rest is plain bouncing. Sound: the ring
fill's tap and thump, nothing new.
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw

from .ball_evolution import FPS, H, W, _font
from .ball_ringfill import RingFillSim

CX, CY, R = 540, 960, 480
N = 36
HERO_R, BALL_R = 60, 43
FAST, SLOW = 1250.0, 620.0              # he slows down as he runs out
TURN = 9.0                              # how sharply he can steer (rad/s)
STILL = 1.7                             # the quiet part, everyone looking at him
SPACE = 270.0                           # how far the others keep from him then
BACK = 420.0                            # the one who comes back
HOLD = 2.4
SECONDS_CAP = 40.0
GREY, HERO_GREY = (92, 94, 106), (112, 114, 126)
GOLD = (255, 206, 64)
INK = (18, 14, 22)
PALETTES = [[(255, 104, 104), (255, 160, 72), (116, 222, 122), (84, 186, 255), (176, 128, 255), (250, 124, 206)],
            [(110, 236, 220), (96, 190, 255), (142, 146, 255), (204, 130, 255), (255, 130, 196), (255, 160, 130)],
            [(255, 128, 88), (255, 96, 122), (228, 100, 188), (160, 110, 236), (100, 160, 250), (90, 214, 180)]]
HOOKS = [f"He had {N} smiles to give away", "He gave every single one away", "Look what it costs him"]
ENDINGS = ["ONE CAME BACK"]


def smiles_recipe(recipe: dict) -> dict:
    rng = random.Random(f"smiles-recipe-{recipe['seed']}")
    recipe.update(hook=rng.choice(HOOKS), palette=rng.randrange(len(PALETTES)), bed="off", ending=ENDINGS[0], loop=True)
    return recipe


def publish_text(recipe: dict) -> dict:
    return {"title": (recipe.get("hook") or HOOKS[0])[:100],
            "description": (f"One happy ball, {N} sad ones, and every smile he gives away is one of his own.\n\n"
                            "Send this to someone who does this 💛\n\n#satisfying #bouncingball #animation")}


class Ball:
    __slots__ = ("x", "y", "vx", "vy", "r", "happy", "c", "ph")

    def __init__(self, x, y, r, c, ph):
        self.x, self.y, self.r, self.c, self.ph = x, y, r, c, ph
        self.vx = self.vy = 0.0
        self.happy = None                       # when it got its smile


class SmilesSim:
    def __init__(self, recipe: dict):
        self.recipe = recipe
        rng = random.Random(f"smiles-{recipe['seed']}")
        self.t = 0.0
        self.hero = Ball(CX, CY, HERO_R, 0, 0.0)
        a = rng.uniform(0, 2 * math.pi)
        self.dir = a
        self.balls: list = []
        while len(self.balls) < N:              # spread out, nobody on top of him
            gap = 14
            for _ in range(4000):
                q, d = rng.uniform(0, 2 * math.pi), (R - BALL_R - 8) * math.sqrt(rng.random())
                x, y = CX + d * math.cos(q), CY + d * math.sin(q)
                if math.hypot(x - CX, y - CY) < HERO_R + BALL_R + 26:
                    continue
                if all(math.hypot(x - b.x, y - b.y) > 2 * BALL_R + gap for b in self.balls):
                    self.balls.append(Ball(x, y, BALL_R, len(self.balls), rng.uniform(0, 6.28)))
                    break
            else:
                self.balls = []
        self.given = 0
        self.alone_at = self.back_at = self.done_at = None
        self.last: "Ball | None" = None
        self.sfx: list = []
        self.events: list = []
        self.chain = [(None, "smiles")]
        self.unlocked_at = {0: 0.0}
        self.best, self.spawned = 0, 1
        self.max_gap, self._prev = 0.0, 0.0

    @property
    def left(self) -> int:
        return N - self.given

    @property
    def finished(self) -> bool:
        return (self.done_at is not None and self.t - self.done_at > HOLD) or self.t > SECONDS_CAP

    @property
    def ok(self) -> bool:
        return self.done_at is not None and self.alone_at < 17 and self.max_gap < 1.6

    def _walls(self, b: Ball, bounce: float):
        dx, dy = b.x - CX, b.y - CY
        d = math.hypot(dx, dy)
        if d <= R - b.r:
            return
        nx, ny = dx / d, dy / d
        b.x, b.y = CX + nx * (R - b.r), CY + ny * (R - b.r)
        vn = b.vx * nx + b.vy * ny
        if vn > 0:
            b.vx -= (1 + bounce) * vn * nx
            b.vy -= (1 + bounce) * vn * ny

    def _drive(self, dt: float):
        h = self.hero
        sad = [b for b in self.balls if b.happy is None]
        sp = SLOW + (FAST - SLOW) * self.left / N
        if sad:
            t = min(sad, key=lambda b: (b.x - h.x) ** 2 + (b.y - h.y) ** 2)
            want = math.atan2(t.y - h.y, t.x - h.x)
            off = (want - math.atan2(h.vy, h.vx) + math.pi) % (2 * math.pi) - math.pi
            a = math.atan2(h.vy, h.vx) + max(-TURN * dt, min(TURN * dt, off))
            if h.vx == h.vy == 0:
                a = self.dir
            h.vx, h.vy = sp * math.cos(a), sp * math.sin(a)

    def _give(self, b: Ball):
        b.happy = self.t
        self.given += 1
        self.max_gap = max(self.max_gap, self.t - self._prev)
        self._prev = self.t
        self.sfx.append((self.t, "tap", 0.85 * self.given / N))
        if self.given == N:
            self.alone_at, self.last = self.t, b

    def step(self):
        dt, sub = 1 / FPS, 4
        self.t += dt
        h = self.hero
        if self.back_at is None and self.alone_at is not None and self.t - self.alone_at > STILL:
            self.back_at = self.t
        for _ in range(sub):
            s = dt / sub
            quiet = self.alone_at is not None and self.done_at is None
            if self.alone_at is None:
                self._drive(s)
            else:
                k = math.exp(-(3.2 if quiet else 0.9) * s)
                h.vx, h.vy = h.vx * k, h.vy * k
                if quiet:                       # he ends up alone in the middle
                    h.x += (CX - h.x) * 1.6 * s
                    h.y += (CY - h.y) * 1.6 * s
            for b in self.balls:
                if quiet:                       # everything stops
                    b.vx, b.vy = b.vx * math.exp(-5 * s), b.vy * math.exp(-5 * s)
                    dx, dy = b.x - h.x, b.y - h.y
                    d = math.hypot(dx, dy) or 1.0
                    if d < SPACE and self.back_at is None:
                        b.vx += 2600 * s * dx / d
                        b.vy += 2600 * s * dy / d
                elif b.happy is None:           # too sad to move
                    b.vx, b.vy = b.vx * math.exp(-2.5 * s), b.vy * math.exp(-2.5 * s)
                else:
                    v = math.hypot(b.vx, b.vy) or 1.0
                    aim = 190.0 if self.done_at is None else 420.0
                    f = 1 + (aim / v - 1) * min(1.0, 3 * s)
                    b.vx, b.vy = b.vx * f, b.vy * f
            if self.back_at is not None and self.done_at is None:
                b = self.last
                dx, dy = h.x - b.x, h.y - b.y
                d = math.hypot(dx, dy) or 1.0
                b.vx, b.vy = BACK * dx / d, BACK * dy / d
            for b in [h] + self.balls:
                b.x += b.vx * s
                b.y += b.vy * s
                self._walls(b, 1.0 if b is h else 0.9)
            self._bumps()

    def _bumps(self):
        every = [self.hero] + self.balls
        for i, a in enumerate(every):
            for b in every[i + 1:]:
                dx, dy = b.x - a.x, b.y - a.y
                m = a.r + b.r
                if abs(dx) >= m or abs(dy) >= m:
                    continue
                d = math.hypot(dx, dy) or 1.0
                if d >= m:
                    continue
                nx, ny = dx / d, dy / d
                hero = a is self.hero
                wa = 0.25 if hero else 0.5      # he's the heavier one
                a.x -= nx * (m - d) * wa
                a.y -= ny * (m - d) * wa
                b.x += nx * (m - d) * (1 - wa)
                b.y += ny * (m - d) * (1 - wa)
                vn = (b.vx - a.vx) * nx + (b.vy - a.vy) * ny
                if vn < 0:
                    if hero and self.alone_at is None:
                        p = 420.0 if b.happy is None else 260.0
                        b.vx, b.vy = nx * p, ny * p
                        if b.happy is None:     # he bounces off, and off to the next one
                            q = a.vx * nx + a.vy * ny
                            a.vx -= 1.7 * q * nx
                            a.vy -= 1.7 * q * ny
                    else:
                        a.vx += vn * nx * 0.95
                        a.vy += vn * ny * 0.95
                        b.vx -= vn * nx * 0.95
                        b.vy -= vn * ny * 0.95
                if hero and b.happy is None:
                    self._give(b)
                elif hero and self.back_at is not None and b is self.last and self.done_at is None:
                    self.done_at = self.t
                    self.sfx.append((self.t, "end", 1))
                    for o in self.balls:        # and the whole room jumps
                        q = math.atan2(o.y - a.y, o.x - a.x)
                        o.vx, o.vy = 700 * math.cos(q), 700 * math.sin(q)

    music_track = RingFillSim.music_track       # the ring fill's tap and thump, as they are


def _mix(a, b, k):
    k = max(0.0, min(1.0, k))
    return tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3))


class SmilesPainter:
    S = 2

    def __init__(self, recipe: dict):
        self.recipe = recipe
        self.pal = PALETTES[int(recipe.get("palette") or 0) % len(PALETTES)]
        self.hook = recipe.get("hook") or HOOKS[0]
        size = 68
        while _font(size).getlength(self.hook) > W - 80 and size > 36:
            size -= 2
        self.f_hook, self.f_s, self.f_end = _font(size), _font(44), _font(96)
        S = self.S
        self.x0, self.y0, self.w = CX - R - 20, CY - R - 20, 2 * R + 40
        self.back = {}
        for lit in (0, 1):
            im = Image.new("RGB", (self.w * S, self.w * S), (8, 8, 11))
            ImageDraw.Draw(im).ellipse([10 * S, 10 * S, (self.w - 10) * S, (self.w - 10) * S],
                                       fill=(17, 17, 22) if not lit else (34, 28, 18),
                                       outline=(92, 90, 104) if not lit else (255, 206, 64), width=8 * S)
            self.back[lit] = im

    def _face(self, d, x, y, r, c, mood: float, look, blink=False):
        """mood -1 (crying) .. 1 (beaming)."""
        S = self.S
        cx, cy, r = (x - self.x0) * S, (y - self.y0) * S, r * S
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=c, outline=INK, width=3 * S)
        e = 0.21 * r
        lx, ly = look[0] - x, look[1] - y
        m = math.hypot(lx, ly) or 1.0
        for s in (-1, 1):
            ex, ey = cx + s * 0.36 * r, cy - 0.14 * r
            if mood > 0.85:                     # happy eyes, closed
                d.arc([ex - e, ey - e * 0.8, ex + e, ey + e * 1.1], 195, 345, fill=INK, width=max(2, int(0.1 * r)))
            elif blink:
                d.line([ex - e, ey, ex + e, ey], fill=INK, width=max(2, int(0.09 * r)))
            else:
                d.ellipse([ex - e, ey - e, ex + e, ey + e], fill=(255, 255, 255))
                p = e * 0.55
                px, py = ex + 0.42 * e * lx / m, ey + 0.42 * e * ly / m
                d.ellipse([px - p, py - p, px + p, py + p], fill=INK)
            if mood < -0.3:                     # brows up in the middle
                d.line([ex + s * e * 1.1, ey - e * 1.25, ex - s * e * 0.8, ey - e * 1.95], fill=INK, width=max(2, int(0.08 * r)))
        w, y1 = 0.36 * r, cy + 0.42 * r
        if mood > 0.85:
            d.chord([cx - w * 1.15, y1 - 0.42 * r, cx + w * 1.15, y1 + 0.32 * r], 0, 180, fill=INK)
        else:                                   # one line that turns over
            pts = [(cx + w * q / 6, y1 + 0.17 * r * mood * (1 - (q / 6) ** 2) * 1.6 - 0.12 * r * mood) for q in range(-6, 7)]
            d.line(pts, fill=INK, width=max(2, int(0.1 * r)), joint="curve")

    def frame(self, sim: SmilesSim) -> Image.Image:
        S, h, t = self.S, sim.hero, sim.t
        done = sim.done_at is not None
        big = self.back[1 if done else 0].copy()
        d = ImageDraw.Draw(big)
        for b in sim.balls:
            a = 9.0 if b.happy is None else t - b.happy
            c = self.pal[b.c % len(self.pal)]
            if b.happy is not None and a < 0.45:        # the smile spreads
                g = (b.r + 6 + 60 * a / 0.45) * S
                x, y = (b.x - self.x0) * S, (b.y - self.y0) * S
                d.ellipse([x - g, y - g, x + g, y + g], outline=_mix(GOLD, (17, 17, 22), a / 0.45), width=6 * S)
        for b in sim.balls:
            c = self.pal[b.c % len(self.pal)]
            blink = (t * 0.6 + b.ph) % 3 < 0.09
            if b.happy is None:
                sigh = 1 + 0.02 * math.sin(t * 2.2 + b.ph)
                self._face(d, b.x, b.y, b.r * sigh, GREY, -1, (h.x, h.y), blink)
                continue
            a = t - b.happy
            r = b.r * (1 + 0.28 * math.exp(-a * 7) * math.cos(a * 16))
            mood = min(1.0, -1 + a / 0.10)
            if sim.alone_at is not None and not done:   # they notice
                mood = min(mood, 1 - 1.2 * min(1.0, (t - sim.alone_at) / 0.7))
                if b is sim.last and sim.back_at is not None:
                    mood = 0.8
            self._face(d, b.x, b.y, r, _mix(GREY, c, a / 0.15), mood, (h.x, h.y), blink)
        k = sim.left / N
        if done:
            a = t - sim.done_at
            col, mood = _mix(HERO_GREY, GOLD, a / 0.2), min(1.0, -1 + a / 0.08)
            r = h.r * (1 + 0.35 * math.exp(-a * 5) * math.cos(a * 14))
            look = (h.x, h.y - 100)
        else:
            col, mood, r = _mix(HERO_GREY, GOLD, k), -1 + 2 * k ** 0.8, h.r
            sad = [b for b in sim.balls if b.happy is None]
            n = min(sad, key=lambda b: (b.x - h.x) ** 2 + (b.y - h.y) ** 2) if sad else None
            look = (n.x, n.y) if n else (h.x, h.y + 100)
            if sim.back_at is not None:
                look = (sim.last.x, sim.last.y)
        self._face(d, h.x, h.y, r, col, mood, look)
        im = Image.new("RGB", (W, H), (8, 8, 11))
        im.paste(big.reduce(S), (self.x0, self.y0))
        d = ImageDraw.Draw(im)
        d.text((W // 2, 300), self.hook, font=self.f_hook, fill=(246, 240, 228), anchor="mm")
        if done:
            if t - sim.done_at > 0.25:
                d.text((W // 2, 1580), self.recipe.get("ending") or ENDINGS[0], font=self.f_end, fill=GOLD, anchor="mm")
        else:
            c = _mix(HERO_GREY, GOLD, k)
            d.text((W // 2, 1560), str(sim.left), font=_font(130), fill=c, anchor="mm")
            d.text((W // 2, 1658), "smile left" if sim.left == 1 else "smiles left", font=self.f_s, fill=(150, 146, 160), anchor="mm")
        return im
