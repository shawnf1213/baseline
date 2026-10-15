"""
MET Norway Locationforecast 2.0 client — Signal 4 (weather), FREEZE_LOG 17.

Operator ruling 2026-10-14: weather from MET Norway with the required
attribution; never Open-Meteo. Terms checked 2026-10-15
(api.met.no/doc/TermsOfService, api.met.no/doc/License):

  identification   an identifying User-Agent with the product name and a
                   website — NOT a browser string. MET treats "impersonating
                   traffic from other clients" as a breach, so this client
                   uses plain `requests`, not the curl_cffi browser profile,
                   and goes DIRECT rather than through the residential proxy:
                   the proxy would hide exactly the identity MET asks for.
  caching          never re-request before the `Expires` header; revalidate
                   with `If-Modified-Since` set to the previous
                   `Last-Modified`. Responses are kept in the durable cache
                   (trimmed to the fields the signal reads) so a redeploy does
                   not cause a burst of refetches.
  rate             far under the 20 requests/second ceiling: one request at a
                   time, at least MIN_INTERVAL_S apart; a 429 backs the client
                   off for BACKOFF_S.
  coordinates      truncated to 4 decimals (5+ is refused for new products).
  deprecation      a 203 status means the product version is deprecated; it
                   is logged as a warning.
  licence          NLOD 2.0 and CC BY 4.0. Credit: "Data from MET Norway".
                   ATTRIBUTION travels with every value the signal logs; any
                   member-facing use must show it.
"""
from __future__ import annotations

import email.utils
import logging
import os
import threading
import time

logger = logging.getLogger("baseline.met")

URL = "https://api.met.no/weatherapi/locationforecast/2.0/complete"
USER_AGENT = os.getenv("MET_USER_AGENT", "BaselineEV/1.0 (+https://baselineev.com)")
ATTRIBUTION = "Data from MET Norway (api.met.no), licensed under CC BY 4.0 and NLOD 2.0"
SOURCE = "MET Norway Locationforecast 2.0 (complete)"
MIN_INTERVAL_S = 0.5
BACKOFF_S = 900
TIMEOUT_S = 20
_KEEP_DAYS = 10               # forecast horizon kept in the trimmed copy

_lock = threading.Lock()
_last = {"at": 0.0, "backoff_until": 0.0}
_mem: dict = {}               # key -> record


def _key(lat: float, lon: float) -> str:
    return "metno:%.4f,%.4f" % (lat, lon)


def _trunc(v: float) -> float:
    return float("%.4f" % float(v))


def _parse_http_date(s):
    try:
        return email.utils.parsedate_to_datetime(s).timestamp() if s else None
    except Exception:  # noqa: BLE001
        return None


def _trim(data: dict) -> dict:
    """Only what the signal reads: meta, point altitude, and per timestep the
    instant details plus the next-hour / next-6-hour precipitation fields."""
    props = (data or {}).get("properties") or {}
    geom = (data or {}).get("geometry") or {}
    keep_inst = ("air_temperature", "relative_humidity", "wind_speed", "wind_speed_of_gust",
                 "wind_from_direction", "air_pressure_at_sea_level", "dew_point_temperature",
                 "cloud_area_fraction")
    cutoff = time.time() + _KEEP_DAYS * 86400
    ts_out = []
    for t in props.get("timeseries") or []:
        tt = t.get("time")
        tsec = _parse_iso(tt)
        if tsec is None or tsec > cutoff or tsec < time.time() - 3 * 3600:
            continue
        d = t.get("data") or {}
        inst = ((d.get("instant") or {}).get("details") or {})
        rec = {"time": tt, "t": tsec, "instant": {k: inst.get(k) for k in keep_inst if k in inst}}
        for nk in ("next_1_hours", "next_6_hours"):
            nd = ((d.get(nk) or {}).get("details") or {})
            if nd:
                rec[nk] = {k: nd.get(k) for k in ("precipitation_amount", "probability_of_precipitation",
                                                  "probability_of_thunder") if k in nd}
        ts_out.append(rec)
    coords = geom.get("coordinates") or []
    return {"updated_at": (props.get("meta") or {}).get("updated_at"),
            "altitude_m": (coords[2] if len(coords) > 2 else None),
            "timeseries": ts_out}


def _parse_iso(s):
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except Exception:  # noqa: BLE001
        return None


def _durable_get(key):
    try:
        from .. import database
        v = database.cache_get(key)
        return v if isinstance(v, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _durable_set(key, rec):
    try:
        from .. import database
        database.cache_set(key, rec, ttl_seconds=2 * 86400)
    except Exception:  # noqa: BLE001
        pass


def forecast(lat: float, lon: float) -> dict | None:
    """{"updated_at", "altitude_m", "timeseries": [...], "fetched_at",
    "expires", "stale"} for the point, or None when nothing is available.
    Never raises."""
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        return None
    lat, lon = _trunc(lat), _trunc(lon)
    key = _key(lat, lon)
    now = time.time()
    rec = _mem.get(key) or _durable_get(key)
    if rec and (rec.get("expires") or 0) > now:
        _mem[key] = rec
        return dict(rec, stale=False)
    with _lock:
        if now < _last["backoff_until"]:
            return dict(rec, stale=True) if rec else None
        wait = MIN_INTERVAL_S - (time.time() - _last["at"])
        if wait > 0:
            time.sleep(wait)
        headers = {"User-Agent": USER_AGENT}
        if rec and rec.get("last_modified"):
            headers["If-Modified-Since"] = rec["last_modified"]
        try:
            import requests
            r = requests.get(URL, params={"lat": "%.4f" % lat, "lon": "%.4f" % lon},
                             headers=headers, timeout=TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001
            _last["at"] = time.time()
            logger.warning("MET | fetch failed for %s: %s", key, str(exc)[:120])
            return dict(rec, stale=True) if rec else None
        _last["at"] = time.time()
    exp = _parse_http_date(r.headers.get("Expires")) or (time.time() + 1800)
    if r.status_code == 304 and rec:
        rec = dict(rec, expires=exp)
        _mem[key] = rec
        _durable_set(key, rec)
        return dict(rec, stale=False)
    if r.status_code in (200, 203):
        if r.status_code == 203:
            logger.warning("MET | 203 for %s — Locationforecast 2.0 is marked deprecated; check the docs", key)
        try:
            body = r.json()
        except Exception:  # noqa: BLE001
            return dict(rec, stale=True) if rec else None
        rec = dict(_trim(body), fetched_at=time.time(), expires=exp,
                   last_modified=r.headers.get("Last-Modified"), lat=lat, lon=lon)
        _mem[key] = rec
        _durable_set(key, rec)
        return dict(rec, stale=False)
    if r.status_code == 429:
        _last["backoff_until"] = time.time() + BACKOFF_S
        logger.warning("MET | 429 — throttled; backing off %ds", BACKOFF_S)
    else:
        logger.warning("MET | HTTP %s for %s", r.status_code, key)
    return dict(rec, stale=True) if rec else None


def conditions(fc: dict, start_ts: float, hours: float = 2.0) -> dict | None:
    """Average the forecast over the match window [start, start + hours].
    Uses hourly steps where the forecast has them, else the nearest steps."""
    ts = (fc or {}).get("timeseries") or []
    if not ts or not isinstance(start_ts, (int, float)):
        return None
    end = float(start_ts) + hours * 3600
    win = [t for t in ts if float(start_ts) - 1800 <= t["t"] <= end]
    if not win:
        # beyond hourly resolution: the nearest step either side of the start
        win = sorted(ts, key=lambda t: abs(t["t"] - float(start_ts)))[:1]
        if not win or abs(win[0]["t"] - float(start_ts)) > 6 * 3600:
            return None
    def avg(k):
        vals = [t["instant"].get(k) for t in win if isinstance(t["instant"].get(k), (int, float))]
        return round(sum(vals) / len(vals), 2) if vals else None
    def mx(k):
        vals = [t["instant"].get(k) for t in win if isinstance(t["instant"].get(k), (int, float))]
        return round(max(vals), 2) if vals else None
    precip, pprob = [], []
    for t in win:
        n1 = t.get("next_1_hours") or {}
        n6 = t.get("next_6_hours") or {}
        if isinstance(n1.get("precipitation_amount"), (int, float)):
            precip.append(float(n1["precipitation_amount"]))
        elif isinstance(n6.get("precipitation_amount"), (int, float)):
            precip.append(float(n6["precipitation_amount"]) / 6.0)
        p = n1.get("probability_of_precipitation", n6.get("probability_of_precipitation"))
        if isinstance(p, (int, float)):
            pprob.append(float(p))
    step_h = (round((win[1]["t"] - win[0]["t"]) / 3600.0, 1) if len(win) > 1 else None)
    return {"temp_c": avg("air_temperature"), "humidity_pct": avg("relative_humidity"),
            "wind_ms": avg("wind_speed"), "gust_ms": mx("wind_speed_of_gust"),
            "wind_from_deg": avg("wind_from_direction"), "pressure_hpa": avg("air_pressure_at_sea_level"),
            "dew_point_c": avg("dew_point_temperature"), "cloud_pct": avg("cloud_area_fraction"),
            "precip_mm_h": (round(sum(precip) / len(precip), 2) if precip else None),
            # The wettest hour in the window — the roof rule (operator,
            # 2026-10-15) asks whether ANY part of the match is forecast wet,
            # which an average over the window can hide.
            "precip_max_mm_h": (round(max(precip), 2) if precip else None),
            "precip_prob_pct": (round(max(pprob), 1) if pprob else None),
            "steps": len(win), "step_hours": step_h,
            "window_start": win[0]["time"], "window_end": win[-1]["time"]}
