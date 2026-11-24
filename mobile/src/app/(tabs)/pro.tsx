// iOS 1.4 — the revamp's Pro tab (frontend/src/revamp/Screens.jsx ProScreen):
// +EV prices, arbitrage and middles from the merged board.
import { ScrollView } from 'react-native'
import { Ground, RevHeader } from '@/revamp/chrome'
import { ProScreen } from '@/revamp/Screens'

export default function ProTab() {
  return (
    <Ground>
      <RevHeader />
      <ScrollView contentContainerStyle={{ padding: 14, paddingBottom: 40 }}>
        <ProScreen />
      </ScrollView>
    </Ground>
  )
}
