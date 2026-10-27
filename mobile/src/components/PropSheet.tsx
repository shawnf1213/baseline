// The prop page in a sheet — what a board row, a top play, a pick, an NBA
// update and a player sheet's board line all open (P0). The body is PropBody;
// this adds the sheet, its title (slate · book · ⭐) and the hand-off to
// Project.
//
// `onNavigate` is for a sheet stacked on another sheet (the player sheet's
// board lines): leaving for Project closes that one as well, so the Project
// tab is not left under it.
import { View } from 'react-native'
import { router } from 'expo-router'
import { Sheet } from './Sheet'
import { Disclaimer } from './ui'
import { PropBody } from './PropBody'
import { PickRow, prettyDate } from '@/lib/picks'
import { ProjectHandoff, bookName, rowId } from '@/lib/propdata'
import { useSport } from '@/lib/sports'

export function PropSheet({ row, onClose, onNavigate }:
  { row: PickRow | null; onClose: () => void; onNavigate?: () => void }) {
  const { setSport } = useSport()
  if (!row) return <Sheet open={false} onClose={onClose}><View /></Sheet>
  const r = row
  // "Full projection →" — Project opens on this prop, stamped so the same
  // prop twice re-runs rather than reading as an unchanged hand-off.
  const project = (h: ProjectHandoff) => {
    const go = () => {
      setSport(r.sport)
      router.push({ pathname: '/project', params: { ...h, t: String(Date.now()) } })
    }
    onClose()
    if (!onNavigate) { go(); return }
    // STACKED ON ANOTHER SHEET: closing both in one render left the one
    // underneath on screen, blank and stuck — iOS dismisses a presenting
    // modal's child, not the modal itself (review of 94ae927). This sheet
    // goes first; once its slide-down is over, the one under it, then Project.
    setTimeout(() => { onNavigate(); go() }, 450)
  }
  const title = [r.date ? prettyDate(r.date) : '', bookName(r.book)].filter(Boolean).join(' · ')
    + (r.isPotd ? ' · ⭐' : '')
  return (
    <Sheet open onClose={onClose} title={title}>
      <PropBody key={rowId(r)} row={r} onProject={project} />
      <Disclaimer />
    </Sheet>
  )
}
