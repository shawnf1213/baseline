// iOS 1.4 — the revamp's Games tab (frontend/src/revamp/Games.jsx): moneyline,
// spread and total across the books for the sport on screen.
import { ScrollView } from 'react-native'
import { Ground, RevHeader } from '@/revamp/chrome'
import { GamesScreen } from '@/revamp/Games'

export default function GamesTab() {
  return (
    <Ground>
      <RevHeader />
      <ScrollView contentContainerStyle={{ padding: 14, paddingBottom: 40 }}>
        <GamesScreen />
      </ScrollView>
    </Ground>
  )
}
