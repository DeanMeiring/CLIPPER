"""Will it fill the whole circle? (Dean, 17 Nov).

From a reel Dean sent (230K likes, 10K shares): a hollow circle bounces
inside a big one and grows on every bounce. When it fills the space it
locks in as a coloured ring, and a new small circle starts in the middle of
the smaller space that's left, round after round, until the last one fills
the centre. Dean's notes on the first sample: the growing circle, not a new
band per bounce; bigger and smoother growth; no music, sound effects only;
and it has to really finish (the first sample's last round filled itself).

Sim + painter for ``format: "ringfill"``, a ``NO_PACK`` kind
(``ball_evolution._parts`` dispatches here). The growth is eased: a bounce
raises the circle's target size and it grows into it over ~0.15 s, so it
swells smoothly instead of jumping. Each locked ring is as thick as a share
of the space it filled (`F_BAND`), so the rounds get quicker toward the end.
The sound (``music_track``) is ours, numpy only: a tap on each bounce that
gets deeper as the circle grows, a thump when one locks in (no whoosh since 9 Dec), a
longer one on the last.
"""
from __future__ import annotations

import math
import random

import numpy as np
from PIL import Image, ImageDraw

from clipper.ball_evolution import FPS, H, SR, W, _font

END_HOLD = 1.8
SECONDS_CAP = 70.0
F_CX, F_CY, F_R0 = 540, 1010, 505      # the big circle (bigger than the sample's 470)
F_START = 14.0                         # a new circle's radius
F_STROKE = 12                          # its outline
F_GROW = 0.15                          # each bounce: +15% of the space left ...
F_GROW_ADD = 2.5                       # ... plus a little, so it always gets there
F_EASE = 14.0                          # how fast it swells into its new size (1/s)
F_SPEED = 900.0
F_SPEEDUP = 0.04                       # each round a little faster
F_BAND = 0.16                          # a locked ring is this share of the radius it filled
F_BAND_MIN = 16
F_GAP = 4
F_LAST = 52                            # below this, the next circle is the last: it fills the centre
PALETTES = [
    [(247, 214, 110), (243, 176, 86), (233, 136, 84), (220, 104, 100), (196, 80, 122), (150, 66, 140), (110, 62, 150)],
    [(140, 230, 255), (110, 190, 255), (120, 150, 250), (150, 120, 240), (190, 100, 220), (230, 90, 180)],
    [(180, 250, 170), (120, 225, 170), (80, 200, 190), (70, 160, 210), (80, 120, 220), (100, 90, 210)],
    [(255, 190, 200), (255, 150, 170), (245, 110, 140), (220, 80, 120), (180, 60, 110), (130, 50, 100)],
    # 30 Nov: more looks so a daily ring fill doesn't read as one template
    [(255, 80, 80), (255, 165, 60), (255, 230, 70), (90, 220, 110), (70, 170, 255), (150, 100, 255), (230, 90, 220)],
    [(240, 240, 240), (200, 200, 205), (160, 160, 170), (120, 120, 132), (85, 85, 98), (60, 60, 72)],
    [(80, 255, 220), (70, 220, 255), (90, 160, 255), (150, 110, 255), (220, 90, 255), (255, 80, 190)],
]
# 30 Nov: the square version ("Will it fill the whole square?"): recipe["shape"]
# == "square" -- squares grow in a square; no shape = the circle, as before
SQUARE_HOOKS = ["Will it fill the whole square?", "Square inside a square inside a square",
                "Every bounce makes the square bigger", "How many squares fit inside?",
                "Fill the square, then start again", "One more square every time"]
HOOKS = ["Will it fill the whole circle?", "Every bounce makes it bigger", "How many circles fit inside?",
         "It grows until it fits", "Fill it, then start again", "Circle inside a circle inside a circle",
         "One more circle every time", "Will the last one fill the middle?"]


def ringfill_recipe(recipe: dict) -> dict:
    rng = random.Random(f"ringfill-recipe-{recipe['seed']}")
    recipe.update(hook=rng.choice(HOOKS), palette=rng.randrange(len(PALETTES)), bed="off", ending="FULL!")
    return recipe


def rounds_for(r0: float = F_R0, gap: float = F_GAP) -> list:
    """The radius of the space at the start of every round. ``gap`` is the
    dark line between locked rings (recipe["gap"]; 0 = no gaps, 6 Dec: the
    top comment under the 32k square said it never filled because of them)."""
    out, R = [], r0
    while True:
        out.append(R)
        if R < F_LAST:
            return out
        R -= max(F_BAND_MIN, F_BAND * R) + gap


def colour(recipe: dict, k: int, n: int) -> tuple:
    pal = PALETTES[int(recipe.get("palette") or 0) % len(PALETTES)]
    t = k / max(1, n - 1) * (len(pal) - 1)
    a = int(t)
    f, b = t - a, min(a + 1, len(pal) - 1)
    return tuple(int(pal[a][i] + (pal[b][i] - pal[a][i]) * f) for i in range(3))


class RingFillSim:
    def __init__(self, recipe: dict):
        self.recipe = recipe
        self.rng = random.Random(f"ringfill-{recipe['seed']}")
        self.t = 0.0
        self.square = recipe.get("shape") == "square"
        self.plan = rounds_for(gap=float(recipe.get("gap", F_GAP)))
        self.n = len(self.plan)
        self.chain = [(None, f"circle {i + 1}") for i in range(self.n + 1)]   # (render's info: the rounds)
        self.R = F_R0
        self.round = 0
        self.locked: list = []          # (outer, inner, round, t); inner 0 = the solid centre
        self.sfx: list = []             # (t, kind, value)
        self.events: list = []          # the shared mixer's ball sounds: none
        self.unlocked_at = {0: 0.0}
        self.best = 0
        self.spawned = 1
        self.done_at = None
        self.bounces = 0
        self._spawn()

    def _spawn(self):
        self.x, self.y = float(F_CX), float(F_CY)
        self.r = self.target = F_START
        if self.round == 0 and self.recipe.get("start_r"):   # 9 Dec moonshot: a big, bold first frame
            self.r = self.target = float(self.recipe["start_r"])
        a = self.rng.uniform(0, 2 * math.pi)
        sp = F_SPEED * (1 + F_SPEEDUP * self.round)
        self.vx, self.vy = sp * math.cos(a), sp * math.sin(a)

    @property
    def finished(self) -> bool:
        return (self.done_at is not None and self.t - self.done_at > END_HOLD) or self.t > SECONDS_CAP

    @property
    def last(self) -> bool:
        return self.round == self.n - 1

    def step(self):
        dt = 1 / FPS
        self.t += dt
        if self.done_at is not None:
            return
        for _ in range(8):
            if self._move(dt / 8):
                break
        if self.t > SECONDS_CAP - END_HOLD - 0.1 and self.done_at is None:
            self.done_at = self.t

    def _move(self, dt) -> bool:
        self.r += (self.target - self.r) * min(1.0, dt * F_EASE)
        self.x += self.vx * dt
        self.y += self.vy * dt
        dx, dy = self.x - F_CX, self.y - F_CY
        d = math.hypot(dx, dy) or 1e-6
        if self.R - self.r < 2.5 and self.R - self.target < 2.5:
            return self._lock()
        if self.square:
            return self._move_square(dx, dy)
        if d + self.r >= self.R:
            nx, ny = dx / d, dy / d
            dot = self.vx * nx + self.vy * ny
            if dot > 0:
                self.vx -= 2 * dot * nx
                self.vy -= 2 * dot * ny
                a = math.atan2(self.vy, self.vx) + self.rng.uniform(-0.25, 0.25)
                sp = F_SPEED * (1 + F_SPEEDUP * self.round)
                self.vx, self.vy = sp * math.cos(a), sp * math.sin(a)
                self.target = min(self.R, self.target + F_GROW * (self.R - self.target) + F_GROW_ADD)
                self.bounces += 1
                self.sfx.append((self.t, "tap", self.r / F_R0))
            back = max(0.0, self.R - self.r - 0.5)
            self.x, self.y = F_CX + nx * min(d, back), F_CY + ny * min(d, back)
        return False

    def _move_square(self, dx: float, dy: float) -> bool:
        """The square version: an axis-aligned square (half-side r) in a square
        space (half-side R); a wall hit flips that axis, nudges the angle and
        grows it the same way as the circle."""
        hit = False
        lim = max(0.0, self.R - self.r)
        if abs(dx) >= lim and dx * self.vx > 0:
            self.vx = -self.vx
            hit = True
        if abs(dy) >= lim and dy * self.vy > 0:
            self.vy = -self.vy
            hit = True
        if hit:
            a = math.atan2(self.vy, self.vx) + self.rng.uniform(-0.25, 0.25)
            # keep clear of a straight-across bounce, which never reaches the corners
            ax = abs(math.cos(a))
            if ax < 0.25 or ax > 0.97:
                a += 0.4
            sp = F_SPEED * (1 + F_SPEEDUP * self.round)
            self.vx, self.vy = sp * math.cos(a), sp * math.sin(a)
            self.target = min(self.R, self.target + F_GROW * (self.R - self.target) + F_GROW_ADD)
            self.bounces += 1
            self.sfx.append((self.t, "tap", self.r / F_R0))
        lim = max(0.0, self.R - self.r - 0.5)
        self.x = F_CX + max(-lim, min(lim, dx))
        self.y = F_CY + max(-lim, min(lim, dy))
        return False

    def _lock(self) -> bool:
        if self.last:
            self.locked.append((self.R, 0.0, self.round, self.t))
            self.sfx.append((self.t, "end", 0))
            self.done_at = self.t
            self.unlocked_at[self.round] = self.t
            return True
        inner = self.R - max(F_BAND_MIN, F_BAND * self.R)
        self.locked.append((self.R, inner, self.round, self.t))
        self.sfx.append((self.t, "lock", self.round))
        self.round += 1
        self.unlocked_at[self.round] = self.t
        self.best = self.round
        self.R = self.plan[self.round]
        self.spawned += 1
        self._spawn()
        return True

    def music_track(self, n: int) -> np.ndarray:
        """Sound effects only (Dean: no music)."""
        mix = np.zeros(n, np.float32)
        g = np.random.default_rng(int(self.recipe.get("seed") or 0))
        last = -1.0
        tune = self.recipe.get("melody")
        if tune:                            # 14 Dec: every bounce plays the tune's next note
            from clipper import ball_melody
            mix += ball_melody.track([et for et, kind, _v in self.sfx if kind == "tap"], tune, n)
        for et, kind, v in self.sfx:
            a0 = int(et * SR)
            if a0 >= n:
                continue
            if kind == "tap":
                if tune:                    # the xylophone note is the bounce sound
                    continue
                if et - last < 0.035:
                    continue
                last = et
                f = 1400 * (1 - 0.75 * v) + 180
                ts = np.arange(int(SR * 0.09)) / SR
                w = (np.sin(2 * np.pi * f * ts) * 0.6 + g.normal(0, 1, len(ts)) * 0.25) * np.exp(-ts * 55) * 0.35
            else:
                d = 0.9 if kind == "lock" else 1.6
                ts = np.arange(int(SR * d)) / SR
                f = 110 * np.exp(-ts * 4) + 42
                thump = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-ts * (5 if kind == "lock" else 2.5))
                # 9 Dec: no noise whoosh under the thump -- viewers heard it as breathing
                w = thump * 0.8 * 0.6
            seg = mix[a0:a0 + len(w)]
            seg += w[:len(seg)].astype(np.float32)
        peak = float(np.abs(mix).max()) or 1.0
        return mix / max(1.0, peak / 0.9)


class RingFillPainter:
    SS = 2                              # rings are drawn at 2x and reduced (smooth edges)

    def __init__(self, recipe: dict):
        self.recipe = recipe
        self.bg = Image.new("RGB", (W, H), (8, 8, 10))
        d = ImageDraw.Draw(self.bg)
        self.f_hook = _font(64)
        self._fit: dict = {}
        self.f_count = _font(46)
        self.f_end = _font(104)
        self.layer = None
        self.layer_n = -1
        self._base = None

    def _rings(self, sim: RingFillSim) -> Image.Image:
        """The big circle and the locked rings, redrawn only when one locks in."""
        if self.layer is not None and self.layer_n == len(sim.locked):
            return self.layer
        S = self.SS
        im = Image.new("RGB", (W * S, H * S), (8, 8, 10))
        d = ImageDraw.Draw(im)
        R0 = F_R0 + 8
        shape = d.rectangle if sim.square else d.ellipse
        shape([S * (F_CX - R0), S * (F_CY - R0), S * (F_CX + R0), S * (F_CY + R0)], outline=(95, 85, 70), width=3 * S)
        for ro, ri, k, _t in sim.locked:
            shape([S * (F_CX - ro), S * (F_CY - ro), S * (F_CX + ro), S * (F_CY + ro)], fill=colour(self.recipe, k, sim.n))
            if ri > 0:
                shape([S * (F_CX - ri), S * (F_CY - ri), S * (F_CX + ri), S * (F_CY + ri)], fill=(8, 8, 10))
        self.layer = im.resize((W, H), Image.LANCZOS)
        self.layer_n = len(sim.locked)
        return self.layer

    def _circle(self, im: Image.Image, x: float, y: float, r: float, c: tuple, fill: bool = False, width: int = F_STROKE,
                square: bool = False):
        """A smooth circle: drawn at 2x on a patch and reduced."""
        S = self.SS
        pad = width + 4
        x0, y0 = int(x - r - pad), int(y - r - pad)
        size = int(2 * (r + pad)) + 2
        patch = Image.new("L", (size * S, size * S), 0)
        cx, cy = (x - x0) * S, (y - y0) * S
        dd = ImageDraw.Draw(patch)
        box = [cx - r * S, cy - r * S, cx + r * S, cy + r * S]
        draw = dd.rectangle if square else dd.ellipse
        if fill:
            draw(box, fill=255)
        else:
            draw(box, outline=255, width=max(1, width * S))
        mask = patch.resize((size, size), Image.LANCZOS)
        im.paste(Image.new("RGB", (size, size), c), (x0, y0), mask)

    def frame(self, sim: RingFillSim) -> Image.Image:
        im = self._rings(sim).copy()
        if sim.locked:
            ro, ri, k, tl = sim.locked[-1]
            age = sim.t - tl
            if age < 0.2:                       # a flash as it locks in
                w = (1 - age / 0.2)
                self._circle(im, F_CX, F_CY, ro + 6 + 22 * w, (255, 245, 225), width=max(2, int(6 * w)),
                             square=sim.square)
        if sim.done_at is None:
            c = colour(self.recipe, sim.round, sim.n)
            self._circle(im, sim.x, sim.y, sim.r, c, square=sim.square)
        d = ImageDraw.Draw(im)
        hook = self.recipe.get("hook") or HOOKS[0]
        f_hook = self.f_hook
        if f_hook.getlength(hook) > W - 80:     # a long hook shrinks to fit (fitting ones draw as before)
            f_hook = self._fit.get(hook) or self._fit.setdefault(
                hook, _font(max(36, int(64 * (W - 80) / f_hook.getlength(hook)))))
        d.text((W // 2, 300), hook, font=f_hook, fill=(240, 228, 205), anchor="mm")
        d.text((W // 2, 1600), f"{'Square' if sim.square else 'Circle'} {min(sim.round + 1, sim.n)}", font=self.f_count, fill=(150, 140, 120),
               anchor="mm")
        if sim.done_at is not None and sim.t - sim.done_at > 0.25:
            k = min(1.0, (sim.t - sim.done_at - 0.25) / 0.2)
            f = self.f_end if k >= 1 else _font(int(60 + 44 * k))
            d.text((W // 2, 1710), self.recipe.get("ending") or "FULL!", font=f, fill=(247, 214, 110), anchor="mm",
                   stroke_width=6, stroke_fill=(0, 0, 0))
        return im


# --- The corner (6 Dec) ------------------------------------------------------
# Dean: the square ring fill reminded viewers of the old bouncing screensaver
# logo ("I love it how it touches the corner..."). recipe["corner"] = True:
# a plain rectangle (no logo, no name) bounces straight like that screensaver,
# changes colour on every wall and leaves a stamp of itself, growing a little
# each time, until it hits a corner exactly; then it floods the box. The title
# only asks about the corner; viewers name the memory themselves. The seed
# picker keeps runs where it nearly hits a corner a few times first.
C_HW, C_HH = 74.0, 46.0          # starting half-size (the old logo's ~1.6:1 box)
C_SPEED = 430.0                  # px/s, straight lines like the screensaver
C_GROW = 0.035                   # each wall: +3.5% of the room left ...
C_MAX = 0.78                     # ... up to this share of the box
C_TOL = 1 / 90                   # both walls inside this many seconds = a corner hit
C_NEAR = 0.12                    # inside this = a near miss ("so close")
C_MIN_T = 16.0                   # no corner hit counts before this
C_NEARS = 2                      # near misses wanted before the hit
CORNER_HOOKS = ["Will it ever hit the corner?", "Wait for the corner...", "Every wall changes its colour. Corner next?",
                "How long until it hits the corner?"]


class CornerSim(RingFillSim):
    """A rectangle bouncing in the square box (half-side F_R0) like the old
    screensaver; ``sfx`` taps per wall, "end" on the corner hit."""

    def __init__(self, recipe: dict):
        self.recipe = recipe
        self.rng = random.Random(f"corner-{recipe['seed']}")
        self.t = 0.0
        self.square = True
        self.n = 1
        self.chain = [(None, "the corner"), (None, "corner")]
        self.R = F_R0
        self.round = 0
        self.locked = []
        self.sfx = []
        self.events = []
        self.unlocked_at = {0: 0.0}
        self.best = 0
        self.spawned = 1
        self.done_at = None
        self.bounces = 0
        self.hw, self.hh = C_HW, C_HH
        self.thw, self.thh = C_HW, C_HH
        self.x = F_CX + self.rng.uniform(-200, 200)
        self.y = F_CY + self.rng.uniform(-200, 200)
        a = self.rng.uniform(0.55, 1.0) * self.rng.choice([1, -1]) + self.rng.choice([0, math.pi])
        self.vx, self.vy = C_SPEED * math.cos(a), C_SPEED * math.sin(a)
        self.stamps: list = []           # (x, y, hw, hh, colour index, t)
        self.near: list = []             # times of near misses
        self.last_x = self.last_y = -9.0
        self.max_gap = 0.0
        self._last_hit = 0.0
        self.corner = None               # (x, y) of the hit
        self.ok = False

    def step(self):
        dt = 1 / FPS
        self.t += dt
        if self.done_at is not None:
            return
        for _ in range(12):
            if self._move(dt / 12):
                break
        if self.t > SECONDS_CAP - END_HOLD - 0.1 and self.done_at is None:
            self.done_at = self.t

    def _move(self, dt) -> bool:
        k = min(1.0, dt * F_EASE)
        self.hw += (self.thw - self.hw) * k
        self.hh += (self.thh - self.hh) * k
        self.x += self.vx * dt
        self.y += self.vy * dt
        lx, ly = F_R0 - self.hw, F_R0 - self.hh
        dx, dy = self.x - F_CX, self.y - F_CY
        hx = abs(dx) >= lx and dx * self.vx > 0
        hy = abs(dy) >= ly and dy * self.vy > 0
        if hx:
            self.vx = -self.vx
            self.last_x = self.t
        if hy:
            self.vy = -self.vy
            self.last_y = self.t
        self.x = F_CX + max(-lx, min(lx, dx))
        self.y = F_CY + max(-ly, min(ly, dy))
        if not (hx or hy):
            return False
        self.max_gap = max(self.max_gap, self.t - self._last_hit)
        self._last_hit = self.t
        gap = abs(self.last_x - self.last_y)
        if gap <= C_TOL and self.t >= C_MIN_T:
            # a corner: snap it exactly into the corner it reached
            self.x = F_CX + math.copysign(lx, dx)
            self.y = F_CY + math.copysign(ly, dy)
            self.corner = (self.x, self.y)
            self.stamps.append((self.x, self.y, self.hw, self.hh, self.bounces, self.t))
            self.sfx.append((self.t, "end", 0))
            self.done_at = self.t
            self.unlocked_at[1] = self.t
            self.best = 1
            self.ok = len(self.near) >= C_NEARS
            return True
        if gap <= C_NEAR and gap > C_TOL and (not self.near or self.t - self.near[-1] > 1.0):
            self.near.append(self.t)
            self.sfx.append((self.t, "near", 0))
        self.bounces += 1
        self.stamps.append((self.x, self.y, self.hw, self.hh, self.bounces, self.t))
        room_w, room_h = F_R0 * C_MAX - self.thw, F_R0 * C_MAX / 1.6 - self.thh
        self.thw += max(0.0, room_w) * C_GROW
        self.thh += max(0.0, room_h) * C_GROW
        self.sfx.append((self.t, "tap", min(1.0, self.hw / (F_R0 * C_MAX))))
        return False

    def music_track(self, n: int) -> np.ndarray:
        """The ring fill's taps and end thump, plus a soft rising "ooh" swoosh
        on a near miss (numpy, ours)."""
        mix = super().music_track(n)
        g = np.random.default_rng(int(self.recipe.get("seed") or 0) + 7)
        for et, kind, _v in self.sfx:
            if kind != "near" or True:      # 9 Dec: the near-miss swoosh is gone too (sounded like a breath)
                continue
            a0 = int(et * SR)
            ts = np.arange(int(SR * 0.5)) / SR
            noise = np.convolve(g.normal(0, 1, len(ts)), np.ones(25) / 25, "same")
            w = noise * np.sin(np.pi * ts / 0.5) * 0.35
            seg = mix[a0:a0 + len(w)]
            seg += w[:len(seg)].astype(np.float32)
        return mix


class CornerPainter(RingFillPainter):
    def __init__(self, recipe: dict):
        super().__init__(recipe)
        self.trail = None
        self.trail_n = 0

    def _col(self, i: int) -> tuple:
        pal = PALETTES[int(self.recipe.get("palette") or 4) % len(PALETTES)]
        return pal[i % len(pal)]

    def _box(self) -> Image.Image:
        if self.trail is None:
            self.trail = Image.new("RGB", (W, H), (8, 8, 10))
            d = ImageDraw.Draw(self.trail)
            R0 = F_R0 + 8
            d.rectangle([F_CX - R0, F_CY - R0, F_CX + R0, F_CY + R0], outline=(95, 85, 70), width=3)
        return self.trail

    def frame(self, sim: CornerSim) -> Image.Image:
        base = self._box()
        if self.trail_n < len(sim.stamps):          # stamps stay: the box slowly fills with colour
            ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            d = ImageDraw.Draw(ov)
            for x, y, hw, hh, i, _t in sim.stamps[self.trail_n:]:
                c = self._col(i)
                d.rectangle([x - hw, y - hh, x + hw, y + hh], fill=c + (70,), outline=c + (200,), width=3)
            base = Image.alpha_composite(base.convert("RGBA"), ov).convert("RGB")
            self.trail = base
            self.trail_n = len(sim.stamps)
        im = base.copy()
        d = ImageDraw.Draw(im)
        c = self._col(sim.bounces)
        if sim.done_at is not None:
            age = sim.t - sim.done_at
            # the hit: the box floods with its colour from the corner
            if age > 0.15:
                k = min(1.0, (age - 0.15) / 0.6)
                cx, cy = sim.corner
                r = k * 2 * 2 * F_R0
                fl = Image.new("L", (W, H), 0)
                ImageDraw.Draw(fl).ellipse([cx - r, cy - r, cx + r, cy + r], fill=255)
                box = Image.new("L", (W, H), 0)
                ImageDraw.Draw(box).rectangle([F_CX - F_R0, F_CY - F_R0, F_CX + F_R0, F_CY + F_R0], fill=255)
                from PIL import ImageChops
                im.paste(Image.new("RGB", (W, H), c), (0, 0), ImageChops.multiply(fl, box))
            if age < 0.12:
                d.rectangle([F_CX - F_R0 - 14, F_CY - F_R0 - 14, F_CX + F_R0 + 14, F_CY + F_R0 + 14],
                            outline=(255, 250, 235), width=10)
        x0, y0 = sim.x - sim.hw, sim.y - sim.hh
        d.rounded_rectangle([x0, y0, sim.x + sim.hw, sim.y + sim.hh], radius=10, fill=c,
                            outline=(250, 250, 250), width=4)
        hook = self.recipe.get("hook") or CORNER_HOOKS[0]
        f_hook = self.f_hook
        if f_hook.getlength(hook) > W - 80:
            f_hook = self._fit.get(hook) or self._fit.setdefault(
                hook, _font(max(36, int(64 * (W - 80) / f_hook.getlength(hook)))))
        d.text((W // 2, 300), hook, font=f_hook, fill=(240, 228, 205), anchor="mm")
        near = sum(1 for t in sim.near if t <= sim.t)
        d.text((W // 2, 1600), f"Bounces {sim.bounces}   ·   So close {near}", font=self.f_count,
               fill=(150, 140, 120), anchor="mm")
        for t in sim.near:                          # "SO CLOSE" pops for a moment
            if 0 <= sim.t - t < 0.7:
                d.text((W // 2, 420), "SO CLOSE!", font=self.f_count, fill=(255, 200, 90), anchor="mm",
                       stroke_width=4, stroke_fill=(0, 0, 0))
        if sim.done_at is not None and sim.t - sim.done_at > 0.25:
            k = min(1.0, (sim.t - sim.done_at - 0.25) / 0.2)
            f = self.f_end if k >= 1 else _font(int(60 + 44 * k))
            end = self.recipe.get("ending")
            end = "CORNER!" if not end or end == "FULL!" else end     # ringfill_recipe sets "FULL!"
            d.text((W // 2, 1710), end, font=f, fill=(247, 214, 110),
                   anchor="mm", stroke_width=6, stroke_fill=(0, 0, 0))
        return im
