// Props (iOS 1.4) — the revamp's first tab: the Board (every prop with every
// book, our projection, the hit windows), and under the sport pills the
// Projections tool, Baseline's Picks, Sheets, Insights and Players. A prop
// opens its page here, whichever tab it was tapped on.
import { ScrollView, View } from 'react-native'
import { Ground, RevHeader } from '@/revamp/chrome'
import { Board } from '@/revamp/Board'
import { PropDetail } from '@/revamp/PropDetail'
import { InsightsList, PlayersList, SheetsList } from '@/revamp/Screens'
import { useRevamp } from '@/revamp/state'
import { CLASSIC } from '@/revamp/data'
import { ModelProject } from '@/revamp/ModelProject'
import { ProjectBody } from './project'
import { PicksBody } from './picks'

export default function Props() {
  const { sub, open, sport, feeds, projectParams, modelFor } = useRevamp()
  const rows = feeds[sport]?.rows || []
  if (open) {
    const openRow = rows.find((r: any) => r.player_key === open.player_key && r.market === open.market) || open
    const siblings = rows.filter((r: any) => r.player_key === open.player_key)
    return (
      <Ground>
        <RevHeader sports={false} />
        <ScrollView contentContainerStyle={{ padding: 14, paddingBottom: 40 }}>
          <PropDetail key={`${openRow.player_key}|${openRow.market}`} feedRow={openRow} siblings={siblings} />
        </ScrollView>
      </Ground>
    )
  }
  // Projections covers the classic sports and every new sport whose model is
  // live (FREEZE_LOG 108); Picks the classic sports. Elsewhere: the Board.
  const model = CLASSIC.includes(sport) ? null : modelFor(sport)
  const eff = (sub === 'picks' && !CLASSIC.includes(sport)) || (sub === 'project' && !CLASSIC.includes(sport) && !model)
    ? 'board' : sub
  return (
    <Ground>
      <RevHeader subs />
      {eff === 'board' ? <Board /> : (
        <ScrollView contentContainerStyle={{ padding: 14, paddingBottom: 40 }}
                    keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag">
          {eff === 'project' ? (model ? <ModelProject model={model} params={projectParams || {}} />
            : <ProjectBody params={projectParams || {}} />)
            : eff === 'picks' ? <PicksBody />
              : eff === 'sheets' ? <SheetsList />
                : eff === 'insights' ? <InsightsList />
                  : <PlayersList />}
          <View style={{ height: 20 }} />
        </ScrollView>
      )}
    </Ground>
  )
}
