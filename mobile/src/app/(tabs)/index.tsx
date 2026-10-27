// Board — the first tab: the live board as the website's screener (operator,
// 2026-10-27, replacing the one-card-per-player board of 10/06). Every line
// the books list for the selected sport, with Baseline's number beside it.
//
// From the top: the sports with their line counts and the book; the prop tabs,
// pinned while the list scrolls; the games to swipe (a tap narrows the board
// to one); the strongest plays as a strip; then one row per prop — the player,
// the line, his last ten against it as bars with his L10 and L5 hit rates
// (over the line, whatever the lean), our projection, edge and confidence —
// sorted by Conf · Edge · L10 % · Time with the ⭐ pinned first, thirty to a
// page. A tap opens the prop page on that exact prop and line. On NBA the
// "🔔 Updates" tab swaps the list for the status-updates feed.
//
// Tennis rows are priced on the backend on a schedule and arrive priced or
// pending; NFL and NBA arrive priced by the bot's scan, every game day still
// to come at once. Each board re-reads itself every three minutes while this
// tab is open and when the app comes back (lib/useLiveRefresh); a read that
// fails keeps the board on screen. The other sports' boards load behind the
// shown one so the sport bar can count their lines.
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { FlatList, Pressable, RefreshControl, StyleSheet, Text, TextInput, View } from 'react-native'
import { useSafeAreaInsets } from 'react-native-safe-area-context'
import { useIsFocused } from 'expo-router'
import { Disclaimer, Empty, Icon, Muted, PageTitle, SectionLabel } from '@/components/ui'
import { SkeletonCard } from '@/components/Skeleton'
import { PickSheet } from '@/components/PickSheet'
import { HeaderAccount } from '@/components/HeaderAccount'
import { PlayerAvatar } from '@/components/Avatar'
import { ConfRing } from '@/components/Ring'
import { AmbientGlow, CardGlow } from '@/components/Glow'
import { ScreenerRow } from '@/components/ScreenerRow'
import { Pager, PropTabs, ScreenerHeader, SortChips, SportBar } from '@/components/ScreenerChrome'
import { GamesStrip } from '@/components/GamesStrip'
import { BoardFilterSheet } from '@/components/BoardFilterSheet'
import { NbaUpdates } from '@/components/NbaUpdates'
import { BoardData, BoardFilters, BoardGame, BoardRow, BoardSortState, DEFAULT_SORT, NO_FILTERS, SortKey,
         UPDATES_KEY, UpdatePlay, activeFilters, boardGames, filterBoard, gameKeyOf, lineCount, loadBoard,
         propTabs, sortBoard, stripGames, updateRow } from '@/lib/board'
import { historyOf, hitRate, useHistoryVersion, useRequestHistory } from '@/lib/rowHistory'
import { useLiveRefresh } from '@/lib/useLiveRefresh'
import { Book, PickRow, fmtLine, fmtSigned, kickoffLabel, normName, prettyDate, propLabel,
         startTimeLabel } from '@/lib/picks'
import { SportKey, useSport } from '@/lib/sports'
import { useSession } from '@/lib/session'
import { F, T, sideTone } from '@/theme'
import { tap } from '@/lib/haptics'

const PAGE = 30
const STALE_MS = 3 * 60_000
// The sport bar's order (the website's), and the sports that have a board.
const ORDER: SportKey[] = ['tennis', 'nba', 'nfl', 'mlb']
const BOARDS: SportKey[] = ['tennis', 'nba', 'nfl']
const SPORT_NAME: Record<SportKey, string> = { tennis: 'Tennis', nba: 'NBA', nfl: 'NFL', mlb: 'MLB' }
const BOOK_NAME: Record<Book, string> = { prizepicks: 'PrizePicks', underdog: 'Underdog' }
const EMPTY: Record<SportKey, string> = {
  tennis: 'has no tennis lines up right now. Check back when matches are near.',
  nfl: 'Lines show up here, priced, as soon as the book lists the next games.',
  nba: 'The board is published in the afternoon on game days.',
  mlb: '',
}
const NO_ROWS: BoardRow[] = []

// One board per (sport, book). `data` null = it never loaded; `failed` = the
// last read failed (the data kept on screen is from the read before).
type Slot = { data: BoardData | null; at: number; failed: boolean }
// The list: the prop tabs (pinned), everything above the rows, then the rows —
// or, in their place, the loading / empty state or the NBA updates feed.
type Item = { kind: 'tabs' } | { kind: 'intro' } | { kind: 'body' } | { kind: 'updates' }
          | { kind: 'row'; r: BoardRow; first: boolean; last: boolean }
const keyOf = (it: Item) => (it.kind === 'row' ? `row|${it.r.key}` : it.kind)

// "Oct 8 – Oct 12 · live lines" — every game day on an NFL/NBA board.
function slateLine(sport: SportKey, b?: BoardData) {
  if (sport === 'tennis' || !b || !b.slates.length) return 'Live lines, priced by Baseline'
  const first = prettyDate(b.slates[0]), last = prettyDate(b.slates[b.slates.length - 1])
  if (b.final) return `${first} · final`
  return `${first === last ? first : `${first} – ${last}`} · live lines`
}

const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`

// "203 lines · 9 games"; tennis "171 of 203 priced · 52 matches · projecting…".
function subline(sport: SportKey, rows: BoardRow[]) {
  const games = new Set(rows.map(gameKeyOf).filter(Boolean)).size
  if (sport === 'tennis') {
    const priced = rows.filter(r => r.state === 'done').length
    return [`${priced}${priced < rows.length ? ` of ${rows.length}` : ''} priced`,
            games ? plural(games, 'match', 'matches') : '',
            rows.some(r => r.state === 'pending') ? 'projecting…' : ''].filter(Boolean).join(' · ')
  }
  return [plural(rows.length, 'line'), games ? plural(games, 'game') : ''].filter(Boolean).join(' · ')
}

export default function Board() {
  const insets = useSafeAreaInsets()
  const { status } = useSession()
  const { sports, sport, setSport } = useSport()
  const focused = useIsFocused()
  const [book, setBook] = useState<Book>('prizepicks')
  const [slots, setSlots] = useState<Record<string, Slot>>({})
  const slotsRef = useRef(slots)
  slotsRef.current = slots
  const [refreshing, setRefreshing] = useState(false)
  const [query, setQuery] = useState('')
  const [filters, setFilters] = useState<BoardFilters>(NO_FILTERS)
  const [sort, setSort] = useState<BoardSortState>(DEFAULT_SORT)
  const [page, setPage] = useState(0)
  const [sheet, setSheet] = useState(false)
  const [open, setOpen] = useState<PickRow | null>(null)
  const [pulls, setPulls] = useState(0)
  const alive = useRef(true)
  useEffect(() => { alive.current = true; return () => { alive.current = false } }, [])
  const inflight = useRef(new Set<string>())
  const listRef = useRef<FlatList<Item>>(null)
  const heights = useRef({ head: 0, intro: 0 })
  const scrollY = useRef(0)

  const bar = useMemo(() => sports.filter(x => x.visible)
    .sort((a, b) => ORDER.indexOf(a.key) - ORDER.indexOf(b.key))
    .map(x => ({ key: x.key, label: x.label })), [sports])
  const counted = useMemo(() => bar.map(x => x.key).filter(k => BOARDS.includes(k)), [bar])

  // 'first' and 'quiet' draw nothing while they read ('first' runs when there
  // is no slot, so the placeholders are already up); 'pull' runs the
  // pull-to-refresh spinner. A read that fails keeps the board on screen;
  // only a board that never loaded says it could not.
  const load = useCallback(async (s: SportKey, b: Book, mode: 'first' | 'pull' | 'quiet' = 'first') => {
    const k = `${s}|${b}`
    if (mode !== 'pull' && inflight.current.has(k)) return
    inflight.current.add(k)
    if (mode === 'pull') setRefreshing(true)
    try {
      const d = await loadBoard(s, b)
      if (alive.current) setSlots(m => ({ ...m, [k]: { data: d, at: Date.now(), failed: false } }))
    } catch {
      if (alive.current) {
        setSlots(m => ({ ...m, [k]: m[k]?.data ? { ...m[k], failed: true } : { data: null, at: Date.now(), failed: true } }))
      }
    } finally {
      inflight.current.delete(k)
      if (alive.current && mode === 'pull') setRefreshing(false)
    }
  }, [])

  const key = `${sport}|${book}`
  useEffect(() => {
    setQuery(''); setFilters(NO_FILTERS); setPage(0)
    const slot = slotsRef.current[key]
    if (!slot?.data) {
      // Never loaded, or the last try failed: placeholders, then a fresh read.
      if (slot) setSlots(m => { const n = { ...m }; delete n[key]; return n })
      load(sport, book)
    } else if (Date.now() - slot.at > STALE_MS) load(sport, book, 'quiet')
  }, [sport, book])  // eslint-disable-line react-hooks/exhaustive-deps

  // THE COUNTS ON THE SPORT BAR need every sport's board for this book, so
  // once the shown board is in, the others load behind it.
  const ready = !!slots[key]
  useEffect(() => {
    if (!ready) return
    for (const s of counted) {
      if (s === sport) continue
      const slot = slotsRef.current[`${s}|${book}`]
      if (!slot || Date.now() - slot.at > STALE_MS) load(s, book, 'quiet')
    }
  }, [ready, sport, book, counted, load])

  // Every three minutes while this tab is open, and on coming back to it.
  useLiveRefresh(() => {
    load(sport, book, 'quiet').then(() => { for (const s of counted) if (s !== sport) load(s, book, 'quiet') })
  })

  const slot = slots[key]
  const board = slot?.data ?? undefined
  const baseRows = board?.rows ?? NO_ROWS

  // Tennis rows are priced on the backend on a schedule; while a board still
  // has pending rows, poll it every minute so they fill in without a pull.
  const pending = sport === 'tennis' && baseRows.some(r => r.state === 'pending')
  useEffect(() => {
    if (!pending || !focused) return
    const t = setInterval(() => { if (alive.current) load(sport, book, 'quiet') }, 60_000)
    return () => clearInterval(t)
  }, [pending, focused, sport, book, load])

  const tabs = useMemo(() => propTabs(sport, baseRows), [sport, baseRows])
  const games = useMemo(() => stripGames(sport, baseRows), [sport, baseRows])
  const sheetGames = useMemo(() => (sport === 'tennis' ? [] : boardGames(sport, baseRows)), [sport, baseRows])
  const counts = useMemo(() => {
    const out: Partial<Record<SportKey, number>> = {}
    for (const s of counted) { const d = slots[`${s}|${book}`]?.data; if (d) out[s] = lineCount(s, d.rows) }
    return out
  }, [counted, slots, book])

  const updatesOpen = sport === 'nba' && filters.prop === UPDATES_KEY
  const rows = useMemo(() => filterBoard(sport, baseRows, filters, query), [sport, baseRows, filters, query])
  // The L10 sort re-reads as each player's log lands; the others do not move.
  const version = useHistoryVersion()
  const l10Version = sort.key === 'l10' ? version : 0
  const sorted = useMemo(() => sortBoard(rows, sort, r => hitRate(historyOf(r), r.line, 10)?.pct ?? null),
                         [rows, sort, l10Version])  // eslint-disable-line react-hooks/exhaustive-deps
  const pages = Math.max(1, Math.ceil(sorted.length / PAGE))
  const pg = Math.min(page, pages - 1)
  const pageRows = useMemo(() => sorted.slice(pg * PAGE, pg * PAGE + PAGE), [sorted, pg])
  useRequestHistory(updatesOpen ? NO_ROWS : rows, updatesOpen ? NO_ROWS : pageRows)

  // The strongest priced plays on the whole board (not the filtered list), one
  // per player so the strip is a spread of the slate, not one name four times.
  const top = useMemo(() => {
    const seen = new Set<string>()
    return [...baseRows].filter(r => r.state === 'done' && r.confidence != null)
      .sort((a, b) => (b.confidence ?? 0) - (a.confidence ?? 0))
      .filter(r => { const k = normName(r.player); if (seen.has(k)) return false; seen.add(k); return true })
      .slice(0, 8)
  }, [baseRows])

  const filterCount = activeFilters(filters)
  const filtering = !!query.trim() || filterCount > 0

  // Back to the first row (just under the pinned tabs) when the list under
  // the reader changes — but only from below it; from above, stay put. The
  // block above the rows can change height with the change (a prop tab hides
  // the top plays), so the move waits for its new layout, or a beat when it
  // keeps its size.
  const wantRows = useRef(false)
  const scrollToRows = () => {
    wantRows.current = false
    const y = T.s3 + heights.current.head + heights.current.intro
    if (scrollY.current > y) listRef.current?.scrollToOffset({ offset: Math.max(0, y), animated: true })
  }
  const toRows = useCallback(() => {
    wantRows.current = true
    setTimeout(() => { if (wantRows.current && alive.current) scrollToRows() }, 120)
  }, [])  // eslint-disable-line react-hooks/exhaustive-deps
  const openRow = useCallback((r: PickRow) => setOpen(r), [])
  const onProp = useCallback((k: string) => { setFilters(f => ({ ...f, prop: k })); setPage(0); toRows() }, [toRows])
  const onGame = useCallback((k: string | null) => {
    // A game picked while the updates feed is open goes back to the lines.
    setFilters(f => ({ ...f, game: !k || f.game === k ? 'All' : k, prop: f.prop === UPDATES_KEY ? 'All' : f.prop }))
    setPage(0)
  }, [])
  const onSort = useCallback((k: SortKey) => {
    setSort(s => ({ key: k, dir: s.key === k ? (s.dir === 1 ? -1 : 1) : k === 'time' ? 1 : -1 }))
    setPage(0)
  }, [])
  const onQuery = useCallback((q: string) => { setQuery(q); setPage(0) }, [])
  const onFilter = useCallback(() => setSheet(true), [])
  const goPage = useCallback((p: number) => { setPage(p); toRows() }, [toRows])
  const openUpdate = useCallback((pl: UpdatePlay, slate: string) => {
    setOpen(updateRow(pl, slate, slotsRef.current[`nba|${book}`]?.data?.rows || [], book))
  }, [book])
  const onRefresh = () => {
    load(sport, book, 'pull')
    if (updatesOpen) setPulls(n => n + 1)
  }

  const bookName = BOOK_NAME[book]
  const sportWord = sport === 'tennis' ? 'tennis' : sport.toUpperCase()
  const bodyKind = !slot ? 'loading' : !board ? 'error' : !board.available ? 'unavailable'
    : !baseRows.length ? 'none' : !rows.length ? 'nomatch' : null
  const body = bodyKind === 'loading' ? <View>{[0, 1, 2, 3, 4, 5].map(i => <SkeletonCard key={i} />)}</View>
    : bodyKind === 'error' ? <Empty title="Couldn't load the board" hint="Could not load the board. Pull down to try again." />
    : bodyKind === 'unavailable' ? <Empty title={`${bookName} didn't answer`} hint="The book's feed could not be read just now. Pull down to try again." />
    : bodyKind === 'none' ? <Empty title={`No ${sportWord} lines on ${bookName}`} hint={sport === 'tennis' ? `${bookName} ${EMPTY.tennis}` : EMPTY[sport]} />
    : bodyKind === 'nomatch' ? <Empty title="Nothing matches" hint="Try another search or clear a filter." />
    : null

  const data = useMemo<Item[]>(() => {
    const head: Item[] = [{ kind: 'tabs' }, { kind: 'intro' }]
    if (updatesOpen) return [...head, { kind: 'updates' }]
    if (bodyKind) return [...head, { kind: 'body' }]
    return [...head, ...pageRows.map((r, i): Item => ({ kind: 'row', r, first: i === 0, last: i === pageRows.length - 1 }))]
  }, [updatesOpen, bodyKind, pageRows])

  const renderItem = ({ item }: { item: Item }) => {
    switch (item.kind) {
      case 'tabs':
        return <PropTabs tabs={tabs} value={filters.prop} onChange={onProp} />
      case 'intro':
        return (
          <View onLayout={e => { heights.current.intro = e.nativeEvent.layout.height; if (wantRows.current) scrollToRows() }}>
            <Intro sport={sport} games={games} game={filters.game} onGame={onGame} updates={updatesOpen}
                   top={top} showTop={top.length > 0 && !filtering} onOpen={openRow}
                   title={`${SPORT_NAME[sport]} Prop Lines`} live={!board?.final}
                   sub={baseRows.length ? subline(sport, rows) : ''} filterCount={filterCount} onFilter={onFilter}
                   query={query} onQuery={onQuery} showSort={baseRows.length > 0} sort={sort} onSort={onSort}
                   failed={!!slot?.failed && !!board} />
          </View>
        )
      case 'updates':
        return <NbaUpdates onOpen={openUpdate} reloadKey={pulls} />
      case 'body':
        return <View style={{ paddingHorizontal: 16 }}>{body}</View>
      case 'row':
        return <ScreenerRow r={item.r} values={historyOf(item.r)} first={item.first} last={item.last} onOpen={openRow} />
    }
  }

  const header = (
    <View style={{ paddingHorizontal: 16 }} onLayout={e => { heights.current.head = e.nativeEvent.layout.height }}>
      <PageTitle sub={slateLine(sport, board)} right={<HeaderAccount />}>Board</PageTitle>
      <SportBar sports={bar} sport={sport} onSport={setSport} counts={counts} book={book} onBook={setBook} />
    </View>
  )
  const footer = updatesOpen ? <Disclaimer style={{ marginTop: 14 }} />
    : !bodyKind ? (
      <View style={{ paddingHorizontal: 16 }}>
        <Pager page={pg} pages={pages} total={sorted.length} onPage={goPage} />
        <Disclaimer style={{ marginTop: 14 }} />
      </View>
    ) : null

  return (
    <View style={{ flex: 1, backgroundColor: T.bg }}>
      <AmbientGlow />
      {/* The list starts under the status bar so the pinned prop tabs stop
          there instead of sliding beneath it. */}
      <View style={{ flex: 1, paddingTop: insets.top }}>
        <FlatList
          ref={listRef}
          data={data}
          keyExtractor={keyOf}
          renderItem={renderItem}
          extraData={version}
          stickyHeaderIndices={[1]}
          ListHeaderComponent={header}
          ListFooterComponent={footer}
          // The 60-second preview's bar floats over the bottom of the tab.
          contentContainerStyle={{ paddingTop: T.s3, paddingBottom: T.s5 + (status === 'preview' ? 76 : 0) }}
          onScroll={e => { scrollY.current = e.nativeEvent.contentOffset.y }} scrollEventThrottle={64}
          keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
          initialNumToRender={12} maxToRenderPerBatch={10} windowSize={9}
          refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh}
                                          tintColor={T.green} colors={[T.green]} />}
        />
      </View>
      <PickSheet pick={open} onClose={() => setOpen(null)} />
      <BoardFilterSheet open={sheet} onClose={() => setSheet(false)} sport={sport}
                        filters={filters} onFilters={f => { setFilters(f); setPage(0) }}
                        sort={sort} onSort={x => { setSort(x); setPage(0) }}
                        props={tabs.filter(t => t.key !== UPDATES_KEY)} games={sheetGames} />
    </View>
  )
}

// Everything between the pinned tabs and the rows: the games, the top plays,
// the screener's header with Filter, search and the sort chips. Memoised so a
// player's log landing redraws his row, not this.
type IntroProps = {
  sport: SportKey; games: BoardGame[]; game: string; onGame: (k: string | null) => void; updates: boolean
  top: BoardRow[]; showTop: boolean; onOpen: (r: PickRow) => void
  title: string; live: boolean; sub: string; filterCount: number; onFilter: () => void
  query: string; onQuery: (q: string) => void; showSort: boolean; sort: BoardSortState; onSort: (k: SortKey) => void
  failed: boolean
}

const Intro = memo(function Intro(p: IntroProps) {
  const sportWord = p.sport === 'tennis' ? 'tennis' : p.sport.toUpperCase()
  return (
    <View>
      <GamesStrip sport={p.sport} games={p.games} active={p.game} onGame={p.onGame} />
      {p.updates ? null : (
        <View style={{ paddingHorizontal: 16 }}>
          {p.showTop ? (
            <>
              <SectionLabel right={`${p.top.length} plays`}>Top plays</SectionLabel>
              <FlatList horizontal data={p.top} keyExtractor={r => `top-${r.key}`} showsHorizontalScrollIndicator={false}
                        contentContainerStyle={{ gap: 10, paddingHorizontal: 16 }} style={{ marginHorizontal: -16 }}
                        renderItem={({ item }) => <TopCard r={item} onPress={p.onOpen} />} />
            </>
          ) : null}
          <ScreenerHeader title={p.title} live={p.live} sub={p.sub} filters={p.filterCount} onFilter={p.onFilter} />
          {p.failed ? <Muted size={11.5} style={{ marginBottom: 8 }}>Couldn't refresh just now — showing the last board.</Muted> : null}
          <View style={s.searchWrap}>
            <Icon name="magnifyingglass" size={15} color={T.muted2} />
            <TextInput value={p.query} onChangeText={p.onQuery} placeholder={`Search ${sportWord} players or props`}
                       placeholderTextColor={T.muted2} autoCorrect={false} autoCapitalize="none"
                       clearButtonMode="while-editing" style={s.search} returnKeyType="search" />
          </View>
          {p.showSort ? <SortChips sort={p.sort} onSort={p.onSort} /> : <View style={{ height: T.s3 }} />}
        </View>
      )}
    </View>
  )
})

function TopCard({ r, onPress }: { r: BoardRow; onPress: (r: PickRow) => void }) {
  const side = sideTone(r.lean)
  const when = r.sport === 'tennis' ? startTimeLabel(r.startTs) : kickoffLabel(r.startsAt)
  return (
    <Pressable onPress={() => { tap(); onPress(r) }} style={({ pressed }) => [pressed && { transform: [{ scale: 0.97 }] }]}>
      <View style={[s.top, { borderColor: `${side.tone}55` }]}>
        <CardGlow color={side.tone} strength={0.3} />
        <View style={{ flexDirection: 'row', alignItems: 'flex-start', justifyContent: 'space-between' }}>
          <PlayerAvatar sport={r.sport} name={r.player} size={54} ring={side.tone} team={r.team} />
          <ConfRing conf={r.confidence} size={46} />
        </View>
        <Text style={s.topName} numberOfLines={1}>{r.player}</Text>
        <View style={{ flexDirection: 'row', alignItems: 'baseline', gap: 5, marginTop: 2 }}>
          <Text style={[s.topSide, { color: side.tone }]}>{r.lean || '—'}</Text>
          <Text style={s.topLine}>{fmtLine(r.line)}</Text>
          <Text style={s.topProp} numberOfLines={1}>{propLabel(r.sport, r.propType)}</Text>
        </View>
        <View style={s.topFoot}>
          <Text style={s.topMeta} numberOfLines={1}>vs {r.opponent}</Text>
          {r.edge != null ? <Text style={[s.topEdge, { color: side.tone }]}>{fmtSigned(r.edge)}</Text> : null}
        </View>
        {when ? <Text style={[s.topMeta, { marginTop: 2 }]} numberOfLines={1}>{when}</Text> : null}
      </View>
    </Pressable>
  )
}

const s = StyleSheet.create({
  searchWrap: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingHorizontal: 14, minHeight: 48,
                backgroundColor: 'rgba(255,255,255,0.045)', borderWidth: 1, borderColor: T.glassLine,
                borderRadius: T.r2 },
  search: { flex: 1, color: T.white, fontFamily: F.body, fontSize: 16, minHeight: 46 },
  top: { width: 210, padding: 14, borderRadius: T.r3, borderWidth: 1, overflow: 'hidden',
         backgroundColor: 'rgba(255,255,255,0.03)' },
  topName: { fontFamily: F.condBlack, fontSize: 18, color: T.white, marginTop: 10 },
  topSide: { fontFamily: F.condHeavy, fontSize: 14, letterSpacing: 0.8 },
  topLine: { fontFamily: F.condHeavy, fontSize: 17, color: T.white },
  topProp: { fontFamily: F.condBold, fontSize: 13, color: T.muted, flexShrink: 1 },
  topFoot: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: 8, gap: 6 },
  topMeta: { fontFamily: F.body, fontSize: 11.5, color: T.muted2, flexShrink: 1 },
  topEdge: { fontFamily: F.condHeavy, fontSize: 14 },
})
