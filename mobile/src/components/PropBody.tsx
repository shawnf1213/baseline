// THE PROP PAGE'S BODY — what the prop sheet shows, and what the Project tab
// can embed under a projection it has already run. One player, one prop, on
// the row's own prop and line: the header and its tiles, his other lines on
// this slate and book as chips that switch the page, the hit chart over each
// window, the books' lines, and the sport's own panels (PropTeam for the NBA
// and NFL, PropTennis for tennis).
//
// THE BOARD ROWS ARE THE BOARD TAB'S OWN — the five-minute copy lib/board
// keeps, one line per book — so opening a prop from the board asks for no
// second board. A row someone else built (a pick, an NBA update) is filled in
// from the board's row for the same prop: the opponent, the start, the ids,
// never the line, lean or numbers it was opened on.
//
// EMBEDDING: <PropBody row={row} result={projection} />. `result` is an
// already-fetched projection for `row` — NBA/NFL /api/{sport}/project, tennis
// /api/prop/calculate — and the page then asks for none of its own. It
// belongs to that row only: a chip switch to another prop reads that prop's
// own. Leave `onProject` off where "Full projection →" would point back at
// the screen it sits on.
import { ReactNode, useEffect, useMemo, useState } from 'react'
import { TeamProp } from './PropTeam'
import { TennisProp } from './PropTennis'
import type { BookLine } from './PropParts'
import type { BoardRow } from '@/lib/board'
import type { PickRow } from '@/lib/picks'
import { ProjectHandoff, fillFrom, otherBook, playerLines, rowId, slateRows } from '@/lib/propdata'

export type PropBodyProps = {
  row: PickRow                               // the prop the page opens on
  result?: any                               // a projection already run for `row`
  onProject?: (h: ProjectHandoff) => void    // "Full projection →"; hidden without it
  // Tennis only: drawn between the header and the bar chart while the page is
  // on the row it opened on (the Project tab's Serve & return card).
  between?: ReactNode
}

export function PropBody({ row, result, onProject, between }: PropBodyProps) {
  const opened = rowId(row)
  const [cur, setCur] = useState<PickRow>(row)
  const [board, setBoard] = useState<BoardRow[]>([])
  useEffect(() => { setCur(row) }, [opened])  // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    let on = true
    setBoard([])
    playerLines(row).then(r => { if (on) setBoard(r) }).catch(() => {})
    return () => { on = false }
  }, [row.sport, row.player])  // eslint-disable-line react-hooks/exhaustive-deps

  const here = useMemo(() => slateRows(board, cur, cur.book), [board, cur])
  // A typed line (no book, the Project tab) sits beside BOTH books' lines.
  const there = useMemo(() => (cur.book ? slateRows(board, cur, otherBook(cur.book))
    : [...slateRows(board, cur, 'prizepicks'), ...slateRows(board, cur, 'underdog')]), [board, cur])
  const own = useMemo(() => here.find(r => r.propType === cur.propType && r.line === cur.line)
    || here.find(r => r.propType === cur.propType) || null, [here, cur])
  const view = useMemo(() => fillFrom(cur, own), [cur, own])
  const siblings = useMemo(() => [...here].sort((a, b) => (b.confidence ?? -1) - (a.confidence ?? -1)), [here])
  const others = (cur.book ? [otherBook(cur.book)] : (['prizepicks', 'underdog'] as const))
    .map(b => there.find(r => r.book === b && r.propType === cur.propType))
    .filter((r): r is BoardRow => !!r)
  const lines: BookLine[] = [
    { book: cur.book, line: view.line, lean: view.lean },
    ...others.map(o => ({ book: o.book, line: o.line, lean: o.lean })),
  ]

  const mine = rowId(cur) === opened
  if (cur.sport === 'tennis') {
    return <TennisProp key={rowId(cur)} row={view} result={mine ? result : undefined}
                       siblings={siblings} lines={lines} onPick={setCur} onProject={onProject}
                       between={mine ? between : undefined} />
  }
  return <TeamProp key={rowId(cur)} row={view} result={mine ? result : undefined}
                   siblings={siblings} lines={lines} onPick={setCur} onProject={onProject} />
}
