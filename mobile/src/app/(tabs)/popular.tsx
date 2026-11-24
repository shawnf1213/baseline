// iOS 1.4 — the revamp's Popular tab (frontend/src/revamp/Popular.jsx): what
// the pick'em crowd is playing, with every book's price.
import { ScrollView } from 'react-native'
import { Ground, RevHeader } from '@/revamp/chrome'
import { PopularScreen } from '@/revamp/Popular'

export default function PopularTab() {
  return (
    <Ground>
      <RevHeader />
      <ScrollView contentContainerStyle={{ padding: 14, paddingBottom: 40 }}>
        <PopularScreen />
      </ScrollView>
    </Ground>
  )
}
