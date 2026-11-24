// iOS 1.4 — the revamp's My Picks tab (frontend/src/revamp/Screens.jsx
// MyPicksScreen): the reader's own slip, kept on the device, shared from here.
import { ScrollView } from 'react-native'
import { Ground, RevHeader } from '@/revamp/chrome'
import { MyPicksScreen } from '@/revamp/Screens'

export default function MyPicksTab() {
  return (
    <Ground>
      <RevHeader sports={false} />
      <ScrollView contentContainerStyle={{ padding: 14, paddingBottom: 40 }}>
        <MyPicksScreen />
      </ScrollView>
    </Ground>
  )
}
