"""
Signal 4 — weather and conditions (shadow). FREEZE_LOG entry 17, Phase 4.

WHAT IT READS, per pick:

    venue        the venue table row for the tournament (src/venues.py):
                 coordinates (Wikidata), indoor flag, roof, time zone
    indoor       the board's per-match flag when Sofascore said indoor
                 (req.indoor, TRUE only — FALSE is not evidence), then the
                 venue table, then the hand-verified INDOOR_TOURNAMENTS list
    start time   the scheduled start (Sofascore next-event read, or the
                 board row's start time the bot passes)
    forecast     MET Norway Locationforecast 2.0 at the venue, averaged over
                 the expected match window [start, start + 2 h]:
                 temperature, wind and gusts, humidity, sea-level pressure,
                 dew point, cloud, precipitation and its probability. Captured
                 at board generation; the forecast's own issue time and the
                 lead time to the match are logged.

INDOOR MATCHES get no adjustment — a KNOWN zero, logged as such, not
missing. A venue whose indoor status is mixed or unknown logs MISSING:
weather on a possibly-indoor court is never guessed. A RETRACTABLE-ROOF
venue with meaningful rain forecast in the match window logs UNCERTAIN with
no adjustment (operator, 2026-10-15): the roof may be closed.

ALTITUDE STAYS SEPARATE. Air density is computed from temperature, humidity
and SEA-LEVEL pressure, so the venue's height never enters this signal;
ALTITUDE_TOURNAMENTS keeps doing that job.

THE PROPOSAL (provisional, declared coefficients — the weekly evaluation
decides whether any of them earns its place; every term is logged):

    aces            +0.5 % per °C above 20 °C (−0.5 % below);
                    −1.5 % per m/s of wind above 4 m/s
    double faults   +2 % per m/s of wind above 4 m/s;
                    +0.5 % per °C below 12 °C
    breaks          +1 % per m/s of wind above 4 m/s;
                    −0.25 % per °C above 20 °C (hot, quick conditions favour servers)

Applied, in shadow, to Aces and Double Faults (posted × multiplier), Break
Points Won (the break base scaled and the prop's own fair line and mixture
re-run at the posted win probability) and Fantasy Score (its ace and
double-fault components scaled and the mixture re-run). Total Games, Player
Total Games Won and Break Points Saved log the conditions with no adjustment:
no weather effect on games is modelled in this phase. Capped ±8 % of the
posted projection.

SOURCE AND CREDIT. MET Norway, CC BY 4.0 / NLOD 2.0 — met_weather.ATTRIBUTION
is logged with every reading, and any member-facing use must show it.
"""
from __future__ import annotations

import math
import time

from . import missing

T_REF_C = 20.0
WIND_FREE_MS = 4.0
DF_COLD_REF_C = 12.0
COEF = {
    "ace_per_c": 0.005, "ace_per_wind": -0.015,
    "df_per_wind": 0.02, "df_per_cold_c": 0.005,
    "breaks_per_wind": 0.01, "breaks_per_c": -0.0025,
}
COEF_VERSION = 1

APPLIES = {"Aces", "Double Faults", "Break Points Won", "Fantasy Score"}

# ── RETRACTABLE ROOFS (operator, 2026-10-15, Phase 4 approval) ───────────────
# At a venue whose main court has a retractable roof, meaningful rain in the
# match window means the roof may be closed and the match played indoors. The
# signal then logs UNCERTAIN with no adjustment instead of applying outdoor
# conditions. "Meaningful", declared: any hour of the window forecast at
# 0.5 mm or more (light rain; trace amounts under that are routine under
# heavy cloud), or a published rain probability of 50 % or more (MET
# publishes one only for some locations).
ROOF_RAIN_MM_H = 0.5
ROOF_RAIN_PROB_PCT = 50.0


def air_density(temp_c, pressure_hpa, rh_pct):
    """kg/m³ from temperature, SEA-LEVEL pressure and humidity (moist air is
    lighter). Reference: 1.225 kg/m³ at 15 °C, 1013.25 hPa, dry."""
    if not all(isinstance(v, (int, float)) for v in (temp_c, pressure_hpa)):
        return None
    t_k = float(temp_c) + 273.15
    rh = max(0.0, min(100.0, float(rh_pct))) / 100.0 if isinstance(rh_pct, (int, float)) else 0.0
    e_s = 6.1078 * 10 ** (7.5 * float(temp_c) / (float(temp_c) + 237.3))     # hPa
    p_v = rh * e_s * 100.0                                                   # Pa
    p_d = float(pressure_hpa) * 100.0 - p_v
    return round(p_d / (287.058 * t_k) + p_v / (461.495 * t_k), 4)


def multipliers(cond: dict) -> dict:
    t = cond.get("temp_c")
    w = cond.get("wind_ms")
    terms = {}
    excess = max(0.0, float(w) - WIND_FREE_MS) if isinstance(w, (int, float)) else None
    dt = (float(t) - T_REF_C) if isinstance(t, (int, float)) else None
    cold = max(0.0, DF_COLD_REF_C - float(t)) if isinstance(t, (int, float)) else None
    ace = 1.0
    if dt is not None:
        terms["ace_temp"] = round(COEF["ace_per_c"] * dt, 4)
        ace += terms["ace_temp"]
    if excess is not None:
        terms["ace_wind"] = round(COEF["ace_per_wind"] * excess, 4)
        ace += terms["ace_wind"]
    df = 1.0
    if excess is not None:
        terms["df_wind"] = round(COEF["df_per_wind"] * excess, 4)
        df += terms["df_wind"]
    if cold is not None:
        terms["df_cold"] = round(COEF["df_per_cold_c"] * cold, 4)
        df += terms["df_cold"]
    brk = 1.0
    if excess is not None:
        terms["breaks_wind"] = round(COEF["breaks_per_wind"] * excess, 4)
        brk += terms["breaks_wind"]
    if dt is not None:
        terms["breaks_temp"] = round(COEF["breaks_per_c"] * dt, 4)
        brk += terms["breaks_temp"]
    return {"aces": round(ace, 4), "df": round(df, 4), "breaks": round(brk, 4), "terms": terms,
            "coef_version": COEF_VERSION}


def capture(court: str, venue: dict, req_indoor, list_indoor: bool, start_ts, prop_type: str) -> dict:
    """The conditions and the multipliers for this match, or a known-zero /
    missing record. The caller computes projection_only."""
    from ..api import met_weather as met
    vin = None
    if venue:
        vin = {k: venue.get(k) for k in ("venue_key", "city", "country", "lat", "lon", "indoor", "indoor_for_surface",
                                          "indoor_source", "surface_note", "roof", "tz", "status", "source",
                                          "matched_by", "notes")}
    if not venue:
        return dict(missing("venue not in the venue table: %r" % (court or "")), applies=prop_type in APPLIES)
    if venue.get("status") != "resolved" or not isinstance(venue.get("lat"), (int, float)):
        return dict(missing("venue %s: %s" % (venue.get("status"), venue.get("source") or venue.get("notes")),
                            venue=vin), applies=prop_type in APPLIES)
    # indoor: the board's TRUE, then the table (for THIS surface), then the
    # hand-verified list (which the caller has already gated on hard courts)
    flag = venue.get("indoor_for_surface") or venue.get("indoor")
    if req_indoor is True or flag == "indoor" or list_indoor:
        why = ("board flagged the match indoor" if req_indoor is True else
               "venue table: indoor (%s)" % venue.get("indoor_source") if flag == "indoor" else
               "INDOOR_TOURNAMENTS list")
        return {"applies": False, "missing": False, "reason": "indoor — no weather adjustment (%s)" % why,
                "inputs": {"venue": vin}, "adjustment": None, "projection_only": None, "capped": False}
    if flag != "outdoor":
        return dict(missing("indoor/outdoor not established for this venue and surface (%s)" % flag,
                            venue=vin), applies=prop_type in APPLIES)
    if "verify" in (venue.get("surface_note") or ""):
        # Sofascore's "outdoor" is sometimes a default; for a northern winter
        # event that is the one reading we do not trust without a check.
        return dict(missing("outdoor flag needs review (%s)" % venue.get("surface_note"), venue=vin),
                    applies=prop_type in APPLIES)
    if not isinstance(start_ts, (int, float)) or start_ts <= 0:
        return dict(missing("no scheduled start time", venue=vin), applies=prop_type in APPLIES)
    now = time.time()
    if float(start_ts) <= now:
        return dict(missing("match already started — forecast not usable", venue=vin), applies=prop_type in APPLIES)
    fc = met.forecast(float(venue["lat"]), float(venue["lon"]))
    if not fc:
        return dict(missing("MET Norway forecast unavailable", venue=vin), applies=prop_type in APPLIES)
    cond = met.conditions(fc, float(start_ts))
    if not cond:
        return dict(missing("start time outside the forecast's range", venue=vin,
                            forecast_updated_at=fc.get("updated_at")), applies=prop_type in APPLIES)
    rho = air_density(cond.get("temp_c"), cond.get("pressure_hpa"), cond.get("humidity_pct"))
    inputs = {"venue": vin, "conditions": cond, "air_density_kg_m3": rho,
              "air_density_ratio": (round(rho / 1.225, 4) if rho else None),
              "forecast": {"updated_at": fc.get("updated_at"), "fetched_at": fc.get("fetched_at"),
                           "stale": bool(fc.get("stale")), "point_altitude_m": fc.get("altitude_m")},
              "lead_hours": round((float(start_ts) - now) / 3600.0, 1),
              "start_timestamp": int(start_ts),
              "source": met.SOURCE, "attribution": met.ATTRIBUTION}
    conditions_used = {"temp_c": cond.get("temp_c"), "wind_ms": cond.get("wind_ms"),
                       "humidity_pct": cond.get("humidity_pct"),
                       "precip_prob_pct": cond.get("precip_prob_pct"),
                       "precip_max_mm_h": cond.get("precip_max_mm_h")}
    if venue.get("roof"):
        pmax, pprob = cond.get("precip_max_mm_h"), cond.get("precip_prob_pct")
        wet_mm = isinstance(pmax, (int, float)) and pmax >= ROOF_RAIN_MM_H
        wet_p = isinstance(pprob, (int, float)) and pprob >= ROOF_RAIN_PROB_PCT
        if wet_mm or wet_p:
            # The conditions stay logged (they are facts about the forecast);
            # no multipliers are produced, so nothing is re-projected.
            return {"applies": prop_type in APPLIES, "missing": False, "uncertain": True,
                    "reason": ("retractable roof and rain forecast in the match window (wettest hour %s mm%s): "
                               "the roof may be closed, so outdoor conditions are not applied"
                               % (pmax, ", rain chance %s %%" % pprob if isinstance(pprob, (int, float)) else "")),
                    "inputs": inputs, "multipliers": None, "conditions_used": conditions_used,
                    "roof_rule": {"precip_max_mm_h": pmax, "precip_prob_pct": pprob,
                                  "mm_h_threshold": ROOF_RAIN_MM_H, "prob_threshold_pct": ROOF_RAIN_PROB_PCT},
                    "adjustment": None, "projection_only": None, "capped": False}
    mult = multipliers(cond)
    out = {"applies": prop_type in APPLIES, "missing": False, "uncertain": False, "reason": None,
           "inputs": inputs, "multipliers": mult, "conditions_used": conditions_used,
           "adjustment": None, "projection_only": None, "capped": False}
    if prop_type not in APPLIES:
        out["reason"] = "no weather effect modelled for %s in this phase — conditions logged" % prop_type
    if venue.get("roof"):
        out["note"] = "main court has a retractable roof; a closed roof makes that match indoor"
    return out
