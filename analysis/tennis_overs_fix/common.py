"""Shared loaders for the tennis OVER-lean diagnosis (2026-11-02 overnight).

Read-only. The production pulls live in the session scratchpad (DATA below);
nothing here writes anywhere but stdout.
"""
from __future__ import annotations

import json
import math
import os
import sys
from datetime import datetime, timezone, timedelta

# Every analysis here scores the LIVE mixture as the baseline, so props must be
# imported with the fix switched off (the candidate is computed separately, in
# elastic_model.py). verify_production.py checks the shipped switch itself.
os.environ.setdefault("BP_SCEN_ELASTIC", "0")

DATA = os.environ.get(
    "TOF_DATA",
    r"D:\claude-tmp\claude\E--claude-tennis-app\e8d667b1-a1a0-4c03-a151-233c281e0f94\scratchpad\diag\data")

ET = timezone(timedelta(hours=-4))   # close enough for day bucketing (EDT until 11/01)

COUNT_PROPS = ("Break Points Won", "Aces", "Double Faults")


def _load(name):
    with open(os.path.join(DATA, name), encoding="utf-8") as fh:
        return json.load(fh)


def pp_rows():
    return _load("tennis_pp.json")["rows"]


def record_picks():
    return _load("tennis_record.json")["picks"]


def jload(v):
    if isinstance(v, dict):
        return v
    if not v:
        return {}
    try:
        return json.loads(v)
    except Exception:
        return {}


def ts_date(ts):
    if not ts:
        return None
    return datetime.fromtimestamp(float(ts), tz=ET).date()


def iso_date(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).astimezone(ET).date()
    except Exception:
        return None


def hit(lean, line, actual):
    """1 win, 0 loss, None push/ungraded."""
    if actual is None or line is None or lean not in ("OVER", "UNDER"):
        return None
    if actual == line:
        return None
    if lean == "OVER":
        return 1 if actual > line else 0
    return 1 if actual < line else 0


def fmt_rec(h):
    w = sum(1 for x in h if x == 1)
    l = sum(1 for x in h if x == 0)
    n = w + l
    return f"{w:>3}-{l:<3} {100.0 * w / n:5.1f}%" if n else f"{w:>3}-{l:<3}   -  "


def mean(xs):
    xs = [x for x in xs if x is not None]
    return sum(xs) / len(xs) if xs else float("nan")


def utf8():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


def is_indoor(court):
    c = (court or "").lower()
    idx = ("basel", "vienna", "paris", "lyon", "stockholm", "metz", "brussels", "antwerp",
           "almaty", "belgrade", "sofia", "astana", "moscow", "st. petersburg", "turin",
           "jiangxi", "ningbo", "hong kong", "chennai", "merida", "tokyo")
    # Tokyo (WTA Pan Pacific) is OUTDOOR; Hong Kong outdoor; kept for an explicit
    # list below instead.
    indoor_names = ("basel", "vienna", "paris", "lyon", "stockholm", "metz", "brussels",
                    "antwerp", "almaty", "belgrade", "sofia", "astana", "turin", "helsinki",
                    "bergamo", "ortisei", "eckental", "mouilleron", "brest", "roanne",
                    "charlottesville", "champaign", "knoxville", "calgary", "hamburg indoor",
                    "kozerki", "glasgow", "shrewsbury", "poitiers", "limoges", "angers",
                    "saint-malo", "le neubourg", "nantes", "rouen", "trnava", "joue")
    return any(n in c for n in indoor_names)
