"""
NBA grading and recap — resolve posted picks against final box scores.

Mirrors nfl/recap.py: same grade() semantics, same "a day posts only once every
pick on it is settled" rule, same separate record. PUSH handling is identical
across all four sports — an exact-equal result pushed, never rounded into a win.

WHAT "PLAYED" MEANS HERE. stats.nba.com emits no row at all for a player who did
not dress, and a row with zero minutes for one who dressed and never left the
bench. Either way the pick is not gradeable as a zero: a DNP is a VOID, not a
loss. nfl/recap.py learned this with its INVOLVEMENT check, and the tennis
resolver produced four misgrades in a week by treating absent data as a real
result. Minutes are the test here because every NBA stat is downstream of them.

COMBOS GRADE FROM THE SAME COMPONENTS THEY WERE PROJECTED FROM, summed off the
box score — never from a separate "PRA" column, because there isn't one and
inventing one is how a graded result stops matching the projection's definition.
"""

import datetime as _dt
import logging
import os

log = logging.getLogger("baseline.nba.recap")

# GRADING READS BOX SCORES AT MOST THIS OLD (seconds). The board's 3-hour
# cache is right for pricing and wrong for grading: the grader also runs
# every 3 hours, so it kept reading the copy its own last pass had taken.
# Ten minutes still lets the priced-line grader reuse the posted grader's
# fetch from seconds earlier, so a pass costs one request (see client.load).
GRADE_MAX_AGE = int(os.getenv("NBA_GRADE_MAX_AGE", "600") or 600)

# Which box-score column settles each prop. Combos list several and are summed.
RESULT_COL = {
    "pts": ("pts",),
    "reb": ("reb",),
    "ast": ("ast",),
    "fg3m": ("fg3m",),
    "nba_fantasy_pts": ("nba_fantasy_pts",),
    "pra": ("pts", "reb", "ast"),
    "pr": ("pts", "reb"),
    "pa": ("pts", "ast"),
    "ra": ("reb", "ast"),
}

_MARK = {"W": "✅", "L": "❌", "PUSH": "⚪", "VOID": "🚫", "PENDING": "⏳"}
# The ⭐ tracker counts from the first Pick of the Day of the live record
# (operator, 2026-10-22: "starts with todays prizepicks and underdog pick of the days").
POTD_SINCE = (os.getenv("NBA_POTD_SINCE", "2026-10-22") or "2026-10-22").strip()


def et_today() -> str:
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        tz = _dt.timezone(_dt.timedelta(hours=-5))
    return _dt.datetime.now(tz).strftime("%Y-%m-%d")


def _played(row) -> bool:
    """Did this player actually take the floor?

    Minutes are the test. A zero-minute row is a player who dressed and never
    played, and nothing downstream of minutes can be graded from it.
    """
    try:
        import pandas as pd
        m = row.get("min")
        if m is None or (isinstance(m, float) and pd.isna(m)):
            return False
        return float(m) > 0
    except Exception:  # noqa: BLE001
        return False


def grade(lean: str, line, actual) -> str:
    """W / L / PUSH for a settled play."""
    if actual is None or line is None or not lean:
        return "PENDING"
    if float(actual) == float(line):
        return "PUSH"
    over = float(actual) > float(line)
    return "W" if over == (str(lean).upper() == "OVER") else "L"


def load_frame(season: int = None):
    """The season's box scores (preseason included), keyed for settle().
    Returns (frame, season); an empty frame when nothing is published yet."""
    from . import client as _c
    import pandas as pd
    season = season or _c.current_season()
    df = _c.load("player_game_logs", season, max_age=GRADE_MAX_AGE)
    pre = _c.load("player_game_logs", season, pre=True, max_age=GRADE_MAX_AGE)
    if len(pre):
        df = pd.concat([df, pre], ignore_index=True) if len(df) else pre
    if not len(df):
        return df, season
    df = df.copy()
    df["_key"] = df["player_name"].astype(str).map(_c._norm_name)
    try:
        df["_day"] = df["game_date"].dt.strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        df["_day"] = df["game_date"].astype(str).str[:10]
    df["_team"] = (df["team_abbreviation"].astype(str).map(_c.normalize_team)
                   if "team_abbreviation" in df.columns else "")
    return df, season


def settle(p: dict, df, today: str = None):
    """One play against the box scores, by resolve()'s rules exactly:
    (result, actual, minutes) with result W / L / PUSH / VOID, or None while
    the game is not published. p carries player, prop_type (or prop), line,
    lean, slate_date and team. A DNP is a VOID, never a zero."""
    from . import client as _c
    cols = RESULT_COL.get(p.get("prop_type") or p.get("prop"))
    if not cols or any(c not in df.columns for c in cols):
        return None, None, None
    today = today or et_today()
    sd = str(p.get("slate_date") or "")
    m = df[(df["_key"] == _c._norm_name(p.get("player") or ""))]
    if sd:
        m = m[m["_day"] == sd]
    if not len(m):
        _tm = _c.normalize_team(str(p.get("team") or ""))
        _day_rows = df[df["_day"] == sd] if sd else df.iloc[0:0]
        if _tm:
            _published = bool(len(_day_rows[_day_rows["_team"] == _tm]))
        else:
            _cutoff = str(_dt.date.fromisoformat(today) - _dt.timedelta(days=2))
            _published = bool(len(_day_rows)) and bool(sd) and sd <= _cutoff
        return ("VOID", None, None) if _published else (None, None, None)
    row = m.iloc[0].to_dict()
    if not _played(row):
        return "VOID", None, None
    try:
        actual = float(sum(float(row.get(c) or 0) for c in cols))
    except (TypeError, ValueError):
        return None, None, None
    res = grade(p.get("lean"), p.get("line"), actual)
    if res == "PENDING":
        return None, None, None
    try:
        mins = float(row.get("min"))
    except (TypeError, ValueError):
        mins = None
    return res, actual, mins


# ── A FINAL GAME stats.nba.com HAS NOT PUBLISHED YET (2026-10-24) ─────────────
# The grader read stats.nba.com's season game logs alone, and that feed lags the
# late games: at 00:56 ET on 10/24 LAC-LAL, POR-SAC and GSW-MEM had all gone
# final, ESPN had every box score, and the logs carried none of them — so seven
# picks and both books' recaps sat waiting (operator: "those games have already
# finished"; recaps are due by 1 AM, FREEZE_LOG 57). For a date where a pending
# pick's TEAM has no rows yet, the games ESPN marks FINAL are read from its game
# summary into the same row shape, for the teams stats.nba.com has not
# published only. Same rules after that: a player absent from a final box
# score (ESPN's didNotPlay) is a DNP -> VOID, zero minutes -> VOID. Fantasy
# score is NBA's own formula, verified equal to NBA_FANTASY_PTS on the logs.
def _espn_final_rows(day: str) -> list:
    """Player rows in the playergamelogs shape for every game ESPN marks FINAL
    on `day` (YYYY-MM-DD). [] on any failure — the slate then waits for
    stats.nba.com, exactly as before."""
    from . import client as _c
    out = []
    try:
        from core import proxy as _px
        r = _px.get(f"{_c.ESPN}/scoreboard", "nba", params={"dates": day.replace("-", "")},
                    headers=_c._ESPN_HEADERS, timeout=_c.TIMEOUT)
        if r is None:
            return []
        r.raise_for_status()
        for e in (r.json() or {}).get("events") or []:
            comp = (e.get("competitions") or [{}])[0]
            st = (comp.get("status") or e.get("status") or {}).get("type") or {}
            if not st.get("completed"):
                continue
            s = _px.get(f"{_c.ESPN}/summary", "nba", params={"event": e.get("id")},
                        headers=_c._ESPN_HEADERS, timeout=_c.TIMEOUT)
            if s is None:
                continue
            s.raise_for_status()
            for tm in ((s.json() or {}).get("boxscore") or {}).get("players") or []:
                team = _c.normalize_team(str((tm.get("team") or {}).get("abbreviation") or ""))
                for block in tm.get("statistics") or []:
                    keys = block.get("keys") or []
                    for a in block.get("athletes") or []:
                        if a.get("didNotPlay") or not a.get("stats"):
                            continue
                        v = dict(zip(keys, a.get("stats") or []))

                        def n(k):
                            try:
                                return float(str(v.get(k, "")).split("-")[0])
                            except (TypeError, ValueError):
                                return None
                        pts, reb, ast, mins = n("points"), n("rebounds"), n("assists"), n("minutes")
                        if None in (pts, reb, ast, mins):
                            continue
                        stl, blk, tov = n("steals") or 0.0, n("blocks") or 0.0, n("turnovers") or 0.0
                        name = str((a.get("athlete") or {}).get("displayName") or "")
                        out.append({
                            "player_name": name, "team_abbreviation": team, "min": mins,
                            "pts": pts, "reb": reb, "ast": ast, "stl": stl, "blk": blk, "tov": tov,
                            "fg3m": n("threePointFieldGoalsMade-threePointFieldGoalsAttempted"),
                            "nba_fantasy_pts": round(pts + 1.2 * reb + 1.5 * ast
                                                     + 3 * stl + 3 * blk - tov, 1),
                            "_key": _c._norm_name(name), "_day": day, "_team": team,
                            "_source": "espn",
                        })
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba recap: ESPN box scores for %s unavailable: %s", day, str(exc)[:160])
        return []
    return out


def resolve(slate_date: str = None, book: str = None, season: int = None,
            commit: bool = True) -> dict:
    """Grade every PENDING pick whose game has finished.

    Returns a summary. Never raises. With no store configured it reports that
    plainly rather than pretending there was nothing to grade.
    """
    from . import store as _store, client as _c
    out = {"graded": 0, "pending": 0, "void": 0, "checked": 0,
           "store": _store.available()}
    if not out["store"]:
        out["error"] = ("the backend results API is unreachable, so nothing "
                        "is being persisted and there is nothing to grade")
        return out
    try:
        rows = _store.pending(book=book, slate_date=slate_date)
        out["checked"] = len(rows)
        if not rows:
            return out
        season = season or _c.current_season()
        import pandas as pd
        df = _c.load("player_game_logs", season, max_age=GRADE_MAX_AGE)
        # The preseason log too, so an exhibition pick grades. A slate date
        # belongs to one kind of game or the other, so matching on player and
        # date below cannot cross them, and the regular-season frame itself
        # stays untouched (client.load keeps the two apart).
        pre = _c.load("player_game_logs", season, pre=True, max_age=GRADE_MAX_AGE)
        if len(pre):
            df = pd.concat([df, pre], ignore_index=True) if len(df) else pre
        if not len(df):
            out["error"] = (f"no {season} game logs published yet — picks "
                            f"stay PENDING")
            out["pending"] = len(rows)
            return out
        df = df.copy()
        df["_key"] = df["player_name"].astype(str).map(_c._norm_name)
        try:
            df["_day"] = df["game_date"].dt.strftime("%Y-%m-%d")
        except Exception:  # noqa: BLE001
            df["_day"] = df["game_date"].astype(str).str[:10]
        df["_team"] = (df["team_abbreviation"].astype(str).map(_c.normalize_team)
                       if "team_abbreviation" in df.columns else "")
        # ESPN's finals for any date where a pending pick's team is not in the
        # logs yet (see _espn_final_rows) — only for the teams the logs lack.
        _need = set()
        for p in rows:
            _sd = str(p.get("slate_date") or "")
            _tm = _c.normalize_team(str(p.get("team") or ""))
            if _sd and _tm and not len(df[(df["_day"] == _sd) & (df["_team"] == _tm)]):
                _need.add(_sd)
        for _sd in sorted(_need):
            _have = set(df.loc[df["_day"] == _sd, "_team"])
            _extra = [r for r in _espn_final_rows(_sd) if r["_team"] not in _have]
            if _extra:
                df = pd.concat([df, pd.DataFrame(_extra)], ignore_index=True)
                log.warning("nba recap resolve: %s — %d player row(s) from ESPN finals for %s "
                            "(not in stats.nba.com's logs yet)", _sd, len(_extra),
                            ", ".join(sorted({r["_team"] for r in _extra})))
        today = et_today()
        for p in rows:
            cols = RESULT_COL.get(p.get("prop_type"))
            if not cols or any(c not in df.columns for c in cols):
                out["pending"] += 1
                continue
            sd = str(p.get("slate_date") or "")
            m = df[(df["_key"] == _c._norm_name(p.get("player") or ""))]
            if sd:
                m = m[m["_day"] == sd]
            if not len(m):
                # No box score for that player on that date. Two different
                # things look like this: the game has not been published yet,
                # or he did not dress — stats.nba.com emits no row at all for
                # a player who was inactive. The first stays PENDING. The
                # second is a VOID, and the two must be told apart or the
                # recap holds for ever: Jalen Johnson sat Atlanta's 10/8
                # exhibition, his pick never graded, and that slate's recap
                # waited on it (operator, 2026-10-11: "preseason recaps have
                # been stuck"). Grading an absent row as a zero would still be
                # the misgrade this guards against; this grades it as absent.
                #
                # THE TEST IS HIS TEAM'S BOX SCORE. Team-mates with rows on
                # that date mean the game is published and he is not in it:
                # DNP, void. With no team on the pick, a date two or more days
                # old with any rows published for it is read the same way.
                _tm = _c.normalize_team(str(p.get("team") or ""))
                _day_rows = df[df["_day"] == sd] if sd else df.iloc[0:0]
                if _tm:
                    _published = bool(len(_day_rows[_day_rows["_team"] == _tm]))
                else:
                    _cutoff = str(_dt.date.fromisoformat(today) - _dt.timedelta(days=2))
                    _published = bool(len(_day_rows)) and bool(sd) and sd <= _cutoff
                if _published:
                    if commit:
                        _store.update_result(p.get("id"), "VOID", None)
                    out["void"] += 1
                    log.info("nba recap resolve: %s %s on %s -> VOID (box score "
                             "published, no row for the player — did not play)",
                             p.get("player"), p.get("prop_type"), sd)
                    continue
                out["pending"] += 1
                continue
            row = m.iloc[0].to_dict()
            if not _played(row):
                if commit:
                    _store.update_result(p.get("id"), "VOID", None)
                out["void"] += 1
                continue
            try:
                actual = float(sum(float(row.get(c) or 0) for c in cols))
            except (TypeError, ValueError):
                out["pending"] += 1
                continue
            res = grade(p.get("lean"), p.get("line"), actual)
            if res == "PENDING":
                out["pending"] += 1
                continue
            # Minutes actually played, stored beside the minutes the number
            # assumed — the weekly log's minutes-accuracy line reads the pair.
            try:
                _mins = float(row.get("min"))
            except (TypeError, ValueError):
                _mins = None
            if commit:
                _store.update_result(p.get("id"), res, actual, minutes=_mins)
            out["graded"] += 1
        log.info("nba recap resolve (%s %s): checked=%d graded=%d void=%d "
                 "pending=%d", book or "all", slate_date or "all",
                 out["checked"], out["graded"], out["void"], out["pending"])
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba resolve failed: %s", exc)
        out["error"] = str(exc)[:200]
        return out


def record(slate_date: str = None, book: str = None,
           since_days: int = None, preseason=None) -> dict:
    """The graded record, optionally scoped. Never raises.

    `preseason`: None -> regular-season picks (the public record), "1" ->
    exhibition picks only, "all" -> both. See store.picks_for."""
    from . import store as _store
    try:
        picks = _store.picks_for(slate_date=slate_date, book=book,
                                 since_days=since_days, preseason=preseason)
        w = sum(1 for p in picks if p.get("result") == "W")
        l = sum(1 for p in picks if p.get("result") == "L")
        pu = sum(1 for p in picks if p.get("result") == "PUSH")
        v = sum(1 for p in picks if p.get("result") == "VOID")
        pend = sum(1 for p in picks
                   if (p.get("result") or "PENDING") == "PENDING")
        dec = w + l
        return {"picks": picks, "wins": w, "losses": l, "pushes": pu,
                "voids": v, "pending": pend,
                "win_rate": (w / dec * 100) if dec else None}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba record failed: %s", exc)
        return {"picks": [], "wins": 0, "losses": 0, "pushes": 0, "voids": 0,
                "pending": 0, "win_rate": None}


def build_recap_embed(book: str, slate_date: str, shadow: bool = True,
                      preseason: bool = False, as_slips: bool = False):
    """One book's recap for one slate. None when there is nothing to show.

    `preseason` reads the exhibition picks instead of the record and titles
    the embed as a preseason recap — the two never share an embed, because a
    slate is one kind of game or the other and the record must not be read
    as containing exhibitions.

    `as_slips` shows the day as the slips it posted, each graded as one unit,
    in place of the pick list; the record and the ⭐ tracker stay (see the
    backend's slipview). Not for preseason days, which post no slips.
    """
    import discord
    import slipview as _sv
    from .post import COLOR, COLOR_SHADOW, FOOTER_RECAP, _md
    from .props import PROP_LABEL
    rec = record(slate_date=slate_date, book=book,
                 preseason=("1" if preseason else None))
    rows = rec.get("picks") or []
    if not rows:
        return None
    label = "PrizePicks" if book == "prizepicks" else "Underdog"
    md = _md(slate_date)

    # THE TENNIS RECAP'S SHAPE, field for field: a titled "Today's Picks" list
    # in PLAYER · PROP · LINE · LEAN -> VALUE order, then a "📋 Record" block
    # reading "X/Y cashed". The first cut put the lean before the prop and the
    # record loose in the description, which is the NFL shape this was changed
    # away from on the same day.
    groups = _sv.groups(rows) if (as_slips and not preseason) else []
    lines, line_of = [], {}
    for r in rows:
        res = (r.get("result") or "PENDING").upper()
        av = r.get("result_value")
        prop = PROP_LABEL.get(r.get("prop_type"), r.get("prop_type") or "")
        star_tag = "⭐ " if (groups and _sv.is_star(r)) else ""
        row = (f"{_MARK.get(res, '⏳')} {star_tag}**{r.get('player')}** {prop} "
               f"{r.get('line')} {(r.get('lean') or '').upper()}")
        if res == "VOID":
            row += " — **DNP**"
        elif isinstance(av, (int, float)):
            row += f" → **{av:g}**"
        lines.append(row)
        line_of[id(r)] = row

    # CASHED = W + PUSH over everything that played — the convention tennis,
    # MLB and now NFL all use. VOID never played and is out of both sides.
    w, l, pu = rec["wins"], rec["losses"], rec["pushes"]
    cashed, played = w + pu, w + l + pu
    tally = (f"{cashed}/{played} cashed ({cashed / played * 100:.0f}%)"
             + (f"  ·  incl. {pu} push" if pu else "")) if played else "nothing settled yet"
    slip_res = [_sv.result(legs) for _, legs in groups]
    if groups:
        day = _sv.record_line(slip_res) + f"\n**Picks:** {tally}"
    else:
        day = f"**Today:** {tally}"
    if rec["voids"]:
        day += f"\n_{rec['voids']} void_"
    # ── THE ⭐ TRACKER, TENNIS'S LINES (operator, 2026-10-22: "for nba track
    # record make sure there is a monthly pick of the day tracker that starts
    # with todays prizepicks and underdog pick of the days ... same format as
    # tennis tracker"). Today's ⭐ and the calendar month's ⭐ record for THIS
    # book — each book's star is its own — counted the way tennis counts it:
    # cashed = W + PUSH over what played, VOID out of both sides, by slate date,
    # from NBA_POTD_SINCE (the first star of the live record) on.
    if not preseason:
        star = next((r for r in rows if r.get("is_star")), None)
        if star is not None:
            day += (f"\n⭐ **Pick of the Day:** "
                    f"{_MARK.get((star.get('result') or 'PENDING').upper(), '⏳')} {star.get('player')}")
        try:
            import datetime as _dt
            from . import store as _store
            _d = _dt.date.fromisoformat(slate_date)
            lo = max(_d.replace(day=1).isoformat(), POTD_SINCE)
            stars = [p for p in (_store.picks_for(book=book) or [])
                     if p.get("is_star") and lo <= str(p.get("slate_date") or "") <= slate_date]
            s_w = sum(1 for p in stars if p.get("result") == "W")
            s_l = sum(1 for p in stars if p.get("result") == "L")
            s_p = sum(1 for p in stars if p.get("result") == "PUSH")
            s_total = s_w + s_l + s_p
            if s_total:
                day += (f"\n⭐ **{_d.strftime('%B')} POTD:** {s_w + s_p}/{s_total} cashed "
                        f"({(s_w + s_p) / s_total * 100:.0f}%)")
        except Exception:  # noqa: BLE001 — the recap must still render
            log.exception("nba recap: month ⭐ tracker failed")

    e = discord.Embed(
        title=f"📊 {md} NBA {label} {'Preseason ' if preseason else ''}Recap",
        colour=COLOR_SHADOW if (shadow or preseason) else COLOR)
    notes = []
    if preseason:
        notes.append("Preseason — tracked apart from the record; these "
                     "exhibition plays are not part of the public track record.")
    if shadow:
        notes.append("⚠️ **SHADOW** — NBA is in testing. This record is "
                     "separate and is not part of the public track record.")
    if notes:
        e.description = "\n".join(notes)
    _singles = _sv.singles(rows) if (as_slips and not preseason) else []
    if groups or _singles:
        for (label, legs), res in zip(groups, slip_res):
            e.add_field(name=f"{label} — {_sv.TXT[res]}",
                        value="\n".join(line_of[id(r)] for r in legs)[:1024], inline=False)
        if _singles:
            # The board's non-slip plays (FREEZE_LOG 82), graded one by one,
            # never as a slip; labelled as the recap always labelled the board.
            e.add_field(name="Today's Picks",
                        value="\n".join(line_of[id(r)] for r in _singles)[:1024], inline=False)
    else:
        e.add_field(name="Today's Picks", value="\n".join(lines)[:1024],
                    inline=False)
    e.add_field(name="📋 Record", value=day, inline=False)
    e.set_footer(text=f"{FOOTER_RECAP} • {md}"
                 + (" · preseason" if preseason else "")
                 + (" · shadow" if shadow else ""))
    return e
