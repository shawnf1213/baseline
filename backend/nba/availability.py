"""
NBA player availability — is the player on this line expected to play tonight?

OPERATOR, 2026-10-16 (priority 1 of the NBA rebuild): "Right before any NBA
board or rescan posts, re-read the injury report fresh. Drop players listed
Out or Doubtful. Show 'Questionable' on those cards. At rescan time, check
every pick already posted today and DM me any whose player is now Out or
Doubtful."

THE SOURCE IS ESPN'S INJURY FEED, read fresh by client.injuries() at the top
of every scan (it is not cached). The league's own report is the better
source once the regular season starts — it is the one that actually says
Out / Doubtful / Questionable / Probable — but it is not published for the
preseason and its PDF host refuses requests from this network, so it is a
follow-up, not today's dependency.

WHAT ESPN SAYS, AND HOW IT IS READ (measured on the live feed, 2026-10-16:
131 entries, every one carrying a returnDate):

    status "Out"          20 entries      -> out
    status "Day-To-Day"  108 entries      -> depends on the return date:
        returnDate AFTER the slate   ESPN expects him back after tonight;
                                     the comment on these reads "won't play
                                     in Monday's game" — treated as OUT for
                                     this slate
        returnDate ON/BEFORE the slate   expected back tonight or already
                                     cleared to return — QUESTIONABLE, shown
                                     on the card, never dropped
    status "Doubtful" / "Questionable" / "Probable" — the regular-season
        words, mapped one to one when they appear
    fantasyStatus OFS ("out for season") -> out, whatever the status says

A player with NO entry is available. That is the only reading an injury
report supports; absence from it is not evidence of anything else.

MATCHING. Names are normalised by client._norm_name (accents, punctuation,
suffixes, initials). When the exact name is not listed, a last-name match on
the SAME team is accepted only when it is unique and the first initial agrees,
which covers the nickname spellings the books and ESPN disagree on (Nic /
Nicolas, Herb / Herbert) without letting two Martins on one roster collide.

Rule 2 throughout: never raises; a failure reads as "no information".
"""

import logging

log = logging.getLogger("baseline.nba.availability")

# Statuses that keep a player OFF the board.
UNAVAILABLE = ("out", "doubtful")
# Statuses that stay on the board with a flag on the card.
FLAGGED = ("questionable",)

# ESPN fantasyStatus abbreviations that mean out regardless of the status word.
_FANTASY_OUT = ("OUT", "OFS", "IR", "SUSP")


def classify(entry: dict, slate_date: str = None) -> dict:
    """One injury entry -> {status, detail, note, return_date, espn_status}.

    `status` is one of out / doubtful / questionable / probable / None.
    """
    out = {"status": None, "detail": "", "note": "", "return_date": None,
           "espn_status": "", "source": "espn"}
    try:
        if not entry:
            return out
        st = str(entry.get("status") or "").strip()
        fs = str(entry.get("fantasy_status") or "").strip().upper()
        rd = str(entry.get("return_date") or "")[:10] or None
        detail = str(entry.get("detail") or "").strip()
        out.update({"detail": detail, "return_date": rd, "espn_status": st,
                    "note": str(entry.get("comment") or "")[:160]})
        s = st.lower()
        sd = str(slate_date)[:10] if slate_date else None
        back_by_slate = bool(rd and sd and rd <= sd)
        rest = detail.lower() == "rest"
        if fs == "OFS":
            out["status"] = "out"
        elif s in ("out", "injured reserve", "suspended", "suspension") \
                or fs in _FANTASY_OUT:
            # ESPN's returnDate is the EXPECTED RETURN. An Out entry whose
            # return date has arrived describes a game he already sat — a
            # one-game rest, typically — so it cannot drop him from tonight's
            # board; it is shown as questionable (or nothing, for a rest).
            if back_by_slate:
                out["status"] = None if rest else "questionable"
                out["note"] = (f"ESPN listed him out ({detail.lower() or 'no detail'}) "
                               f"with a return date of {rd}")
            else:
                out["status"] = "out"
        elif s == "doubtful":
            out["status"] = "doubtful"
        elif s == "questionable":
            out["status"] = "questionable"
        elif s == "probable":
            out["status"] = "probable"
        elif s in ("day-to-day", "day to day", "game time decision", "gtd"):
            if rd and sd and rd > sd:
                out["status"] = "out"
                out["note"] = (f"ESPN lists him day-to-day with a return "
                               f"date of {rd}, after this slate"
                               + (f" — {detail}" if detail else ""))
            elif rest:
                # "Rested for Tuesday's exhibition, expected back Thursday":
                # a healthy player who sat an earlier game. Measured live on
                # 2026-10-16, 20 of the 78 day-to-day flags on the board were
                # these — LeBron, Doncic, Embiid — and none was in doubt.
                out["status"] = None
                out["note"] = f"rested a previous game (reported {entry.get('reported') or '?'})"
            else:
                out["status"] = "questionable"
        elif s:
            # An unfamiliar word: shown, never dropped on. A status this code
            # has not seen must not quietly take a player off the board.
            out["status"] = "questionable"
            out["note"] = f"ESPN status {st!r} (unmapped — shown, not dropped)"
        return out
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba availability classify failed: %s", str(exc)[:120])
        return out


def lookup(inj: dict, player: str, team: str = None) -> dict:
    """The injury entry for a player, or {} when he is not listed.

    Exact normalised-name match first; then the unique same-team last-name
    match described in the module docstring.
    """
    try:
        from . import client as _c
        if not inj or not player:
            return {}
        key = _c._norm_name(player)
        hit = inj.get(key)
        if hit:
            return hit
        toks = key.split()
        if len(toks) < 2:
            return {}
        last, first = toks[-1], toks[0]
        tm = _c.normalize_team(team or "") if team else ""
        cands = []
        for k, v in inj.items():
            kt = k.split()
            if len(kt) < 2 or kt[-1] != last:
                continue
            if tm and _c.normalize_team(v.get("team") or "") != tm:
                continue
            if not tm:
                continue            # without a team the fallback is unsafe
            if kt[0][:1] != first[:1]:
                continue
            cands.append(v)
        return cands[0] if len(cands) == 1 else {}
    except Exception as exc:  # noqa: BLE001 — Rule 2
        log.warning("nba availability lookup failed for %s: %s", player,
                    str(exc)[:120])
        return {}


def status_for(inj: dict, player: str, team: str = None,
               slate_date: str = None) -> dict:
    """classify(lookup(...)) with the player's name attached."""
    entry = lookup(inj, player, team)
    out = classify(entry, slate_date) if entry else {
        "status": None, "detail": "", "note": "", "return_date": None,
        "espn_status": "", "source": "espn"}
    out["player"] = player
    out["listed"] = bool(entry)
    return out


def label(av: dict) -> str:
    """The card's word for a status, e.g. 'Questionable (knee)'."""
    st = (av or {}).get("status")
    if not st:
        return ""
    word = st.capitalize()
    det = (av or {}).get("detail")
    return f"{word} ({det.lower()})" if det else word


def posted_now_unavailable(inj: dict, posted: list, slate_date: str) -> list:
    """Which already-posted plays have a player now Out or Doubtful.

    posted: [{player, team, prop, line, lean, book}] — the plays an earlier
    scan put in the channel. Returns the subset, each with its `availability`.
    """
    out = []
    for p in posted or []:
        try:
            av = status_for(inj, p.get("player"), p.get("team"), slate_date)
            if av.get("status") in UNAVAILABLE:
                out.append(dict(p, availability=av))
        except Exception:  # noqa: BLE001 — one bad row must not hide the rest
            log.exception("nba availability: posted check failed for %s",
                          p.get("player"))
    return out


def summary(statuses: list) -> dict:
    """Counts by status for a scan's log line."""
    c = {}
    for s in statuses or []:
        c[s or "available"] = c.get(s or "available", 0) + 1
    return c
