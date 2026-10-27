// What every pick and board line opens: the prop page (PropSheet — website
// revamp 2026-10-21, ported 2026-10-27), on the row's own prop and line. The
// Board and Picks tabs have always called it this way; the signature stays.
//
// A tennis tap that names no prop opens the player dashboard instead, as the
// website does. Both sheets stay mounted, so each slides away when closed.
import { PickRow } from '@/lib/picks'
import { PropSheet } from './PropSheet'
import { PlayerSheet } from './PlayerSheet'

export function PickSheet({ pick, onClose, onNavigate }:
  { pick: PickRow | null; onClose: () => void; onNavigate?: () => void }) {
  const dashboard = !!pick && pick.sport === 'tennis' && !pick.propType
  return (
    <>
      <PropSheet row={dashboard ? null : pick} onClose={onClose} onNavigate={onNavigate} />
      <PlayerSheet onClose={onClose}
                   player={dashboard && pick ? { sport: 'tennis', name: pick.player, id: pick.playerId,
                                                 tour: pick.tour || undefined, rank: pick.playerRank } : null} />
    </>
  )
}
