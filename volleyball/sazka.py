"""SazkaBet (Allwyn) set handicaps for the volleyball tracker.

OddsPortal shows Czech visitors Tipsport, Fortuna, Chance and Betano, but not
SazkaBet, so its prices come from Allwyn's own JSON - the call its sportsbook
page makes, with the fixed X-API-KEY the site sends from every browser (the
owner chose to read SazkaBet this way; bpoints/sazka.py does the same for
basketball):

    /rest/sportsbook/events/prematch?leagueIds=...    (at most 10 leagues a call)

Each indoor match comes with MATCH_WINNER_SET_HANDICAP inline: both teams at
-2.5, -1.5, +1.5 and +2.5 sets. Correct scores (3:1, 3:2) are only on a match's
own page, which Allwyn serves from another host behind its bot protection, so
they are not read; -2.5 sets is the same bet as 3:0, so straight-set wins are
covered. Beach matches have no set handicaps there.

A SazkaBet price is judged against the same fair chance as the other
bookmakers': collect.js exports it for every OddsPortal match it priced, and a
SazkaBet match is paired with one by kickoff and team names. Unpaired matches
are skipped, so every tip still settles from OddsPortal's result.
"""

import logging
import os
import re
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import requests

log = logging.getLogger(__name__)

BOOK = "Sazka"
BASE = "https://www.allwyn.cz"
API_KEY = "tMfvrMeSypT5qQW"      # the website's own, sent by every browser
GAP = 1.0
# Allwyn's indoor volleyball leagues (sport 42), from the site's league links
# (/kurzove-sazky/kurzy/42/<id>) on 12 Dec 2026. A league Allwyn adds later is
# not read until its id is added here; vb.run logs how many matches came back.
LEAGUES = {
    9457: "Czech 1. liga", 4406: "Czech 1. liga W", 3266: "Germany 1. Bundesliga",
    3267: "Germany 1. Bundesliga W", 9396: "Belgium", 4422: "Brazil Superliga", 5006: "China W",
    3846: "Estonia", 9393: "France Ligue A", 9104: "France Ligue A W", 3433: "Italy Serie A1 W",
    14531: "Club World Championship W", 4072: "Norway 2", 8667: "Poland PlusLiga",
    8668: "Poland Liga Siatkowki W", 9106: "Portugal", 3823: "Austria", 9391: "Greece",
    3621: "Sweden W", 5038: "Thailand W", 3734: "Turkey Efeler Ligi", 9133: "Turkey 2 W",
    5978: "Ukraine",
}

_s = requests.Session()
_s.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                 "AppleWebKit/537.36 Chrome/128 Safari/537.36",
                   "Accept": "application/json", "X-API-KEY": API_KEY})


class Blocked(RuntimeError):
    """Allwyn answered with something other than its JSON."""


def events():
    """Indoor matches still to start, each {id, kickoff, home, away, ml, ah{('home'|'away', line): price}}."""
    ids, out, now = list(LEAGUES), [], datetime.now(timezone.utc)
    for i in range(0, len(ids), 10):
        if i:
            time.sleep(GAP)
        r = _s.get(BASE + "/rest/sportsbook/events/prematch",
                   params=[("leagueIds", x) for x in ids[i:i + 10]], timeout=40)
        if r.status_code in (401, 403, 429, 503) or "json" not in r.headers.get("content-type", ""):
            raise Blocked(f"HTTP {r.status_code}, {r.headers.get('content-type')}")
        r.raise_for_status()
        for e in r.json() or []:
            teams = {t.get("side"): t.get("name") for t in e.get("teams") or []}
            start = datetime.fromisoformat(e["startTime"].replace("Z", "+00:00"))
            if e.get("liveNow") or e.get("started") or start <= now + timedelta(minutes=10) \
                    or not teams.get("HOME") or not teams.get("AWAY"):
                continue
            home, away = teams["HOME"], teams["AWAY"]
            ml, ah = {}, {}
            for m in e.get("groupedMarkets") or []:
                for o in m.get("outcomes") or []:
                    price = (o.get("prices") or [{}])[0].get("decimal")
                    if not price or not o.get("active", True):
                        continue
                    name = (o.get("name") or "").strip()
                    if m.get("groupCode") == "MATCH_WINNER":
                        side = "home" if name == home else "away" if name == away else None
                        if side:
                            ml[side] = float(price)
                    elif m.get("groupCode") == "MATCH_WINNER_SET_HANDICAP":
                        # "Lvi Praha -2.5": the team, then its own line.
                        mm = re.match(r"^(.*\S)\s+([+-]\d+(?:\.\d+)?)$", name)
                        if not mm:
                            continue
                        side = "home" if mm[1] == home else "away" if mm[1] == away else None
                        if side:
                            ah[(side, float(mm[2]))] = float(price)
            if ah:
                out.append({"id": str(e["id"]), "kickoff": start, "home": home, "away": away,
                            "league": LEAGUES.get(int(e.get("competitionDrilldownTagId") or 0), ""),
                            "ml": ml, "ah": ah})
    return out


_DROP = {"w", "z", "women", "zeny", "volley", "volleyball", "volejbal", "vc", "sk", "tj", "ks", "club",
         "sc", "sv", "tv", "fc", "ac", "as", "us", "cs", "sport", "team", "de", "the", "and"}


def _tokens(name):
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return {t for t in re.split(r"[^a-z0-9]+", s) if len(t) >= 3 and t not in _DROP}


def pair(sz, matches):
    """The OddsPortal match a SazkaBet one is, and whether its home side is
    OddsPortal's away side. None when no single match fits."""
    th, ta = _tokens(sz["home"]), _tokens(sz["away"])
    found, half = [], []
    for m in matches:
        try:
            k = datetime.fromisoformat(m["kickoff"].replace("Z", "+00:00"))
        except Exception:
            continue
        if abs((k - sz["kickoff"]).total_seconds()) > 20 * 60:
            continue
        oh, _sep, oa = m["match"].partition(" - ")
        ph, pa = _tokens(oh), _tokens(oa)
        if th & ph and ta & pa:
            found.append((m, False))
        elif th & pa and ta & ph:
            found.append((m, True))
        elif th & ph or ta & pa:             # one team agrees ("BR Volleys" v "Berlin Recycling Volley")
            half.append((m, False))
        elif th & pa or ta & ph:
            half.append((m, True))
    if found:
        return found[0] if len(found) == 1 else None
    return half[0] if len(half) == 1 else None


def tips(matches, ev_min=0.08, max_price=10.0):
    """SazkaBet set-handicap tips, in collect.js's tip shape. Returns (tips, log lines)."""
    lines = []
    try:
        evs = events()
    except Exception as e:                              # blocked or down: the run goes on without it
        return [], [f"sazka: not read ({e})"]
    priced = [m for m in matches if m.get("ah")]
    paired = 0
    out = []
    for sz in evs:
        hit = pair(sz, priced)
        if not hit:
            continue
        m, swapped = hit
        paired += 1
        flip = {"home": "away", "away": "home"}
        # Every SazkaBet set line, tip or not, home view: job.py keeps them in vb.set_price.
        m["szPrices"] = {f"{flip[s] if swapped else s} {ln:+.1f}": pr for (s, ln), pr in sz["ah"].items()}
        for (side, line), price in sz["ah"].items():
            op_side = flip[side] if swapped else side
            sel = f"{op_side} {line:+.1f}"
            p = m["ah"].get(sel)
            if p is None or p <= 0:
                continue
            ev = price * p - 1
            if ev < ev_min or price > max_price:
                continue
            # OddsPortal's row for this bet: the home side's line, home column 1, away column 2.
            home_line = line if op_side == "home" else -line
            ml = sz["ml"]
            ml_row = [BOOK, ml.get("away" if swapped else "home"), ml.get("home" if swapped else "away")]
            out.append({
                "key": f"{m['id']}|AH|{sel}", "id": m["id"], "url": m["url"],
                "created": datetime.now(timezone.utc).isoformat(), "kickoff": m["kickoff"],
                "league": m["league"], "match": m["match"], "beach": False, "pH": m["pH"],
                "market": "AH", "sel": sel, "label": f"Asian Handicap {home_line:+g} Sets",
                "col": 1 if op_side == "home" else 2, "price": price, "book": BOOK,
                "fair": round(1 / p, 2), "p": round(p, 3), "ev": round(ev, 3),
                "allBooks": [[BOOK, price]], "mlBooks": m["mlBooks"] + ([ml_row] if None not in ml_row else []),
            })
    lines.append(f"sazka: {len(evs)} matches with set handicaps, {len(priced)} OddsPortal matches priced, "
                 f"{paired} paired, {len(out)} tips")
    if os.environ.get("VB_DUMP"):
        import json
        with open(os.environ["VB_DUMP"], "w", encoding="utf-8") as f:
            json.dump({"oddsportal": matches, "sazka": [dict(e, kickoff=e["kickoff"].isoformat(),
                       ah={f"{k[0]} {k[1]:+}": v for k, v in e["ah"].items()}) for e in evs]},
                      f, ensure_ascii=False, indent=1)
    return out, lines
