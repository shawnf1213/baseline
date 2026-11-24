// The Board (iOS 1.4; frontend/src/revamp/PropsFeed.jsx): every prop for the
// sport with every book, sorted the way the reader asks — our edge, the
// chance, EV, or a hit window. A FlatList: 400 cards stay smooth.
import { useMemo, useState } from 'react'
import { FlatList, RefreshControl, StyleSheet, Text, TextInput, View } from 'react-native'
import { F, T } from '@/theme'
import { BOOKS, leadSide, pickId } from './data'
import { PropCard } from './PropCard'
import { EmptyState, Loading, Pills } from './ui'
import { useTheme } from './sportTheme'
import { useRevamp } from './state'

const SORTS = [
  { key: 'edge', label: 'Edge' }, { key: 'chance', label: 'Chance' }, { key: 'ev', label: 'EV' },
  { key: 'l5', label: 'L5' }, { key: 'l10', label: 'L10' }, { key: 'l20', label: 'L20' },
  { key: 'h2h', label: 'H2H' }, { key: 'szn', label: 'SZN' }, { key: 'time', label: 'Time' },
]

function sideRate(row: any, k: string) {
  const p = row.hits?.[k]?.pct
  if (p == null) return null
  return leadSide(row) === 'under' ? 100 - p : p
}

function score(row: any, sort: string): number {
  const side = leadSide(row)
  switch (sort) {
    case 'edge': {
      const o = row.ours
      if (o?.edge != null && row.line) return 100 + Math.abs(o.edge) / Math.max(1, row.line) * 100 + (o.confidence || 0) / 10
      const evs = (['over', 'under'] as const).map(sd => {
        const b = row.best?.[sd]
        return b ? row.ev?.[b.book]?.[sd]?.ev : null
      }).filter((v: any) => v != null) as number[]
      return evs.length ? Math.max(...evs) * 100 : -50
    }
    case 'chance': return row.ours?.confidence ?? (row.fair ? row.fair[side] * 100 : sideRate(row, 'l10') ?? -1)
    case 'ev': {
      const b = row.best?.[side]
      return b ? (row.ev?.[b.book]?.[side]?.ev ?? -1) : -1
    }
    case 'time': return row.start ? -new Date(row.start).getTime() : -9e15
    default: return sideRate(row, sort) ?? -1
  }
}

export function Board() {
  const th = useTheme()
  const { sport, feeds, loadFeed, slip, togglePick, openProp, prefs } = useRevamp()
  const feed = feeds[sport] || {}
  const rows = feed.rows
  const [sort, setSort] = useState('edge')
  const [market, setMarket] = useState('all')
  const [q, setQ] = useState('')
  const [book, setBook] = useState('all')

  const markets = useMemo(() => {
    const m = new Map<string, { key: string; label: string; n: number }>()
    for (const r of rows || []) m.set(r.market, { key: r.market, label: r.market_label, n: (m.get(r.market)?.n || 0) + 1 })
    return [{ key: 'all', label: 'All props', n: 0 }, ...[...m.values()].sort((a, b) => b.n - a.n)].slice(0, 14)
  }, [rows])
  const bookOpts = useMemo(() => {
    const seen = new Set<string>()
    for (const r of rows || []) Object.keys(r.books || {}).forEach(b => seen.add(b))
    return [{ key: 'all', label: 'All books' }, ...Object.keys(BOOKS).filter(b => seen.has(b))
      .map(b => ({ key: b, label: BOOKS[b].label }))]
  }, [rows])
  const list = useMemo(() => {
    const qq = q.trim().toLowerCase()
    return (rows || [])
      .filter((r: any) => market === 'all' || r.market === market)
      .filter((r: any) => book === 'all' || r.books?.[book])
      .filter((r: any) => !qq || r.player.toLowerCase().includes(qq) || String(r.team || '').toLowerCase().includes(qq))
      .map((r: any) => [score(r, sort), r] as [number, any]).sort((a, b) => b[0] - a[0]).map(x => x[1])
  }, [rows, market, book, q, sort])
  const picked = useMemo(() => new Set(slip.map(pickId)), [slip])

  const header = (
    <View style={{ gap: 8, marginBottom: 6 }}>
      <TextInput value={q} onChangeText={setQ} placeholder="Search players or teams" placeholderTextColor={T.muted2}
                 style={s.search} autoCorrect={false} autoCapitalize="none" clearButtonMode="while-editing" />
      <Pills size="sm" options={bookOpts} value={book} onChange={setBook} />
      <Pills size="sm" options={markets.map(m => ({ key: m.key, label: m.label }))} value={market} onChange={setMarket} />
      <Pills size="sm" options={SORTS} value={sort} onChange={setSort} />
      <Text style={s.count}>
        {list.length} prop{list.length === 1 ? '' : 's'}
        {feed.total && rows && feed.total > rows.length ? ` · the top ${rows.length} of ${feed.total} tonight` : ''}
      </Text>
    </View>
  )

  let empty = null
  if (feed.loading && !rows?.length) empty = <Loading />
  else if (feed.error && !rows?.length) empty = <EmptyState title="The books did not answer" hint={String(feed.error)} />
  else if (!rows?.length) empty = <EmptyState title="No lines yet" hint="Nothing is posted for this sport right now. Lines appear as the books open them." />

  return (
    <FlatList
      data={rows?.length ? list : []}
      keyExtractor={(r: any) => `${r.player_key}|${r.market}`}
      renderItem={({ item }) => (
        <View style={{ marginBottom: 12 }}>
          <PropCard row={item} onOpen={openProp} onPick={togglePick} prefBooks={prefs?.books}
                    picked={picked.has(pickId({ ...item, side: leadSide(item) }))} />
        </View>
      )}
      ListHeaderComponent={rows?.length ? header : null}
      ListEmptyComponent={empty}
      contentContainerStyle={{ padding: 14, paddingBottom: 40 }}
      initialNumToRender={6} windowSize={7} maxToRenderPerBatch={8} removeClippedSubviews
      keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
      refreshControl={<RefreshControl refreshing={!!feed.loading && !!rows?.length} onRefresh={() => loadFeed(sport)}
                                      tintColor={th.primary} colors={[th.primary]} />}
    />
  )
}

const s = StyleSheet.create({
  search: { backgroundColor: 'rgba(255,255,255,0.04)', borderWidth: 1, borderColor: T.glassLine, borderRadius: 12,
            paddingHorizontal: 12, paddingVertical: 10, color: T.white, fontFamily: F.body, fontSize: 14 },
  count: { fontFamily: F.body, fontSize: 12, color: T.muted2, marginTop: 2 },
})
