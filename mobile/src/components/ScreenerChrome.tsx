// The controls around the Board's screener, from the website's phone frame
// (MobileChrome.jsx, TopBar.jsx PropTabs, Screener.jsx, bits.jsx Pager):
//
//   SportBar        the sports with their line counts, and the book (PP / UD)
//   PropTabs        "All props" and one tab per prop, pinned while the list
//                   scrolls (the Board makes it a sticky list header)
//   ScreenerHeader  "{Sport} Prop Lines", the Live pill, the counts, Filter
//   SortChips       Conf · Edge · L10 % · Time
//   Pager           thirty rows a page
import { memo } from 'react'
import { Pressable, ScrollView, StyleSheet, Text, View } from 'react-native'
import { Icon, Pill } from './ui'
import { F, T } from '@/theme'
import type { Book } from '@/lib/picks'
import type { BoardSortState, PropTab, SortKey } from '@/lib/board'
import type { SportKey } from '@/lib/sports'
import { select, tap } from '@/lib/haptics'

const BOOKS: { key: Book; short: string; name: string }[] = [
  { key: 'prizepicks', short: 'PP', name: 'PrizePicks' },
  { key: 'underdog', short: 'UD', name: 'Underdog' },
]

// ── the sport bar ───────────────────────────────────────────────────────────
// A sport's count is the lines on its games for the selected book; a sport
// whose board has not loaded yet shows none rather than a zero. Words and
// counts only, no icons: that is what keeps three sports and the book on one
// line of a 375-point phone.
export const SportBar = memo(function SportBar({ sports, sport, onSport, counts, book, onBook }:
  { sports: { key: SportKey; label: string }[]; sport: SportKey; onSport: (k: SportKey) => void;
    counts: Partial<Record<SportKey, number>>; book: Book; onBook: (b: Book) => void }) {
  return (
    <View style={s.sportBar}>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={{ flex: 1 }}
                  contentContainerStyle={{ gap: 6, paddingRight: 4 }}>
        {sports.map(o => {
          const on = o.key === sport
          const n = counts[o.key]
          return (
            <Pressable key={o.key} onPress={() => { if (!on) { select(); onSport(o.key) } }}
                       accessibilityRole="button" accessibilityState={{ selected: on }}
                       accessibilityLabel={`${o.label}${n ? `, ${n} lines` : ''}`} hitSlop={{ top: 4, bottom: 4 }}
                       style={[s.sport, on && s.sportOn]}>
              <Text style={[s.sportText, on && s.sportTextOn]}>{o.label}</Text>
              {n ? <Text style={[s.sportCount, { color: on ? T.green : T.muted2 }]}>{n}</Text> : null}
            </Pressable>
          )
        })}
      </ScrollView>
      <View style={s.books} accessibilityLabel="Book">
        {BOOKS.map(b => {
          const on = b.key === book
          return (
            <Pressable key={b.key} onPress={() => { if (!on) { select(); onBook(b.key) } }}
                       accessibilityRole="button" accessibilityLabel={b.name} accessibilityState={{ selected: on }}
                       hitSlop={{ top: 6, bottom: 6 }} style={[s.book, on && s.bookOn]}>
              <Text style={[s.bookText, on && { color: T.green }]}>{b.short}</Text>
            </Pressable>
          )
        })}
      </View>
    </View>
  )
})

// ── the prop tabs ───────────────────────────────────────────────────────────
export const PropTabs = memo(function PropTabs({ tabs, value, onChange }:
  { tabs: PropTab[]; value: string; onChange: (k: string) => void }) {
  const all = [{ key: 'All', label: 'All props' }, ...tabs]
  return (
    <View style={s.tabsWrap}>
      <ScrollView horizontal showsHorizontalScrollIndicator={false}
                  contentContainerStyle={{ gap: 4, paddingHorizontal: 16 }}>
        {all.map(o => {
          const on = o.key === value
          return (
            <Pressable key={o.key} onPress={() => { if (!on) { select(); onChange(o.key) } }}
                       accessibilityRole="tab" accessibilityState={{ selected: on }} hitSlop={{ top: 6, bottom: 6 }}
                       style={[s.tab, on && s.tabOn]}>
              <Text style={[s.tabText, on && s.tabTextOn]}>{o.label}</Text>
              {on ? <View style={s.tabBar} /> : null}
            </Pressable>
          )
        })}
      </ScrollView>
    </View>
  )
})

// ── the screener's header ───────────────────────────────────────────────────
export function ScreenerHeader({ title, live, sub, filters, onFilter }:
  { title: string; live: boolean; sub: string; filters: number; onFilter?: () => void }) {
  return (
    <View style={s.head}>
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={s.title} numberOfLines={1}>{title}</Text>
        <View style={s.subRow}>
          {live ? <Pill live>Live</Pill> : <Pill tone={T.muted2}>Final</Pill>}
          {sub ? <Text style={s.sub} numberOfLines={1}>{sub}</Text> : null}
        </View>
      </View>
      {onFilter ? (
        <Pressable onPress={() => { tap(); onFilter() }} accessibilityRole="button"
                   accessibilityLabel={`Filter and sort${filters ? `, ${filters} active` : ''}`}
                   style={({ pressed }) => [s.filter, filters > 0 && s.filterOn, pressed && { opacity: 0.85 }]}>
          <Icon name="line.3.horizontal.decrease" size={14} color={filters ? T.green : T.white}
                fallback={<Text style={{ color: filters ? T.green : T.white, fontSize: 13 }}>☰</Text>} />
          <Text style={[s.filterText, filters > 0 && { color: T.green }]}>Filter{filters ? ` · ${filters}` : ''}</Text>
        </Pressable>
      ) : null}
    </View>
  )
}

// ── sort ────────────────────────────────────────────────────────────────────
// A first tap sorts high to low (Time: soonest first); tapping the chosen
// chip again turns it round.
const SORT_CHIPS: { key: SortKey; label: string }[] = [
  { key: 'confidence', label: 'Conf' }, { key: 'edge', label: 'Edge' },
  { key: 'l10', label: 'L10 %' }, { key: 'time', label: 'Time' },
]

export const SortChips = memo(function SortChips({ sort, onSort }:
  { sort: BoardSortState; onSort: (k: SortKey) => void }) {
  return (
    <View style={s.sortRow}>
      <Text style={s.sortK}>Sort</Text>
      {SORT_CHIPS.map(o => {
        const on = sort.key === o.key
        return (
          <Pressable key={o.key} onPress={() => { select(); onSort(o.key) }} hitSlop={{ top: 6, bottom: 6 }}
                     accessibilityRole="button" accessibilityState={{ selected: on }}
                     accessibilityLabel={`Sort by ${o.label}${on ? (sort.dir < 0 ? ', high to low' : ', low to high') : ''}`}
                     style={[s.sortChip, on && s.sortChipOn]}>
            <Text style={[s.sortText, on && s.sortTextOn]}>{o.label}{on ? (sort.dir < 0 ? ' ▼' : ' ▲') : ''}</Text>
          </Pressable>
        )
      })}
    </View>
  )
})

// ── pages ───────────────────────────────────────────────────────────────────
// A window of five page numbers around the current one: every page is a
// couple of taps away without a row of twenty numbers.
export function Pager({ page, pages, total, onPage }:
  { page: number; pages: number; total: number; onPage: (p: number) => void }) {
  if (pages <= 1) return null
  const from = Math.max(0, Math.min(page - 2, pages - 5))
  const nums = Array.from({ length: Math.min(5, pages) }, (_, k) => from + k)
  const go = (p: number) => { if (p !== page && p >= 0 && p < pages) { select(); onPage(p) } }
  return (
    <View style={s.pager}>
      <View style={s.pagerRow}>
        <Pressable onPress={() => go(page - 1)} disabled={page === 0} accessibilityRole="button"
                   accessibilityLabel="Previous page" style={[s.pbtn, page === 0 && s.pbtnOff]}>
          <Text style={[s.pbtnText, page === 0 && { color: T.muted2 }]}>Prev</Text>
        </Pressable>
        {nums.map(p => {
          const on = p === page
          return (
            <Pressable key={p} onPress={() => go(p)} accessibilityRole="button" accessibilityLabel={`Page ${p + 1}`}
                       accessibilityState={{ selected: on }} style={[s.pnum, on && s.pnumOn]}>
              <Text style={[s.pnumText, on && { color: T.green }]}>{p + 1}</Text>
            </Pressable>
          )
        })}
        <Pressable onPress={() => go(page + 1)} disabled={page >= pages - 1} accessibilityRole="button"
                   accessibilityLabel="Next page" style={[s.pbtn, page >= pages - 1 && s.pbtnOff]}>
          <Text style={[s.pbtnText, page >= pages - 1 && { color: T.muted2 }]}>Next</Text>
        </Pressable>
      </View>
      <Text style={s.pagerNote}>{total} props · page {page + 1} of {pages}</Text>
    </View>
  )
}

const s = StyleSheet.create({
  sportBar: { flexDirection: 'row', alignItems: 'center', gap: 8, marginBottom: T.s2 },
  sport: { flexDirection: 'row', alignItems: 'center', gap: 5, minHeight: 36, paddingHorizontal: 11,
           borderRadius: 999, borderWidth: 1, borderColor: T.glassLine, backgroundColor: 'rgba(255,255,255,0.03)' },
  sportOn: { borderColor: `${T.green}66`, backgroundColor: 'rgba(0,230,118,0.10)' },
  sportText: { fontFamily: F.bodyMed, fontSize: 13.5, color: T.muted },
  sportTextOn: { fontFamily: F.bodySemi, color: T.white },
  sportCount: { fontFamily: F.bodySemi, fontSize: 11.5, fontVariant: ['tabular-nums'] },
  books: { flexDirection: 'row', gap: 2, padding: 2, borderRadius: 999, borderWidth: 1, borderColor: T.glassLine,
           backgroundColor: 'rgba(255,255,255,0.03)' },
  book: { minHeight: 30, minWidth: 40, paddingHorizontal: 8, borderRadius: 999, alignItems: 'center',
          justifyContent: 'center', borderWidth: 1, borderColor: 'transparent' },
  bookOn: { borderColor: `${T.green}55`, backgroundColor: `${T.green}1C` },
  bookText: { fontFamily: F.condBlack, fontSize: 12.5, letterSpacing: 1, color: T.muted2 },

  tabsWrap: { paddingVertical: 8, backgroundColor: `${T.ground}F5`, borderBottomWidth: StyleSheet.hairlineWidth,
              borderBottomColor: T.glassLine },
  tab: { minHeight: 32, paddingHorizontal: 13, borderRadius: 8, justifyContent: 'center', overflow: 'hidden' },
  tabOn: { backgroundColor: 'rgba(255,255,255,0.10)' },
  tabText: { fontFamily: F.bodyMed, fontSize: 13.5, color: T.muted },
  tabTextOn: { fontFamily: F.bodySemi, color: T.white },
  tabBar: { position: 'absolute', left: 0, right: 0, bottom: 0, height: 2, backgroundColor: T.green },

  head: { flexDirection: 'row', alignItems: 'center', gap: 12, marginTop: T.s4, marginBottom: T.s2 },
  title: { fontFamily: F.condHeavy, fontSize: 24, color: T.white, letterSpacing: 0.3 },
  subRow: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 4 },
  sub: { fontFamily: F.body, fontSize: 12.5, color: T.muted2, flexShrink: 1 },
  filter: { flexDirection: 'row', alignItems: 'center', gap: 8, minHeight: 44, paddingHorizontal: 15,
            borderRadius: T.r2, borderWidth: 1, borderColor: T.glassLine, backgroundColor: T.glass },
  filterOn: { borderColor: `${T.green}55`, backgroundColor: `${T.green}1A` },
  filterText: { fontFamily: F.condBold, fontSize: 14, letterSpacing: 0.8, textTransform: 'uppercase', color: T.white },

  sortRow: { flexDirection: 'row', alignItems: 'center', gap: 6, marginTop: T.s2, marginBottom: T.s2 },
  sortK: { fontFamily: F.condBold, fontSize: 10.5, letterSpacing: 0.9, textTransform: 'uppercase', color: T.muted2,
           marginRight: 2 },
  sortChip: { minHeight: 32, paddingHorizontal: 11, borderRadius: 999, justifyContent: 'center', borderWidth: 1,
              borderColor: T.glassLine },
  sortChipOn: { borderColor: `${T.green}55`, backgroundColor: `${T.green}14` },
  sortText: { fontFamily: F.bodyMed, fontSize: 12.5, color: T.muted },
  sortTextOn: { fontFamily: F.bodySemi, color: T.green },

  pager: { marginTop: T.s3, marginBottom: T.s1, alignItems: 'center' },
  pagerRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'center', gap: 6, flexWrap: 'wrap' },
  pbtn: { minHeight: 40, paddingHorizontal: 12, borderRadius: T.r1, justifyContent: 'center', borderWidth: 1,
          borderColor: T.glassLine, backgroundColor: T.glass },
  pbtnOff: { borderColor: 'rgba(255,255,255,0.04)', backgroundColor: 'transparent' },
  pbtnText: { fontFamily: F.condBlack, fontSize: 12.5, letterSpacing: 1, textTransform: 'uppercase', color: T.white },
  pnum: { minWidth: 38, minHeight: 40, borderRadius: T.r1, alignItems: 'center', justifyContent: 'center',
          borderWidth: 1, borderColor: T.glassLine, backgroundColor: T.glass },
  pnumOn: { borderColor: `${T.green}66`, backgroundColor: `${T.green}1F` },
  pnumText: { fontFamily: F.condBlack, fontSize: 13.5, color: T.muted },
  pagerNote: { fontFamily: F.body, fontSize: 11, color: T.muted2, marginTop: 6 },
})
