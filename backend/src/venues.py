"""
The venue table — Signal 4 (weather and conditions), FREEZE_LOG 17.

Operator ruling 2026-10-14: build the venue location table for every
tournament on our calendar, with an indoor or outdoor flag; weather from MET
Norway; never Open-Meteo.

WHAT "THE CALENDAR" IS. Every tournament in our five-year results corpus with
a match in the last 400 days — ATP, WTA, Challenger, ITF men and women — plus
any tournament string the board or the record has used that the corpus did
not name. Tournaments recur yearly, so a 400-day window is one full season.

WHERE EACH FIELD COMES FROM

  tournament key   the board's own tournament string ("Wuhan, China"),
                   normalised, with "Qualifying" folded into the main draw.
                   Read from ONE Sofascore event per tournament (the most
                   recent in the corpus) through the throttled client, paced.
  city, country    that event's venue object (tour and Challenger); ITF events
                   carry no venue, so their city is read from the tournament
                   name ("M15 Bol" → Bol) and the country stays unknown.
  coordinates      Wikidata (structured data is CC0 — no attribution or
                   share-alike obligation travels with it), through the
                   search + entity APIs with an identifying User-Agent, at
                   most one request a second, every answer durably cached.
                   A candidate must carry coordinates, sit in the right
                   country where the country is known, and read as a
                   settlement; with no country (ITF) the name must resolve to
                   ONE settlement or the venue is left unresolved. Never a
                   guess: an unresolved venue logs "missing" at pick time.
  indoor flag      Sofascore groundType across the tournament's matches
                   ("Hardcourt indoor" / "… outdoor"), cross-checked against
                   the hand-verified INDOOR_TOURNAMENTS list and "(indoor)" in
                   the name. Sofascore's TRUE is evidence; its "outdoor" is
                   sometimes a default (Singapore WTA, 2026-09-21), so an
                   outdoor flag from groundType alone is marked for review
                   when the event is played Oct–Mar above 45° latitude.
  roof             informational: tournaments whose main court has a
                   retractable roof (closed for rain or heat on that court only).
  tz               venue_tz.zone_for, the board's own venue clock.
  elevation        Wikidata P2044, reference only — altitude stays in
                   ALTITUDE_TOURNAMENTS and the weather signal never reads it.

Team events with a different venue every tie (Davis Cup, Billie Jean King
Cup, United Cup, Laver Cup, Hopman Cup) are recorded as multi-venue; their
weather logs "missing" until a tie's venue is resolved.
"""
from __future__ import annotations

import json
import logging
import os
import random
import re
import threading
import time
import unicodedata
from datetime import datetime, timezone

logger = logging.getLogger("baseline.venues")

WD_API = "https://www.wikidata.org/w/api.php"
WDQS = "https://query.wikidata.org/sparql"
USER_AGENT = os.getenv("VENUES_USER_AGENT",
                       "BaselineEV-venues/1.0 (+https://baselineev.com) python-requests")
WD_MIN_INTERVAL_S = 1.0
SS_PACE_S = 2.5

ROOF_RETRACTABLE = ("australian open", "roland garros", "wimbledon", "us open", "madrid",
                    "beijing", "shanghai", "wuhan", "tokyo", "halle", "hamburg")
MULTI_VENUE = ("davis cup", "billie jean king cup", "fed cup", "united cup", "laver cup",
               "hopman cup", "atp cup")
# Sofascore's non-ISO home-nation codes.
_CC_FIX = {"EN": "GB", "SX": "GB", "WA": "GB", "NI": "GB", "UK": "GB"}
# Wikidata files some cities under a constituent country rather than the ISO
# entity (Rotterdam is in Q55 "Netherlands", the code belongs to the Kingdom),
# and territories' cities under the parent state (Nouméa is in France, Hong
# Kong's own item sits in China). Both are accepted for that code.
_CC_EXTRA_QIDS = {"NL": {"Q55", "Q29999"}, "DK": {"Q35", "Q756617"}, "NZ": {"Q664"}}
_CC_PARENT = {"HK": "CN", "MO": "CN", "NC": "FR", "PF": "FR", "RE": "FR", "GP": "FR", "MQ": "FR",
              "GF": "FR", "YT": "FR", "PR": "US", "GU": "US", "VI": "US", "AW": "NL", "CW": "NL",
              "GI": "GB", "JE": "GB", "GG": "GB", "IM": "GB", "BM": "GB", "KY": "GB"}
_NAME_CC: dict = {}                 # folded country name -> alpha-2, learned from event venues

_ITF_STRIP = re.compile(r"\b(itf|men|women|mens|womens|qualifying|qualification|[mw]\s?\d{2,3}k?|"
                        r"futures|challenger|singles|doubles)\b", re.I)
_SETTLEMENT = ("city", "town", "village", "municipality", "commune", "capital", "metropolis",
               "resort", "borough", "settlement", "comune", "suburb", "neighbourhood", "neighborhood",
               "seat of", "spa town", "port", "conurbation", "urban area", "locality", "hamlet",
               "community", "census-designated place", "unincorporated", "administrative area",
               "quarter", "ward", "parish")
_REJECT = ("state of", "province of", "region of", "region in", "country in", "sovereign state",
           "river", "lake", "mountain", "football club", "tennis tournament", "family name", "given name",
           "film", "album", "song", "railway station", "airport", "electoral", "constituency",
           "county of", "department of", "disambiguation", "ship", "episode", "band", "novel",
           "federal subject", "state in", "province in", "prefecture of", "autonomous community",
           "governorate", "canton of", "district of", "state of the", "u.s. state")

_wd_lock = threading.Lock()
_wd_last = {"at": 0.0}
_country_qids: dict = {}            # alpha2 -> set(QID)
_state = {"job": None, "started_at": None, "finished_at": None, "result": None, "error": None, "progress": {}}
_job_lock = threading.Lock()


# ── names ────────────────────────────────────────────────────────────────────
def _fold(s: str) -> str:
    s = "".join(c for c in unicodedata.normalize("NFKD", s or "") if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9, ]", " ", s.lower())).strip()


def tournament_key(name: str) -> str:
    parts = [_fold(p) for p in (name or "").split(",")]
    parts = [p for p in parts if p and p not in ("qualifying", "qualification")]
    return ", ".join(parts)


def city_country(name: str) -> tuple:
    try:
        from .venue_tz import parse
        return parse(name or "")
    except Exception:  # noqa: BLE001
        return "", ""


def itf_city(name: str) -> str:
    s = _ITF_STRIP.sub(" ", name or "")
    s = re.sub(r"\b\d+\b", " ", s)
    return re.sub(r"\s+", " ", s).strip(" ,-")


def _multi(name: str) -> bool:
    n = _fold(name)
    return any(m in n for m in MULTI_VENUE)


# Request counters for the weekly jobs line (operator note 3, 2026-10-16):
# Sofascore event reads go through the proxy, Wikidata is direct.
_REQ = {"sofascore": 0, "wikidata": 0, "bytes": 0}


# ── Wikidata ────────────────────────────────────────────────────────────────
def _wd_get(url: str, params: dict, accept: str = None):
    import requests
    with _wd_lock:
        wait = WD_MIN_INTERVAL_S - (time.time() - _wd_last["at"])
        if wait > 0:
            time.sleep(wait)
        headers = {"User-Agent": USER_AGENT}
        if accept:
            headers["Accept"] = accept
        try:
            r = requests.get(url, params=params, headers=headers, timeout=60)
        finally:
            _wd_last["at"] = time.time()
    _REQ["wikidata"] += 1
    try:
        _REQ["bytes"] += len(r.content or b"")
    except Exception:  # noqa: BLE001
        pass
    if r.status_code == 429:
        time.sleep(30)
        return None
    if r.status_code != 200:
        logger.warning("WIKIDATA | HTTP %s for %s", r.status_code, url[:60])
        return None
    try:
        return r.json()
    except Exception:  # noqa: BLE001
        return None


def _load_country_qids() -> dict:
    if _country_qids:
        return _country_qids
    try:
        from . import database
        cached = database.cache_get("wd:country_qids")
        if isinstance(cached, dict) and cached:
            _country_qids.update({k: set(v) for k, v in cached.items()})
            return _country_qids
    except Exception:  # noqa: BLE001
        pass
    q = "SELECT ?c ?code WHERE { ?c wdt:P297 ?code . }"
    d = _wd_get(WDQS, {"query": q, "format": "json"}, accept="application/sparql-results+json")
    for b in ((d or {}).get("results") or {}).get("bindings") or []:
        code = (b.get("code") or {}).get("value", "").upper()
        qid = (b.get("c") or {}).get("value", "").rsplit("/", 1)[-1]
        if code and qid:
            _country_qids.setdefault(code, set()).add(qid)
    if _country_qids:
        try:
            from . import database
            database.cache_set("wd:country_qids", {k: sorted(v) for k, v in _country_qids.items()})
        except Exception:  # noqa: BLE001
            pass
    return _country_qids


def _claim_values(ent: dict, prop: str) -> list:
    out = []
    for c in ((ent.get("claims") or {}).get(prop) or []):
        dv = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if dv is not None:
            out.append(dv)
    return out


def _settlement_ok(desc: str, has_pop: bool) -> tuple:
    """Read what the description is ABOUT: its first kind-word decides. "city
    in the state of São Paulo" is a city; "state of the United States" is a
    state. Whichever list's word comes first wins."""
    d = (desc or "").lower()
    big = 10 ** 6
    s_pos = min([d.find(w) for w in _SETTLEMENT if w in d] or [big])
    r_pos = min([d.find(w) for w in _REJECT if w in d] or [big])
    if r_pos < s_pos:
        return False, "rejected by description"
    if s_pos < big:
        return True, "settlement by description"
    if has_pop:
        return True, "has population"
    if "island" in d:
        return True, "island (fallback)"
    return False, "not a settlement"


def geocode(city: str, cc: str = None, country: str = None) -> dict:
    """{status, lat, lon, elevation_m, qid, label, description, population, why}.
    status: resolved / unresolved / ambiguous. Durably cached per query."""
    city = (city or "").strip()
    if not city:
        return {"status": "unresolved", "why": "no city"}
    cc = _CC_FIX.get((cc or "").upper(), (cc or "").upper()) or None
    ckey = "geo:wd:%s|%s" % (_fold(city), (cc or _fold(country or "")))
    try:
        from . import database
        hit = database.cache_get(ckey)
        # Resolved and ambiguous answers are deterministic and kept; anything
        # else (unresolved, a fetch error) is asked again.
        if isinstance(hit, dict) and hit.get("status") in ("resolved", "ambiguous"):
            return hit
    except Exception:  # noqa: BLE001
        database = None  # noqa: F841
    qids = set()
    if cc:
        cq = _load_country_qids()
        qids = set(cq.get(cc, set())) | set(_CC_EXTRA_QIDS.get(cc, set()))
        if cc in _CC_PARENT:
            qids |= set(cq.get(_CC_PARENT[cc], set()))
        if not qids:
            return {"status": "error", "why": "country codes for %s unavailable" % cc}
    variants = [city]
    if "-" in city:
        variants.append(city.replace("-", " "))
    if " " in city:
        variants.append(city.replace(" ", "-"))
    ids = []
    answered = False
    for v in variants:
        sr = _wd_get(WD_API, {"action": "wbsearchentities", "search": v, "language": "en", "uselang": "en",
                              "type": "item", "limit": 25, "format": "json"})
        if sr is not None:
            answered = True
        for x in (sr or {}).get("search") or []:
            if x.get("id") and x["id"] not in ids:
                ids.append(x["id"])
        if len(ids) >= 20:
            break
    if not answered:
        return {"status": "error", "why": "Wikidata search failed (not cached)"}
    if not ids:
        res = {"status": "unresolved", "why": "no Wikidata search result for %r" % city}
        _gcache(ckey, res)
        return res
    e = _wd_get(WD_API, {"action": "wbgetentities", "ids": "|".join(ids[:40]), "props": "claims|labels|descriptions|aliases",
                         "languages": "en", "format": "json"})
    if e is None:
        return {"status": "error", "why": "Wikidata entity fetch failed (not cached)"}
    ents = (e or {}).get("entities") or {}
    target = _fold(city).replace("-", " ")
    cands = []
    for rank, qid in enumerate(ids):
        ent = ents.get(qid) or {}
        coords = _claim_values(ent, "P625")
        if not coords or not isinstance(coords[0], dict):
            continue
        countries = {c.get("id") for c in _claim_values(ent, "P17") if isinstance(c, dict)}
        if qids and not (countries & qids) and qid not in qids:
            continue
        pops = []
        for p in _claim_values(ent, "P1082"):
            try:
                pops.append(float(str(p.get("amount", "0")).lstrip("+")))
            except (TypeError, ValueError, AttributeError):
                pass
        desc = ((ent.get("descriptions") or {}).get("en") or {}).get("value", "")
        ok, why = _settlement_ok(desc, bool(pops))
        if not ok:
            continue
        label = ((ent.get("labels") or {}).get("en") or {}).get("value", "")
        aliases = [a.get("value", "") for a in ((ent.get("aliases") or {}).get("en") or [])]
        exact = any(_fold(n).replace("-", " ") == target for n in [label] + aliases)
        elev = None
        for ev in _claim_values(ent, "P2044"):
            try:
                amt = float(str(ev.get("amount", "")).lstrip("+"))
                unit = str(ev.get("unit", ""))
                elev = round(amt * 0.3048, 1) if unit.endswith("Q3710") else round(amt, 1)
                break
            except (TypeError, ValueError, AttributeError):
                continue
        cands.append({"qid": qid, "label": label, "description": desc, "lat": coords[0].get("latitude"),
                      "lon": coords[0].get("longitude"), "population": (max(pops) if pops else None),
                      "elevation_m": elev, "exact": exact, "why": why, "rank": rank,
                      "island_only": why.startswith("island"), "countries": sorted(countries)})
    if not cands:
        res = {"status": "unresolved", "why": "no settlement with coordinates%s" % (" in %s" % cc if cc else "")}
        _gcache(ckey, res)
        return res
    cands.sort(key=lambda c: (not c["exact"], c["island_only"], -(c["population"] or 0), c["rank"]))
    best = cands[0]
    if not cc:
        # No country to anchor on (ITF): the name must resolve to ONE settlement.
        exact = [c for c in cands if c["exact"] and not c["island_only"]]
        other_countries = {tuple(c["countries"]) for c in exact if c["countries"] != best["countries"]}
        if len(exact) > 1 and other_countries:
            p1 = exact[0]["population"] or 0
            p2 = max((c["population"] or 0) for c in exact[1:])
            if not (p1 and p1 >= 10 * max(p2, 1)):
                res = {"status": "ambiguous", "why": "%d settlements named %r in different countries" % (len(exact), city),
                       "candidates": [{k: c[k] for k in ("qid", "label", "description", "population")} for c in exact[:4]]}
                _gcache(ckey, res)
                return res
        if not best["exact"]:
            res = {"status": "unresolved", "why": "no exact-name settlement for %r without a country" % city}
            _gcache(ckey, res)
            return res
    res = {"status": "resolved", **{k: best[k] for k in ("lat", "lon", "elevation_m", "qid", "label",
                                                          "description", "population", "why")},
           "exact_name": best["exact"], "candidates_considered": len(cands)}
    _gcache(ckey, res)
    return res


def _gcache(key, val):
    try:
        from . import database
        database.cache_set(key, val, ttl_seconds=(None if val.get("status") == "resolved" else 30 * 86400))
    except Exception:  # noqa: BLE001
        pass


# ── Sofascore: one event per tournament ─────────────────────────────────────
def _event_venue(event_id) -> dict:
    """{tournament_name, city, country, cc, ground} from /event/{id}, durably
    cached (a played event's venue never changes)."""
    if not event_id:
        return {}
    key = "ss_event_venue:%s" % event_id
    try:
        from . import database
        hit = database.cache_get(key)
        if isinstance(hit, dict) and hit.get("ok"):
            return hit
    except Exception:  # noqa: BLE001
        pass
    from .api import sofascore_client as sc
    data, status = sc._get(f"{sc.BASE_URL}/event/{event_id}", with_status=True)
    _REQ["sofascore"] += 1
    try:
        _REQ["bytes"] += len(json.dumps(data, separators=(",", ":"))) if isinstance(data, (dict, list)) else 0
    except Exception:  # noqa: BLE001
        pass
    ev = (data or {}).get("event") or {}
    if status != 200 or not ev:
        return {"ok": False, "status": status}
    venue = ev.get("venue") or {}
    vc = (venue.get("city") or {})
    vco = (venue.get("country") or {}) or ((vc.get("country") or {}))
    try:
        ground = " ".join(str(x) for x in sc._ground_candidates(ev) if x)
    except Exception:  # noqa: BLE001
        ground = str(ev.get("groundType") or "")
    out = {"ok": True, "tournament_name": (ev.get("tournament") or {}).get("name"),
           "city": vc.get("name"), "country": vco.get("name"), "cc": vco.get("alpha2"),
           "venue_name": venue.get("name"), "ground": ground}
    try:
        from . import database
        database.cache_set(key, out)
    except Exception:  # noqa: BLE001
        pass
    return out


# ── the build ────────────────────────────────────────────────────────────────
_REVIEW_MONTHS = (10, 11, 12, 1, 2, 3)


def _flag_for_surface(surface: str, st: dict, names_indoor: bool, listed: bool, lat) -> dict:
    """Indoor flag for ONE surface of a tournament key.

    The INDOOR_TOURNAMENTS list is applied to hard courts only — its own rule
    ("clay/grass are always outdoor"); without that, its "paris" fragment made
    the clay Slam an indoor event."""
    i1, i0 = st.get("i1", 0), st.get("i0", 0)
    known = i1 + i0
    share = (i1 / known) if known else None
    base = {"n": st.get("n", 0), "i1": i1, "i0": i0}
    if names_indoor:
        return dict(base, flag="indoor", source="indoor in the tournament name")
    if surface == "Hard" and listed:
        return dict(base, flag="indoor", source="INDOOR_TOURNAMENTS list (hard courts)")
    if share is not None and share >= 0.5:
        return dict(base, flag="indoor", source="groundType indoor on %d of %d matches" % (i1, known))
    if share is not None and known >= 5 and share <= 0.1:
        note = None
        if isinstance(lat, (int, float)) and lat > 45 and any(m in _REVIEW_MONTHS for m in st.get("months", [])):
            note = "outdoor only from Sofascore groundType, played Oct–Mar above 45°N — verify"
        return dict(base, flag="outdoor", source="groundType outdoor on %d of %d matches" % (i0, known), note=note)
    if share is not None and 0.1 < share < 0.5:
        return dict(base, flag="mixed", source="groundType indoor on %d of %d matches" % (i1, known),
                    note="indoor and outdoor courts both used; per-match flag needed")
    return dict(base, flag="unknown", source="no groundType on these matches")


def _merge_surface(dst: dict, src: dict) -> None:
    for surf, st in (src or {}).items():
        d = dst.setdefault(surf, {"n": 0, "i1": 0, "i0": 0, "months": []})
        d["n"] += st.get("n", 0)
        d["i1"] += st.get("i1", 0)
        d["i0"] += st.get("i0", 0)
        for m in st.get("months", []):
            if m not in d["months"]:
                d["months"].append(m)


def _geocode_first(cities: list, cc, country) -> dict:
    """Try each city spelling in turn (Sofascore's venue city first — it can be
    a transliteration like "Kitzbuehel" — then the board string's city)."""
    last = {"status": "unresolved", "why": "no city"}
    seen = set()
    for c in cities:
        c = (c or "").strip()
        if not c or _fold(c) in seen:
            continue
        seen.add(_fold(c))
        g = geocode(c, cc, country)
        if g.get("status") in ("resolved", "ambiguous"):
            return dict(g, city_used=c)
        last = dict(g, city_used=c)
    return last


def build(days: int = 400, only_new: bool = False) -> dict:
    """Assemble the table from the corpus calendar (+ record strings)."""
    from . import database
    try:
        from .constants import is_indoor_court
    except Exception:  # noqa: BLE001
        is_indoor_court = lambda _n: False  # noqa: E731
    _REQ.update({"sofascore": 0, "wikidata": 0, "bytes": 0})
    _t0 = time.time()
    cal = database.tennis_calendar(days)
    existing = {v["venue_key"]: v for v in database.venues_all()} if only_new else {}
    known_ids = set()
    for v in existing.values():
        try:
            known_ids.update(json.loads(v.get("unique_ids") or "[]"))
        except Exception:  # noqa: BLE001
            pass
    todo = [t for t in cal if not (only_new and t.get("unique_tournament_id") in known_ids)]
    _state["progress"] = {"calendar": len(cal), "to_process": len(todo), "stage": "events", "done": 0}
    rows: dict = {}
    for i, t in enumerate(sorted(todo, key=lambda x: -x["n"]), 1):
        cat = t.get("category") or ""
        uname = t.get("tournament") or ""
        if cat.startswith("ITF"):
            full, vcity, country, cc = uname, itf_city(uname), "", None
        else:
            info = _event_venue(t.get("latest_event_id"))
            if not info.get("ok"):
                time.sleep(max(0.5, SS_PACE_S + random.uniform(-0.4, 0.6)))
                info = _event_venue(t.get("latest_event_id"))        # one retry
            time.sleep(max(0.5, SS_PACE_S + random.uniform(-0.4, 0.6)))
            full = info.get("tournament_name") or uname
            vcity = info.get("city")
            country = info.get("country") or city_country(full)[1]
            cc = info.get("cc")
            if country and cc:
                _NAME_CC[_fold(country)] = _CC_FIX.get(cc.upper(), cc.upper())
        key = tournament_key(full) or tournament_key(uname)
        if not key:
            continue
        r = rows.setdefault(key, {"venue_key": key, "cities": [], "country": country, "country_code": cc,
                                  "tournaments": set(), "unique_names": set(), "unique_ids": set(),
                                  "categories": set(), "indoor_1": 0, "indoor_0": 0, "n": 0,
                                  "last_day": "", "by_surface": {}})
        for c in (vcity, city_country(full)[0], (itf_city(uname) if cat.startswith("ITF") else None)):
            if c and c not in r["cities"]:
                r["cities"].append(c)
        r["tournaments"].add(full)
        r["unique_names"].add(uname)
        if t.get("unique_tournament_id"):
            r["unique_ids"].add(t["unique_tournament_id"])
        r["categories"].add(cat)
        r["indoor_1"] += t.get("indoor_1") or 0
        r["indoor_0"] += t.get("indoor_0") or 0
        r["n"] += t.get("n") or 0
        r["last_day"] = max(r["last_day"], t.get("last_day") or "")
        _merge_surface(r["by_surface"], t.get("by_surface"))
        if not r.get("country_code") and cc:
            r["country_code"] = cc
        if not r.get("country") and country:
            r["country"] = country
        _state["progress"]["done"] = i
    # tournament strings the record used that the calendar did not name
    try:
        for p in database.picks_recent(400):
            full = p.get("tournament") or ""
            key = tournament_key(full)
            if key and key not in rows and key not in existing:
                c2, k2 = city_country(full)
                rows[key] = {"venue_key": key, "cities": [c2], "country": k2,
                             "country_code": _NAME_CC.get(_fold(k2)), "tournaments": {full},
                             "unique_names": set(), "unique_ids": set(), "categories": {"record"},
                             "indoor_1": 0, "indoor_0": 0, "n": 0, "last_day": "", "by_surface": {}}
    except Exception:  # noqa: BLE001
        pass
    for r in rows.values():
        if not r.get("country_code") and r.get("country"):
            r["country_code"] = _NAME_CC.get(_fold(r["country"]))
    _state["progress"].update({"stage": "geocode", "venues": len(rows), "geocoded": 0})
    out_rows = []
    for j, (key, r) in enumerate(rows.items(), 1):
        if _multi(key):
            g = {"status": "multi-venue", "why": "a different venue every tie"}
        else:
            g = _geocode_first(r["cities"], r.get("country_code"), r.get("country"))
        names = list(r["tournaments"]) + list(r["unique_names"])
        names_indoor = any("indoor" in (n or "").lower() for n in names)
        listed = any(is_indoor_court(n) for n in names)
        per = {s: _flag_for_surface(s, st, names_indoor, listed, g.get("lat"))
               for s, st in r["by_surface"].items() if s and s != "?"}
        if not per:
            per = {"?": _flag_for_surface("?", {"n": 0, "i1": 0, "i0": 0}, names_indoor, listed, g.get("lat"))}
        top_s = max(per, key=lambda s: per[s]["n"])
        flags = {v["flag"] for v in per.values()}
        top = per[top_s]
        notes = [v.get("note") for v in per.values() if v.get("note")]
        if g.get("status") not in ("resolved",):
            notes.append(g.get("why"))
        if len(flags) > 1:
            notes.append("indoor flag differs by surface: " + ", ".join("%s %s" % (s, v["flag"]) for s, v in sorted(per.items())))
        try:
            from .venue_tz import zone_for
            z = zone_for(next(iter(r["tournaments"])))
            tz = getattr(z, "key", None) if z else None
        except Exception:  # noqa: BLE001
            tz = None
        known = r["indoor_1"] + r["indoor_0"]
        out_rows.append({
            "venue_key": key, "city": g.get("city_used") or (r["cities"][0] if r["cities"] else None),
            "country": r.get("country"), "country_code": r.get("country_code"),
            "lat": g.get("lat"), "lon": g.get("lon"), "elevation_m": g.get("elevation_m"), "tz": tz,
            "indoor": (top["flag"] if len(flags) == 1 else "by-surface"),
            "indoor_by_surface": json.dumps({s: {k: v[k] for k in ("flag", "source", "n", "i1", "i0") if k in v}
                                             | ({"note": v["note"]} if v.get("note") else {})
                                             for s, v in per.items()}),
            "indoor_share": (round(r["indoor_1"] / known, 3) if known else None),
            "indoor_source": top.get("source"),
            "roof": ("retractable" if any(x in key for x in ROOF_RETRACTABLE) else None),
            "status": g.get("status"),
            "source": (("wikidata:%s %s" % (g.get("qid"), g.get("label"))) if g.get("qid") else g.get("why")),
            "notes": "; ".join(n for n in notes if n) or None,
            "tournaments": json.dumps(sorted(r["tournaments"])), "categories": json.dumps(sorted(r["categories"])),
            "unique_ids": json.dumps(sorted(r["unique_ids"])), "matches_window": r["n"],
            "last_day": r["last_day"] or None, "updated_at": datetime.now(timezone.utc),
        })
        _state["progress"]["geocoded"] = j
    written = database.venues_upsert(out_rows)
    stats, flags_ct = {}, {}
    for r in out_rows:
        stats[r["status"]] = stats.get(r["status"], 0) + 1
        flags_ct[r["indoor"]] = flags_ct.get(r["indoor"], 0) + 1
    _LOOKUP["at"] = 0.0
    res = {"calendar": len(cal), "processed": len(todo), "venues": len(out_rows), "written": written,
           "status": stats, "indoor": flags_ct, "only_new": only_new,
           "requests_sofascore": _REQ["sofascore"], "requests_wikidata": _REQ["wikidata"], "bytes_est": _REQ["bytes"]}
    try:
        from . import jobs_log
        jobs_log.record("venue_refresh" if only_new else "venue_build", requests=_REQ["sofascore"],
                        bytes_est=_REQ["bytes"], elapsed_s=time.time() - _t0,
                        via="proxy (Sofascore); Wikidata direct", direct_requests=_REQ["wikidata"],
                        processed=len(todo), venues=len(out_rows))
    except Exception:  # noqa: BLE001
        logger.exception("job log record failed (ignored)")
    logger.info("VENUES | build %s", res)
    return res


def refresh_new() -> dict:
    """Daily: add tournaments from the last 21 days that the table has not seen."""
    return build(days=21, only_new=True)

# ── jobs ─────────────────────────────────────────────────────────────────────
def _run(name: str, fn, *args) -> bool:
    with _job_lock:
        if _state["job"] and _state["finished_at"] is None:
            return False
        try:
            from .elo import jobs as _ej
            if _ej._state.get("job") and _ej._state.get("finished_at") is None:
                return False            # never two corpus-scale jobs at once
        except Exception:  # noqa: BLE001
            pass
        _state.update({"job": name, "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "finished_at": None, "result": None, "error": None, "progress": {}})

    def _body():
        try:
            _state["result"] = fn(*args)
        except Exception as exc:  # noqa: BLE001
            logger.exception("VENUES | job %s failed", name)
            _state["error"] = str(exc)[:200]
        finally:
            _state["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")

    threading.Thread(target=_body, name="venues-" + name, daemon=True).start()
    return True


def start_build(days: int = 400) -> bool:
    return _run("build", build, int(days))


def start_refresh_new() -> bool:
    return _run("refresh_new", refresh_new)


def status(export: bool = False) -> dict:
    from . import database
    rows = database.venues_all()
    out = {k: v for k, v in _state.items()}
    out["running"] = bool(_state["job"]) and _state["finished_at"] is None
    out["venues"] = len(rows)
    by = {}
    for r in rows:
        k = "%s/%s" % (r.get("status"), r.get("indoor"))
        by[k] = by.get(k, 0) + 1
    out["by_status_indoor"] = by
    out["needs_review"] = [r["venue_key"] for r in rows if r.get("notes") and "verify" in (r.get("notes") or "")]
    if export:
        out["rows"] = sorted(rows, key=lambda r: r["venue_key"])
    return out


# ── pick-time lookup ─────────────────────────────────────────────────────────
_LOOKUP = {"at": 0.0, "by_key": {}, "by_city": {}}
_LOOKUP_TTL = 1800.0


def _load():
    now = time.time()
    if now - _LOOKUP["at"] < _LOOKUP_TTL and _LOOKUP["by_key"]:
        return
    try:
        from . import database
        rows = database.venues_all()
    except Exception:  # noqa: BLE001
        rows = []
    by_key, by_city = {}, {}
    for r in rows:
        by_key[r["venue_key"]] = r
        by_city.setdefault((_fold(r.get("city") or ""), _fold(r.get("country") or "")), []).append(r)
    _LOOKUP.update({"at": now, "by_key": by_key, "by_city": by_city})


def _surface_view(row: dict, surface: str) -> dict:
    """The row with `indoor_for_surface` / `surface_note` for the request's
    surface. A row whose surfaces disagree and whose request surface is not
    on record gets "unknown" — never a guess."""
    out = dict(row)
    try:
        per = json.loads(row.get("indoor_by_surface") or "{}") or {}
    except Exception:  # noqa: BLE001
        per = {}
    v = per.get(surface or "")
    if v:
        out["indoor_for_surface"] = v.get("flag")
        out["surface_note"] = v.get("note")
        out["indoor_source"] = v.get("source")
    elif per and len({x.get("flag") for x in per.values()}) == 1:
        one = next(iter(per.values()))
        out["indoor_for_surface"] = one.get("flag")
        out["surface_note"] = one.get("note")
    elif row.get("indoor") not in (None, "by-surface"):
        out["indoor_for_surface"] = row.get("indoor")
    else:
        out["indoor_for_surface"] = "unknown"
        out["surface_note"] = "indoor flag differs by surface and %r is not on record" % (surface,)
    return out


_ELEV = {"at": 0.0, "by_city": {}}


def elevation_for(court: str):
    """Elevation in metres for a tournament string, or None (FREEZE_LOG 29: the
    ace model's altitude term). The venue row first; then ANY venue in the same
    city — unlike the indoor flag, elevation does not depend on which of a
    city's tournaments it is; then a venue city named anywhere in the string,
    longest name wins (the join the ace model's coefficient was fitted on)."""
    if not court:
        return None
    _load()
    row = _LOOKUP["by_key"].get(tournament_key(court))
    if row and isinstance(row.get("elevation_m"), (int, float)):
        return float(row["elevation_m"])
    city, country = city_country(court)
    rows = _LOOKUP["by_city"].get((_fold(city), _fold(country))) or []
    ev = sorted(float(r["elevation_m"]) for r in rows if isinstance(r.get("elevation_m"), (int, float)))
    if ev:
        return ev[len(ev) // 2]
    now = time.time()
    if now - _ELEV["at"] > _LOOKUP_TTL or not _ELEV["by_city"]:
        by = {}
        for r in _LOOKUP["by_key"].values():
            c = _fold(r.get("city") or "").replace(",", " ").strip()
            if len(c) >= 4 and isinstance(r.get("elevation_m"), (int, float)):
                by.setdefault(c, []).append(float(r["elevation_m"]))
        _ELEV.update({"at": now, "by_city": {c: sorted(v)[len(v) // 2] for c, v in by.items()}})
    n = " " + _fold(court).replace(",", " ") + " "
    best = None
    for c, e in _ELEV["by_city"].items():
        if (" " + c + " ") in n and (best is None or len(c) > best[0]):
            best = (len(c), e)
    return best[1] if best else None


def lookup(court: str, surface: str = None) -> dict | None:
    """The venue row for a tournament string (and the request's surface), or
    None. Exact key first; then a city match only when every tournament in
    that city agrees on the indoor flag (Paris hosts an outdoor Slam and an
    indoor Masters — never guessed)."""
    _load()
    key = tournament_key(court)
    row = _LOOKUP["by_key"].get(key)
    if row:
        return dict(_surface_view(row, surface), matched_by="tournament")
    city, country = city_country(court)
    rows = _LOOKUP["by_city"].get((_fold(city), _fold(country))) or []
    if rows and len({r.get("indoor") for r in rows}) == 1:
        return dict(_surface_view(rows[0], surface), matched_by="city (all its tournaments share the indoor flag)")
    # ITF board strings ("ITF M15 Bol Men") and corpus names ("M15 Bol") differ;
    # both reduce to the city, and ITF rows carry no country.
    ic = itf_city(court)
    if ic and _fold(ic) != _fold(court):
        rows = [r for r in (_LOOKUP["by_city"].get((_fold(ic), "")) or [])]
        if rows and len({r.get("indoor") for r in rows}) == 1:
            return dict(_surface_view(rows[0], surface), matched_by="ITF city")
    return None
