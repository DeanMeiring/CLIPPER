"""Two balls, one box: which one traps itself first? (23 Dec moonshot)

The walls video (ball_ringfill.WallsSim) holds viewers (112-124% average
watched) but nobody argues about it or sends it on: 0-5 shares a video. So
here two balls with faces share the box. Every bounce turns the path that ball
just flew into a wall in its own colour, and the first one trapped in a cell
barely bigger than itself loses. You pick one in the first second and have
something to say at the end.

``recipe["walls"] = True`` + ``recipe["rivals"] = True`` (plan slots only).
The sounds are the walls video's own taps and end thump.
"""
from __future__ import annotations

import math

from PIL import Image, ImageDraw, ImageFilter

from .ball_evolution import W, _font
from .ball_ringfill import (F_CX, F_CY, F_R0, W_Q, W_SPEED, W_T, WallsPainter, WallsSim)

V_R = 34.0                      # the balls: bigger than the walls video's, they have faces
V_SPEED = 0.7                   # of the walls video's speed: two to follow
V_CLOSE = 8.0                   # the survivor's cell is at most (V_CLOSE * r)^2 at the end: it was close
V_MIN_WALLS = 7                 # each builds at least this many first
V_ZOOM = 2.6                    # the camera goes in on the loser ...
V_ZOOM_S = 1.15                 # ... for this long, then back out
PAIRS = [                       # name, ball colour, its walls' / fills' shades
    (("RED", (235, 64, 56), [(235, 64, 56), (250, 120, 70), (200, 40, 70)]),
     ("BLUE", (56, 128, 240), [(56, 128, 240), (70, 180, 245), (70, 90, 215)])),
    (("ORANGE", (250, 140, 40), [(250, 140, 40), (250, 185, 70), (225, 100, 40)]),
     ("PURPLE", (150, 84, 230), [(150, 84, 230), (190, 120, 245), (115, 70, 200)])),
    (("PINK", (245, 90, 160), [(245, 90, 160), (250, 140, 190), (210, 60, 130)]),
     ("GREEN", (50, 185, 100), [(50, 185, 100), (110, 215, 130), (35, 150, 100)])),
    (("RED", (214, 40, 48), [(214, 40, 48), (240, 90, 70), (170, 30, 50)]),       # Christmas; the green is
     ("GREEN", (120, 215, 110), [(120, 215, 110), (165, 235, 140), (80, 190, 100)])),   # light, so colour-blind eyes can tell
]
STATE = ("x", "y", "vx", "vy", "lastp", "armed", "hits")


def _cross(p, q, w):
    """Where the segment p-q crosses the wall w, or None."""
    ax, ay, bx, by = w[:4]
    dx, dy, ex, ey = q[0] - p[0], q[1] - p[1], bx - ax, by - ay
    den = dx * ey - dy * ex
    if abs(den) < 1e-9:
        return None
    t = ((ax - p[0]) * ey - (ay - p[1]) * ex) / den
    u = ((ax - p[0]) * dy - (ay - p[1]) * dx) / den
    return (p[0] + t * dx, p[1] + t * dy) if 0 <= t <= 1 and 0 <= u <= 1 else None


class RivalsSim(WallsSim):
    """WallsSim's ball, twice, on shared walls: each ball's state is swapped in
    for its move. ``owner[i]`` built wall i; ``loser`` is set at the trap."""

    def __init__(self, recipe: dict):
        super().__init__(recipe)
        self.r = self.target = V_R
        self.owner: list = []
        self.loser = None
        self.touched = False            # they overlapped before a wall parted them: not a good seed
        self.balls = []
        for k in (0, 1):
            a = self.rng.uniform(0, 2 * math.pi)
            x = F_CX + (-1 if k == 0 else 1) * F_R0 * self.rng.uniform(0.35, 0.55)
            y = F_CY + self.rng.uniform(-0.4, 0.4) * F_R0
            self.balls.append({"x": x, "y": y, "vx": W_SPEED * math.cos(a),
                               "vy": W_SPEED * math.sin(a), "lastp": (x, y), "armed": [], "hits": []})
        self.armed = []

    def step(self):
        from .ball_evolution import END_HOLD, FPS, SECONDS_CAP
        dt = 1 / FPS
        self.t += dt
        if self.done_at is not None:
            return
        for _ in range(10):
            for k in (0, 1):
                self._turn(k, dt / 10)
                if self.done_at is not None:
                    break
            if self.done_at is not None:
                break
        a, b = self.balls
        if math.hypot(a["x"] - b["x"], a["y"] - b["y"]) < 2 * self.r:
            self.touched = True
        if self.done_at is None and self.t > SECONDS_CAP - END_HOLD - 0.1:
            self.done_at, self.ok = self.t, False

    def _turn(self, k: int, dt: float):
        b, o = self.balls[k], self.balls[1 - k]
        for a in STATE:
            setattr(self, a, b[a])
        before = len(self.walls)
        over = self._move(dt * V_SPEED)
        for a in STATE:
            b[a] = getattr(self, a)
        if len(self.walls) > before:
            self.owner.append(k)
            self._wall_near(o, self.walls[-1])
        # the painter waits with colouring until both balls are clear of a wall
        self.armed = [p and q for p, q in zip(b["armed"], o["armed"])]
        if over:
            self.loser = k
            free = self._free(o)
            n = [self.owner.count(0), self.owner.count(1)]
            self.ok = min(n) >= V_MIN_WALLS and free <= (V_CLOSE * self.r) ** 2
            self.cell = self.cell_of(b)
            self.ok = self.ok and self.cell is not None and not self.touched

    def _wall_near(self, o: dict, w: tuple):
        """A new wall for the other ball: it stays on its centre's side, and its
        flight counts from there, so its next wall never crosses this one."""
        at = _cross(o["lastp"], (o["x"], o["y"]), w)
        if at:
            o["lastp"] = at
        ax, ay, bx, by = w[:4]
        ex, ey = bx - ax, by - ay
        L = math.hypot(ex, ey) or 1e-9
        nx, ny = -ey / L, ex / L
        s = (o["x"] - ax) * nx + (o["y"] - ay) * ny
        u = ((o["x"] - ax) * ex + (o["y"] - ay) * ey) / (L * L)
        reach = self.r + W_T / 2 + 0.5
        if abs(s) < reach and -0.02 <= u <= 1.02:
            k = (math.copysign(reach, s) - s)
            o["x"] += nx * k
            o["y"] += ny * k
        o["armed"].append(True)

    def cell_of(self, b: dict, grow: float = 0.0):
        """The part of the box ball ``b`` is in, as an "L" mask at 1/W_Q size."""
        m = self._map(grow)
        p = (int((b["x"] - F_CX + F_R0) / W_Q), int((b["y"] - F_CY + F_R0) / W_Q))
        lim = m.size[0] - 1
        near = [(p[0] + i, p[1] + j) for i in range(-3, 4) for j in range(-3, 4)]
        near = [q for q in near if 0 <= q[0] <= lim and 0 <= q[1] <= lim and m.getpixel(q) == 0]
        if not near:
            return None
        ImageDraw.floodfill(m, min(near, key=lambda q: (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2), 128)
        return m.point(lambda v: 255 if v == 128 else 0)

    def _free(self, b: dict) -> float:
        c = self.cell_of(b)
        return 1e9 if c is None else c.histogram()[255] * W_Q * W_Q


class RivalsPainter(WallsPainter):
    def __init__(self, recipe: dict):
        super().__init__(recipe)
        self.pair = PAIRS[int(recipe.get("pair") or 0) % len(PAIRS)]
        self.sim = None
        self.cells = None                # each ball's cell at the last colouring, once they're apart
        self.f_vs = _font(58)

    def _col(self, i: int) -> tuple:
        own = self.sim.owner if self.sim else []
        k = own[i] if 0 <= i < len(own) else 0
        shades = self.pair[k][2]
        return shades[sum(1 for q in own[:i] if q == k) % len(shades)]

    def _seal(self, sim: RivalsSim):
        """Colour every part of the box neither ball is in, in the colour of the
        ball whose wall cut it off."""
        cells = [sim.cell_of(b) for b in sim.balls]
        if None in cells or not sim.walls:
            return
        free = sim._map(0).point(lambda v: 255 if v == 0 else 0)
        new = Image.composite(free, Image.new("L", free.size, 0), self.fmask.point(lambda v: 255 - v))
        for c in cells:
            new.paste(0, (0, 0), c)
        new = new.filter(ImageFilter.MaxFilter(3))
        for c in cells:
            new.paste(0, (0, 0), c)
        if new.getbbox():
            # a part belongs to the ball whose cell it was cut from; while both
            # still share one cell, to the ball that built the wall
            was, last = self.cells, sim.owner[-1]
            for k in (1 - last, last):
                own = [i for i, q in enumerate(sim.owner) if q == k]
                if not own:
                    continue
                part = new
                if was is not None:
                    part = Image.composite(new, Image.new("L", new.size, 0), was[k].filter(ImageFilter.MaxFilter(5)))
                elif k != last:
                    continue
                c = tuple(int(v * 0.66) for v in self._col(own[-1]))
                self.fill.paste(Image.new("RGB", self.fill.size, c), (0, 0), part)
            self.fmask.paste(255, (0, 0), new)
            self.fill_t = sim.t
        self.cells = cells if cells[0].tobytes() != cells[1].tobytes() else None

    def _face(self, im: Image.Image, b: dict, col: tuple, sim: RivalsSim, k: int):
        """A ball with eyes that look where it flies: wide when its cell gets
        small, crossed out when it's trapped, happy when it wins."""
        S, R = 4, int(sim.r) + 4
        p = Image.new("RGBA", (2 * R * S, 2 * R * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(p)
        c, r = R * S, sim.r * S
        d.ellipse([c - r, c - r, c + r, c + r], fill=(252, 252, 252, 255))
        d.ellipse([c - r + 3 * S, c - r + 3 * S, c + r - 3 * S, c + r - 3 * S], fill=col + (255,))
        a = math.atan2(b["vy"], b["vx"])
        done = sim.done_at is not None
        for sx in (-1, 1):
            ex, ey = c + sx * 0.36 * r, c - 0.12 * r
            if done and k == sim.loser:
                q = 0.17 * r
                for u in (-1, 1):
                    d.line([ex - q, ey - u * q, ex + q, ey + u * q], fill=(20, 16, 20, 255), width=int(3.2 * S))
            elif done:
                q = 0.2 * r
                d.arc([ex - q, ey - q, ex + q, ey + q], 180, 360, fill=(20, 16, 20, 255), width=int(3.2 * S))
            else:
                q = 0.27 * r
                d.ellipse([ex - q, ey - q, ex + q, ey + q], fill=(255, 255, 255, 255))
                px, py, q2 = ex + math.cos(a) * 0.1 * r, ey + math.sin(a) * 0.1 * r, 0.14 * r
                d.ellipse([px - q2, py - q2, px + q2, py + q2], fill=(20, 16, 20, 255))
        if done and k != sim.loser:
            d.chord([c - 0.32 * r, c, c + 0.32 * r, c + 0.56 * r], 0, 180, fill=(20, 16, 20, 255))
        p = p.resize((2 * R, 2 * R), Image.LANCZOS)
        im.paste(p, (int(round(b["x"])) - R, int(round(b["y"])) - R), p)

    def frame(self, sim: RivalsSim) -> Image.Image:
        self.sim = sim
        im = self._layer(sim).copy()
        age = sim.t - self.fill_t
        if self.prev is not None and 0 <= age < self.FILL_FADE:
            im = Image.blend(self.prev, im, age / self.FILL_FADE)
        if sim.done_at is not None and sim.cell is not None:        # the loser's cell floods
            age = sim.t - sim.done_at
            s = sim.cell.width * W_Q
            mask = sim.cell.resize((s, s), Image.BILINEAR).point(lambda v: int(v * min(1.0, age / 0.35)))
            col = (255, 250, 235) if age < 0.1 else tuple(v // 3 for v in self.pair[sim.loser][1])
            im.paste(Image.new("RGB", mask.size, col), (F_CX - F_R0, F_CY - F_R0), mask)
            if self.cam_t < sim.done_at:                            # in on the loser, then back out
                b = sim.balls[sim.loser]
                lim = F_R0 * (1 - 1 / V_ZOOM)
                self.cam_to = (V_ZOOM, max(-lim, min(lim, b["x"] - F_CX)), max(-lim, min(lim, b["y"] - F_CY)))
        for i, (ax, ay, bx, by, _i, t) in enumerate(sim.walls):
            if 0 <= sim.t - t < 0.12:
                self._line(im, ax, ay, bx, by, (255, 250, 240), W_T + 2)
        for k, b in enumerate(sim.balls):
            col = self.pair[k][1]
            if sim.done_at is None:
                self._line(im, b["lastp"][0], b["lastp"][1], b["x"], b["y"], tuple(v // 2 for v in col), 5)
        for k, b in enumerate(sim.balls):
            self._face(im, b, self.pair[k][1], sim, k)
        im = self._zoom(im, sim)
        d = ImageDraw.Draw(im)
        hook = self.recipe.get("hook") or "One of them traps itself first. Pick one"
        f = self.f_hook
        if f.getlength(hook) > W - 80:
            f = self._fit.get(hook) or self._fit.setdefault(
                hook, _font(max(36, int(64 * (W - 80) / f.getlength(hook)))))
        d.text((W // 2, 270), hook, font=f, fill=(240, 228, 205), anchor="mm")
        for k, x, anchor in ((0, W // 2 - 60, "rm"), (1, W // 2 + 60, "lm")):
            d.text((x, 375), self.pair[k][0], font=self.f_vs, fill=self.pair[k][1], anchor=anchor)
        d.text((W // 2, 375), "or", font=self.f_count, fill=(150, 140, 120), anchor="mm")
        d.text((W // 2, 1600), f"Walls {len(sim.walls)}", font=self.f_count, fill=(150, 140, 120), anchor="mm")
        if sim.done_at is not None and sim.loser is not None and sim.t - sim.done_at > 0.25:
            k = min(1.0, (sim.t - sim.done_at - 0.25) / 0.2)
            end = f"{self.pair[1 - sim.loser][0]} SURVIVES!"
            fe = _font(int(60 + 44 * k))
            if fe.getlength(end) > W - 60:
                fe = _font(int(fe.size * (W - 60) / fe.getlength(end)))
            d.text((W // 2, 1710), end, font=fe, fill=self.pair[1 - sim.loser][1], anchor="mm", stroke_width=6,
                   stroke_fill=(0, 0, 0))
        return im

    def _zoom(self, im: Image.Image, sim: RivalsSim) -> Image.Image:
        """No camera while both play; in on the loser at the trap, then back out."""
        dt, self.cam_t = max(0.0, sim.t - self.cam_t), sim.t
        if sim.done_at is None:
            return im
        to = self.cam_to if sim.t - sim.done_at < V_ZOOM_S else (1.0, 0.0, 0.0)
        k = min(1.0, dt * 7.0)
        z0, x0, y0 = self.cam
        self.cam = (math.exp(math.log(z0) + (math.log(to[0]) - math.log(z0)) * k),
                    x0 + (to[1] - x0) * k, y0 + (to[2] - y0) * k)
        z, cx, cy = self.cam
        if z < 1.01:
            return im
        half = F_R0 / z
        lim = F_R0 - half
        cx, cy = max(-lim, min(lim, cx)), max(-lim, min(lim, cy))
        view = im.resize((2 * F_R0, 2 * F_R0), Image.BICUBIC,
                         box=(F_CX + cx - half, F_CY + cy - half, F_CX + cx + half, F_CY + cy + half))
        out = im.copy()
        out.paste(view, (F_CX - F_R0, F_CY - F_R0),
                  self.inside.crop((F_CX - F_R0, F_CY - F_R0, F_CX + F_R0, F_CY + F_R0)))
        return out
