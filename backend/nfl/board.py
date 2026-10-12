"""
NFL board — turn a book's posted lines into a ranked list of plays.

Mirrors mlb/board.py: scan one book, price every line the engine supports, rank
by the model's confidence on the side it likes, and hand back rows. Books are
scanned INDEPENDENTLY and never pooled, for the same reason the MLB board keeps
them apart — two markets that price differently produce one meaningless record
if you merge them.

WHAT MAKES A ROW
----------------
A row needs three things and is dropped if any is missing:

    a posted line      from nfl.lines (standard only, exact-NFL league)
    a game             from client.upcoming_week() — supplies spread and total
    a projection       from nfl.props.project()

The GAME is not optional in spirit even though the engine tolerates its absence.
Without a spread there is no game-script mixture, and the projection degrades to
a league-neutral volume estimate that says "script_applied: false". Those rows
are kept but ranked below every scripted row, because a play whose volume term
is guesswork should never outrank one whose is priced. See _rank_key.

ONE PROP PER PLAYER
-------------------
A receiver's receiving yards and his receptions are the same targets seen twice;
a quarterback's pass yards and attempts likewise. Boarding both doubles the
exposure to a single outcome while looking like diversification. The board keeps
only that player's single best-ranked prop — the same rule the MLB board applies
to a pitcher's strikeouts and earned runs.
"""

import logging
import os

log = logging.getLogger("baseline.nfl.board")

# A play must beat the line by at least this much to be worth posting. Below it
# the projection and the market disagree by less than rounding, and the "edge"
# is noise. Yardage props and count props live on different scales, so the
# threshold is expressed in STANDARD DEVIATIONS, not yards — 4 yards on a 90-yard
# receiving line is nothing, 4 receptions on a 4.5 line is everything.
# Env-tunable, because how much filtering is right depends on how big the slate
# is. On a 13-game Sunday a strict threshold still leaves plenty; on a
# two-game Wednesday it can empty the board entirely.
MIN_EDGE_SD = float(os.getenv("NFL_MIN_EDGE_SD", "0.10") or 0.10)

# Confidence floor on the side the model likes. 0.50 is a coin flip by
# definition, so anything near it is not a play regardless of edge.
MIN_PROB = float(os.getenv("NFL_MIN_PROB", "0.52") or 0.52)

# ── THE DATA-SUFFICIENCY GATE ────────────────────────────────────────────────
# A row whose usage window is "prior season only" is priced entirely on LAST
# season, because nflverse publishes no performance data until games are played.
# Measured on the live 2026-09-08 board, those rows carry +25.3% mean relative
# error against the market, concentrated exactly where roles change — while the
# SAME model backtests at -2.16 yards of bias in-season (2025, n=1552, beating
# both baselines). The model is not wrong; it is being asked a question it has
# no evidence for.
#
# So the gate is on EVIDENCE, not on a calendar date: a player is priced once he
# has current-season games, whenever that happens. In practice the board is
# empty in week 1, thin in weeks 2-3, and full from about week 4 — and it fills
# itself without anyone flipping a switch.
#
# Deliberately NOT solved by anchoring the projection to the posted line. That
# would drive error-vs-market to zero by construction while proving nothing:
# with no 2026 games played there are no outcomes to validate against, so the
# only available yardstick would be the very thing being fitted to. The edge has
# to come from the model seeing something the book missed, which requires the
# model to have seen something at all.
#
# NFL_ALLOW_PRIOR_SEASON=1 lifts the gate for research and one-off scans. Rows
# are still LABELLED either way, so a lifted gate is visible on the board rather
# than silent.
REQUIRE_CURRENT_SEASON = os.getenv(
    "NFL_ALLOW_PRIOR_SEASON", "0").strip() not in ("1", "true", "True", "yes", "on")



# ── WHAT HAS ALREADY BEEN POSTED ─────────────────────────────────────────────
# The board is genuinely re-scanned every run — the PrizePicks feed is fetched
# live, no cache — and it still returned the same names, because the two things
# that decide the ranking barely move:
#
#   1. The projections are FROZEN. Until 2026 games are played the usage window
#      is "prior season only", so every player's number is identical run to run.
#      Only the lines change, and they had not.
#
#   2. The ranking is a NEAR-TIE. Measured on the live board: top win_prob
#      0.7629, 8th 0.7465 — eleven plays within 0.02 of the top, twenty-three
#      within 0.05, sd 0.063 across 136 qualifying rows. The "top 8" is not
#      eight best plays, it is eight samples from one large cluster.
#
# So a board posted twice showed the same names in a slightly different order,
# which reads as a stuck scan. MLB solved this with board_state; NFL had no
# equivalent. This is that: a small on-disk log of what has been posted, so a
# later scan shows what the earlier one could not.
#
# DELIBERATELY FILE-BACKED, NOT A DATABASE. The bot has no NFL store, one is a
# much larger build, and a daily board only needs to remember today. It lives in
# the nflverse cache directory, which Railway keeps for the life of a deploy —
# so a redeploy forgets, and the next board may repeat. That is a real limit and
# is stated rather than hidden; the alternative was blocking the fix on a store.
POSTED_LOG = os.path.join(
    os.getenv("NFL_CACHE_DIR",
              os.path.join(os.path.dirname(os.path.abspath(__file__)), "_cache")),
    "posted.json")


def _et_today() -> str:
    import datetime
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/New_York")
    except Exception:  # noqa: BLE001
        tz = datetime.timezone(datetime.timedelta(hours=-5))
    return datetime.datetime.now(tz).strftime("%Y-%m-%d")


def _load_posted() -> dict:
    import json
    try:
        with open(POSTED_LOG, encoding="utf-8") as fh:
            return json.load(fh) or {}
    except Exception:  # noqa: BLE001 — a missing or corrupt log is not an error
        return {}


def posted_keys(day: str = None) -> set:
    """(player, prop) already posted FOR THIS SLATE (an ET game date)."""
    d = _load_posted().get(day or _et_today()) or []
    return {(r[0], r[1]) for r in d if isinstance(r, (list, tuple)) and len(r) >= 2}


def posted_players(day: str = None) -> set:
    """Players already posted for this slate, on ANY prop.

    Excluding by PLAYER, not by (player, prop), for the reason the MLB board
    does the same: a receiver's yards and his receptions are the same targets,
    so boarding both is one bet shown twice.
    """
    return {p for p, _ in posted_keys(day)}


def record_posted(rows: list, day: str = None) -> None:
    """Remember what a board posted, under the SLATE it was about.

    `day` is the game date, not the posting date — see posted_players. Never
    raises: a log failure must not cost the post that already succeeded.
    """
    import json
    try:
        day = day or _et_today()
        data = _load_posted()
        have = data.get(day) or []
        seen = {(r[0], r[1]) for r in have if len(r) >= 2}
        for r in rows or []:
            k = (r.get("player"), r.get("prop"))
            if k[0] and k not in seen:
                have.append([k[0], k[1]])
                seen.add(k)
        data[day] = have
        # Keep only the last few days; this file is a scratch pad, not history.
        for old in sorted(data)[:-5]:
            data.pop(old, None)
        os.makedirs(os.path.dirname(POSTED_LOG), exist_ok=True)
        with open(POSTED_LOG, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        log.info("nfl board: recorded %d posted play(s) for %s", len(rows or []), day)
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nfl board: could not record posted plays: %s", str(exc)[:120])


# ── THE SLATE: WHICH GAMES THIS BOARD IS ABOUT ───────────────────────────────
# The 9/9 board carried plays from SIX different days, including a week-2 game
# nine days out (DJ Moore, DET at BUF on 9/18). upcoming_week() returns an
# eight-day window — right for warming a cache, wrong for a board that says
# "9/9" at the top and pings everyone.
#
# AND THE DATES ARE UTC. NE at SEA is stamped 2026-09-10T00:20Z, which is
# 8:20pm ET on the NINTH — so a naive string compare on the kickoff drops the
# one game that actually plays tonight and keeps the ones that do not. Every
# comparison here converts to ET first.
SLATE_TZ = "America/New_York"


def _et_date(kickoff: str):
    """ET calendar date of a kickoff timestamp, or None."""
    import datetime
    if not kickoff:
        return None
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(SLATE_TZ)
    except Exception:  # noqa: BLE001
        tz = datetime.timezone(datetime.timedelta(hours=-4))
    txt = str(kickoff).strip().replace("Z", "+00:00")
    try:
        dt = datetime.datetime.fromisoformat(txt)
    except ValueError:
        try:
            dt = datetime.datetime.fromisoformat(txt[:19])
        except ValueError:
            return None
    if dt.tzinfo is None:
        # games.csv gives a local kickoff with no zone; it is already ET.
        return dt.date()
    return dt.astimezone(tz).date()


def slate_date(when=None):
    """Today's ET date — the default slate a board is about."""
    import datetime
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(SLATE_TZ)
    except Exception:  # noqa: BLE001
        tz = datetime.timezone(datetime.timedelta(hours=-4))
    return (when or datetime.datetime.now(tz)).date()


def games_on(games: list, day=None, window_days: int = 0) -> list:
    """Games kicking off on `day` (ET), or within window_days after it.

    window_days=0 means strictly that day. It exists because the NFL week is
    not a day: a Thursday board is one game, a Sunday board is a dozen, and a
    Tuesday board is correctly empty.
    """
    import datetime
    day = day or slate_date()
    out = []
    for g in games or []:
        d = _et_date(g.get("kickoff"))
        if d is None:
            continue
        delta = (d - day).days
        if 0 <= delta <= max(0, window_days):
            out.append(g)
    return out


def _team_index(games: list, earliest: bool = True) -> dict:
    """team abbr -> (game, is_home). Both sides of every upcoming game.

    earliest=True keeps each team's FIRST game rather than its last. It only
    matters when a team has two games in the list, which a one-day board never
    does but the week-long website board does: a club that plays Sunday and
    again on Thursday has both inside seven days, and a book's line is always
    for the NEXT one. Without this the later game overwrote the earlier and the
    row was priced against the wrong opponent, spread and total.

    EARLIEST IS NOW THE DEFAULT (2026-10-12). The board already asked for it;
    the Project endpoint, the player sheet's next-game lookup and /nflprop
    took the old last-wins default, and a subscriber caught the result on
    Monday of a week with a Monday night game: Kyren Williams priced against
    Arizona on 10/18 while the Rams played Buffalo that night. The list is
    pre-game only (client.upcoming_week), so the earliest kickoff is the game
    that has not happened yet. No caller wants the other answer.
    """
    from .client import normalize_team
    seq = list(games or [])
    if earliest:
        import datetime
        seq.sort(key=lambda g: (_et_date(g.get("kickoff")) or datetime.date.max,
                                str(g.get("kickoff") or "")))
    idx = {}
    for g in seq:
        for abbr, home in ((g.get("home_abbr"), True), (g.get("away_abbr"), False)):
            if not abbr:
                continue
            k = normalize_team(abbr)
            if earliest and k in idx:
                continue
            idx[k] = (g, home)
    return idx


def _game_for(team: str, idx: dict) -> dict:
    """Build the `game` dict nfl.props.project() expects, from this player's side.

    The spread is stated FROM THE PLAYER'S SIDE — the schedule carries
    spread_home, so the away side is its negation. Getting this backwards would
    invert every game script on the board: favourites would be priced as
    underdogs, run-heavy scripts as pass-heavy. It is the single most
    consequential sign in this module.
    """
    from .client import normalize_team
    if not team:
        return {}
    hit = idx.get(normalize_team(team))
    if not hit:
        return {}
    g, is_home = hit
    sh = g.get("spread_home")
    spread = None
    if isinstance(sh, (int, float)):
        spread = float(sh) if is_home else -float(sh)
    return {
        "player_team": normalize_team(team),
        "opponent_team": normalize_team(g.get("away_abbr") if is_home
                                        else g.get("home_abbr")),
        "player_spread": spread,
        "total": g.get("total"),
        "game_id": g.get("game_id"),
        "kickoff": g.get("kickoff"),
        "matchup": g.get("name"),
        # Abbreviations too — the board renders "SF @ LAR", not two club names.
        "away_abbr": g.get("away_abbr"),
        "home_abbr": g.get("home_abbr"),
    }


def _win_prob(r: dict):
    """The model's probability on the side it actually likes."""
    lean = (r.get("lean") or "").upper()
    if lean == "OVER":
        return r.get("p_over")
    if lean == "UNDER":
        return r.get("p_under")
    return None


def _rank_key(r: dict):
    """Sort key: scripted rows first, then by confidence, then by edge in SDs.

    Scripted-first is a correctness rule, not a cosmetic one — see module
    docstring. Within each group the model's own probability is the ranking, the
    same quantity the MLB board sorts on.
    """
    return (0 if r.get("script_applied") else 1,
            -(_win_prob(r) or 0.0),
            -(r.get("edge_sd") or 0.0))


def scan_board(book: str = "prizepicks", season: int = None,
               one_per_player: bool = True,
               exclude_posted: bool = False,
               day=None, window_days: int = None) -> list:
    """Price every supported line on ONE book. Returns ranked rows; [] on failure.

    Never raises — Rule 2. A book that fails returns an empty board and says so
    in the log, rather than taking the other book or the tennis bot down.
    """
    from . import lines as _lines, props as _props, client as _client
    try:
        posted = _lines.fetch_lines(book)
        if not posted:
            log.warning("nfl board (%s): no lines fetched — nothing to price", book)
            return []
        try:
            games = _client.upcoming_week()
        except Exception:  # noqa: BLE001 — Rule 2
            log.exception("nfl board (%s): schedule unavailable; pricing without "
                          "game script", book)
            games = []
        # SCOPE TO THE SLATE before anything is priced. Without this the board
        # mixes tonight's game with next Sunday's and one from the week after.
        # Default +1 day. The NFL slate is not a calendar day: a Wednesday
        # opener and the Thursday game that follows it are one drop to a reader,
        # and a board titled "9/9" that showed only one of them read as broken.
        _win = (int(os.getenv("NFL_SLATE_WINDOW_DAYS", "1") or 1)
                if window_days is None else window_days)
        _day = day or slate_date()
        allg = games
        games = games_on(games, _day, _win)
        log.info("nfl board (%s): slate %s (+%dd) -> %d of %d upcoming game(s)",
                 book, _day, _win, len(games), len(allg))
        if not games and allg:
            log.warning("nfl board (%s): no games on %s — nothing to price. "
                        "The next kickoff is %s.", book, _day,
                        min((_et_date(g.get("kickoff")) for g in allg
                             if _et_date(g.get("kickoff"))), default="unknown"))
        idx = _team_index(games, earliest=True)
        if not idx:
            log.warning("nfl board (%s): no upcoming games — every row will be "
                        "unscripted", book)

        rows, skipped, no_usage, off_slate = [], 0, 0, 0
        for (_nkey, prop), ln in posted.items():
            game = _game_for(ln.get("team"), idx)
            if not game:
                # Not playing on this slate. Previously these were priced
                # anyway, unscripted, and ranked below the scripted rows — so
                # they still reached the board when it was thin. A player who
                # is not playing today does not belong on today's board at all.
                off_slate += 1
                continue
            r = _props.project(ln["player"], prop, line=ln["line"],
                               game=game or None, season=season)
            if not r:
                no_usage += 1
                continue
            if r.get("skipped"):
                skipped += 1
                continue
            p = _win_prob(r)
            sd = r.get("sd") or 0.0
            # ── EDGE IS MEASURED FROM THE FAIR LINE, NOT THE MEAN (2026-09-24) ──
            # This was (projection - line), and `projection` is an expected value
            # while `lean` comes from P(over), which is median-based. For a
            # right-skewed prop those disagree: a receiver at mu=50 against a
            # line of 45 gave edge +5.0 (reads OVER) while the lean said UNDER,
            # because the median outcome is ~40.9. edge_sd orders this board and
            # gates it via MIN_EDGE_SD, so the ranking was measuring distance
            # from the wrong reference point on every skill-position row.
            #
            # fair_line is the coin-flip line (mu x median ratio), so edge now
            # always carries the same sign as the lean. Falls back to the mean
            # when the empirical table does not cover a prop/volume (the gamma
            # path), which is the old behaviour rather than a silent zero.
            _fair = r.get("fair_line")
            _ref = (_fair if isinstance(_fair, (int, float))
                    else (r.get("projection") or 0.0))
            edge = _ref - float(ln["line"])
            r.update({
                "book": book,
                "line": ln["line"],
                "edge": round(edge, 2),
                "edge_sd": round(abs(edge) / sd, 3) if sd else None,
                # Published so a row can say which reference its edge used —
                # None means the empirical table did not cover this prop/volume
                # and the edge fell back to the mean.
                "fair_line": r.get("fair_line"),
                "edge_basis": ("fair line" if isinstance(r.get("fair_line"), (int, float))
                               else "mean (no empirical table)"),
                "team": ln.get("team"),
                "board_position": ln.get("position"),
                "matchup": game.get("matchup"),
                "away_abbr": game.get("away_abbr"),
                "home_abbr": game.get("home_abbr"),
                "kickoff": game.get("kickoff"),
                "game_id": game.get("game_id"),
                "win_prob": p,
                # Stated on the row, never inferred at render time — a board
                # that shows a number must be able to say what it knew.
                "prior_season_only": r.get("window") == "prior season only",
                "role_change": r.get("role_change"),
            })
            # RECORDED, NOT RENDERED (operator, 2026-10-11). The opponent's
            # coverage and pressure habits and this offence's own, kept on
            # the row so store.log_board can write them into the pick's
            # drivers. A separate key from `drivers` on purpose: post.py
            # prints the first numeric drivers on the projection card, and
            # this must appear on no card, embed or page.
            try:
                from . import tendencies as _tend
                r["tendencies"] = _tend.tendencies_for(game.get("player_team"),
                                                       game.get("opponent_team"))
            except Exception:  # noqa: BLE001 — never cost a price
                log.exception("nfl board: tendencies failed for %s", ln.get("player"))
            rows.append(r)

        log.info("nfl board (%s): priced %d of %d line(s) — %d not on this "
                 "slate, %d no usage, %d below volume floor", book, len(rows),
                 len(posted), off_slate, no_usage, skipped)

        # Filters applied AFTER pricing so the log above reports true coverage.
        # Evidence gate FIRST — see REQUIRE_CURRENT_SEASON. A play with no
        # current-season data behind it is not a weak play, it is an uninformed
        # one, and it should not compete for a board slot on a confidence number
        # derived from last year's role.
        stale = [r for r in rows if r.get("window") == "prior season only"]
        if stale:
            if REQUIRE_CURRENT_SEASON:
                rows = [r for r in rows if r.get("window") != "prior season only"]
                log.warning("nfl board (%s): %d play(s) held back — priced on "
                            "prior-season usage only, which measured +25%% "
                            "relative error on the 2026-09-08 board. They post "
                            "once these players have current-season games "
                            "(NFL_ALLOW_PRIOR_SEASON=1 to override).",
                            book, len(stale))
            else:
                log.warning("nfl board (%s): %d play(s) priced on PRIOR-SEASON "
                            "usage only (gate lifted) — rows are labelled",
                            book, len(stale))
        keep = [r for r in rows
                if (r.get("win_prob") or 0) >= MIN_PROB
                and (r.get("edge_sd") or 0) >= MIN_EDGE_SD]
        log.info("nfl board (%s): %d play(s) clear p>=%.2f and edge>=%.2f sd",
                 book, len(keep), MIN_PROB, MIN_EDGE_SD)
        keep.sort(key=_rank_key)

        # A LATER SCAN SHOWS WHAT THE EARLIER ONE COULD NOT. Without this the
        # board repeats: the projections are frozen until real games are played
        # and the confidences are packed into a narrow band, so the same cluster
        # wins every time. See the POSTED_LOG note above.
        if exclude_posted:
            # KEYED ON THE SLATE, not on today. A Sunday slate can be posted on
            # Friday and again on Sunday morning; keying the repeat guard to the
            # posting date would call those different boards and show the same
            # eight players twice. What must not repeat is a play for a GAME.
            already = posted_players(str(_day))
            if already:
                before = len(keep)
                keep = [r for r in keep if r.get("player") not in already]
                log.info("nfl board (%s): %d play(s) hidden — already posted "
                         "today; showing %d that are new", book,
                         before - len(keep), len(keep))
        if one_per_player:
            seen, dedup = set(), []
            for r in keep:
                nm = r.get("player")
                if nm in seen:
                    continue
                seen.add(nm)
                dedup.append(r)
            if len(dedup) != len(keep):
                log.info("nfl board (%s): %d row(s) dropped by one-prop-per-player",
                         book, len(keep) - len(dedup))
            keep = dedup
        return keep
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.exception("nfl board (%s) failed: %s", book, exc)
        return []
