"""Inside the ball (26 Dec 2026): the walls video with no end. recipe["walls"] +
["inside"] (plan slots only, always the round box): the ball traps itself, the
camera pulls back out of the finished, coloured circle ... and that circle is the
ball, in an empty box, about to do it again. The last frame is the first frame, so
the replay carries on. The ball carries the finished picture inside it from the
start: anyone who looks closely can see it coming. Walls, colours, taps and the end
thump are the walls video's; the pull-back is silent."""
import math

import numpy as np
from PIL import Image, ImageDraw

from clipper.ball_ringfill import F_CX, F_CY, F_R0, FPS, H, W, WallsPainter, WallsSim, _font

I_WAIT = 0.6                     # s from the trap to the pull-back
I_PULL = 2.3                     # s it takes
I_RUN = 0.5                      # s before the end the new ball starts moving, so the loop doesn't jolt
I_RIM = 2.5                      # the ball's white rim
I_R = 25.0                       # the ball: bigger than the walls video's 17, so a phone shows the picture in it
I_BIG = 0.42                     # no part of the finished picture is bigger than this share of it
Z_MAX = (F_R0 + 3) / I_R         # the finished circle is the ball seen this much closer


class InsideSim(WallsSim):
    def __init__(self, recipe: dict):
        super().__init__({**recipe, "shape": "circle"})
        self.r = self.target = I_R
        self.start = (self.x, self.y, self.vx, self.vy)

    def _bounce(self, nx: float, ny: float) -> bool:
        ended = super()._bounce(nx, ny)
        if ended and self.ok:             # a well cut-up picture: two big halves look like nothing in the ball
            m = self._map(0)
            free = m.histogram()[0]
            while self.ok and free:       # part by part; stops at the first one that is too big
                y, x = np.unravel_index(int(np.argmax(np.asarray(m) == 0)), (m.height, m.width))
                if m.getpixel((int(x), int(y))) != 0:
                    break
                before = m.histogram()[0]
                ImageDraw.floodfill(m, (int(x), int(y)), 200)
                self.ok = before - m.histogram()[0] <= I_BIG * free
        return ended

    @property
    def finished(self) -> bool:
        if self.done_at is None:
            return False
        return self.t - self.done_at > I_WAIT + I_PULL - 0.5 / FPS


class InsidePainter(WallsPainter):
    def __init__(self, recipe: dict):
        super().__init__({**recipe, "shape": "circle"})
        self.disc = self._finished()
        self._sprites: dict = {}
        self.f_again = _font(104)
        self.pull = None                 # the camera when the pull-back starts

    def _finished(self) -> Image.Image:
        """What the box looks like once it's trapped: run the video ahead, drawing only the walls."""
        sim, p = InsideSim(self.recipe), WallsPainter(self.recipe)
        im = p._layer(sim)
        while sim.done_at is None:
            sim.step()
            im = p._layer(sim)
        im = im.copy()
        if sim.cell is not None:
            size = sim.cell.width * 3
            col = p._col(len(sim.walls))
            im.paste(Image.new("RGB", (size, size), col), (F_CX - F_R0, F_CY - F_R0),
                     sim.cell.resize((size, size), Image.BILINEAR))
        p._circle(im, sim.x, sim.y, sim.r, (250, 250, 250), fill=True)
        p._circle(im, sim.x, sim.y, sim.r - 4, p._col(len(sim.walls)), fill=True)
        return im.crop((F_CX - F_R0, F_CY - F_R0, F_CX + F_R0, F_CY + F_R0))

    def _ball(self, im: Image.Image, x: float, y: float, z: float):
        """The ball at ``z`` times its size, the finished picture inside it."""
        r = I_R * z
        k = min(1.0, math.log(max(1.0, z)) / math.log(Z_MAX))
        rim = I_RIM * z ** 0.55 * (1 - k) + 5 * k
        key = round(r, 1)
        if key not in self._sprites:
            if len(self._sprites) > 40:
                self._sprites.clear()
            s, S = int(r) + 3, 4 if r < 200 else 2
            n = 2 * s + 1
            def dot(rad):
                m = Image.new("L", (n * S, n * S), 0)
                c = (s + 0.5) * S
                ImageDraw.Draw(m).ellipse([c - rad * S, c - rad * S, c + rad * S, c + rad * S], fill=255)
                return m.resize((n, n), Image.LANCZOS)
            pic = Image.new("RGB", (n, n), (int(250 - 15 * k), int(250 - 20 * k), int(250 - 30 * k)))
            q = max(2, int(round(2 * (r - rim))))
            face = Image.new("RGB", (n, n))
            face.paste(self.disc.resize((q, q), Image.LANCZOS), ((n - q) // 2, (n - q) // 2))
            pic.paste(face, (0, 0), dot(r - rim))
            self._sprites[key] = (pic, dot(r), s)
        pic, mask, s = self._sprites[key]
        im.paste(pic, (int(round(x)) - s, int(round(y)) - s), mask)

    def _circle(self, im, x, y, r, *a, **k):
        pass                              # the ball is drawn over the zoomed picture, sharp, by _zoom

    def _zoom(self, im: Image.Image, sim) -> Image.Image:
        since = -1.0 if sim.done_at is None else sim.t - sim.done_at - I_WAIT
        if since < 0:
            out = super()._zoom(im, sim)
            z, cx, cy = self.cam if self.cam[0] >= 1.01 else (1.0, 0.0, 0.0)
            return self._with_ball(im if out is None else out, sim, z, cx, cy)
        if self.pull is None:
            self.pull = self.cam
        z0, cx0, cy0 = self.pull
        u = min(1.0, since / I_PULL)
        s = u * u * (3 - 2 * u)
        full = math.log(z0) + math.log(Z_MAX)
        left = full * (1 - s)             # log zoom still to go, down to the new box
        z = math.exp(left - math.log(Z_MAX))
        if z > 1.0:                       # still inside: the finished circle fills the frame
            f = (1 - 1 / z) / (1 - 1 / z0) if z0 > 1.001 else 0.0
            cx, cy = cx0 * f, cy0 * f
            half = F_R0 / z
            view = im.resize((2 * F_R0, 2 * F_R0), Image.BICUBIC,
                             box=(F_CX + cx - half, F_CY + cy - half, F_CX + cx + half, F_CY + cy + half))
            out = self.base.copy()
            out.paste(view, (F_CX - F_R0, F_CY - F_R0),
                      self.inside.crop((F_CX - F_R0, F_CY - F_R0, F_CX + F_R0, F_CY + F_R0)))
            return self._with_ball(out, sim, z, cx, cy)
        Z = max(1.0, z * Z_MAX)           # outside: the circle is a ball in a box Z times too big for the frame
        x0, y0, vx, vy = sim.start
        to_go = max(0.0, I_PULL - since)
        run = min(to_go, I_RUN)           # it picks up speed over the last I_RUN s and arrives at the start position
        back = run - run * run / (2 * I_RUN)
        px, py = x0 - vx * back, y0 - vy * back
        fx, fy = ((Z_MAX * p - c) / (Z_MAX - 1) for p, c in ((px, F_CX), (py, F_CY)))
        at = lambda x, y: (fx + (x - fx) * Z, fy + (y - fy) * Z)
        if Z <= 1.0:
            out = self.base.copy()
        else:
            out = Image.new("RGB", (W, H), (8, 8, 10))
            bx, by = at(F_CX, F_CY)
            R = (F_R0 + 3) * Z
            if R < 3 * H:                 # its walls come into the frame
                ImageDraw.Draw(out).ellipse([bx - R, by - R, bx + R, by + R], outline=(235, 230, 220),
                                            width=max(5, int(round(5 * Z))))
        self._ball(out, *at(px, py), Z)
        return out

    def _with_ball(self, im: Image.Image, sim, z: float, cx: float, cy: float) -> Image.Image:
        x, y = F_CX + (sim.x - F_CX - cx) * z, F_CY + (sim.y - F_CY - cy) * z
        out = im.copy()
        self._ball(out, x, y, z)
        return Image.composite(out, im, self.inside) if z > 1.0 else out

    def _text(self, im: Image.Image, sim):
        since = -1.0 if sim.done_at is None else sim.t - sim.done_at
        d = ImageDraw.Draw(im)
        self._hook(d)
        new = since > I_WAIT + I_PULL * 0.6            # the new box starts at 0 again
        d.text((W // 2, 1600), f"Walls {0 if new else len(sim.walls)}", font=self.f_count, fill=(150, 140, 120),
               anchor="mm")
        for word, a, b in (("TRAPPED!", 0.25, I_WAIT + 0.65), ("...AGAIN.", I_WAIT + I_PULL * 0.62, I_WAIT + I_PULL)):
            k = min(1.0, (since - a) / 0.15, (b - since) / 0.25)
            if k > 0:                                  # fades out before the loop, so the seam has no text jump
                c = tuple(int(v * k + 8 * (1 - k)) for v in (247, 214, 110))
                d.text((W // 2, 1710), word, font=self.f_again, fill=c, anchor="mm")
