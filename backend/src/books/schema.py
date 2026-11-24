"""
The one row every book adapter returns (docs/revamp/PLAN.md, FREEZE_LOG 104).

An adapter turns a book's own payload into a list of `Offer`s and nothing else:
no grouping, no best-price logic, no storage. The aggregator (`aggregate.py`)
does the rest, the same way for every book, so a book is one file.

Prices are AMERICAN integers. A DFS app's payout multiplier or decimal price
is converted here (`american_from_decimal`), so every consumer reads one unit.
A one-sided offer ("N+" ladder rung, anytime TD, a Kalshi YES) has `under`
None — it is not a two-way market and is never de-vigged as one.

Sport keys are lower-case and fixed: tennis nba nfl nhl mlb wnba cbb cfb
soccer ufc cs2 lol dota2 val. Market keys are the canonical names in MARKETS;
an adapter that meets a market it cannot map drops it (and counts it in
`unmapped`) rather than inventing a key.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import asdict, dataclass, field
from typing import Optional

SPORTS = ("tennis", "nba", "nfl", "nhl", "mlb", "wnba", "cbb", "cfb", "soccer", "ufc",
          "cs2", "lol", "dota2", "val")

# canonical market key -> display label. Per sport; a key is only valid for the
# sports listed with it.
MARKETS = {
    # basketball (nba, wnba, cbb)
    "points": "Points", "rebounds": "Rebounds", "assists": "Assists", "threes": "3-Pointers Made",
    "pts_reb_ast": "Pts + Reb + Ast", "pts_reb": "Pts + Reb", "pts_ast": "Pts + Ast",
    "reb_ast": "Reb + Ast", "steals": "Steals", "blocks": "Blocks", "stl_blk": "Steals + Blocks",
    "turnovers": "Turnovers", "fantasy": "Fantasy Score", "double_double": "Double-Double",
    "first_q_points": "1Q Points",
    # football (nfl, cfb)
    "pass_yds": "Pass Yards", "pass_tds": "Pass TDs", "pass_att": "Pass Attempts",
    "pass_cmp": "Completions", "ints": "Interceptions", "rush_yds": "Rush Yards",
    "rush_att": "Rush Attempts", "rec_yds": "Receiving Yards", "receptions": "Receptions",
    "rush_rec_yds": "Rush + Rec Yards", "pass_rush_yds": "Pass + Rush Yards",
    "anytime_td": "Anytime TD", "longest_rec": "Longest Reception", "longest_rush": "Longest Rush",
    "kicking_pts": "Kicking Points", "tackles_ast": "Tackles + Assists", "sacks": "Sacks",
    # hockey (nhl)
    "shots": "Shots on Goal", "goals": "Goals", "hockey_points": "Points", "hockey_assists": "Assists",
    "saves": "Saves", "blocked_shots": "Blocked Shots", "hits": "Hits",
    # tennis
    "aces": "Aces", "double_faults": "Double Faults", "total_games": "Total Games",
    "games_won": "Games Won", "bp_won": "Break Points Won", "tennis_fantasy": "Fantasy Score",
    "first_set_games": "1st Set Games",
    # esports — maps (CS2/VAL), games (LoL/Dota 2)
    "kills_m1": "Kills Map 1", "kills_m12": "Kills Maps 1-2", "kills_m123": "Kills Maps 1-3",
    "kills_m2": "Kills Map 2", "kills_m3": "Kills Map 3",
    "hs_m1": "Headshots Map 1", "hs_m12": "Headshots Maps 1-2",
    "hs_m2": "Headshots Map 2", "hs_m3": "Headshots Map 3",
    "assists_m12": "Assists Maps 1-2", "deaths_m12": "Deaths Maps 1-2",
    "fantasy_m12": "Fantasy Maps 1-2",
}

KINDS = ("main", "alt", "standard", "goblin", "demon", "ladder")


@dataclass
class Offer:
    book: str                      # registry key, e.g. "draftkings"
    sport: str                     # one of SPORTS
    market: str                    # one of MARKETS
    player: str                    # display name as the book prints it
    line: float
    over: Optional[int] = None     # American price for the OVER / YES side
    under: Optional[int] = None    # American price for the UNDER side; None = one-sided
    kind: str = "main"             # one of KINDS
    team: Optional[str] = None
    opponent: Optional[str] = None
    home: Optional[str] = None
    away: Optional[str] = None
    start: Optional[str] = None    # event start, ISO-8601 UTC
    event_id: Optional[str] = None  # the book's own event id
    book_market: Optional[str] = None  # the book's own market label (debugging, never shown)
    url: Optional[str] = None      # deep link for a BET button, when the book has one
    player_key: str = field(default="", init=True)
    fetched_at: Optional[float] = None

    def __post_init__(self):
        if not self.player_key:
            self.player_key = player_key(self.player)
        try:
            self.line = float(self.line)
        except (TypeError, ValueError):
            self.line = None

    def ok(self) -> bool:
        """A row worth keeping: known sport and market, a name, a line, a price or a DFS kind."""
        if self.sport not in SPORTS or self.market not in MARKETS or not self.player_key:
            return False
        if self.line is None:
            return False
        if self.over is None and self.under is None and self.kind not in ("standard", "goblin", "demon"):
            return False
        return True

    def as_dict(self) -> dict:
        return asdict(self)


# ── names ────────────────────────────────────────────────────────────────────
_SUFFIX = re.compile(r"\b(jr|sr|ii|iii|iv|v)\b\.?$")
_NONALNUM = re.compile(r"[^a-z0-9 ]+")


def player_key(name: str) -> str:
    """Accent-, punctuation- and suffix-free lower-case key: one player, one key,
    across books. "Luka Dončić" == "Luka Doncic"; "Jaren Jackson Jr." ==
    "Jaren Jackson"; "P.J. Washington" == "PJ Washington". Esports handles keep
    their letters and digits ("ZywOo" -> "zywoo", "s1mple" -> "s1mple")."""
    if not name:
        return ""
    s = unicodedata.normalize("NFKD", str(name)).encode("ascii", "ignore").decode("ascii")
    s = s.lower().replace(".", "").replace("'", "").replace("’", "").replace("-", " ")
    s = _NONALNUM.sub(" ", s)
    s = " ".join(s.split())
    s = _SUFFIX.sub("", s).strip()
    return s


ESPORTS = ("cs2", "lol", "dota2", "val")
_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "$": "s", "@": "a"})


def group_key(sport: str, key: str) -> str:
    """The key offers are merged on. Esports handles are spelled differently
    from book to book ("dev1ce" / "device", "s1mple" / "simple", "m0NESY" /
    "monesy"), so for esports the key is leet-folded and space-free — the
    same fold esports/cs2/lines.py joins bo3 nicknames with."""
    if sport in ESPORTS:
        return (key or "").translate(_LEET).replace(" ", "")
    return key or ""


# ── prices ───────────────────────────────────────────────────────────────────
def american_from_decimal(dec) -> Optional[int]:
    """Decimal odds (or a DFS payout multiplier per leg) -> American integer."""
    try:
        d = float(dec)
    except (TypeError, ValueError):
        return None
    if d <= 1.0:
        return None
    if d >= 2.0:
        return int(round((d - 1.0) * 100))
    return int(round(-100.0 / (d - 1.0)))


def american_from_prob(p) -> Optional[int]:
    """Probability (vig included) -> American integer; Kalshi/Polymarket cents."""
    try:
        p = float(p)
    except (TypeError, ValueError):
        return None
    if not 0.0 < p < 1.0:
        return None
    return int(round(-100.0 * p / (1.0 - p))) if p >= 0.5 else int(round(100.0 * (1.0 - p) / p))


def parse_american(s) -> Optional[int]:
    """'−127' / '+105' / '-110' / 'EVEN' / 105 -> int. The unicode minus DraftKings
    prints is handled."""
    if s is None:
        return None
    if isinstance(s, (int, float)):
        return int(s)
    t = str(s).strip().replace("−", "-").replace("+", "")
    if t.upper() in ("EVEN", "EV"):
        return 100
    try:
        return int(float(t))
    except ValueError:
        return None


# ── game lines (the Games tab) ───────────────────────────────────────────────
GAME_MARKETS = ("moneyline", "spread", "total")


@dataclass
class GameLine:
    """One book's moneyline, spread or total for one game. Spread `line` is
    the HOME side's number (negative = home favoured); total `line` is the
    total; moneyline has no line. Prices are American integers."""
    book: str
    sport: str
    market: str                    # one of GAME_MARKETS
    home: str
    away: str
    line: Optional[float] = None
    home_price: Optional[int] = None   # moneyline / spread
    away_price: Optional[int] = None
    over: Optional[int] = None         # total
    under: Optional[int] = None
    start: Optional[str] = None
    event_id: Optional[str] = None
    url: Optional[str] = None
    fetched_at: Optional[float] = None

    def ok(self) -> bool:
        if self.sport not in SPORTS or self.market not in GAME_MARKETS or not self.home or not self.away:
            return False
        if self.market == "total":
            return self.line is not None and (self.over is not None or self.under is not None)
        if self.market == "spread" and self.line is None:
            return False
        return self.home_price is not None or self.away_price is not None

    def as_dict(self) -> dict:
        return asdict(self)


_NICK_SPORTS = ("nba", "nfl", "nhl", "mlb", "wnba")
_TEAM_NOISE = {"team", "esports", "esport", "gaming", "club", "gg", "clan", "cs", "go", "csgo", "cs2", "the"}
# names books spell differently that the filler fold cannot meet (11/23 CS2 splits);
# add a pair only after seeing a real split in group_games
TEAM_ALIASES = {"9z globant": "9z", "parivision": "pvision"}


def team_key(name: str, sport: str = "nba") -> str:
    """One key per club across books: the nickname for the US leagues
    ("Los Angeles Lakers" / "LA Lakers" -> "lakers"; "Portland Trail Blazers"
    -> "blazers"); elsewhere the cleaned name without filler words ("Team
    Vitality" -> "vitality", "G2 Esports" -> "g2")."""
    if sport not in _NICK_SPORTS and name and "," in name and "/" not in name:
        last, _, first = str(name).partition(",")
        name = f"{first.strip()} {last.strip()}"
    k = player_key(name)
    if sport in _NICK_SPORTS:
        return k.split(" ")[-1] if " " in k else k
    words = [w for w in k.split(" ") if w not in _TEAM_NOISE]
    out = " ".join(words) or k
    return TEAM_ALIASES.get(out, out)
