"""Ranked Earth: what each map is about, and the numbers behind it.

Every topic is one World Bank World Development Indicator. ``fetch`` reads
the last ~8 years for every country, keeps each UN member state's latest
value, checks there is enough recent data, and returns a ``spec`` the
renderer (clipper/earth_map.py) draws. Nothing on screen is typed in by
hand: the ranking, the values and the years all come from the fetch.

Who counts as a "country": the 193 UN member states (``UN_MEMBERS``). The
World Bank's list also has territories (Hong Kong, Macao, Bermuda...) that
would take the top spots on per-person topics under a title that says
"country", so they're left out, and the description says so.
"""
from __future__ import annotations

import datetime
import json
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

WB = "https://api.worldbank.org/v2"

# A topic needs data for at least this many UN members, from no further back
# than MAX_AGE_Y years, or it's skipped this time (logged).
MIN_COUNTRIES = 120
MAX_AGE_Y = 6
SPAN_Y = 8              # years asked for; each country's latest non-empty one is used
# Microstates (Monaco, Liechtenstein, San Marino...) top most per-person maps
# and are too small to draw, so a map only ranks countries this big.
MIN_POP = 500_000

UN_MEMBERS = set("""
AFG ALB DZA AND AGO ATG ARG ARM AUS AUT AZE BHS BHR BGD BRB BLR BEL BLZ BEN BTN BOL BIH BWA BRA BRN BGR
BFA BDI CPV KHM CMR CAN CAF TCD CHL CHN COL COM COG COD CRI CIV HRV CUB CYP CZE PRK DNK DJI DMA DOM ECU
EGY SLV GNQ ERI EST SWZ ETH FJI FIN FRA GAB GMB GEO DEU GHA GRC GRD GTM GIN GNB GUY HTI HND HUN ISL IND
IDN IRN IRQ IRL ISR ITA JAM JPN JOR KAZ KEN KIR KWT KGZ LAO LVA LBN LSO LBR LBY LIE LTU LUX MDG MWI MYS
MDV MLI MLT MHL MRT MUS MEX FSM MDA MCO MNG MNE MAR MOZ MMR NAM NRU NPL NLD NZL NIC NER NGA MKD NOR OMN
PAK PLW PAN PNG PRY PER PHL POL PRT QAT KOR ROU RUS RWA KNA LCA VCT WSM SMR STP SAU SEN SRB SYC SLE SGP
SVK SVN SLB SOM ZAF SSD ESP LKA SDN SUR SWE CHE SYR TJK TZA THA TLS TGO TON TTO TUN TUR TKM TUV UGA UKR
ARE GBR USA URY UZB VUT VEN VNM YEM ZMB ZWE
""".split())

# Plain names for the World Bank's formal ones ("Korea, Rep." ...).
NAMES = {
    "BHS": "Bahamas", "COD": "DR Congo", "COG": "Congo", "CIV": "Ivory Coast", "CZE": "Czechia",
    "PRK": "North Korea", "KOR": "South Korea", "EGY": "Egypt", "GMB": "Gambia", "IRN": "Iran",
    "KGZ": "Kyrgyzstan", "LAO": "Laos", "FSM": "Micronesia", "RUS": "Russia", "KNA": "Saint Kitts and Nevis",
    "LCA": "Saint Lucia", "VCT": "Saint Vincent", "SVK": "Slovakia", "SYR": "Syria", "TUR": "Turkey",
    "VEN": "Venezuela", "VNM": "Vietnam", "YEM": "Yemen", "STP": "Sao Tome and Principe", "MKD": "North Macedonia",
    "SWZ": "Eswatini", "BRN": "Brunei", "CPV": "Cape Verde", "TLS": "Timor-Leste", "TZA": "Tanzania",
    "BOL": "Bolivia", "MDA": "Moldova", "GBR": "United Kingdom", "USA": "United States", "ARE": "UAE",
    "BIH": "Bosnia and Herzegovina", "CAF": "Central African Rep.", "DOM": "Dominican Rep.",
    "GNQ": "Equatorial Guinea", "PNG": "Papua New Guinea", "TTO": "Trinidad and Tobago",
    "ATG": "Antigua and Barbuda", "SLB": "Solomon Islands", "MHL": "Marshall Islands",
    "SOM": "Somalia",
}


def _num(v: float, digits: int = 1) -> str:
    return f"{v:,.{digits}f}"


def _big(v: float) -> str:
    a = abs(v)
    for div, s in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "k")):
        if a >= div:
            x = v / div
            return f"{x:.1f}{s}" if abs(x) < 100 else f"{x:.0f}{s}"
    return f"{v:.0f}"


FORMATS: Dict[str, Callable[[float], str]] = {
    "years": lambda v: f"{v:.1f} yrs",
    "usd": lambda v: "$" + _big(v),
    "pct": lambda v: f"{v:.1f}%",
    "growth": lambda v: f"{v:+.1f}%",
    "people": _big,
    "dens": lambda v: f"{v:,.0f} per km²",
    "kids": lambda v: f"{v:.2f} kids",
    "per100": lambda v: f"{v:.0f} per 100",
    "per1000": lambda v: f"{v:.1f} per 1,000",
    "km2": lambda v: _big(v) + " km²",
    "tons": lambda v: f"{v:.1f} t",
}


def T(id, codes, title, q1, q2, sub, fmt, top="high", ends=("lower", "higher"), max=None):
    """One map. ``top`` "high": #1 is the biggest value; "low": the smallest.
    ``ends`` names the two ends of the colour key (last place, #1). ``max``:
    a value above it is a data glitch (Fiji 574 phones per 100), left out."""
    return {"id": id, "codes": [codes] if isinstance(codes, str) else list(codes), "title": title,
            "q1": q1, "q2": q2, "sub": sub, "fmt": fmt, "top": top, "ends": ends, "max": max}


TOPICS: List[dict] = [
    T("life_long", "SP.DYN.LE00.IN", "Where do people live the longest?", "WHERE DO PEOPLE", "LIVE THE LONGEST?",
      "life expectancy at birth", "years", ends=("shorter", "longer")),
    T("rich", "NY.GDP.PCAP.CD", "Which country is richest per person?", "WHICH COUNTRY IS", "RICHEST PER PERSON?",
      "GDP per person (US$)", "usd", ends=("poorer", "richer")),
    T("online", "IT.NET.USER.ZS", "Where is everyone online?", "WHERE IS", "EVERYONE ONLINE?",
      "share of people using the internet", "pct", ends=("fewer", "more")),
    T("offline", "IT.NET.USER.ZS", "Where are the fewest people online?", "WHERE ARE THE FEWEST", "PEOPLE ONLINE?",
      "share of people using the internet", "pct", top="low", ends=("more", "fewer")),
    T("people", "SP.POP.TOTL", "Which country has the most people?", "WHICH COUNTRY HAS", "THE MOST PEOPLE?",
      "population", "people", ends=("fewer", "more")),
    T("packed", "EN.POP.DNST", "Where are people packed in the tightest?", "WHERE ARE PEOPLE", "PACKED IN TIGHTEST?",
      "people per km² of land", "dens", ends=("emptier", "packed")),
    T("empty", "EN.POP.DNST", "Which country is the emptiest?", "WHICH COUNTRY IS", "THE EMPTIEST?",
      "people per km² of land", "dens", top="low", ends=("packed", "emptier")),
    T("kids", "SP.DYN.TFRT.IN", "Where do families have the most kids?", "WHERE DO FAMILIES", "HAVE THE MOST KIDS?",
      "births per woman", "kids", ends=("fewer", "more")),
    T("babies_few", "SP.DYN.TFRT.IN", "Where are the fewest babies born?", "WHERE ARE THE FEWEST", "BABIES BORN?",
      "births per woman", "kids", top="low", ends=("more", "fewer")),
    T("rural", "SP.RUR.TOTL.ZS", "Which country is the most rural?", "WHICH COUNTRY IS", "THE MOST RURAL?",
      "share of people living in the countryside", "pct", ends=("urban", "rural")),
    T("forest", "AG.LND.FRST.ZS", "Which country is most covered in forest?", "WHICH COUNTRY IS",
      "MOST COVERED IN FOREST?", "share of land that is forest", "pct", ends=("bare", "forest")),
    T("no_power", "EG.ELC.ACCS.ZS", "Where do people live without electricity?", "WHERE DO PEOPLE LIVE",
      "WITHOUT ELECTRICITY?", "share of people with electricity at home", "pct", top="low", ends=("all have it", "few have it")),
    T("jobless", "SL.UEM.TOTL.ZS", "Where are the most people out of work?", "WHERE ARE THE MOST",
      "PEOPLE OUT OF WORK?", "unemployment (ILO estimate)", "pct", ends=("lower", "higher")),
    T("army", "MS.MIL.XPND.GD.ZS", "Who puts the biggest share of their economy into the army?", "WHO PUTS THE BIGGEST",
      "SHARE INTO THE ARMY?",
      "military spending, share of GDP", "pct", ends=("less", "more")),
    T("oldest", "SP.POP.65UP.TO.ZS", "Which country has the oldest population?", "WHICH COUNTRY HAS",
      "THE OLDEST POPULATION?",
      "share of people aged 65 and over", "pct", ends=("younger", "older")),
    T("youngest", "SP.POP.0014.TO.ZS", "Which country has the youngest population?", "WHICH COUNTRY HAS",
      "THE YOUNGEST POPULATION?",
      "share of people under 15", "pct", ends=("older", "younger")),
    T("phones", "IT.CEL.SETS.P2", "Where do people have the most phones?", "WHERE DO PEOPLE HAVE",
      "THE MOST PHONES?", "mobile subscriptions per 100 people", "per100", ends=("fewer", "more"), max=300),
    T("farmland", "AG.LND.ARBL.ZS", "Which country is mostly farmland?", "WHICH COUNTRY IS", "MOSTLY FARMLAND?",
      "share of land that is farmed (arable)", "pct", ends=("less", "more")),
    T("economy", "NY.GDP.MKTP.CD", "Which country has the biggest economy?", "WHICH COUNTRY HAS",
      "THE BIGGEST ECONOMY?", "GDP (US$)", "usd", ends=("smaller", "bigger")),
    T("health", "SH.XPD.CHEX.PC.CD", "Who spends the most on health?", "WHO SPENDS THE MOST", "ON HEALTH?",
      "health spending per person (US$)", "usd", ends=("less", "more")),
    T("green", "EG.FEC.RNEW.ZS", "Which country runs on renewable energy?", "WHICH COUNTRY RUNS",
      "ON RENEWABLE ENERGY?", "renewables' share of energy used", "pct", ends=("less", "more")),
    T("women_work", "SL.TLF.CACT.FE.ZS", "Where do the most women work?", "WHERE DO THE MOST", "WOMEN WORK?",
      "women in the labour force (ILO estimate)", "pct", ends=("fewer", "more")),
    T("women_power", "SG.GEN.PARL.ZS", "Where are women in charge?", "WHERE ARE WOMEN", "IN CHARGE?",
      "share of seats in parliament held by women", "pct", ends=("fewer", "more")),
    T("biggest", "AG.LND.TOTL.K2", "Which country is the biggest?", "WHICH COUNTRY IS", "THE BIGGEST?",
      "land area", "km2", ends=("smaller", "bigger")),
    T("trade", "NE.TRD.GNFS.ZS", "Which country trades the most?", "WHICH COUNTRY", "TRADES THE MOST?",
      "trade, share of GDP", "pct", ends=("less", "more")),
    T("prices", "FP.CPI.TOTL.ZG", "Where are prices rising fastest?", "WHERE ARE PRICES", "RISING FASTEST?",
      "inflation, consumer prices (yearly)", "growth", ends=("slower", "faster")),
    T("babies_safe", "SP.DYN.IMRT.IN", "Where are newborns safest?", "WHERE ARE", "NEWBORNS SAFEST?",
      "infant deaths per 1,000 live births", "per1000", top="low", ends=("riskier", "safer")),
    T("tourists", "ST.INT.ARVL", "Which country gets the most tourists?", "WHICH COUNTRY GETS",
      "THE MOST TOURISTS?", "international tourist arrivals", "people", ends=("fewer", "more")),
    T("co2", ("EN.GHG.CO2.PC.CE.AR5", "EN.ATM.CO2E.PC"), "Who emits the most CO2 per person?", "WHO EMITS THE MOST",
      "CO2 PER PERSON?", "CO2 per person (tonnes)", "tons", ends=("less", "more")),
    T("growing", "NY.GDP.MKTP.KD.ZG", "Which economy is growing fastest?", "WHICH ECONOMY IS",
      "GROWING FASTEST?", "GDP growth (yearly)", "growth", ends=("slower", "faster")),
    # 12 Dec: cities / no_trees dropped (their #1 is always a tie: 100% urban, 0% forest).
    # More like the winners (fewest babies, emptiest, packed): who is growing / shrinking.
    T("pop_growing", "SP.POP.GROW", "Which country is growing the fastest?", "WHICH COUNTRY IS",
      "GROWING THE FASTEST?", "population growth (yearly)", "growth", ends=("slower", "faster")),
    T("shrinking", "SP.POP.GROW", "Which country is shrinking the fastest?", "WHICH COUNTRY IS",
      "SHRINKING THE FASTEST?", "population growth (yearly)", "growth", top="low", ends=("growing", "shrinking")),
    T("few_women", "SP.POP.TOTL.FE.ZS", "Where are women outnumbered the most?", "WHERE ARE WOMEN",
      "OUTNUMBERED THE MOST?", "women's share of the population", "pct", top="low", ends=("more women", "fewer women")),
    T("doctors", "SH.MED.PHYS.ZS", "Where are there the most doctors?", "WHERE ARE THERE", "THE MOST DOCTORS?",
      "doctors per 1,000 people", "per1000", ends=("fewer", "more")),
]

BY_ID = {t["id"]: t for t in TOPICS}


class TopicError(Exception):
    pass


def _get(requests, url: str, params: dict) -> list:
    last = None
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, timeout=60)
            r.raise_for_status()
            data = r.json()
            if not isinstance(data, list) or len(data) < 2 or not isinstance(data[1], list):
                msg = data[0].get("message") if isinstance(data, list) and data and isinstance(data[0], dict) else data
                raise TopicError(f"World Bank answered without data: {str(msg)[:200]}")
            return data[1]
        except TopicError:
            raise
        except Exception as e:     # network / 5xx: try again
            last = e
            time.sleep(2 * (attempt + 1))
    raise TopicError(f"World Bank request failed: {last}")


def countries(requests, cache: Optional[Path] = None) -> Dict[str, dict]:
    """UN member -> {name, lon, lat} (capital city, for the dots of countries
    too small for the map). Cached 30 days in ``cache``."""
    if cache and cache.is_file() and time.time() - cache.stat().st_mtime < 30 * 86400:
        try:
            return json.loads(cache.read_text())
        except Exception:
            pass
    out = {}
    for c in _get(requests, f"{WB}/country", {"format": "json", "per_page": 400}):
        iso = c.get("id")
        if iso not in UN_MEMBERS:
            continue
        try:
            lon, lat = float(c.get("longitude") or "x"), float(c.get("latitude") or "x")
        except ValueError:
            lon = lat = None
        out[iso] = {"name": NAMES.get(iso, c.get("name") or iso), "lon": lon, "lat": lat,
                    "capital": c.get("capitalCity") or None}
    if cache and len(out) > 150:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(out))
    return out


def latest_values(rows: list, today: Optional[datetime.date] = None) -> Dict[str, tuple]:
    """iso3 -> (value, year): each UN member's latest non-empty value no
    older than MAX_AGE_Y years."""
    year = (today or datetime.date.today()).year
    best: Dict[str, tuple] = {}
    for r in rows:
        iso = r.get("countryiso3code") or ""
        v = r.get("value")
        if iso not in UN_MEMBERS or v is None:
            continue
        try:
            y, v = int(r.get("date")), float(v)
        except (TypeError, ValueError):
            continue
        if y < year - MAX_AGE_Y:
            continue
        if iso not in best or y > best[iso][1]:
            best[iso] = (v, y)
    return best


def population(requests, cache_dir: Optional[Path] = None, today: Optional[datetime.date] = None) -> Dict[str, float]:
    """iso3 -> latest population (cached a week), for the MIN_POP floor."""
    cache = cache_dir / "wb_population.json" if cache_dir else None
    if cache and cache.is_file() and time.time() - cache.stat().st_mtime < 7 * 86400:
        try:
            return json.loads(cache.read_text())
        except Exception:
            pass
    today = today or datetime.date.today()
    rows = _get(requests, f"{WB}/country/all/indicator/SP.POP.TOTL",
                {"format": "json", "per_page": 20000, "date": f"{today.year - SPAN_Y}:{today.year}"})
    out = {iso: v for iso, (v, _y) in latest_values(rows, today).items()}
    if cache and len(out) > 150:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(out))
    return out


def fetch(topic: dict, requests, cache_dir: Optional[Path] = None,
          today: Optional[datetime.date] = None, log=print) -> dict:
    """The renderer's spec for one topic, or TopicError when the World Bank
    has too little recent data for it."""
    today = today or datetime.date.today()
    names = countries(requests, cache_dir / "wb_countries2.json" if cache_dir else None)
    pops = population(requests, cache_dir, today)
    vals: Dict[str, tuple] = {}
    used = None
    for code in topic["codes"]:
        try:
            rows = _get(requests, f"{WB}/country/all/indicator/{code}",
                        {"format": "json", "per_page": 20000, "date": f"{today.year - SPAN_Y}:{today.year}"})
        except TopicError as e:
            log(f"[earth] {topic['id']}: {code} failed: {e}")
            continue
        vals = {iso: v for iso, v in latest_values(rows, today).items() if pops.get(iso, 0) >= MIN_POP}
        if topic.get("max") is not None:
            bad = {iso: v for iso, v in vals.items() if v[0] > topic["max"]}
            if bad:
                log(f"[earth] {topic['id']}: left out as data glitches: "
                    + ", ".join(f"{iso} {v[0]:g} ({v[1]})" for iso, v in bad.items()))
                vals = {iso: v for iso, v in vals.items() if iso not in bad}
        if len(vals) >= MIN_COUNTRIES:
            used = code
            break
        log(f"[earth] {topic['id']}: {code} has only {len(vals)} countries with recent data")
    if not used:
        raise TopicError(f"{topic['id']}: not enough recent data ({len(vals)} countries)")
    # fill order: last place first, #1 last
    order = sorted(vals.items(), key=lambda kv: kv[1][0], reverse=topic["top"] == "low")
    fmt = FORMATS[topic["fmt"]]
    rows = [{"iso": iso, "name": NAMES.get(iso) or (names.get(iso) or {}).get("name") or iso,
             "value": v, "year": y, "label": fmt(v)} for iso, (v, y) in order]
    # a #1 that's really a tie (three countries at "100.0%") is a bad reveal
    if len(rows) > 2 and rows[-1]["label"] == rows[-2]["label"]:
        tied = [r["name"] for r in rows if r["label"] == rows[-1]["label"]]
        raise TopicError(f"{topic['id']}: the top is a tie ({len(tied)} at {rows[-1]['label']}: {', '.join(tied[:4])})")
    years = [r["year"] for r in rows]
    dots = {iso: [c["lon"], c["lat"]] for iso, c in names.items() if c.get("lon") is not None}
    top = list(reversed(rows[-5:]))
    log(f"[earth] {topic['id']}: {used}, {len(rows)} countries, {min(years)}-{max(years)}, top 5: "
        + "; ".join(f"{r['name']} {r['label']} ({r['year']})" for r in top))
    return {"topic": topic["id"], "code": used, "title": topic["title"], "q1": topic["q1"], "q2": topic["q2"],
            "sub": topic["sub"], "ends": list(topic["ends"]), "rows": rows, "dots": dots,
            "years": [min(years), max(years)], "fetched": today.isoformat()}


def publish_text(spec: dict) -> dict:
    """YouTube title + description. The description never names the #1."""
    y0, y1 = spec["years"]
    yrs = f"{y0}" if y0 == y1 else f"{y0}–{y1}"
    n = len(spec["rows"])
    title = f"{spec['title']} 🌍"
    desc = (f"{spec['title']} Every country ranked by {spec['sub']}, last place first. #1 comes at the end.\n\n"
            "Did you guess it? 👇\n\n"
            f"Data: World Bank, World Development Indicators ({spec['code']}), each country's latest year "
            f"({yrs}). Ranked: the {n} UN member states with data and over 500,000 people; grey = not ranked. "
            "Countries too small for the map are shown as dots.\n"
            "Map: Natural Earth (public domain). Satellite view: NASA Blue Marble (public domain)." + ("\nPhotos: Pixabay." if spec.get("photos") else "") + "\n\n"
            "#maps #geography #shorts")
    return {"title": title[:100], "description": desc}


RECENT_CODES = 4


def pick(history: List[dict], failed: Dict[str, float], now: Optional[float] = None) -> Optional[dict]:
    """The topic made longest ago (never made first), skipping topics that
    failed in the last 3 days and the indicators of the last RECENT_CODES
    videos (5 Dec: "packed" and "empty", both population density, went out
    two days apart; so did the two fertility maps)."""
    now = now or time.time()
    last_made: Dict[str, float] = {}
    for h in history:
        last_made[h["topic"]] = max(last_made.get(h["topic"], 0), h.get("made", 0))
    recent = sorted(history, key=lambda h: h.get("made", 0))[-RECENT_CODES:]
    used = [BY_ID[h["topic"]]["codes"] for h in recent if h.get("topic") in BY_ID]
    ok = [t for t in TOPICS if now - failed.get(t["id"], 0) > 3 * 86400]
    cands = [t for t in ok if t["codes"] not in used] or [t for t in ok if not used or t["codes"] != used[-1]]
    if not cands:
        return None
    return min(cands, key=lambda t: (last_made.get(t["id"], 0), TOPICS.index(t)))
