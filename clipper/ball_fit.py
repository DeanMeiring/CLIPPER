"""He doesn't fit anywhere (2 Jan, innovation run).

A board full of holes and little shapes that pop into theirs. One half-moon
tries hole after hole and gets "nope" every time. When everyone else is in he
gives up and walks off the picture; the camera pulls back, and the board is a
giant face with no mouth. He tips over and drops in: he was the smile.

``format: "fit"``, a ``NO_PACK`` kind, plan slots only. The missing hole is on
the board from the first frame, just below the picture. Choreographed, no
physics engine. Sound: the ring fill's tap and thump, nothing new.
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw

from .ball_evolution import FPS, H, W, _font
from .ball_ringfill import RingFillSim

VIEW, VX, VY = 1040, 20, 420            # the square picture on screen
NEAR, FAR = (-30.0, 430.0), (130.0, 785.0)      # camera: centre y, half width
FACE = (0.0, 130.0, 750.0)
SLOT = (0.0, 440.0)                     # the mouth: flat side up here, out of the first view
HW = 150.0                              # his half width (and height)
#   kind, x, y of every hole
HOLES = [("bar", -235, -300), ("bar", 235, -300), ("circle", -215, -95), ("circle", 215, -95),
         ("tri", 0, 90), ("heart", -325, 185), ("heart", 325, 185)]
RAD = {"bar": 78, "circle": 74, "tri": 66, "heart": 68}
DASH, BACK, POP = 0.62, 0.42, 0.16      # he runs up, he is thrown back, a shape clicks in
FIRST = 0.55
ALONE = 1.5                             # he looks round: everyone has a place
LEAVE = 1.5                             # he walks out of the picture
LOOK = 0.55                             # he sees it
DROP = 0.5                              # and tips over into it
HOLD = 2.6
TRIES = 6
INK = (24, 18, 28)
BOARD, HOLE = (96, 92, 150), (40, 36, 68)
COL = {"bar": (110, 214, 130), "circle": (92, 170, 255), "tri": (255, 168, 72), "heart": (255, 122, 160)}
HERO = (190, 140, 255)
PALETTES = [(255, 208, 66), (255, 168, 92), (126, 222, 196)]
HOOKS = ["He doesn't fit anywhere", "Everyone has a place but him", "There's no hole for him"]
ENDINGS = ["HE WAS THE SMILE"]


def fit_recipe(recipe: dict) -> dict:
    rng = random.Random(f"fit-recipe-{recipe['seed']}")
    recipe.update(hook=rng.choice(HOOKS), palette=rng.randrange(len(PALETTES)), bed="off", ending=ENDINGS[0], loop=True)
    return recipe


def publish_text(recipe: dict) -> dict:
    return {"title": (recipe.get("hook") or HOOKS[0])[:100],
            "description": ("Every shape finds its place, except one.\n\n"
                            "Send this to someone who needs it today 💛\n\n#satisfying #animation #shapes")}


def _ease(k: float) -> float:
    k = max(0.0, min(1.0, k))
    return k * k * (3 - 2 * k)


class Piece:
    def __init__(self, kind, hx, hy, x, y, a, rng):
        self.kind, self.hx, self.hy, self.x, self.y = kind, hx, hy, x, y
        v = rng.uniform(150, 210)
        self.vx, self.vy = v * math.cos(a), v * math.sin(a)
        self.r = RAD[kind]
        self.ang, self.spin = rng.uniform(-0.5, 0.5), rng.uniform(-0.8, 0.8)
        self.go = self.home = None      # when it heads home, when it is in
        self.fx = self.fy = self.fa = 0.0


class FitSim:
    def __init__(self, recipe: dict):
        self.recipe = recipe
        rng = random.Random(f"fit-{recipe['seed']}")
        self.t = 0.0
        self.pieces = []
        for kind, hx, hy in HOLES:
            for _ in range(500):
                x, y = rng.uniform(-340, 340), rng.uniform(-370, 310)
                if (math.hypot(x - hx, y - hy) > 230 and math.hypot(x, y - 20) > 215
                        and all(math.hypot(x - p.x, y - p.y) > 165 for p in self.pieces)):
                    break
            self.pieces.append(Piece(kind, hx, hy, x, y, rng.uniform(0, 6.28), rng))
        order = list(range(len(HOLES)))
        rng.shuffle(order)
        while order[0] in (4,) or any(HOLES[a][0] == HOLES[b][0] for a, b in zip(order, order[1:])):
            rng.shuffle(order)
        # he tries a hole, is thrown back, and the one it was made for clicks in
        self.acts, t = [], FIRST
        for n, i in enumerate(order):
            if n < TRIES:
                hit = t + DASH
                self.acts.append((t, hit, i))
                self.pieces[i].go = hit + 0.12
                t = hit + BACK
            else:                       # the last one goes in over his head
                self.pieces[i].go = t + 0.1
                t += 0.45
        self.alone_at = t
        self.leave_at = t + ALONE
        self.look_at = self.leave_at + LEAVE
        self.drop_at = self.look_at + LOOK
        self.in_at = self.drop_at + DROP
        self.x, self.y, self.ang, self.squash = 0.0, 20.0, 0.0, 0.0
        self._from = (self.x, self.y)
        self._n = 0
        self._nopes = []
        self.done_at = None
        self.sfx, self.events = [], []
        self.chain = [(None, "fit")]
        self.unlocked_at = {0: 0.0}
        self.best, self.spawned, self.max_gap = 0, 1, 1.2

    @property
    def finished(self) -> bool:
        return self.t > self.in_at + HOLD

    @property
    def ok(self) -> bool:
        return self.done_at is not None

    def camera(self):
        k = _ease((self.t - self.leave_at - 0.55) / 1.5)
        return NEAR[0] + (FAR[0] - NEAR[0]) * k, NEAR[1] + (FAR[1] - NEAR[1]) * k

    def _pieces(self, dt):
        free = [p for p in self.pieces if p.home is None]
        for p in free:
            if self.t >= p.go:
                if not p.fx and not p.fy:
                    p.fx, p.fy, p.fa = p.x, p.y, p.ang
                k = (self.t - p.go) / 0.3
                e = _ease(k)
                p.x, p.y, p.ang = p.fx + (p.hx - p.fx) * e, p.fy + (p.hy - p.fy) * e, p.fa * (1 - e)
                if k >= 1:
                    p.home = self.t
                    self.sfx.append((self.t, "tap", 0.8 * sum(q.home is not None for q in self.pieces) / len(HOLES)))
                continue
            p.x, p.y = p.x + p.vx * dt, p.y + p.vy * dt
            p.ang = max(-0.6, min(0.6, p.ang + p.spin * dt))
            if abs(p.ang) >= 0.6:
                p.spin = -p.spin
            if abs(p.x) > 420 - p.r:
                p.x, p.vx = math.copysign(420 - p.r, p.x), -math.copysign(abs(p.vx), p.x)
            lo, hi = -450 + p.r, 390 - p.r
            if not lo <= p.y <= hi:
                p.vy = abs(p.vy) if p.y < lo else -abs(p.vy)
                p.y = max(lo, min(hi, p.y))
        for i, a in enumerate(free):
            for b in free[i + 1:]:
                dx, dy = b.x - a.x, b.y - a.y
                d = math.hypot(dx, dy) or 1.0
                if d < a.r + b.r and self.t < min(a.go, b.go):
                    nx, ny, q = dx / d, dy / d, (a.r + b.r - d) / 2
                    a.x, a.y, b.x, b.y = a.x - nx * q, a.y - ny * q, b.x + nx * q, b.y + ny * q
                    vn = (b.vx - a.vx) * nx + (b.vy - a.vy) * ny
                    if vn < 0:
                        a.vx, a.vy, b.vx, b.vy = a.vx + vn * nx, a.vy + vn * ny, b.vx - vn * nx, b.vy - vn * ny

    def _hero(self):
        t = self.t
        self.squash = 0.0
        if t < self.alone_at:
            act = next((a for a in reversed(self.acts) if t >= a[0]), None)
            if act is None:
                self.y = 20 + 6 * math.sin(t * 6)
                self._from = (self.x, self.y)
                return
            t0, hit, i = act
            n = self.acts.index(act)
            _, hx, hy = HOLES[i]
            hx = max(-270, min(270, hx))                # and stays in the picture
            if n != self._n - 1 and t < hit:
                self._n, self._from = n + 1, (self.x, self.y)
            fx, fy = self._from
            d = math.hypot(hx - fx, hy - fy) or 1.0
            ux, uy = (hx - fx) / d, (hy - fy) / d
            if t < hit:
                k = (t - t0) / DASH
                k = k * k * (2.2 - 1.2 * k)             # he runs at it
                self.x, self.y = fx + (hx - fx) * k, fy + (hy - fy) * k
                self.ang = 0.16 * math.sin(k * 9)
            else:                                       # nope
                if len(self._nopes) <= n:
                    self._nopes.append((hit, hx, hy))
                    self.sfx.append((t, "tap", 0.95))
                k = min(1.0, (t - hit) / BACK)
                e = 1 - (1 - k) ** 2
                back = 190.0
                gx, gy = max(-250, min(250, hx - ux * back)), max(-280, min(250, hy - uy * back))
                self.x, self.y = hx + (gx - hx) * e, hy + (gy - hy) * e - 46 * math.sin(math.pi * k)
                self.ang = 0.5 * (1 if ux > 0 else -1) * math.sin(math.pi * k)
                self.squash = math.exp(-k * 6)
        elif t < self.leave_at:
            k = _ease((t - self.alone_at) / 0.5)
            if self._n >= 0:
                self._n, self._from = -1, (self.x, self.y)
            self.x, self.y = self._from[0] * (1 - k), self._from[1] + (235 - self._from[1]) * k
            self.ang, self.squash = 0.0, 0.18 * k       # he sinks
            self._walk = (self.x, self.y)
        elif t < self.look_at:                          # little hops, out of the picture
            k = (t - self.leave_at) / LEAVE
            self.x = self._walk[0] + 330 * _ease(k)
            self.y = self._walk[1] + 330 * k - 24 * abs(math.sin(k * 4 * math.pi))
            self.ang = 0.1 * math.sin(k * 4 * math.pi)
            self._seen = (self.x, self.y)
        elif t < self.drop_at:
            self.x, self.y = self._seen
            self.ang = -0.14 * _ease((t - self.look_at) / 0.25)
        else:
            k = min(1.0, (t - self.drop_at) / DROP)
            e = _ease(k)
            sx, sy = self._seen
            # his middle sits half his height from the flat side, whichever way up he is
            self.x = sx + (SLOT[0] - sx) * e
            self.y = sy + (SLOT[1] + HW / 2 - sy) * e - 190 * math.sin(math.pi * k)
            self.ang = -0.14 - (math.pi - 0.14) * e
            if k >= 1:
                if self.done_at is None:
                    self.done_at = t
                    self.sfx.append((t, "end", 1))
                self.ang = math.pi

    def step(self):
        self.t += 1 / FPS
        self._pieces(1 / FPS)
        self._hero()

    music_track = RingFillSim.music_track       # the ring fill's tap and thump, as they are


def _mix(a, b, k):
    k = max(0.0, min(1.0, k))
    return tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3))


def _arc(cx, cy, r, a0, a1, n=14):
    return [(cx + r * math.cos(a0 + (a1 - a0) * i / n), cy + r * math.sin(a0 + (a1 - a0) * i / n)) for i in range(n + 1)]


def _round(pts, r):
    """A polygon with its corners rounded (each corner is cut by a small curve)."""
    out, n = [], len(pts)
    for i in range(n):
        (ax, ay), (bx, by), (cx, cy) = pts[i - 1], pts[i], pts[(i + 1) % n]
        da, dc = math.hypot(ax - bx, ay - by), math.hypot(cx - bx, cy - by)
        p = (bx + (ax - bx) * r / da, by + (ay - by) * r / da)
        q = (bx + (cx - bx) * r / dc, by + (cy - by) * r / dc)
        for k in range(7):
            u = k / 6
            out.append(((1 - u) ** 2 * p[0] + 2 * u * (1 - u) * bx + u * u * q[0],
                        (1 - u) ** 2 * p[1] + 2 * u * (1 - u) * by + u * u * q[1]))
    return out


P = math.pi
SHAPES = {
    "bar": _arc(54, 0, 34, -P / 2, P / 2) + _arc(-54, 0, 34, P / 2, 3 * P / 2),
    "circle": _arc(0, 0, 76, 0, 2 * P, 48),
    "tri": _round([(0, -66), (74, 58), (-74, 58)], 26),
    "heart": [(4.5 * 16 * math.sin(a) ** 3, -4.5 * (13 * math.cos(a) - 5 * math.cos(2 * a) - 2 * math.cos(3 * a) - math.cos(4 * a)) - 6)
              for a in (2 * P * i / 60 for i in range(60))],
    "hero": [(x, y + HW / 2) for x, y in _arc(0, 0, HW, -P + 0.06, -0.06, 40)]
            + _arc(HW - 22, HW / 2 - 4, 22, 0, P / 2, 6) + _arc(-HW + 22, HW / 2 - 4, 22, P / 2, P, 6),
}


class FitPainter:
    S = 2

    def __init__(self, recipe: dict):
        self.recipe = recipe
        self.lit = PALETTES[int(recipe.get("palette") or 0) % len(PALETTES)]
        self.hook = recipe.get("hook") or HOOKS[0]
        size = 74
        while _font(size).getlength(self.hook) > W - 80 and size > 36:
            size -= 2
        end, e = recipe.get("ending") or ENDINGS[0], 104
        while _font(e).getlength(end) > W - 80 and e > 40:
            e -= 2
        self.f_hook, self.end, self.f_end, self.f_no = _font(size), end, _font(e), _font(58 * self.S)
        self.mask = Image.new("L", (VIEW, VIEW), 0)
        ImageDraw.Draw(self.mask).rounded_rectangle([0, 0, VIEW - 1, VIEW - 1], 44, fill=255)

    def _poly(self, d, kind, x, y, ang, grow, fill, outline=None, width=0, sq=0.0):
        c, s = math.cos(ang), math.sin(ang)
        pts = []
        for px, py in SHAPES[kind]:
            px, py = px * grow * (1 + 0.5 * sq), py * grow * (1 - 0.6 * sq) + sq * 40
            pts.append(self.at(x + px * c - py * s, y + px * s + py * c))
        d.polygon(pts, fill=fill)
        if outline:
            d.line(pts + pts[:2], fill=outline, width=max(1, int(width * self.z)), joint="curve")

    def at(self, x, y):
        return ((x - 0.0) * self.z + VIEW * self.S / 2, (y - self.cy) * self.z + VIEW * self.S / 2)

    def _eyes(self, d, x, y, ang, r, look, mood, blink, body, k=1.0, gap=0.5):
        """Two eyes and a mouth, r = face size. k fades them into the body."""
        if k <= 0.02:
            return
        ink, white = _mix(body, INK, k), _mix(body, (255, 255, 255), k)
        c, s, z = math.cos(ang), math.sin(ang), self.z
        for side in (-1, 1):
            ex, ey = side * gap * r, -0.1 * r
            px, py = self.at(x + ex * c - ey * s, y + ex * s + ey * c)
            e = 0.27 * r * z
            if blink or mood > 0.9:
                w = max(2, int(0.11 * r * z))
                if mood > 0.9:
                    d.arc([px - e, py - e * 0.7, px + e, py + e], 195, 345, fill=ink, width=w)
                else:
                    d.line([px - e, py, px + e, py], fill=ink, width=w)
                continue
            d.ellipse([px - e, py - e, px + e, py + e], fill=white)
            lx, ly = look[0] - x, look[1] - y
            m = math.hypot(lx, ly) or 1.0
            qx, qy, q = px + 0.4 * e * lx / m, py + 0.4 * e * ly / m, e * 0.58
            d.ellipse([qx - q, qy - q, qx + q, qy + q], fill=ink)
        pts = []
        for i in range(-6, 7):
            u = i / 6
            mx, my = 0.3 * r * u, 0.42 * r + 0.2 * r * mood * (1 - u * u) - 0.08 * r * mood
            pts.append(self.at(x + mx * c - my * s, y + mx * s + my * c))
        d.line(pts, fill=ink, width=max(2, int(0.1 * r * z)), joint="curve")

    def frame(self, sim: FitSim) -> Image.Image:
        S, t = self.S, sim.t
        self.cy, half = sim.camera()
        self.z = VIEW * S / 2 / half
        done = sim.done_at is not None
        lit = _ease((t - sim.done_at) / 0.35) if done else 0.0
        wake = _ease((t - sim.done_at - 0.1) / 0.5) if done else 0.0
        big = Image.new("RGB", (VIEW * S, VIEW * S), (14, 12, 20))
        d = ImageDraw.Draw(big)
        fx, fy, fr = FACE
        pop = 1 + (0.035 * math.exp(-(t - sim.done_at) * 5) * math.cos((t - sim.done_at) * 18) if done else 0)
        board = _mix(BOARD, self.lit, lit)
        (x0, y0), (x1, y1) = self.at(fx - fr * pop, fy - fr * pop), self.at(fx + fr * pop, fy + fr * pop)
        d.ellipse([x0, y0, x1, y1], fill=board, outline=_mix((120, 116, 142), _mix(self.lit, (255, 255, 255), 0.5), lit),
                  width=int(14 * self.z))
        hole = _mix(HOLE, _mix(self.lit, INK, 0.45), lit)
        for p in sim.pieces:
            self._poly(d, p.kind, p.hx, p.hy, 0, 1.09, hole)
        self._poly(d, "hero", SLOT[0], SLOT[1] + HW / 2, math.pi, 1.06, hole)
        hero = (sim.x, sim.y)
        gone = t > sim.alone_at
        for p in sorted(sim.pieces, key=lambda q: q.home is None):
            c = _mix(COL[p.kind], {"bar": INK, "circle": INK, "tri": _mix(self.lit, (225, 110, 40), 0.6),
                                   "heart": (255, 128, 142)}[p.kind], wake)
            g, blink = 1.0, (t * 0.7 + p.hx * 0.01) % 2.6 < 0.09 and t > 0.6
            if p.home is not None:
                a = t - p.home
                g = 1 + 0.25 * math.exp(-a * 9) * math.cos(a * 22)
                mood = 1.0 if a < 0.8 and not gone else 0.5
                if gone and not done:
                    mood = -0.35
            else:
                mood = 0.5
            self._poly(d, p.kind, p.x, p.y, p.ang, g, c, _mix(INK, c, wake), 7)
            r = {"bar": 46, "circle": 56, "tri": 46, "heart": 50}[p.kind]
            self._eyes(d, p.x, p.y + (16 if p.kind == "tri" else -8 if p.kind == "heart" else 0), p.ang, r, hero, mood, blink, c, 1 - wake)
            if p.kind == "circle" and wake > 0:          # the giant's eyes light up
                k = _mix(c, (255, 255, 255), wake)
                ex, ey = self.at(p.x - 24, p.y - 26)
                e = 22 * self.z * wake
                d.ellipse([ex - e, ey - e, ex + e, ey + e], fill=k)
        # him
        if t < sim.alone_at:
            act = next((a for a in reversed(sim.acts) if t >= a[0]), sim.acts[0])
            look, mood = HOLES[act[2]][1:], (0.7 if t < act[1] else -0.9)
            if t >= act[1]:
                look = (sim.x, sim.y + 90)
        elif t < sim.leave_at:                           # looks left, looks right, looks down
            a = (t - sim.alone_at) / ALONE
            look, mood = ((sim.x + (-200 if a < 0.38 else 200 if a < 0.72 else 0), sim.y + (-60 if a < 0.72 else 200)), -1.0)
        elif t < sim.look_at:
            look, mood = (sim.x + 60, sim.y + 120), -1.0
        else:
            look, mood = (SLOT[0], SLOT[1] + 60), 0.1 if t < sim.drop_at else 0.9
        col = _mix(HERO, (150, 34, 56), wake)
        self._poly(d, "hero", sim.x, sim.y, sim.ang, 1 + 0.45 * wake, col, _mix(INK, _mix(col, INK, 0.5), wake), 7, sim.squash)
        if wake > 0:                                     # a tongue: now it's a mouth
            tx, ty = self.at(SLOT[0], SLOT[1] + HW * 0.9)
            a, b = 84 * self.z * wake, 40 * self.z * wake
            d.ellipse([tx - a, ty - b, tx + a, ty + b], fill=(255, 120, 130))
        if sim.ang > -1.2 and t < sim.in_at:
            self._eyes(d, sim.x, sim.y + 8 + sim.squash * 40, sim.ang, 84, look, mood, 2.2 < (t % 2.3), col, 1.0, 0.44)
        for at, hx, hy in sim._nopes:
            a = t - at
            if a < 0.55:
                px, py = self.at(max(-300, min(300, hx)), hy - 96 - 60 * a)
                d.text((px, py), "nope", font=self.f_no, fill=(255, 255, 255), anchor="mm",
                       stroke_width=7 * S, stroke_fill=INK)
        im = Image.new("RGB", (W, H), (14, 12, 20))
        im.paste(big.reduce(S), (VX, VY), self.mask)
        d = ImageDraw.Draw(im)
        d.text((W // 2, 300), self.hook, font=self.f_hook, fill=(246, 240, 228), anchor="mm")
        if done and t - sim.done_at > 0.3:
            d.text((W // 2, 1545), self.end, font=self.f_end, fill=self.lit, anchor="mm")
        return im
