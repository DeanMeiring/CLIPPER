"""Ranked Earth: real photos of the top 3 countries (Dean, 1 Dec: "actual
visuals of the place").

Pixabay's API (free key ``PIXABAY_API_KEY``; Pixabay's licence allows free
use, no attribution needed -- the description still says "Photos:
Pixabay"). For each of the top 3 it tries a few searches (the capital, the
country's landscape, the plain name) and keeps the first photo whose tags
name the country or its capital, with no people in the tags. A country
with no such photo simply gets none: the map stays on screen.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Callable, Dict, List, Optional

API = "https://pixabay.com/api/"
PEOPLE = {"woman", "man", "girl", "boy", "people", "person", "child", "children", "kid", "portrait",
          "model", "face", "lady", "baby", "couple", "family", "men", "women", "selfie"}
# indoor / close-up shots say nothing about the place (Kuwait got a meeting room, 1 Dec)
INDOOR = {"room", "meeting room", "office", "interior", "indoor", "conference", "desk", "kitchen", "bedroom",
          "living room", "hotel room", "restaurant", "food", "dish", "meal", "drink", "coffee", "computer",
          "laptop", "business", "workplace", "money", "banknote", "coin", "passport", "flag", "map", "document"}
# Pixabay search words for names that read differently in English tags
ALIAS = {"United States": "usa", "United Kingdom": "england", "UAE": "dubai", "DR Congo": "congo",
         "Ivory Coast": "ivory coast", "South Korea": "korea", "North Korea": "pyongyang",
         "Czechia": "czech", "Turkey": "turkey istanbul"}


def _words(*names: str) -> List[str]:
    out = []
    for n in names:
        if n:
            out.append(n.lower())
            out += [w for w in n.lower().replace(",", " ").split() if len(w) > 3]
    return out


def ok_hit(hit: dict, words: List[str]) -> bool:
    tags = [t.strip().lower() for t in (hit.get("tags") or "").split(",")]
    joined = " , ".join(tags)
    if any(t in PEOPLE or t in INDOOR for t in tags):
        return False
    return any(w in joined for w in words) and bool(hit.get("largeImageURL"))


def find(name: str, capital: Optional[str], requests, key: str, log: Callable = print) -> Optional[dict]:
    """The best photo hit for one country, or None."""
    words = _words(name, capital or "", ALIAS.get(name, ""))
    queries = [q for q in [f"{capital} city" if capital else None, f"{ALIAS.get(name, name)} landscape",
                           ALIAS.get(name, name)] if q]
    for q in queries:
        try:
            r = requests.get(API, params={"key": key, "q": q, "image_type": "photo", "orientation": "horizontal",
                                          "safesearch": "true", "per_page": 30, "order": "popular",
                                          "min_width": 1200}, timeout=30)
            r.raise_for_status()
            hits = r.json().get("hits") or []
        except Exception as e:
            log(f"[earth] photo search {q!r} failed: {e}")
            continue
        for h in hits:
            if ok_hit(h, words):
                return h
    return None


def for_top3(spec: dict, out_dir: Path, requests, names: Dict[str, dict], log: Callable = print) -> List[dict]:
    """Download a photo for each of the top 3 into out_dir; returns
    [{iso, path, page}] for the ones found. Empty without a key."""
    key = (os.environ.get("PIXABAY_API_KEY") or "").strip()
    if not key:
        return []
    out = []
    for r in spec["rows"][-3:]:
        info = names.get(r["iso"]) or {}
        hit = find(r["name"], info.get("capital"), requests, key, log)
        if not hit:
            log(f"[earth] no photo for {r['name']}")
            continue
        try:
            img = requests.get(hit["largeImageURL"], timeout=60)
            img.raise_for_status()
            p = Path(out_dir) / f"photo_{r['iso']}.jpg"
            p.write_bytes(img.content)
            out.append({"iso": r["iso"], "path": str(p), "page": hit.get("pageURL"), "tags": hit.get("tags")})
            log(f"[earth] photo for {r['name']}: {hit.get('tags')} ({hit.get('pageURL')})")
        except Exception as e:
            log(f"[earth] photo download for {r['name']} failed: {e}")
    return out
