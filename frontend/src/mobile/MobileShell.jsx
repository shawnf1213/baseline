import { useState, useEffect, useCallback, useMemo } from 'react'
import { T, SAFE_TOP, SAFE_BOTTOM, useIsWide } from './theme'
import BottomNav from './BottomNav'
import { motion, AnimatePresence } from 'framer-motion'
import BoardTab, { DEFAULT_FILTERS } from './BoardTab'
import Sidebar, { SIDEBAR_W } from './Sidebar'
import TopBar, { PropTabs } from './TopBar'
import { MobileHeader, SportBar, GameStrip } from './MobileChrome'
import { nbaGames, nflGames, tennisGames } from './games'
import { TEAM_DEFAULT, propChips } from './teamFilters'
import { NBA_PROP_LABEL, NFL_PROP_LABEL, NBA_UPDATES_KEY, HITRATE_KEY, HITRATES_ON } from './teamdata'
import ProjectionsTab from './ProjectionsTab'
import PicksTab from './PicksTab'
import PlayersTab from './PlayersTab'
import SearchTab from './SearchTab'
import ResearchTab from './ResearchTab'
import PLTab from './PLTab'
import PropPage, { TennisPropPage } from './PropPage'
import SlipSheet, { SlipDock } from './SlipSheet'
import PlayerDashboard from './PlayerDashboard'
import NflPlayerSheet from './NflPlayerSheet'
import NbaPlayerSheet from './NbaPlayerSheet'
import InstallPrompt from '../components/InstallPrompt'
import AccountSheet from './AccountSheet'
import useLiveRefresh from './useLiveRefresh'
import { fetchPrizePicksBoard, fetchUnderdogBoard, fetchSlate, fetchRecord,
         fetchNflBoard, fetchNflRecord, fetchNbaBoard, fetchNbaRecord } from '../utils/api'
import { parsePrizePicksBoard, parseUnderdogBoard, PROP_TYPES } from './data'
import { useAccess } from '../components/access'

const EMPTY_BOARD = { date: null, isToday: false, rows: [] }
// rows/posted null = not loaded yet; [] = loaded and empty.
const EMPTY_TEAM = { rows: null, posted: null, error: null }

export default function MobileShell() {
  const [tab, setTab] = useState('board')
  // PICKS AND THE NBA UPDATES FEED ARE FOR MEMBERS (operator 2026-11-17,
  // FREEZE_LOG 100). The free look has no Picks in the menu (BottomNav,
  // Sidebar), lands anywhere that asks for Picks on the board instead, and is
  // not offered the updates feed, which is written about the posted plays.
  const { member } = useAccess()
  useEffect(() => { if (!member && tab === 'picks') setTab('board') }, [member, tab])
  const [book, setBook] = useState('prizepicks')
  // ONE SPORT FOR EVERY TAB. The switch is drawn on Boards, Project, Picks,
  // Players and Search, and it is one control — switching to NFL on the board
  // and opening Picks shows the NFL picks (operator, 2026-10-12: the Picks,
  // Players and Search tabs showed tennis only).
  const [sport, setSport] = useState('tennis')
  const [accountOpen, setAccountOpen] = useState(false)
  // The slip the boards' + buttons fill, logged to the P/L tab.
  const [slipOpen, setSlipOpen] = useState(false)
  const [openPlayer, setOpenPlayer] = useState(null)
  // The prop page (website revamp, 2026-10-21) — NBA players open here, in the
  // page itself, rather than in the overlay sheet.
  const [openProp, setOpenProp] = useState(null)
  // A prop tapped on the board, handed to the Projections tab to run straight
  // away. The board is where someone decides they care about a prop; making
  // them re-enter the same matchup by hand is where they give up.
  const [projectPrefill, setProjectPrefill] = useState(null)
  const [boards, setBoards] = useState({ prizepicks: EMPTY_BOARD, underdog: EMPTY_BOARD })
  const [record, setRecord] = useState(null)
  const [slate, setSlate] = useState(null)
  // The NFL and NBA boards the bot published, with their posted records — read
  // once here so Players, Picks and the player sheets share one copy.
  const [teamData, setTeamData] = useState({ nfl: EMPTY_TEAM, nba: EMPTY_TEAM })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [recordError, setRecordError] = useState(null)

  const load = useCallback(async () => {
    setLoading(true); setError(null); setRecordError(null)
    try {
      // The LIVE markets are the source of truth for the Boards tabs — the app is
      // independent of the bot here. The record is only for the Picks tab.
      // Slate enriches tour / surface / start time where names match.
      const [pp, ud, slate, rec] = await Promise.all([
        fetchPrizePicksBoard().catch(e => ({ __err: e })),
        fetchUnderdogBoard().catch(e => ({ __err: e })),
        fetchSlate().catch(() => null),
        fetchRecord().catch(e => ({ __err: e })),
      ])
      // One book failing must not blank the other.
      setBoards({
        prizepicks: pp?.__err ? EMPTY_BOARD : parsePrizePicksBoard(pp, slate),
        underdog: ud?.__err ? EMPTY_BOARD : parseUnderdogBoard(ud, slate),
      })
      setSlate(slate)
      if (pp?.__err && ud?.__err) setError(pp.__err?.message || 'load failed')
      if (rec?.__err) setRecordError(rec.__err?.message || 'record failed')
      else setRecord(rec)
    } catch (e) {
      setError(e?.message || 'load failed')
    } finally {
      setLoading(false)
    }
  }, [])

  // The team sports load beside tennis rather than behind it: four small
  // JSON reads, each failing on its own without touching the others.
  //
  // KEPT CURRENT, NOT READ ONCE (2026-10-23). This copy feeds the game strip,
  // the Players tab and the NBA/NFL prop pages, so it re-reads with the boards
  // (useLiveRefresh) — and a refresh that fails keeps the last good copy.
  const loadTeams = useCallback(async (refresh = false) => {
    const one = async (sport, board, rec) => {
      const [rows, posted] = await Promise.all([
        board().then(d => d?.rows || []).catch(e => ({ __err: e })),
        rec().then(d => d?.picks || []).catch(e => ({ __err: e })),
      ])
      setTeamData(t => ({ ...t, [sport]: {
        rows: rows?.__err ? (refresh ? t[sport].rows : []) : rows,
        posted: posted?.__err ? (refresh ? t[sport].posted : []) : posted,
        error: refresh ? t[sport].error
          : rows?.__err && posted?.__err ? (rows.__err?.message || 'load failed') : null,
      } }))
    }
    await Promise.all([
      one('nfl', fetchNflBoard, fetchNflRecord),
      one('nba', fetchNbaBoard, fetchNbaRecord),
    ])
  }, [])

  useEffect(() => { load(); loadTeams() }, [load, loadTeams])
  useLiveRefresh(() => loadTeams(true))

  // Open at the TOP. Browsers restore the previous scroll offset on reload, and
  // in an installed PWA that persists across launches — so the app could open
  // part-way down its own header and look like content was missing above.
  useEffect(() => {
    if ('scrollRestoration' in window.history) window.history.scrollRestoration = 'manual'
    window.scrollTo(0, 0)
  }, [])

  // Switching tabs should also start at the top rather than inherit the last
  // tab's offset — a long Boards scroll otherwise carries into a short Picks list.
  useEffect(() => { window.scrollTo(0, 0); setOpenProp(null) }, [tab])

  const wide = useIsWide()

  const onOpenPlayer = useCallback((p) => {
    // A tennis PROP (a tapped line) opens the prop page; a tennis PLAYER
    // (search, players, "Player →") keeps the full player dashboard.
    if ((!p?.sport || p?.sport === 'tennis') && p?.prop) {
      setOpenPlayer(null)
      setOpenProp({ sport: 'tennis', player: p.name, opponent: p.opponent, prop: p.prop,
                    line: p.line, tour: p.tour })
    } else if (p?.sport === 'nba' || p?.sport === 'nfl') {
      setOpenPlayer(null)
      setOpenProp({ sport: p.sport, player: p.name, team: p.team, opponent: p.opponent, prop: p.prop,
                    line: p.line, slate_date: p.slate_date, position: p.position, tipoff: p.tipoff })
    } else {
      setOpenPlayer(p)
    }
    window.scrollTo(0, 0)
  }, [])

  // Board prop -> full projection, in one tap.
  const onProject = useCallback((payload) => {
    setOpenPlayer(null)
    setOpenProp(null)
    // stamped so re-tapping the SAME prop re-runs rather than being ignored as
    // an unchanged prop
    setProjectPrefill({ ...payload, _at: Date.now() })
    if (payload?.sport) setSport(payload.sport)
    setTab('project')
    window.scrollTo(0, 0)
  }, [])

  // ── THE BOARD'S FILTERS, LIFTED (2026-10-21) ──────────────────────────────
  // The desktop frame drives them from outside the board: the prop tabs across
  // the top and the games in the sidebar. Team filters reset with the sport —
  // an NBA prop key means nothing to NFL.
  const [tennisFilters, setTennisFilters] = useState(DEFAULT_FILTERS)
  const [teamFilters, setTeamFilters] = useState(TEAM_DEFAULT)
  useEffect(() => { setTeamFilters(TEAM_DEFAULT); setOpenProp(null) }, [sport])
  const [searchQ, setSearchQ] = useState('')
  const onQuery = useCallback((q) => { setSearchQ(q); setTab('search') }, [])

  const gamesBy = useMemo(() => ({
    tennis: tennisGames(boards[book]?.rows || []),
    nba: nbaGames(teamData.nba.rows || [], book),
    nfl: nflGames(teamData.nfl.rows || [], book),
  }), [boards, book, teamData])
  const counts = useMemo(() => Object.fromEntries(
    Object.entries(gamesBy).map(([k, g]) => [k, g.reduce((a, x) => a + x.props, 0)])), [gamesBy])
  const isTennis = sport === 'tennis'
  const activeGame = isTennis ? tennisFilters.match : teamFilters.game
  const onGame = useCallback((g) => {
    if (sport === 'tennis') {
      setTennisFilters(f => ({ ...f, match: !g || f.match === g.key ? 'All' : g.key }))
    } else {
      // A game picked while the NBA updates tab is open goes back to the props.
      setTeamFilters(f => ({ ...f, game: !g || f.game === g.key ? 'All' : g.key,
                             prop: f.prop === NBA_UPDATES_KEY ? 'All' : f.prop }))
    }
    setOpenPlayer(null)
    setOpenProp(null)
    setTab('board')
  }, [sport])
  const propOptions = useMemo(() => {
    // THE HIT-RATE LIST (operator, 2026-11-03), first after "All props" on
    // every sport, so it is in view on a phone without scrolling the row.
    const hit = HITRATES_ON ? [{ key: HITRATE_KEY, label: '🔥 Hit rates' }] : []
    if (sport === 'tennis') return [...hit, ...PROP_TYPES.map(p => ({ key: p.key, label: p.short }))]
    const rows = (sport === 'nba' ? teamData.nba.rows : teamData.nfl.rows) || []
    const opts = propChips(rows.filter(r => !r.book || r.book === book),
                           sport === 'nba' ? NBA_PROP_LABEL : NFL_PROP_LABEL)
      .map(p => ({ key: p.key, label: p.short }))
    // NBA'S STATUS UPDATES, a sub-tab of NBA (operator, 2026-10-21): next to
    // "All props" so it is in view on a phone without scrolling the row.
    return sport === 'nba' && member
      ? [...hit, { key: NBA_UPDATES_KEY, label: '🔔 Updates' }, ...opts] : [...hit, ...opts]
  }, [sport, teamData, book, member])
  const propValue = isTennis ? tennisFilters.prop : teamFilters.prop
  const setProp = useCallback((k) => {
    if (sport === 'tennis') setTennisFilters(f => ({ ...f, prop: k }))
    else setTeamFilters(f => ({ ...f, prop: k }))
  }, [sport])
  const sportLabel = sport === 'nba' ? 'NBA' : sport === 'nfl' ? 'NFL' : 'tennis'

  const openSport = openPlayer?.sport || 'tennis'

  // The page itself, the same on every layout.
  const content = openProp?.sport === 'tennis' ? (
    <TennisPropPage ctx={openProp} rows={boards[book]?.rows || []} book={book}
                    onBack={() => setOpenProp(null)} onProject={onProject}
                    onSwitchProp={(k) => setOpenProp(o => ({ ...o, prop: k, line: undefined }))} />
  ) : openProp ? (
    <PropPage ctx={openProp} rows={(openProp.sport === 'nfl' ? teamData.nfl.rows : teamData.nba.rows) || []} book={book}
              onBack={() => setOpenProp(null)} onProject={onProject}
              onSwitchProp={(k) => setOpenProp(o => ({ ...o, prop: k, line: undefined }))} />
  ) : (
    <AnimatePresence initial={false}>
      <motion.div
        key={tab}
        initial={{ opacity: 0, y: 8 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.2, ease: [0.16, 1, 0.3, 1] }}
      >
        {tab === 'board' && <BoardTab boards={boards} book={book} setBook={setBook} loading={loading} error={error} reload={load} onOpenPlayer={onOpenPlayer} onProject={onProject} sport={sport} setSport={setSport} filters={tennisFilters} setFilters={setTennisFilters} teamFilters={teamFilters} setTeamFilters={setTeamFilters} desktopChrome teamData={teamData} />}
        {tab === 'project' && <ProjectionsTab prefill={projectPrefill} sport={sport} setSport={setSport} />}
        {/* The Picks tab hands a pick to Projections the way the board
            does (operator, 2026-10-08: "it should work for both"). */}
        {tab === 'picks' && member && <PicksTab record={record} slate={slate} loading={loading} error={recordError} onOpenPlayer={onOpenPlayer} onProject={onProject} sport={sport} setSport={setSport} teamData={teamData} />}
        {tab === 'players' && <PlayersTab boards={boards} loading={loading} onOpenPlayer={onOpenPlayer} sport={sport} setSport={setSport} teamData={teamData} />}
        {tab === 'search' && <SearchTab onOpenPlayer={onOpenPlayer} sport={sport} setSport={setSport} initialQuery={searchQ} />}
        {tab === 'research' && <ResearchTab onOpenPlayer={onOpenPlayer} onProject={onProject} />}
        {tab === 'pl' && <PLTab onGoBoards={() => setTab('board')} />}
      </motion.div>
    </AnimatePresence>
  )
  const overlays = (
    <>
      <AccountSheet open={accountOpen} onClose={() => setAccountOpen(false)} />
      <SlipDock onOpen={() => setSlipOpen(true)} hidden={slipOpen || !!openPlayer} />
      <SlipSheet open={slipOpen} onClose={() => setSlipOpen(false)}
                 onOpenPL={() => setTab('pl')} />
      <InstallPrompt />

      {/* The player page, by sport: tennis's dashboard, or the NFL / NBA
          sheet the boards open — the same page whether it was reached from
          the board, Players, Picks or Search. */}
      {openPlayer && openSport === 'tennis' && (
        <PlayerDashboard
          key={openPlayer.name}
          player={openPlayer}
          boards={boards}
          onClose={() => setOpenPlayer(null)}
          onOpenPlayer={onOpenPlayer}
          onProject={onProject}
        />
      )}
      {openPlayer && openSport === 'nfl' && (
        <NflPlayerSheet
          key={`nfl-${openPlayer.name}`}
          player={{ player: openPlayer.name, team: openPlayer.team,
                    opponent: openPlayer.opponent, slate_date: openPlayer.slate_date }}
          rows={teamData.nfl.rows || []} posted={teamData.nfl.posted || []}
          focusProp={openPlayer.prop || null}
          onProject={onProject}
          onClose={() => setOpenPlayer(null)}
        />
      )}
      {openPlayer && openSport === 'nba' && (
        <NbaPlayerSheet
          key={`nba-${openPlayer.name}`}
          player={{ player: openPlayer.name, team: openPlayer.team,
                    opponent: openPlayer.opponent, slate_date: openPlayer.slate_date }}
          rows={teamData.nba.rows || []} posted={teamData.nba.posted || []}
          focusProp={openPlayer.prop || null}
          onProject={onProject}
          onClose={() => setOpenPlayer(null)}
        />
      )}
    </>
  )

  // ── DESKTOP: THE ANALYSIS FRAME (operator, 2026-10-21) ──────────────────────
  // Sports and today's games down the left, search and the book across the
  // top, the prop types under it, the page in the middle.
  if (wide) {
    return (
      <div style={{ minHeight: '100vh', color: T.white, fontFamily: T.font }}>
        <Sidebar tab={tab} setTab={setTab} sport={sport} setSport={setSport} counts={counts}
                 games={gamesBy[sport] || []} activeGame={activeGame} onGame={onGame} />
        <div style={{ marginLeft: SIDEBAR_W }}>
          <TopBar query={searchQ} onQuery={onQuery} book={book} setBook={setBook}
                  onAccount={() => setAccountOpen(true)} sportLabel={sportLabel} />
          {tab === 'board' && !openProp ? <PropTabs options={propOptions} value={propValue} onChange={setProp} /> : null}
          <main className="baseline-wide" style={{ padding: '20px 28px 52px', maxWidth: 1640 }}>
            {content}
          </main>
        </div>
        {overlays}
      </div>
    )
  }

  // ── PHONE: THE SAME FRAME, FOLDED (operator, 2026-10-21) ────────────────────
  // A slim header with search and the account; on the board, the sports with
  // their counts and the book, today's games to swipe, and the prop tabs.
  return (
    <div style={{ minHeight: '100vh', background: 'transparent', color: T.white, fontFamily: T.font }}>
      <MobileHeader onSearch={() => setTab('search')} onAccount={() => setAccountOpen(true)} />

      {/* The sport first (it decides which props exist), then the prop tabs
          pinned under the header, then the games and the page. */}
      {tab === 'board' && !openProp ? (
        <>
          <div style={{ padding: '12px 16px 4px', maxWidth: 680, margin: '0 auto' }}>
            <SportBar sport={sport} setSport={setSport} counts={counts} book={book} setBook={setBook} />
          </div>
          <PropTabs options={propOptions} value={propValue} onChange={setProp}
                    top={`calc(51px + ${SAFE_TOP})`} pad="8px 16px" />
        </>
      ) : null}

      <main style={{ padding: `14px 16px calc(92px + ${SAFE_BOTTOM})`, maxWidth: 680, margin: '0 auto' }}>
        {tab === 'board' && !openProp ? (
          <GameStrip sport={sport} games={gamesBy[sport] || []} activeGame={activeGame} onGame={onGame} />
        ) : null}
        {content}
      </main>

      <BottomNav active={tab} onChange={setTab} />
      {overlays}
    </div>
  )
}
