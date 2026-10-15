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
        if isinstance(hit, dict) and hit.get("status"):
            return hit
    except Exception:  # noqa: BLE001
        database = None  # noqa: F841
    qids = _load_country_qids().get(cc, set()) if cc else set()
    variants = [city]
    if "-" in city:
        variants.append(city.replace("-", " "))
    if " " in city:
        variants.append(city.replace(" ", "-"))
    ids = []
    for v in variants:
        s = _wd_get(WD_API, {"action": "wbsearchentities", "search": v, "language": "en", "uselang": "en",
                             "type": "item", "limit": 25, "format": "json"})
        for x in (s or {}).get("search") or []:
            if x.get("id") and x["id"] not in ids:
                ids.append(x["id"])
        if len(ids) >= 20:
            break
    if not ids:
        res = {"status": "unresolved", "why": "no Wikidata search result for %r" % city}
        _gcache(ckey, res)
        return res
    e = _wd_get(WD_API, {"action": "wbgetentities", "ids": "|".join(ids[:40]), "props": "claims|labels|descriptions|aliases",
                         "languages": "en", "format": "json"})
    ents = (e or {}).get("entities") or {}
    target = _fold(city).replace("-", " ")
    cands = []
    for rank, qid in enumerate(ids):
        ent = ents.get(qid) or {}
        coords = _claim_values(ent, "P625")
        if not coords or not isinstance(coords[0], dict):
            continue
        countries = {c.get("id") for c in _claim_values(ent, "P17") if isinstance(c, dict)}
        if qids and not (countries & qids):
            continue
        if not qids and country and not cc:
            pass  # no ISO code: the description check below carries the country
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
def _indoor_flag(r: dict) -> tuple:
    """(flag, source, note)."""
    try:
        from .constants import is_indoor_court
    except Exception:  # noqa: BLE001
        is_indoor_court = lambda _n: False  # noqa: E731
    names = list(r["tournaments"]) + list(r["unique_names"])
    listed = any(is_indoor_court(n) for n in names)
    named = any("indoor" in (n or "").lower() for n in names) or ("indoor" in (r.get("ground") or "").lower())
    known = r["indoor_1"] + r["indoor_0"]
    share = (r["indoor_1"] / known) if known else None
    if listed:
        return "indoor", "INDOOR_TOURNAMENTS list", None
    if named:
        return "indoor", "indoor in the tournament name or groundType", None
    if share is not None and share >= 0.5:
        return "indoor", "groundType indoor on %d of %d matches" % (r["indoor_1"], known), None
    if share is not None and known >= 5 and share <= 0.1:
        note = None
        lat = r.get("lat")
        if isinstance(lat, (int, float)) and lat > 45 and any(m in (10, 11, 12, 1, 2, 3) for m in r["months"]):
            note = "outdoor only from Sofascore groundType, played Oct–Mar above 45°N — verify"
        return "outdoor", "groundType outdoor on %d of %d matches" % (r["indoor_0"], known), note
    if share is not None and 0.1 < share < 0.5:
        return "mixed", "groundType indoor on %d of %d matches" % (r["indoor_1"], known), \
            "indoor and outdoor courts both used; per-match flag needed"
    return "unknown", "no groundType on its matches", None


def build(days: int = 400, only_new: bool = False) -> dict:
    """Assemble the table from the corpus calendar (+ record and board strings)."""
    from . import database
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
            full, city, country, cc, ground = uname, itf_city(uname), "", None, ""
        else:
            info = _event_venue(t.get("latest_event_id"))
            time.sleep(max(0.5, SS_PACE_S + random.uniform(-0.4, 0.6)))
            full = info.get("tournament_name") or uname
            c2, k2 = city_country(full)
            city = info.get("city") or c2
            country = info.get("country") or k2
            cc = info.get("cc")
            ground = info.get("ground") or ""
        key = tournament_key(full) or tournament_key(uname)
        if not key:
            continue
        r = rows.setdefault(key, {"venue_key": key, "city": city, "country": country, "country_code": cc,
                                  "tournaments": set(), "unique_names": set(), "unique_ids": set(),
                                  "categories": set(), "indoor_1": 0, "indoor_0": 0, "n": 0,
                                  "last_day": "", "months": set(), "ground": ground})
        r["tournaments"].add(full)
        r["unique_names"].add(uname)
        if t.get("unique_tournament_id"):
            r["unique_ids"].add(t["unique_tournament_id"])
        r["categories"].add(cat)
        r["indoor_1"] += t.get("indoor_1") or 0
        r["indoor_0"] += t.get("indoor_0") or 0
        r["n"] += t.get("n") or 0
        r["last_day"] = max(r["last_day"], t.get("last_day") or "")
        r["months"].update(t.get("months") or [])
        if not r.get("city") and city:
            r["city"] = city
        if not r.get("country_code") and cc:
            r["country_code"] = cc
        _state["progress"]["done"] = i
    # strings the record / board used that the calendar did not
    try:
        for p in database.picks_recent(180):
            full = p.get("tournament") or ""
            key = tournament_key(full)
            if key and key not in rows and key not in existing:
                c2, k2 = city_country(full)
                rows[key] = {"venue_key": key, "city": c2, "country": k2, "country_code": None,
                             "tournaments": {full}, "unique_names": set(), "unique_ids": set(),
                             "categories": {"record"}, "indoor_1": 0, "indoor_0": 0, "n": 0,
                             "last_day": "", "months": set(), "ground": ""}
    except Exception:  # noqa: BLE001
        pass
    _state["progress"].update({"stage": "geocode", "venues": len(rows), "geocoded": 0})
    out_rows = []
    for j, (key, r) in enumerate(rows.items(), 1):
        note = None
        if _multi(key):
            g = {"status": "multi-venue", "why": "a different venue every tie"}
        else:
            g = geocode(r.get("city") or "", r.get("country_code"), r.get("country"))
        r["lat"], r["lon"] = g.get("lat"), g.get("lon")
        flag, src, note = _indoor_flag(r)
        try:
            from .venue_tz import zone_for
            z = zone_for(next(iter(r["tournaments"])))
            tz = getattr(z, "key", None) if z else None
        except Exception:  # noqa: BLE001
            tz = None
        known = r["indoor_1"] + r["indoor_0"]
        out_rows.append({
            "venue_key": key, "city": r.get("city"), "country": r.get("country"),
            "country_code": r.get("country_code"), "lat": g.get("lat"), "lon": g.get("lon"),
            "elevation_m": g.get("elevation_m"), "tz": tz, "indoor": flag,
            "indoor_share": (round(r["indoor_1"] / known, 3) if known else None), "indoor_source": src,
            "roof": ("retractable" if any(x in key for x in ROOF_RETRACTABLE) else None),
            "status": g.get("status"),
            "source": (("wikidata:%s %s" % (g.get("qid"), g.get("label"))) if g.get("qid") else g.get("why")),
            "notes": "; ".join(x for x in (note, (g.get("why") if g.get("status") != "resolved" else None)) if x) or None,
            "tournaments": json.dumps(sorted(r["tournaments"])), "categories": json.dumps(sorted(r["categories"])),
            "unique_ids": json.dumps(sorted(r["unique_ids"])), "matches_window": r["n"],
            "last_day": r["last_day"] or None, "updated_at": datetime.now(timezone.utc),
        })
        _state["progress"]["geocoded"] = j
    written = database.venues_upsert(out_rows)
    stats = {}
    for r in out_rows:
        stats.setdefault(r["status"], 0)
        stats[r["status"]] += 1
    flags = {}
    for r in out_rows:
        flags[r["indoor"]] = flags.get(r["indoor"], 0) + 1
    _LOOKUP["at"] = 0.0
    res = {"calendar": len(cal), "processed": len(todo), "venues": len(out_rows), "written": written,
           "status": stats, "indoor": flags, "only_new": only_new}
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


def lookup(court: str) -> dict | None:
    """The venue row for a tournament string, or None. Exact key first; then a
    city match only when every tournament in that city agrees on the indoor
    flag (Paris hosts an outdoor Slam and an indoor Masters — never guessed)."""
    _load()
    key = tournament_key(court)
    row = _LOOKUP["by_key"].get(key)
    if row:
        return dict(row, matched_by="tournament")
    city, country = city_country(court)
    rows = _LOOKUP["by_city"].get((_fold(city), _fold(country))) or []
    if rows and len({r.get("indoor") for r in rows}) == 1:
        return dict(rows[0], matched_by="city (all its tournaments share the indoor flag)")
    return None
