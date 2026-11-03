"""
The NBA board — price every supported line on one book, qualify, rank.

SCOPED TO THE SLATE BEFORE ANYTHING IS PRICED. The NBA plays most nights, so a
week-wide window would mix tonight's slate with five others and a board titled
for today would carry games three days out. The default window is ONE day,
unlike NFL's, which is a weekly sport with a two-day drop.

ONE PROP PER PLAYER
-------------------
A player's points and his Pts+Rebs+Asts are the same night seen twice; so are
his rebounds and his Rebs+Asts. Boarding both doubles the exposure to a single
outcome while looking like diversification. The board keeps only that player's
single best-ranked prop — the same rule the NFL board applies to a receiver's
yards and receptions, and the MLB board to a pitcher's strikeouts and earned
runs.

COMBOS ARE HELD TO A HIGHER BAR AND CANNOT BE THE STAR
------------------------------------------------------
A PRA is compounded from three projections, so its errors compound too. This is
the NBA's Total Games: tennis blocks Total Games and Player Total Games Won from
the star slot and caps their confidence at 80 for exactly this reason, and the
same treatment applies here. Single-stat props — points, rebounds, assists,
threes — are star-eligible; combos are board-eligible only, and only at a
stricter bar.

Rule 2: never raises. A book that fails returns an empty board and says so in
the log, rather than taking the other book or the tennis bot down.
"""

import logging
import os

log = logging.getLogger("baseline.nba.board")

# ── QUALIFICATION ────────────────────────────────────────────────────────────
# The standard bar MATCHES THE NFL PIPELINE'S, per spec: a model probability
# floor and an edge expressed in standard deviations rather than raw units,
# because 2 points on a 24.5 line and 2 rebounds on a 4.5 line are not the same
# claim.
MIN_PROB = float(os.getenv("NBA_MIN_PROB", "0.52") or 0.52)
MIN_EDGE_SD = float(os.getenv("NBA_MIN_EDGE_SD", "0.10") or 0.10)

# Confidence floor. Separate from MIN_PROB: the probability says which side the
# model likes, the confidence says how much evidence stands behind it, and a
# board needs both.
MIN_CONF = float(os.getenv("NBA_MIN_CONF", "60") or 60)

# ── THE COMBO BAR ────────────────────────────────────────────────────────────
# Stricter on every axis, because a combo's error is the sum of three. These are
# ADDITIVE to the standard bar, not replacements, so loosening the standard bar
# cannot accidentally loosen the combo one.
COMBO_PROPS = ("pra", "pr", "pa", "ra")
COMBO_MIN_PROB = float(os.getenv("NBA_COMBO_MIN_PROB", "0.56") or 0.56)
COMBO_MIN_EDGE_SD = float(os.getenv("NBA_COMBO_MIN_EDGE_SD", "0.20") or 0.20)
COMBO_MIN_CONF = float(os.getenv("NBA_COMBO_MIN_CONF", "68") or 68)

# Props that may hold the star slot. Combos are deliberately absent — see the
# module docstring.
STAR_ELIGIBLE = ("pts", "reb", "ast", "fg3m")

# ── THE DATA-SUFFICIENCY GATE ────────────────────────────────────────────────
# A row whose usage window is "prior season only" is priced entirely on LAST
# season, because the current one has published no games yet. NFL measured
# exactly this at +25.3% relative error against the market, concentrated where
# roles change — and an NBA offseason moves roles at least as much as an NFL
# one.
#
# So the gate is on EVIDENCE, not on a calendar date: a player is priced once he
# has current-season games, whenever that happens. In practice the board is
# empty on opening night, thin for a week, and full from about game 10 — and it
# fills itself without anyone flipping a switch.
#
# NBA_ALLOW_PRIOR_SEASON=1 lifts the gate for research and one-off scans. Rows
# are still LABELLED either way, so a lifted gate is visible rather than silent.
REQUIRE_CURRENT_SEASON = os.getenv(
    "NBA_ALLOW_PRIOR_SEASON", "0").strip() not in ("1", "true", "True", "yes", "on")

# What the last scan_board call saw, per book — {book: {...}}. A scan that
# returns [] because the feed failed and one that returns [] because nothing
# cleared the bar look identical to a caller, and the afternoon rescan must
# not announce "every morning play is off the board" over a dead feed. "ok"
# is False when the lines could not be fetched or the scan raised.
LAST_SCAN = {}


def _et_today() -> str:
    import datetime
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        tz = datetime.timezone(datetime.timedelta(hours=-5))
    return datetime.datetime.now(tz).strftime("%Y-%m-%d")


def _et_date(tipoff: str):
    """The ET calendar date a tip-off falls on. None when unparseable."""
    if not tipoff:
        return None
    try:
        import datetime
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo("America/New_York")
        except Exception:  # noqa: BLE001
            tz = datetime.timezone(datetime.timedelta(hours=-5))
        dt = datetime.datetime.fromisoformat(str(tipoff).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.astimezone(tz).strftime("%Y-%m-%d")
    except Exception:  # noqa: BLE001
        return None


SLATE_CUT_HOUR = int(os.getenv("NBA_SLATE_CUT_HOUR", "23") or "23")


def slate_date(when=None) -> str:
    """Which slate a scan is building.

    A scan run LATE at night is building tomorrow's card, because tonight's
    games have all tipped. Before that it is today's. The cut is 23:00 ET.

    It was 20:00 — "after the last NBA tip-off of a normal night" — which a
    normal night is not: West Coast games tip at 22:00-22:30 ET. On 2026-10-22
    the website's board (whose finished-slate filter reads this same date)
    went blank for both books at 20:00 with DEN @ OKC still to tip at 21:30,
    and the 45-minute refresh priced tomorrow's card instead of tonight's
    late game. Lines for games that have tipped come off the books, so a
    scan before the cut simply prices whatever is still to play.
    NBA_SLATE_CUT_HOUR overrides.
    """
    import datetime
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        tz = datetime.timezone(datetime.timedelta(hours=-5))
    now = when or datetime.datetime.now(tz)
    d = now.date()
    if now.hour >= SLATE_CUT_HOUR:
        d = d + datetime.timedelta(days=1)
    return d.strftime("%Y-%m-%d")


def games_on(games: list, day: str = None, window_days: int = 0) -> list:
    """Games tipping off on `day`, optionally plus `window_days` after it."""
    import datetime
    day = day or slate_date()
    try:
        d0 = datetime.date.fromisoformat(day)
    except Exception:  # noqa: BLE001
        return games
    out = []
    for g in games:
        gd = _et_date(g.get("tipoff"))
        if not gd:
            continue
        try:
            d = datetime.date.fromisoformat(gd)
        except Exception:  # noqa: BLE001
            continue
        if 0 <= (d - d0).days <= max(0, int(window_days)):
            out.append(g)
    return out


def _team_index(games: list) -> dict:
    """{team abbr: the game row}, both sides of every fixture — each team's
    NEXT game when the list spans several days.

    Last-wins was the old behaviour: a team listed tonight and again in two
    nights was indexed to the later game, so the Project tool and /nbaprop
    priced tonight's player against the wrong opponent. The NFL helper had the
    same fault and the website caught it on 2026-10-12 (Kyren Williams priced
    against Arizona on 10/18 while the Rams played Buffalo that night). The
    list is pre-game only (client.upcoming), so the earliest tip-off is the
    game that has not happened yet.
    """
    from .client import normalize_team
    seq = sorted(games or [], key=lambda g: str(g.get("tipoff") or "9999"))
    idx = {}
    for g in seq:
        for side, other in (("home_abbr", "away_abbr"), ("away_abbr", "home_abbr")):
            tm = normalize_team(g.get(side) or "")
            if not tm or tm in idx:
                continue
            idx[tm] = dict(g, player_team=tm,
                           opponent_team=normalize_team(g.get(other) or ""),
                           matchup=f"{g.get('away_abbr')} @ {g.get('home_abbr')}")
    return idx


def _game_for(team: str, idx: dict) -> dict:
    from .client import normalize_team
    return idx.get(normalize_team(team or "")) or {}


def game_vs(team: str, opponent: str, games: list) -> dict:
    """The game a player's projection is priced on when the opponent is CHOSEN
    (operator, 2026-10-21: "nba does not have the option to input the team a
    player is playing against").

    The next scheduled meeting of the two clubs, in _team_index's shape, when
    the schedule has one — venue, tip-off, spread and total all apply. When it
    does not, the matchup alone: the opponent's defence and pace apply, and
    venue and the market are unknown and say so, exactly as a projection with
    no game says so. {} without two different teams.
    """
    from .client import normalize_team
    tm, op = normalize_team(team or ""), normalize_team(opponent or "")
    if not tm or not op or tm == op:
        return {}
    for g in sorted(games or [], key=lambda g: str(g.get("tipoff") or "9999")):
        sides = {normalize_team(g.get("home_abbr") or ""), normalize_team(g.get("away_abbr") or "")}
        if sides == {tm, op}:
            return dict(g, player_team=tm, opponent_team=op,
                        matchup=f"{g.get('away_abbr')} @ {g.get('home_abbr')}")
    return {"player_team": tm, "opponent_team": op, "matchup": f"{tm} vs {op}",
            "scheduled": False}


def slate_is_preseason(day: str = None, games: list = None):
    """True when every game on the slate is an exhibition, False when none is,
    None when the slate has no games (or the schedule is unavailable).

    Read by the bot before it publishes or notifies: a preseason slate is
    Discord-only (operator, 2026-10-08), and the website refresh has nothing
    to do on one.
    """
    from . import client as _client
    try:
        day = day or slate_date()
        if games is None:
            games = _client.upcoming(days=3)
        on = games_on(games, day, 0)
        if not on:
            return None
        pre = sum(1 for g in on if g.get("preseason"))
        return pre == len(on) if pre in (0, len(on)) else None
    except Exception:  # noqa: BLE001 — Rule 2
        log.exception("nba slate_is_preseason failed")
        return None


def _win_prob(r: dict):
    """The model's probability on the side it actually likes."""
    lean = (r.get("lean") or "").upper()
    if lean == "OVER":
        return r.get("p_over")
    if lean == "UNDER":
        return r.get("p_under")
    return None


def _rank_key(r: dict):
    """Sort key (ascending sort, so terms are negated): confidence, then edge.

    CONFIDENCE FIRST, EDGE AS THE TIEBREAK — the ranking the tennis board uses.
    A large edge computed from thin evidence is not a large edge, and ordering
    purely on edge surfaces precisely the plays where the projection is least
    supported.

    Deliberately TWO terms and no more. The tennis board carried a third,
    strength-of-field, as the LEAD term, and because tuple comparison is
    lexicographic it outranked confidence and edge together — one bit decided
    the order and buried plays that had earned their place. That was removed on
    2026-10-02 and is not reproduced here.
    """
    # The framework's number ranks (FREEZE_LOG 82): `confidence` is now the
    # calibrated chance shown to members, a monotone map of the same model.
    return (-(r.get("confidence_framework", r.get("confidence")) or 0),
            -(r.get("edge_sd") or 0.0))


def _passes(r: dict) -> bool:
    """Does this row clear its bar? Combos face a stricter one.

    2026.10.22-uncapped lifted the early-season ceilings, which only ever
    LOWERED a number above them, so the same rows clear MIN_CONF and
    COMBO_MIN_CONF with or without them."""
    p = _win_prob(r) or 0.0
    esd = r.get("edge_sd") or 0.0
    # The bar reads the framework's number (FREEZE_LOG 82), not the
    # calibrated one members see — the same rows qualify as before.
    conf = r.get("confidence_framework", r.get("confidence")) or 0
    if r.get("prop") in COMBO_PROPS:
        return (p >= COMBO_MIN_PROB and esd >= COMBO_MIN_EDGE_SD
                and conf >= COMBO_MIN_CONF)
    return p >= MIN_PROB and esd >= MIN_EDGE_SD and conf >= MIN_CONF


def star_eligible(r: dict) -> bool:
    """May this row hold the star slot? Combos may not — see module docstring.

    Nor may an exhibition: a preseason board exists to track the model, not
    to headline a play, and a ⭐ on it would be logged as a starred pick.
    """
    return (r.get("prop") in STAR_ELIGIBLE
            and not r.get("coin_flip")
            and not r.get("prior_season_only")
            and not r.get("preseason"))


# How many qualified rows get the previous-version re-price (projection_prev).
# The posted board is the top ten; the website board can run to a hundred
# rows and is refreshed every 45 minutes, so the second pricing pass is
# bounded rather than doubled across the whole scan.
PREV_PROJECTION_ROWS = int(os.getenv("NBA_PREV_PROJECTION_ROWS", "40") or 40)


def scan_board(book: str = "prizepicks", season: int = None,
               one_per_player: bool = True, day=None,
               window_days: int = None) -> list:
    """Price every supported line on ONE book. Returns ranked rows; [] on failure.

    AVAILABILITY (operator, 2026-10-16, priority 1): the injury report is read
    fresh at the top of every scan, a player listed Out or Doubtful for this
    slate is dropped before he is priced, and a Questionable one is priced
    and carries the flag onto the card. The report snapshot is kept on
    LAST_SCAN[book]["injuries"] so the rescan can check the morning's posted
    plays against the same read.
    """
    from . import lines as _lines, props as _props, client as _client
    from . import availability as _avail, versions as _v
    LAST_SCAN[book] = {"ok": False, "lines": 0, "games": 0, "priced": 0,
                       "qualified": 0, "pre_thin": 0, "unavailable": [],
                       "questionable": [], "injuries": {}, "injuries_at": None,
                       "all_rows": [], "slate": None}
    try:
        posted = _lines.fetch_lines(book)
        if not posted:
            log.warning("nba board (%s): no lines fetched — nothing to price", book)
            return []
        LAST_SCAN[book]["lines"] = len(posted)
        try:
            games = _client.upcoming(days=3)
        except Exception:  # noqa: BLE001 — Rule 2
            log.exception("nba board (%s): schedule unavailable; pricing without "
                          "a matchup", book)
            games = []
        _win = (int(os.getenv("NBA_SLATE_WINDOW_DAYS", "0") or 0)
                if window_days is None else window_days)
        _day = day or slate_date()
        LAST_SCAN[book]["slate"] = str(_day)
        allg = games
        games = games_on(games, _day, _win)
        log.info("nba board (%s): slate %s (+%dd) -> %d of %d upcoming game(s)",
                 book, _day, _win, len(games), len(allg))
        if not games and allg:
            log.warning("nba board (%s): no games on %s — nothing to price. "
                        "The next tip-off is %s.", book, _day,
                        min((_et_date(g.get("tipoff")) for g in allg
                             if _et_date(g.get("tipoff"))), default="unknown"))
        idx = _team_index(games)
        if not idx:
            log.warning("nba board (%s): no upcoming games — every row would be "
                        "unmatched", book)
        _n_pre = sum(1 for g in games if g.get("preseason"))
        if games and _n_pre:
            log.info("nba board (%s): %d of %d game(s) on this slate are "
                     "PRESEASON — priced on exhibition minutes only when "
                     "NBA_PRESEASON is on", book, _n_pre, len(games))

        # ONE INJURY FETCH FOR THE WHOLE SCAN, and a FRESH one — client.injuries
        # does not cache, so a scan that runs right before a post reads the
        # report as it stands at that moment. usage_vacuum is called per line
        # and would otherwise re-fetch the report for each of them.
        try:
            inj = _client.injuries()
        except Exception:  # noqa: BLE001 — Rule 2
            inj = {}
        import time as _time
        LAST_SCAN[book]["injuries"] = inj
        LAST_SCAN[book]["injuries_at"] = _time.time()
        if not inj:
            log.warning("nba board (%s): injury report unavailable — no player "
                        "can be dropped for availability on this scan", book)

        rows, skipped, no_usage, off_slate, wrong_game = [], 0, 0, 0, 0
        pre_thin, moved_wait = 0, 0
        unavailable, questionable = [], []
        LAST_SCAN[book]["games"] = len(games)
        for (_nkey, prop), ln in posted.items():
            game = _game_for(ln.get("team"), idx)
            if not game:
                # Not playing on this slate. A player who is not playing today
                # does not belong on today's board at all.
                off_slate += 1
                continue
            # ── AVAILABILITY GATE ────────────────────────────────────────────
            # Out or Doubtful for this slate: not priced, not boarded. Checked
            # before the projection runs so the log can say how many lines
            # were held for it, separately from the no-usage count.
            av = _avail.status_for(inj, ln["player"], ln.get("team"),
                                   _et_date(game.get("tipoff")) or _day)
            if av.get("status") in _avail.UNAVAILABLE:
                unavailable.append((ln["player"], av["status"],
                                    av.get("detail") or ""))
                continue
            # THE LINE MUST BE FOR THIS GAME, not merely this team. In October
            # a book lists tonight's exhibition and opening night side by side
            # for the same player, and a team's slate fixture is one of them.
            # Matched on the game's date and kind: a 10/20 line never prices a
            # 10/8 exhibition, and an exhibition line never prices a regular-
            # season game. A line with no date or kind is trusted as before.
            _ls = _et_date(ln.get("start")) if ln.get("start") else None
            if _ls and _et_date(game.get("tipoff")) and \
                    _ls != _et_date(game.get("tipoff")):
                wrong_game += 1
                continue
            if ln.get("preseason") is not None and \
                    bool(ln.get("preseason")) != bool(game.get("preseason")):
                wrong_game += 1
                continue
            # The book publishes a position on its own board rows; passing it
            # saves a roster lookup and is the more current of the two.
            r = _props.project(ln["player"], prop, line=ln["line"],
                               game=game, season=season, inj=inj,
                               position=ln.get("position"))
            if not r:
                no_usage += 1
                continue
            if r.get("skipped"):
                if r.get("pre_thin"):
                    pre_thin += 1
                elif r.get("moved_wait"):
                    moved_wait += 1
                else:
                    skipped += 1
                continue
            r.update({
                "book": book,
                "team": ln.get("team"),
                "board_position": ln.get("position"),
                "matchup": game.get("matchup"),
                "away_abbr": game.get("away_abbr"),
                "home_abbr": game.get("home_abbr"),
                "tipoff": game.get("tipoff"),
                "game_id": game.get("game_id"),
                "win_prob": _win_prob(r),
                "slate_date": _day,
                # The game's kind decides where the row may go: a preseason
                # row is Discord-only (no ⭐, never published to the website,
                # logged with preseason=1 so the app's record never shows it).
                "preseason": bool(game.get("preseason")),
                # What the injury report said about HIM, for the card and the
                # record. None when he is not listed.
                "availability": av.get("status"),
                "availability_detail": av.get("detail") or None,
                "availability_note": av.get("note") or None,
                "availability_source": av.get("source") if av.get("listed") else None,
                # Kept for the previous-version re-price below; not stored.
                "_game": game,
            })
            if av.get("status") in _avail.FLAGGED:
                questionable.append(ln["player"])
            rows.append(r)

        _early = sum(1 for r in rows if r.get("early_season"))
        log.info("nba board (%s): priced %d of %d line(s) — %d not on this "
                 "slate, %d for another game, %d no usage, %d below the "
                 "minutes floor, %d listed Out/Doubtful%s%s%s", book, len(rows),
                 len(posted), off_slate, wrong_game, no_usage, skipped,
                 len(unavailable),
                 (f", {pre_thin} held for too few preseason appearances"
                  if pre_thin else ""),
                 (f", {moved_wait} held: changed team, priced from his first game"
                  if moved_wait else ""),
                 (f" | {_early} on the early-season blend" if _early else ""))
        if unavailable:
            _names = sorted({f"{p} ({s}{', ' + d.lower() if d else ''})"
                             for p, s, d in unavailable})
            log.warning("nba board (%s): AVAILABILITY — %d line(s) dropped, "
                        "%d player(s) listed Out/Doubtful for %s: %s", book,
                        len(unavailable), len(_names), _day,
                        "; ".join(_names)[:1500])
        if questionable:
            log.info("nba board (%s): %d priced row(s) carry a Questionable "
                     "flag: %s", book, len(questionable),
                     ", ".join(sorted(set(questionable)))[:600])
        LAST_SCAN[book].update({"priced": len(rows), "pre_thin": pre_thin,
                                "unavailable": unavailable,
                                "questionable": sorted(set(questionable)),
                                "ok": True})
        # EVERY PRICED LINE, before any filter (operator, 2026-10-19: "grade
        # every priced line nightly"). The scheduled callers hand these to
        # nba.pricedlines.record; a research scan reads LAST_SCAN and records
        # nothing. Each row is flagged with whether it cleared the bar.
        LAST_SCAN[book]["all_rows"] = list(rows)
        for r in rows:
            r["qualified"] = False

        # Filters applied AFTER pricing so the log above reports true coverage.
        stale = [r for r in rows if r.get("prior_season_only")]
        if stale:
            if REQUIRE_CURRENT_SEASON:
                rows = [r for r in rows if not r.get("prior_season_only")]
                log.warning("nba board (%s): %d play(s) held back — priced on "
                            "prior-season usage only. They post once these "
                            "players have current-season games "
                            "(NBA_ALLOW_PRIOR_SEASON=1 to override).",
                            book, len(stale))
            else:
                log.warning("nba board (%s): %d play(s) priced on PRIOR-SEASON "
                            "usage only (gate lifted) — rows are labelled",
                            book, len(stale))

        keep = [r for r in rows if _passes(r)]
        for r in keep:
            r["qualified"] = True
        _combo_kept = sum(1 for r in keep if r.get("prop") in COMBO_PROPS)
        log.info("nba board (%s): %d play(s) qualified — singles need p>=%.2f / "
                 "edge>=%.2f sd / conf>=%.0f, combos need %.2f / %.2f / %.0f "
                 "(%d combo(s) kept)", book, len(keep), MIN_PROB, MIN_EDGE_SD,
                 MIN_CONF, COMBO_MIN_PROB, COMBO_MIN_EDGE_SD, COMBO_MIN_CONF,
                 _combo_kept)
        keep.sort(key=_rank_key)

        if one_per_player:
            seen, dedup = set(), []
            for r in keep:
                nm = r.get("player")
                if nm in seen:
                    continue
                seen.add(nm)
                dedup.append(r)
            if len(dedup) != len(keep):
                log.info("nba board (%s): %d row(s) dropped by one-prop-per-player",
                         book, len(keep) - len(dedup))
            keep = dedup
        LAST_SCAN[book]["qualified"] = len(keep)

        # ── THE PREVIOUS VERSION'S NUMBER, ON EVERY QUALIFIED ROW ────────────
        # (operator, 2026-10-16: "store the projection the previous version
        # would have produced alongside the new one on each pick"). The same
        # projector, the same inputs, priced as the tag before this build —
        # see nba/versions.py. Bounded to the top rows; see PREV_PROJECTION_ROWS.
        prev_tag = _v.previous()
        # Every tag from the fair-line base up to (not including) the
        # current one: a deploy that carries several changes still records
        # what EACH did (projection_by_version in the pick's drivers), and
        # projection_prev is the entry for the tag just before this build.
        ladder = [t for t in _v.ladder() if t != _v.MODEL_VERSION]
        for i, r in enumerate(keep):
            r["model_version"] = _v.MODEL_VERSION
            r["prev_model_version"] = prev_tag
            r["projection_prev"] = None
            r["projection_by_version"] = {}
            game = r.pop("_game", None)
            if not prev_tag or i >= PREV_PROJECTION_ROWS:
                continue
            for tag in ladder:
                try:
                    p = _props.project(r["player"], r["prop"], line=r.get("line"),
                                       game=game, season=season, inj=inj,
                                       position=r.get("board_position"),
                                       version=tag)
                    if p and not p.get("skipped") and isinstance(
                            p.get("projection"), (int, float)):
                        r["projection_by_version"][tag] = p["projection"]
                        if tag == prev_tag:
                            r["projection_prev"] = p["projection"]
                            r["lean_prev"] = p.get("lean")
                            r["confidence_prev"] = p.get("confidence")
                            r["minutes_prev"] = p.get("minutes")
                except Exception:  # noqa: BLE001 — the comparison must never cost the board
                    log.exception("nba board (%s): %s re-price failed for %s %s",
                                  book, tag, r.get("player"), r.get("prop"))
            r["projection_by_version"][_v.MODEL_VERSION] = r.get("projection")
        for r in rows:
            r.pop("_game", None)
        _moved = [r for r in keep if isinstance(r.get("projection_prev"), (int, float))
                  and abs(r["projection_prev"] - (r.get("projection") or 0)) >= 0.05]
        if prev_tag:
            log.info("nba board (%s): model %s vs previous %s — %d of %d "
                     "qualified rows re-priced, %d differ by 0.05+%s", book,
                     _v.MODEL_VERSION, prev_tag,
                     sum(1 for r in keep if r.get("projection_prev") is not None),
                     len(keep), len(_moved),
                     (": " + "; ".join(f"{r['player']} {r['prop']} "
                                        f"{r['projection_prev']}->{r['projection']}"
                                        for r in _moved[:8])) if _moved else "")
        return keep
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nba board (%s) failed: %s", book, exc)
        LAST_SCAN[book]["ok"] = False
        return []


def pick_star(rows: list):
    """The highest-ranked STAR-ELIGIBLE row, or None.

    Returns None rather than falling back to a combo: if nothing single-stat
    qualifies, the card has no star that day. A compounded prop must not inherit
    the slot by default — that is precisely the failure mode the tennis board
    guards against with Total Games.
    """
    for r in rows:
        if star_eligible(r):
            return r
    return None
