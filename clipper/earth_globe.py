"""Ranked Earth: a satellite globe that turns and dives onto a country.

Dean (1 Dec): "zoom in on the place and then it brings up an image of that
place". The texture is NASA's Blue Marble Next Generation (public domain,
NASA Earth Observatory), 5400x2700, bundled as assets/earth/bluemarble.jpg
(it comes with the `basemap-data` Python package). Each frame is an
orthographic projection done in numpy: every card pixel -> latitude /
longitude -> a bilinear read of the texture, from a smaller copy when
zoomed out (no shimmer). Limb shading and a thin atmosphere glow make it
look round. ~40-70 ms a frame at 1020x780.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image

TEXTURE = Path(__file__).parent / "assets" / "earth" / "bluemarble.jpg"
SPACE = np.array([4, 7, 16], np.float32)
GLOW = np.array([110, 170, 255], np.float32)


class Globe:
    def __init__(self, w: int, h: int, texture: Path = TEXTURE, scale: float = 0.5):
        """Drawn at ``scale`` of the card (half: ~4x faster) and scaled up."""
        self.w, self.h = w, h
        self.k = scale
        gw, gh = int(w * scale), int(h * scale)
        im = Image.open(texture).convert("RGB")
        self.levels = []                         # (texels per radian, array), finest first
        while True:
            arr = np.asarray(im)                 # uint8: a quarter of the memory; math is float per pixel
            self.levels.append((im.width / (2 * math.pi), arr))
            if im.width <= 1400:
                break
            im = im.resize((im.width // 2, im.height // 2), Image.LANCZOS)
        self.gw, self.gh = gw, gh
        ys, xs = np.mgrid[0:gh, 0:gw].astype(np.float32)
        self.x = (xs - gw / 2 + 0.5) / scale     # in card pixels
        self.y = (gh / 2 - ys - 0.5) / scale     # up is positive
        rng = np.random.default_rng(3)           # a few faint stars behind it
        self.stars = np.zeros((gh, gw), np.float32)
        n = gw * gh // 400
        self.stars[rng.integers(0, gh, n), rng.integers(0, gw, n)] = rng.uniform(0.3, 1.0, n)

    def _level(self, r: float):
        for tpr, arr in reversed(self.levels):   # coarsest that still has >= 1 texel per pixel
            if tpr >= r * self.k * 0.9:
                return tpr, arr
        return self.levels[0]

    def frame(self, r: float, lon0: float, lat0: float) -> Image.Image:
        """The globe of radius r px centred on (lon0, lat0), degrees."""
        lam0, phi0 = math.radians(lon0), math.radians(lat0)
        x, y = self.x, self.y
        rho = np.sqrt(x * x + y * y)
        inside = rho < r
        out = np.empty((self.gh, self.gw, 3), np.float32)
        out[:] = SPACE
        out += self.stars[..., None] * 120 * (rho >= r)[..., None]
        # atmosphere glow just outside the rim
        g = np.clip(1 - (rho - r) / max(6.0, r * 0.06), 0, 1) * (rho >= r)
        out += g[..., None] ** 2 * GLOW * 0.7
        if inside.any():
            xi, yi, ri = x[inside], y[inside], rho[inside]
            c = np.arcsin(np.clip(ri / r, 0, 1))
            sc, cc = np.sin(c), np.cos(c)
            safe = np.where(ri == 0, 1, ri)
            lat = np.arcsin(np.clip(cc * math.sin(phi0) + yi * sc * math.cos(phi0) / safe, -1, 1))
            lon = lam0 + np.arctan2(xi * sc, safe * cc * math.cos(phi0) - yi * sc * math.sin(phi0))
            tpr, tex = self._level(r)
            th, tw = tex.shape[:2]
            u = ((lon + math.pi) % (2 * math.pi)) * tpr - 0.5
            v = (math.pi / 2 - lat) * tpr - 0.5
            u0 = np.floor(u).astype(np.int32)
            v0 = np.clip(np.floor(v).astype(np.int32), 0, th - 2)
            fu, fv = (u - u0)[:, None], np.clip(v - v0, 0, 1)[:, None]
            u0 %= tw
            u1 = (u0 + 1) % tw
            col = (tex[v0, u0] * (1 - fu) * (1 - fv) + tex[v0, u1] * fu * (1 - fv)
                   + tex[v0 + 1, u0] * (1 - fu) * fv + tex[v0 + 1, u1] * fu * fv)
            shade = (0.45 + 0.55 * cc)[:, None]           # darker toward the rim
            col = col * shade + GLOW * (1 - cc)[:, None] ** 3 * 0.35
            out[inside] = col
        im = Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")
        return im.resize((self.w, self.h), Image.BICUBIC) if (self.gw, self.gh) != (self.w, self.h) else im

    def project(self, ring: List[Tuple[float, float]], r: float, lon0: float, lat0: float):
        """Screen points (card px) of a lon/lat ring, split where it goes
        behind the globe."""
        lam0, phi0 = math.radians(lon0), math.radians(lat0)
        parts, cur = [], []
        for lon, lat in ring:
            lam, phi = math.radians(lon), math.radians(lat)
            cosc = math.sin(phi0) * math.sin(phi) + math.cos(phi0) * math.cos(phi) * math.cos(lam - lam0)
            if cosc <= 0:
                if len(cur) > 1:
                    parts.append(cur)
                cur = []
                continue
            px = r * math.cos(phi) * math.sin(lam - lam0)
            py = r * (math.cos(phi0) * math.sin(phi) - math.sin(phi0) * math.cos(phi) * math.cos(lam - lam0))
            cur.append((self.w / 2 + px, self.h / 2 - py))
        if len(cur) > 1:
            parts.append(cur)
        return parts


def target(rings: Optional[list], dot: Optional[Tuple[float, float]]):
    """(lon, lat, extent in degrees) to aim the dive at: the middle of the
    country's biggest piece, or its capital for a dot country."""
    if rings:
        big = max(rings, key=len)
        lons = [p[0] for p in big]
        lats = [p[1] for p in big]
        lon = (min(lons) + max(lons)) / 2
        lat = (min(lats) + max(lats)) / 2
        ext = max((max(lons) - min(lons)) * math.cos(math.radians(lat)), max(lats) - min(lats))
        return lon, lat, max(ext, 1.2)
    if dot:
        return dot[0], dot[1], 1.2
    return 0.0, 0.0, 30.0


def ease(u: float) -> float:
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def dive(t: float, t0: float, t1: float, start: Tuple[float, float], goal: Tuple[float, float, float],
         card_h: int, max_r: float) -> Tuple[float, float, float]:
    """(radius, lon, lat) at time t of a dive from the whole globe centred
    on ``start`` to ``goal`` (lon, lat, extent) between t0 and t1. The turn
    leads, the zoom follows, so it reads as "find it, then fly in"."""
    u = (t - t0) / max(1e-6, t1 - t0)
    turn = ease(u / 0.6)
    zoom = ease((u - 0.25) / 0.75)
    lon0, lat0 = start
    lon1, lat1, ext = goal
    dl = (lon1 - lon0 + 540) % 360 - 180          # the short way round
    r0 = card_h * 0.40
    r1 = min(max_r, card_h * 0.55 / math.radians(ext))
    r = math.exp(math.log(r0) + (math.log(max(r0, r1)) - math.log(r0)) * zoom)
    return r, lon0 + dl * turn, lat0 + (lat1 - lat0) * turn
