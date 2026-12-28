"""Hanging by a string (28 Dec, planning run).

"Every bounce cuts a string" is the fastest-growing idea in the niche this
month (1.4M and 700k on channels under 2K subs), but there the strings hold
nothing. Ours hold somebody: a big ball sleeps in a hammock of coloured
strings, a small ball bounces around and snaps the string of every coloured
tile it hits. He wakes up, starts to swing, and watches the last one. When it
goes he hangs in the air for a moment, the small ball drops to the floor,
looks up, and he lands on it.

``format: "strings"``, a ``NO_PACK`` kind, plan slots only. Nothing decides
when a string goes but the bounces; the small ball turns a little (at most
``AIM``) on each one, toward a tile that's left when there is one in reach.
Sound: the ring fill's tap and thump, nothing new.
"""
from __future__ import annotations

import math
import random

from PIL import Image, ImageDraw

from .ball_evolution import FPS, H, W, _font
from .ball_ringfill import RingFillSim

CX, CY, R = 540, 985, 480
N = 18                                  # strings, one per coloured tile
ARC = (152, 388)                        # the tiles run over the top, from low left to low right (degrees)
GUY_R, BALL_R = 104, 30
SPEED = 1250.0
AIM = 0.30                              # the most a bounce may turn (rad)
G = 1500.0
STIFF, DAMP = 260.0, 1.1                # a string pulls (never pushes); the swing dies down slowly
HANG = 0.75                             # the moment in the air after the last string
FALL_G = 5200.0
HOLD = 2.0
SECONDS_CAP = 40.0
HOOKS = ["He's hanging by a string", "Don't cut the last one", "Someone should wake him up",
         "Every bounce cuts one string"]
ENDINGS = ["WORTH IT?", "HAD IT COMING"]
PALETTES = [[(255, 92, 92), (255, 170, 60), (255, 228, 80), (110, 225, 120), (80, 180, 255), (170, 120, 255), (250, 110, 210)],
            [(120, 240, 255), (90, 180, 255), (130, 140, 255), (190, 120, 255), (250, 110, 220), (255, 120, 150), (255, 190, 120)],
            [(255, 236, 130), (255, 200, 80), (255, 150, 80), (255, 105, 95), (235, 85, 135), (180, 90, 190), (120, 110, 230)]]
GUYS = [(255, 214, 90), (140, 226, 170), (255, 160, 190)]
INK = (18, 14, 22)


def strings_recipe(recipe: dict) -> dict:
    rng = random.Random(f"strings-recipe-{recipe['seed']}")
    recipe.update(hook=rng.choice(HOOKS), palette=rng.randrange(len(PALETTES)), bed="off", ending=rng.choice(ENDINGS), loop=True)
    return recipe


def publish_text(recipe: dict) -> dict:
    return {"title": (recipe.get("hook") or HOOKS[0])[:100],
            "description": (f"He was asleep. {N} strings held him up, and every coloured tile the small ball hits "
                            "cuts one.\n\nWhose side are you on? 👇\n\n#satisfying #bouncingball #simulation")}


def tile(k: int) -> float:
    """The middle of tile k, in radians (0 = right, clockwise on screen)."""
    a, b = ARC
    return math.radians(a + (b - a) * (k + 0.5) / N)


class StringsSim:
    def __init__(self, recipe: dict):
        self.recipe = recipe
        rng = self.rng = random.Random(f"strings-{recipe['seed']}")
        self.t = 0.0
        self.alive = [True] * N
        self.cut: list = []                     # (t, tile, where it was tied)
        self.gx, self.gy, self.gu, self.gv = float(CX), float(CY), 0.0, 0.0
        self.rest = [R * 0.985] * N
        self._settle()
        a = rng.uniform(0.15, math.pi - 0.15)   # starts below him
        self.x, self.y = CX + (GUY_R + 120) * math.cos(a), CY + (GUY_R + 120) * math.sin(a)
        b = rng.uniform(0, 2 * math.pi)
        self.vx, self.vy = SPEED * math.cos(b), SPEED * math.sin(b)
        self.sfx: list = []
        self.events: list = []
        self.hits = self.misses = 0             # misses: wall hits while one string is left
        self.bumped = -9.0
        self.last_at = self.free_at = self.done_at = None
        self.chain = [(None, "strings")]
        self.unlocked_at = {0: 0.0}
        self.best, self.spawned = 0, 1
        self.max_gap, self._prev = 0.0, 0.0
        self.squash = 0.0

    # -- the hanging ball
    def _pull(self, dt: float):
        n = max(1, sum(self.alive))
        ax, ay = 0.0, G
        for k, on in enumerate(self.alive):
            if not on:
                continue
            tx, ty = CX + R * math.cos(tile(k)) - self.gx, CY + R * math.sin(tile(k)) - self.gy
            d = math.hypot(tx, ty) or 1.0
            over = d - self.rest[k]
            if over > 0:
                f = STIFF * over * (0.45 + 0.55 * 4 / max(4, n))
                ax += f * tx / d
                ay += f * ty / d
        self.gu += (ax - DAMP * self.gu) * dt
        self.gv += (ay - DAMP * self.gv) * dt
        self.gx += self.gu * dt
        self.gy += self.gv * dt
        dx, dy = self.gx - CX, self.gy - CY     # he can swing into the wall
        d, lim = math.hypot(dx, dy), R - GUY_R - 10
        if d > lim:
            nx, ny = dx / d, dy / d
            self.gx, self.gy = CX + nx * lim, CY + ny * lim
            vn = self.gu * nx + self.gv * ny
            if vn > 0:
                self.gu -= 1.4 * vn * nx
                self.gv -= 1.4 * vn * ny

    def _settle(self):
        for _ in range(1500):
            self._pull(1 / 240)
            self.gu *= 0.97
            self.gv *= 0.97
        self.gu = self.gv = 0.0

    # -- the small ball
    def _ahead(self, a: float) -> "int | None":
        """The tile a ball leaving here at angle ``a`` reaches, if its string is still there and he isn't in the way."""
        dx, dy = math.cos(a), math.sin(a)
        px, py = self.x - CX, self.y - CY
        lim = R - BALL_R
        b = px * dx + py * dy
        s = -b + math.sqrt(max(0.0, b * b - px * px - py * py + lim * lim))
        if s < 60:
            return None
        gx, gy = self.gx - self.x, self.gy - self.y
        along = gx * dx + gy * dy
        if 0 < along < s and abs(gx * dy - gy * dx) < GUY_R + BALL_R + 6:
            return None
        k = self._tile_at(px + dx * s, py + dy * s)
        return k if k is not None and self.alive[k] else None

    @staticmethod
    def _tile_at(px: float, py: float) -> "int | None":
        a = math.degrees(math.atan2(py, px)) % 360
        for q in (a, a + 360):
            if ARC[0] <= q < ARC[1]:
                return int((q - ARC[0]) / (ARC[1] - ARC[0]) * N)
        return None

    def _turn(self):
        a = math.atan2(self.vy, self.vx)
        inward = math.atan2(CY - self.y, CX - self.x)
        off = (a - inward + math.pi) % (2 * math.pi) - math.pi
        a = inward + max(-1.05, min(1.05, off))         # never skims along the wall
        opts = [a + self.rng.uniform(-AIM, AIM) for _ in range(5)]
        left = sum(self.alive)
        pick = opts[0]
        if left > 1 or self.misses >= 3:        # the last one is luck for a while: that's the nervous part
            pick = next((o for o in opts if self._ahead(o) is not None), opts[0])
        self.vx, self.vy = SPEED * math.cos(pick), SPEED * math.sin(pick)

    def _fly(self, dt: float):
        self.x += self.vx * dt
        self.y += self.vy * dt
        dx, dy = self.x - self.gx, self.y - self.gy
        d = math.hypot(dx, dy) or 1.0
        if d < GUY_R + BALL_R:                  # bumps into him
            nx, ny = dx / d, dy / d
            self.x, self.y = self.gx + nx * (GUY_R + BALL_R), self.gy + ny * (GUY_R + BALL_R)
            vn = self.vx * nx + self.vy * ny
            if vn < 0:
                self.vx -= 2 * vn * nx
                self.vy -= 2 * vn * ny
                self.gu -= nx * 150
                self.gv -= ny * 150
                self.bumped = self.t
                self.sfx.append((self.t, "tap", 0.9))
        dx, dy = self.x - CX, self.y - CY
        d = math.hypot(dx, dy)
        if d <= R - BALL_R:
            return
        nx, ny = dx / d, dy / d
        self.x, self.y = CX + nx * (R - BALL_R), CY + ny * (R - BALL_R)
        vn = self.vx * nx + self.vy * ny
        if vn <= 0:
            return
        self.vx -= 2 * vn * nx
        self.vy -= 2 * vn * ny
        k = self._tile_at(dx, dy)
        self.hits += 1
        left = sum(self.alive)
        self.sfx.append((self.t, "tap", 0.75 * (1 - left / N)))
        if k is not None and self.alive[k]:
            self.alive[k] = False
            self.cut.append((self.t, k, (self.gx, self.gy)))
            self.max_gap = max(self.max_gap, self.t - self._prev)
            self._prev = self.t
            if left == 2:
                self.last_at = self.t
            elif left == 1:
                self.free_at = self.t
                self.fx, self.fy = self.x, self.y
                self.hx, self.hy = self.gx, self.gy
                return
        elif left == 1:
            self.misses += 1
        self._turn()

    @property
    def finished(self) -> bool:
        return (self.done_at is not None and self.t - self.done_at > HOLD) or self.t > SECONDS_CAP

    @property
    def ok(self) -> bool:
        """A nervous last string (missed at least twice), held from above, and room to fall."""
        if self.free_at is None:
            return False
        a = math.degrees(tile(self.cut[-1][1]))
        return self.misses >= 2 and 2.2 <= self.free_at - self.last_at <= 6.5 and 205 < a < 335 and self.hy < CY + 120

    def step(self):
        dt, sub = 1 / FPS, 4
        self.t += dt
        if self.free_at is None:
            for _ in range(sub):
                self._pull(dt / sub)
                if self.free_at is None:
                    self._fly(dt / sub)
            return
        a = self.t - self.free_at
        k = min(1.0, a / 0.6)                   # the small ball drops to the floor under him
        floor = CY + R - BALL_R
        self.x = self.fx + (CX - self.fx) * k
        self.y = self.fy + (floor - self.fy) * k * k
        self.gu = self.gv = 0.0
        if a < HANG:
            self.gx, self.gy = self.hx, self.hy
            return
        f = a - HANG
        end = CY + R - GUY_R - 4
        self.gy = min(end, self.hy + FALL_G * f * f / 2)
        self.gx = self.hx + (CX - self.hx) * min(1.0, (self.gy - self.hy) / max(1.0, end - self.hy))
        if self.gy + GUY_R > floor - BALL_R:    # ...and he's on it
            self.squash = min(1.0, (self.gy + GUY_R - floor + BALL_R) / (2 * BALL_R - 14))
        if self.gy >= end and self.done_at is None:
            self.done_at = self.t
            self.sfx.append((self.t, "end", 1))

    music_track = RingFillSim.music_track       # the ring fill's tap and thump, as they are


class StringsPainter:
    def __init__(self, recipe: dict):
        self.recipe = recipe
        p = int(recipe.get("palette") or 0) % len(PALETTES)
        self.pal, self.guy = PALETTES[p], GUYS[p]
        self.hook = recipe.get("hook") or HOOKS[0]
        size = 68
        while _font(size).getlength(self.hook) > W - 80 and size > 36:
            size -= 2
        self.f_hook = _font(size)
        self.f_n, self.f_s, self.f_end = _font(120), _font(44), _font(100)
        self._base, self._key = None, None

    def _col(self, k: int) -> tuple:
        v = k / (N - 1) * (len(self.pal) - 1)
        i = min(int(v), len(self.pal) - 2)
        a, b = self.pal[i], self.pal[i + 1]
        return tuple(int(a[j] + (b[j] - a[j]) * (v - i)) for j in range(3))

    def _back(self, sim: StringsSim) -> Image.Image:
        key = tuple(sim.alive)
        if key != self._key:
            S = 2
            im = Image.new("RGB", (W * S, H * S), (8, 8, 11))
            d = ImageDraw.Draw(im)
            r1, r2 = R + 4, R + 30
            box = [S * (CX - r2), S * (CY - r2), S * (CX + r2), S * (CY + r2)]
            d.ellipse([S * (CX - r1 - 4), S * (CY - r1 - 4), S * (CX + r1 + 4), S * (CY + r1 + 4)], outline=(92, 90, 104), width=8)
            step = (ARC[1] - ARC[0]) / N
            for k, on in enumerate(sim.alive):
                d.arc(box, ARC[0] + k * step + 0.7, ARC[0] + (k + 1) * step - 0.7,
                      fill=self._col(k) if on else (36, 35, 43), width=S * 26)
            self._base, self._key = im.resize((W, H), Image.LANCZOS), key
        return self._base.copy()

    def _strings(self, im: Image.Image, sim: StringsSim):
        S = 2
        x0, y0, w = CX - R - 10, CY - R - 10, 2 * R + 20
        layer = Image.new("RGBA", (w * S, w * S), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)

        def line(ax, ay, bx, by, c, a=255, wd=7):
            d.line([(ax - x0) * S, (ay - y0) * S, (bx - x0) * S, (by - y0) * S], fill=c + (a,), width=wd * S)

        left = sum(sim.alive)
        for k, on in enumerate(sim.alive):
            if on:
                tx, ty = CX + (R + 2) * math.cos(tile(k)), CY + (R + 2) * math.sin(tile(k))
                q = 0.0
                if left <= 3:                   # the last ones tremble
                    q = 5 * math.sin(sim.t * 60 + k)
                mx, my = (tx + sim.gx) / 2 + q, (ty + sim.gy) / 2
                wd = 7 if left > 3 else 9
                line(tx, ty, mx, my, self._col(k), wd=wd)
                line(mx, my, sim.gx, sim.gy, self._col(k), wd=wd)
        for t, k, _at in sim.cut:               # a cut one whips back to him
            a = (sim.t - t) / 0.35
            if a < 1:
                tx, ty = CX + R * math.cos(tile(k)) - sim.gx, CY + R * math.sin(tile(k)) - sim.gy
                v = 0.2 + 0.8 * (1 - a) ** 2
                line(sim.gx, sim.gy, sim.gx + v * tx, sim.gy + v * ty + 60 * a, self._col(k), int(255 * (1 - a * a)))
        layer = layer.reduce(S)
        im.paste(layer, (x0, y0), layer)

    @staticmethod
    def _stamp(im, x, y, w, h, draw, S=3):
        w, h = int(w), int(h)
        p = Image.new("RGBA", (w * S, h * S), (0, 0, 0, 0))
        draw(ImageDraw.Draw(p), S, w * S / 2, h * S / 2)
        p = p.reduce(S)
        im.paste(p, (int(round(x - w / 2)), int(round(y - h / 2))), p)

    def _big(self, im, sim: StringsSim):
        left, r, c = sum(sim.alive), GUY_R, self.guy
        hang = sim.free_at is not None and sim.t - sim.free_at < HANG
        down = sim.done_at is not None
        sleep = left > N * 0.62 and sim.t - sim.bumped > 0.4 and not down
        q = 0.0
        if down:
            a = sim.t - sim.done_at
            q = 0.22 * math.exp(-a * 7) * math.cos(a * 26)
        rx, ry = r * (1 + 0.7 * q), r * (1 - q)

        def draw(d, S, cx, cy):
            d.ellipse([cx - rx * S, cy - ry * S, cx + rx * S, cy + ry * S], fill=c + (255,), outline=INK + (255,), width=5 * S)
            ink = INK + (255,)
            e = 0.25 * r * S
            for s in (-1, 1):
                ex, ey = cx + s * 0.38 * rx * S, cy - 0.12 * ry * S
                if sleep:
                    d.arc([ex - e, ey - e * 0.9, ex + e, ey + e * 0.7], 20, 160, fill=ink, width=7 * S)
                    continue
                if down:                        # rather pleased
                    d.arc([ex - e, ey - e * 0.7, ex + e, ey + e], 195, 345, fill=ink, width=8 * S)
                    continue
                k = 1.0 if left > 5 else 1.22
                d.ellipse([ex - e * k, ey - e * k, ex + e * k, ey + e * k], fill=(255, 255, 255, 255), outline=ink, width=3 * S)
                tx, ty = sim.x - sim.gx, sim.y - sim.gy
                if hang:                        # looks straight at you
                    tx = ty = 0.0
                m = math.hypot(tx, ty) or 1.0
                px, py = 0.42 * e * tx / m, 0.42 * e * ty / m
                pr = e * (0.5 if left > 5 else 0.34)
                d.ellipse([ex + px - pr, ey + py - pr, ex + px + pr, ey + py + pr], fill=ink)
                if left <= N * 0.5:             # worried
                    d.line([ex - s * e * 0.9, ey - e * 1.75, ex + s * e * 0.9, ey - e * 1.35], fill=ink, width=7 * S)
            m = 0.18 * r * S
            y = cy + 0.40 * ry * S
            if sleep:
                b = m * (0.55 + 0.18 * math.sin(sim.t * 2.4))
                d.ellipse([cx - b, y - b * 0.8, cx + b, y + b * 0.8], fill=ink)
            elif down:
                d.chord([cx - 1.7 * m, y - 1.9 * m, cx + 1.7 * m, y + 1.1 * m], 0, 180, fill=ink)
            elif hang:
                d.line([cx - m, y, cx + m, y], fill=ink, width=7 * S)
            elif left <= 5 or sim.free_at is not None:
                d.ellipse([cx - m, y - m * 0.8, cx + m, y + m * 1.3], fill=ink)
            else:
                d.arc([cx - m, y - m * 0.2, cx + m, y + m * 1.5], 200, 340, fill=ink, width=7 * S)

        self._stamp(im, sim.gx, sim.gy, 2 * r * 1.25, 2 * r * 1.25, draw)
        if sleep:
            d = ImageDraw.Draw(im)
            for i in range(3):
                a = (sim.t * 0.45 + i / 3) % 1
                v = math.sin(a * math.pi)
                d.text((sim.gx + 78 + 70 * a, sim.gy - 85 - 110 * a), "z", font=_font(int(34 + 26 * a)),
                       fill=tuple(int(v * 235 + (1 - v) * 11) for _ in range(3)), anchor="mm")

    def _small(self, im, sim: StringsSim):
        r = BALL_R
        q = sim.squash
        rx, ry = r * (1 + 1.5 * q), max(6.0, r * (1 - 0.78 * q))
        y = sim.y + (r - ry) if q else sim.y
        scared = sim.free_at is not None

        def draw(d, S, cx, cy):
            d.ellipse([cx - rx * S, cy - ry * S, cx + rx * S, cy + ry * S], fill=(255, 255, 255, 255), outline=INK + (255,), width=3 * S)
            for s in (-1, 1):
                ex, ey = cx + s * 0.40 * rx * S, cy - (0.1 if not scared else 0.25) * ry * S
                e = 0.24 * min(r, ry * 1.6) * S
                d.ellipse([ex - e, ey - e, ex + e, ey + e], fill=INK + (255,))
                if not scared:                  # it knows what it's doing
                    d.line([ex + s * e * 1.4, ey - e * 2.2, ex - s * e * 1.2, ey - e * 1.0], fill=INK + (255,), width=4 * S)
            m = 0.3 * r * S
            if scared:
                d.ellipse([cx - m * 0.5, cy + 0.25 * ry * S, cx + m * 0.5, cy + 0.65 * ry * S], fill=INK + (255,))
            else:
                d.arc([cx - m, cy - 0.1 * r * S, cx + m, cy + 0.55 * r * S], 15, 165, fill=INK + (255,), width=4 * S)

        self._stamp(im, sim.x, y, 2 * r * 2.8, 2 * r * 1.3, draw)

    def frame(self, sim: StringsSim) -> Image.Image:
        im = self._back(sim)
        self._strings(im, sim)
        d = ImageDraw.Draw(im)
        for t, k, _at in sim.cut:               # the tile that broke
            a = (sim.t - t) / 0.25
            if a < 1:
                x, y = CX + (R + 16) * math.cos(tile(k)), CY + (R + 16) * math.sin(tile(k))
                g = 20 + 70 * a
                w = max(1, int(9 * (1 - a)))
                d.ellipse([x - g, y - g, x + g, y + g], outline=self._col(k), width=w)
        self._small(im, sim)
        self._big(im, sim)
        if sim.done_at is not None and sim.t - sim.done_at < 0.3:
            a = (1 - (sim.t - sim.done_at) / 0.3) * 18
            im = im.transform(im.size, Image.AFFINE, (1, 0, 0, 0, 1, a * math.cos((sim.t - sim.done_at) * 70)), Image.BILINEAR)
        d = ImageDraw.Draw(im)
        d.text((W // 2, 300), self.hook, font=self.f_hook, fill=(246, 240, 228), anchor="mm")
        left = sum(sim.alive)
        if sim.done_at is not None and sim.t - sim.done_at > 0.3:
            d.text((W // 2, 1610), self.recipe.get("ending") or ENDINGS[0], font=self.f_end, fill=self.guy, anchor="mm")
        elif sim.free_at is None:
            pop = max(0.0, 1 - (sim.t - sim.cut[-1][0]) / 0.2) if sim.cut else 0.0
            c = (255, 84, 84) if left <= 3 else (246, 240, 228)
            d.text((W // 2, 1590), str(left), font=_font(int(120 + 34 * pop)), fill=c, anchor="mm")
            d.text((W // 2, 1684), "string left" if left == 1 else "strings left", font=self.f_s, fill=(150, 146, 160), anchor="mm")
        return im
