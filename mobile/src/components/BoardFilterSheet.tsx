// Filter & Sort for the Board — the website's FilterSheet.jsx (2026-10-19),
// one sheet for every sport. Sort and prop on all three; NBA and NFL add the
// game, tennis the tour and the surface. Reset puts everything back,
// including a game picked on the strip.
import { ReactNode } from 'react'
import { Pressable, StyleSheet, Text, View } from 'react-native'
import { Sheet } from './Sheet'
import { Button, Chip } from './ui'
import { F, T } from '@/theme'
import { BoardFilters, BoardGame, BoardSortState, DEFAULT_SORT, NO_FILTERS, PropTab, SortKey, TOURS } from '@/lib/board'
import { SURFACES } from '@/lib/picks'
import type { SportKey } from '@/lib/sports'
import { select } from '@/lib/haptics'

const SORTS: { key: SortKey; label: string; dir: 1 | -1 }[] = [
  { key: 'confidence', label: 'Confidence', dir: -1 },
  { key: 'edge', label: 'Model Edge', dir: -1 },
  { key: 'time', label: 'Start Time', dir: 1 },
]

type Props = {
  open: boolean
  onClose: () => void
  sport: SportKey
  filters: BoardFilters
  onFilters: (f: BoardFilters) => void
  sort: BoardSortState
  onSort: (s: BoardSortState) => void
  props: PropTab[]        // the prop tabs, the updates feed left out
  games: BoardGame[]      // NBA / NFL
}

export function BoardFilterSheet({ open, onClose, sport, filters, onFilters, sort, onSort, props, games }: Props) {
  const set = (patch: Partial<BoardFilters>) => onFilters({ ...filters, ...patch })
  const reset = () => { select(); onFilters(NO_FILTERS); onSort(DEFAULT_SORT) }
  const team = sport === 'nba' || sport === 'nfl'
  return (
    <Sheet open={open} onClose={onClose}
           title={(
             <View style={s.titleRow}>
               <Text style={s.title} numberOfLines={1}>{'Filter & Sort'}</Text>
               <Pressable onPress={reset} hitSlop={10} accessibilityRole="button" style={s.reset}>
                 <Text style={s.resetText}>Reset</Text>
               </Pressable>
             </View>
           )}
           footer={<Button label="Show results" onPress={onClose} />}>
      <Group label="Sort by">
        {SORTS.map(o => (
          <Chip key={o.key} active={sort.key === o.key} onPress={() => onSort({ key: o.key, dir: o.dir })}>{o.label}</Chip>
        ))}
      </Group>
      <Group label="Prop type">
        <Chip active={filters.prop === 'All'} onPress={() => set({ prop: 'All' })}>All</Chip>
        {props.map(p => <Chip key={p.key} active={filters.prop === p.key} onPress={() => set({ prop: p.key })}>{p.label}</Chip>)}
      </Group>
      {team && games.length ? (
        <Group label="Game">
          <Chip active={filters.game === 'All'} onPress={() => set({ game: 'All' })}>All</Chip>
          {games.map(g => <Chip key={g.key} active={filters.game === g.key} onPress={() => set({ game: g.key })}>{g.short}</Chip>)}
        </Group>
      ) : null}
      {sport === 'tennis' ? (
        <>
          <Group label="Tour">
            <Chip active={filters.tour === 'All'} onPress={() => set({ tour: 'All' })}>All</Chip>
            {TOURS.map(t => <Chip key={t} active={filters.tour === t} onPress={() => set({ tour: t })}>{t}</Chip>)}
          </Group>
          <Group label="Surface">
            <Chip active={filters.surface === 'All'} onPress={() => set({ surface: 'All' })}>All</Chip>
            {SURFACES.map(x => <Chip key={x} active={filters.surface === x} onPress={() => set({ surface: x })}>{x}</Chip>)}
          </Group>
        </>
      ) : null}
    </Sheet>
  )
}

function Group({ label, children }: { label: string; children: ReactNode }) {
  return (
    <View style={{ marginTop: T.s3 }}>
      <Text style={s.group}>{label}</Text>
      <View style={s.chips}>{children}</View>
    </View>
  )
}

const s = StyleSheet.create({
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: 14 },
  title: { fontFamily: F.condBlack, fontSize: 19, color: T.white, letterSpacing: 0.3, flexShrink: 1 },
  reset: { minHeight: 44, justifyContent: 'center' },
  resetText: { fontFamily: F.condBold, fontSize: 13, letterSpacing: 1, textTransform: 'uppercase', color: T.muted },
  group: { fontFamily: F.condBlack, fontSize: 12, letterSpacing: 1.8, textTransform: 'uppercase', color: T.muted,
           marginBottom: 10 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
})
