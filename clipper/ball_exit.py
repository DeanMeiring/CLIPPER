"""Walls with a way out (24 Dec 2026). The top comment on the best walls video
("Can the ball escape its own walls?") was "How is it gonna escape if there's no
exit", so this one has an exit: recipe["walls"] + ["exit"] = "out" (it gets out
at the last moment) or "trapped" (it walls itself in with the door right there).
A square box with a gap in its top edge; everything else -- walls, colours,
camera, taps and the end thump -- is the walls video's. Plan slots only."""
import math
import random

from PIL import Image, ImageDraw

from clipper.ball_ringfill import (F_CX, F_CY, F_R0, FPS, H, W, W_Q, W_T, WallsPainter,
                                   WallsSim, _font)

X_HALF = 85                      # half the exit's width (the ball's radius is 17)
X_MIN_WALLS = 9                  # the box must be well cut up before it ends
X_MIN_T = 8.0                    # ... and it takes this long
X_NEAR = 200                     # a bounce this close to the exit that did not get out = a near miss
X_OPEN = 0.55                    # trapped: the exit was still within reach this far into the video
X_OUT_SPEED = 1.25               # it leaves a little faster than it came
GREEN = (80, 235, 130)


class ExitSim(WallsSim):
    def __init__(self, recipe: dict):
        super().__init__({**recipe, "shape": "square"})
        self.want = "trapped" if recipe.get("exit") == "trapped" else "out"
        self.gap_x = F_CX + random.Random(f"exit-{recipe['seed']}").uniform(-280, 280)
        self.out = False
        self.mids: list = []      # the middle of each path that became a wall
        self.chances = 0          # near misses: bounces close to the exit that did not get out

    def _move(self, dt) -> bool:
        if self.out:
            return True
        top = F_CY - F_R0
        # Its next step would touch the top edge inside the gap: nothing there to bounce off.
        ny, nx = self.y + self.vy * dt, self.x + self.vx * dt
        if self.vy < 0 and ny - self.r <= top and abs(nx - self.gap_x) < X_HALF - self.r - 2:
            blocked = any(min(math.hypot(nx - a, top - b) for a, b in ((w[0], w[1]), (w[2], w[3])))
                          < self.r + W_T for w in self.walls)
            if not blocked:
                self.x, self.y = nx, ny
                self.out = True
                self.vx *= X_OUT_SPEED
                self.vy *= X_OUT_SPEED
                self.sfx.append((self.t, "end", 0))
                self.done_at = self.t
                self.unlocked_at[1] = self.t
                self.best = 1
                self._judge()
                return True
        n, k, last = self.bounces, len(self.walls), self.lastp
        hit = super()._move(dt)            # True only once it is trapped
        if self.bounces > n and math.hypot(self.x - self.gap_x, self.y - top) < X_NEAR:
            self.chances += 1
        if len(self.walls) > k:
            self.mids.append(((last[0] + self.lastp[0]) / 2, (last[1] + self.lastp[1]) / 2))
        if self.done_at is not None:
            self._judge()
        return hit

    def _judge(self):
        self.ok = (self.out == (self.want == "out") and len(self.walls) >= X_MIN_WALLS
                   and self.t >= X_MIN_T and self.chances >= (1 if self.out else 2)
                   and (self.out or self._open_at(sum(w[5] < X_OPEN * self.t for w in self.walls))))

    def _open_at(self, k: int) -> bool:
        """Could the ball still reach the exit when it had made ``k`` walls?"""
        walls, (mx, my) = self.walls, self.mids[min(k, len(self.mids) - 1)]
        self.walls = walls[:k]
        m = self._map(0)
        self.walls = walls
        q = lambda x, y: (int((x - F_CX + F_R0) / W_Q), int((y - F_CY + F_R0) / W_Q))
        if m.getpixel(q(mx, my)) != 0:
            return False
        ImageDraw.floodfill(m, q(mx, my), 128)
        y = F_CY - F_R0 + 9
        free = sum(m.getpixel(q(self.gap_x + o, y)) == 128 for o in range(-X_HALF + 6, X_HALF - 5, 6))
        return free * 6 > 2 * self.r + 12          # wide enough to fit through

    def step(self):
        super().step()
        if self.out:                       # it keeps flying, out of the picture
            self.x += self.vx / FPS
            self.y += self.vy / FPS
        elif self.done_at is not None and self.cell is None:
            self.ok = False                # ran out of time


class ExitPainter(WallsPainter):
    def __init__(self, recipe: dict):
        end = recipe.get("ending")
        if not end or end == "FULL!":       # ringfill_recipe sets "FULL!"
            end = "SO CLOSE." if recipe.get("exit") == "trapped" else "IT GOT OUT!"
        super().__init__({**recipe, "shape": "square", "ending": end})
        self.f_exit = _font(44)

    def _make_base(self, sim):
        super()._make_base(sim)
        d = ImageDraw.Draw(self.base)
        top, a, b = F_CY - F_R0, sim.gap_x - X_HALF, sim.gap_x + X_HALF
        d.rectangle([a, top - 9, b, top + 5], fill=(8, 8, 10))
        for x in (a, b):                    # the door posts
            d.rounded_rectangle([x - 5, top - 16, x + 5, top + 26], radius=5, fill=GREEN)

    def _circle(self, im, x, y, r, *a, **k):
        if getattr(self, "_hide", False):    # once it's out it's drawn over the zoomed picture instead
            return
        super()._circle(im, x, y, r, *a, **k)

    def _zoom(self, im: Image.Image, sim) -> Image.Image:
        if sim.out:
            self.cam_to = (1.0, 0.0, 0.0)
        im = super()._zoom(im, sim)
        z, cx, cy = self.cam
        to = lambda x, y: (F_CX + (x - F_CX - cx) * z, F_CY + (y - F_CY - cy) * z)
        gx, gy = to(sim.gap_x, F_CY - F_R0)
        top, half = F_CY - F_R0, X_HALF * z
        d = ImageDraw.Draw(im)
        if z >= 1.01:                       # the unzoomed door posts above the box go
            d.rectangle([F_CX - F_R0 - 8, top - 17, F_CX + F_R0 + 8, top - 6], fill=(8, 8, 10))
        if gy > top - 40 and F_CX - F_R0 + 60 < gx < F_CX + F_R0 - 60:             # the exit is in view
            a, b = max(F_CX - F_R0, gx - half), min(F_CX + F_R0, gx + half)
            if z >= 1.01:
                d.rectangle([a, top - 17, b, top + 2], fill=(8, 8, 10))
                for x in (gx - half, gx + half):
                    if F_CX - F_R0 <= x <= F_CX + F_R0:
                        d.rounded_rectangle([x - 5, top - 16, x + 5, top + 26], radius=5, fill=GREEN)
            d.text((gx, top - 52), "EXIT", font=self.f_exit, fill=GREEN, anchor="mm")
        if sim.out:
            self._hide = False
            x, y = to(sim.x, sim.y)
            if y > -200:
                self._circle(im, x, y, sim.r * z, (250, 250, 250), fill=True)
                self._circle(im, x, y, (sim.r - 4) * z, self._col(len(sim.walls)), fill=True)
        return im

    def frame(self, sim) -> Image.Image:
        self._hide = sim.out
        try:
            return super().frame(sim)
        finally:
            self._hide = False
