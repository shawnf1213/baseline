// The board's games as cards to swipe — the website phone frame's GameStrip
// (MobileChrome.jsx, 2026-10-21). Each card: the start in Eastern time, who
// is playing (NBA/NFL the two clubs as abbreviations, never a crest; tennis
// "A vs B"), up to three faces with props on it and how many props it has.
// A tap narrows the board to that game; a second tap clears it.
import { memo } from 'react'
import { FlatList, Pressable, StyleSheet, Text, View } from 'react-native'
import { PlayerAvatar } from './Avatar'
import { F, T } from '@/theme'
import { BoardGame, gameTime } from '@/lib/board'
import { prettyDate } from '@/lib/picks'
import type { SportKey } from '@/lib/sports'
import { select } from '@/lib/haptics'

const CARD_BG = T.card
const CARD_ON = '#0c1a12'     // the card's ground under a green wash, for the faces' rings

type Props = { sport: SportKey; games: BoardGame[]; active: string; onGame: (key: string | null) => void }

export const GamesStrip = memo(function GamesStrip({ sport, games, active, onGame }: Props) {
  if (!games.length) return null
  return (
    <FlatList horizontal data={games} keyExtractor={g => g.key} extraData={active}
              showsHorizontalScrollIndicator={false} initialNumToRender={6} windowSize={5}
              contentContainerStyle={{ gap: 8, paddingHorizontal: 16 }} style={{ marginTop: T.s3 }}
              renderItem={({ item }) => <GameCard g={item} sport={sport} on={active === item.key} onGame={onGame} />} />
  )
})

function GameCard({ g, sport, on, onGame }: { g: BoardGame; sport: SportKey; on: boolean; onGame: Props['onGame'] }) {
  const teams = sport !== 'tennis' && g.teams.length === 2
  const when = gameTime(g.start) || prettyDate(g.slate)
  const bg = on ? CARD_ON : CARD_BG
  return (
    <Pressable onPress={() => { select(); onGame(on ? null : g.key) }} accessibilityRole="button"
               accessibilityState={{ selected: on }}
               accessibilityLabel={`${teams ? g.short : g.label}${when ? `, ${when}` : ''}, ${g.props} props`}
               style={({ pressed }) => [s.card, { width: teams ? 128 : 170, backgroundColor: bg },
                                        on && s.cardOn, pressed && { opacity: 0.85 }]}>
      <Text style={s.when} numberOfLines={1}>{when}</Text>
      {teams ? (
        <View style={{ marginTop: 3 }}>
          {g.teams.map(t => <Text key={t} style={s.abbr} numberOfLines={1}>{t}</Text>)}
        </View>
      ) : (
        <Text style={s.label} numberOfLines={2}>{g.label}</Text>
      )}
      <View style={s.faces}>
        {g.players.slice(0, 3).map((n, i) => (
          <View key={n} style={[s.face, { borderColor: bg }, i > 0 && { marginLeft: -6 }]}>
            <PlayerAvatar sport={sport} name={n} size={18} />
          </View>
        ))}
        <Text style={s.props}>{g.props}</Text>
      </View>
    </Pressable>
  )
}

const s = StyleSheet.create({
  card: { paddingVertical: 8, paddingHorizontal: 10, borderRadius: 12, borderWidth: 1, borderColor: T.glassLine },
  cardOn: { borderColor: `${T.green}66` },
  when: { fontFamily: F.bodySemi, fontSize: 10.5, color: T.muted2 },
  abbr: { fontFamily: F.condBlack, fontSize: 14, letterSpacing: 0.6, color: T.white, lineHeight: 17 },
  label: { fontFamily: F.bodySemi, fontSize: 12, color: T.white, lineHeight: 16, marginTop: 3, minHeight: 32 },
  faces: { flexDirection: 'row', alignItems: 'center', marginTop: 6 },
  face: { borderRadius: 11, borderWidth: 2 },
  props: { fontFamily: F.bodyMed, fontSize: 10.5, color: T.muted2, marginLeft: 6 },
})
