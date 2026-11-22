// Serve & return, for a tennis prop on the Project tab — the two players
// compared rather than listed (website 2026-10-23, app port 2026-10-27, J2).
//
// WHAT is shown is unchanged: the same rows the Discord card prints
// (bot.py::_prop_stats), prop-aware, same precision (0 decimals on a
// percentage, 1 on a count). HOW it reads changed: a stat both players carry
// is one duel row with the better side lit where "better" is unambiguous
// (BETTER below); a stat only one carries is a tile under that player, with
// the projections themselves in green; style, archetype and hand are chips
// under the name. Prop mode only — a serve table under a match verdict is
// evidence for a question that verdict did not answer.
import { StyleSheet, Text, View } from 'react-native'
import { PlayerAvatar } from './Avatar'
import { Duel, DuelRow, Evidence, VsHead } from './charts'
import { F, T } from '@/theme'

type StatRow = Duel & { label: string; text: string }

const pct = (v: unknown) => (typeof v === 'number' ? `${v.toFixed(0)}%` : '—')
const num = (v: unknown) => (typeof v === 'number' ? v.toFixed(1) : '—')
const raw = (v: unknown) => (typeof v === 'number' && Number.isFinite(v) ? v : null)
const P = (label: string, v: unknown): StatRow => ({ label, text: pct(v), raw: raw(v), kind: 'pct' })
const N = (label: string, v: unknown): StatRow => ({ label, text: num(v), raw: raw(v), kind: 'num' })
const X = (label: string, text: string): StatRow => ({ label, text, raw: null, kind: 'text' })
// Over 35% earns the marker — the bot's threshold.
const TB = (r: unknown): StatRow => ({ ...P('Tiebreak rate', r), specialist: typeof r === 'number' && r > 35 })

// Which way is better, by row label. Unlisted rows (tiebreak rate, the
// per-match counts) stay neutral: drawn, never judged.
const BETTER: Record<string, number> = {
  '1st serve points won': 1, '2nd serve points won': 1, 'Win rate': 1, 'Service games held': 1,
  'Return games won': 1, 'Hold rate': 1, '1st serve in': 1, 'Return pts won vs 1st': 1,
  'Return pts won vs 2nd': 1, 'Break point conversion': 1, 'Double faults per match': -1,
}

export function statRows(prop: string, res: any, surface: string): [StatRow[], StatRow[]] {
  const ps = res?.player_stats || {}
  const os = res?.opponent_stats || {}
  const sfx = surface && surface !== 'All' ? ` (${surface})` : ''
  let p: StatRow[], o: StatRow[]
  switch (prop) {
    case 'Aces':
      p = [N(`Aces per match${sfx}`, ps.aces), P('1st serve in', ps.first_serve_pct),
           P('1st serve points won', ps.first_serve_pts_won)]
      o = [N(`Aces allowed per match${sfx}`, res?.opponent_ace_against),
           P('Return pts won vs 1st', os.return_first_serve_pts_won),
           N(`Own aces per match${sfx}`, os.aces)]
      break
    case 'Double Faults':
      p = [N('Double faults per match', ps.double_faults), P('2nd serve points won', ps.second_serve_pts_won),
           P('1st serve in', ps.first_serve_pct)]
      o = [P('Return pts won vs 2nd', os.return_second_serve_pts_won),
           N('Double faults per match', os.double_faults)]
      break
    case 'Break Points Won':
      p = [N('Break points created per match', res?.bp_generated_per_match),
           N('Created, quality-adjusted', res?.bp_generated_quality_adj),
           P('Break point conversion', res?.bp_blended_conv_pct ?? ps.bp_converted),
           P('Service games held', ps.service_games_won_pct),
           P('Return games won', ps.return_games_won_pct)]
      o = [N('Break points faced per match', res?.bp_blended_opp_faced),
           P('Service games held', os.service_games_won_pct),
           P('Hold rate', res?.opp_hold_rate_pct),
           X('Server quality', String(res?.opp_server_quality_tier || res?.opp_serve_tier || '—')),
           P('1st serve points won', os.first_serve_pts_won),
           P('2nd serve points won', os.second_serve_pts_won)]
      break
    case 'Break Points Saved':
      // Drivers of (games broken) × (save rate); serve-point splits and win
      // rate are deliberately absent, exactly as in the bot.
      p = [P('Service games held', ps.service_games_won_pct),
           P('Hold vs this opponent', res?.bps_effective_hold),
           P('Break points saved', res?.bps_save_rate ?? ps.bp_saved),
           N('Break points faced per match', ps.bp_faced_count),
           N('Projected break points faced', res?.bps_faced_proj)]
      o = [P('Return games won', os.return_games_won_pct),
           N('Break points created per match', os.return_bp_opportunities),
           P('Break point conversion', os.bp_converted),
           P('Service games held', os.service_games_won_pct)]
      break
    case 'Player Total Games Won':
      p = [P('Hold rate', res?.player_hold_rate), P('Break rate vs opponent', res?.player_break_rate)]
      o = [P('Hold rate', res?.opp_hold_rate_g), P('Win rate', os.win_rate)]
      break
    case 'Fantasy Score':
      // A composite shows what composes it: the per-match ace and double
      // fault projections the score is built from, then the rates under them.
      p = [N('Projected aces', res?.fs_ace_proj), N('Projected double faults', res?.fs_df_proj),
           N(`Aces per match${sfx}`, ps.aces), N('Double faults per match', ps.double_faults),
           P('1st serve in', ps.first_serve_pct), P('1st serve points won', ps.first_serve_pts_won),
           P('2nd serve points won', ps.second_serve_pts_won), P('Win rate', ps.win_rate)]
      o = [N(`Aces allowed per match${sfx}`, res?.opponent_ace_against),
           N('Double faults per match', os.double_faults),
           P('Return pts won vs 1st', os.return_first_serve_pts_won),
           P('Return pts won vs 2nd', os.return_second_serve_pts_won),
           P('1st serve points won', os.first_serve_pts_won),
           P('2nd serve points won', os.second_serve_pts_won), P('Win rate', os.win_rate)]
      break
    default:   // Total Games
      p = [P('1st serve points won', ps.first_serve_pts_won),
           P('2nd serve points won', ps.second_serve_pts_won), P('Win rate', ps.win_rate)]
      o = [P('1st serve points won', os.first_serve_pts_won),
           P('2nd serve points won', os.second_serve_pts_won), P('Win rate', os.win_rate)]
  }
  // Suppressed for Break Points Saved: reaching 6-6 is a match-length signal,
  // not a serve-pressure one.
  if (prop !== 'Break Points Saved') {
    if (res?.player_tiebreak_rate != null) p.push(TB(res.player_tiebreak_rate))
    if (res?.opponent_tiebreak_rate != null) o.push(TB(res.opponent_tiebreak_rate))
  }
  return [p, o]
}

const hand = (h: unknown) => {
  const u = String(h || '').toUpperCase()
  return u.startsWith('L') ? 'Left-handed' : u.startsWith('R') ? 'Right-handed' : null
}
// One line under the name (1.3): the serve profile, unless the archetype
// already starts with it ("All-Court" beside "All-Court Player"), the
// archetype, and the hand.
const chips = (serve: unknown, arch: unknown, hd: string | null) => {
  const a = arch ? String(arch) : ''
  const sv = serve ? String(serve) : ''
  return [sv && !a.toLowerCase().startsWith(sv.toLowerCase()) ? sv : '', a, hd || ''].filter(Boolean)
}

// One player's one-sided stats, in that player's own column under the
// matchup above. SIDE BY SIDE (website 2026-10-29, operator: "the formatting
// for players should be side by side and currently they're stacked"): two
// columns. 1.3: each a compact list — label, value — under the player's name
// in that player's colour, instead of a stack of tiles a screen tall.
function SideTiles({ name, rows, right }: { name: string; rows: StatRow[]; right?: boolean }) {
  return (
    <View style={s.col}>
      {rows.length ? (
        <>
          <Text style={[s.who, { color: right ? T.violetHi : T.green }]} numberOfLines={1}>{name}</Text>
          {rows.map(r => (
            <View key={r.label} style={s.line}>
              <Text style={s.lineK} numberOfLines={2}>{r.label}</Text>
              <Text style={[s.lineV, /^Projected/.test(r.label) && { color: T.cyan }]}>{r.text}</Text>
            </View>
          ))}
        </>
      ) : null}
    </View>
  )
}

export function ServeReturn({ prop, res, surface, playerName, opponentName }:
  { prop: string; res: any; surface: string; playerName: string; opponentName: string }) {
  const [pRows, oRows] = statRows(prop, res, surface)
  const oBy = new Map(oRows.map(r => [r.label, r]))
  const pBy = new Map(pRows.map(r => [r.label, r]))
  const duels = pRows.filter(r => oBy.has(r.label))
  const pOnly = pRows.filter(r => !oBy.has(r.label))
  const oOnly = oRows.filter(r => !pBy.has(r.label))
  return (
    <Evidence title="Serve & return">
      <VsHead
        left={{ name: playerName, avatar: <PlayerAvatar sport="tennis" name={playerName} size={32} ring={T.green} />,
                tags: chips(res?.player_serve_profile, res?.player_archetype, hand(res?.player_handedness)) }}
        right={{ name: opponentName, avatar: <PlayerAvatar sport="tennis" name={opponentName} size={32} ring={T.violet} />,
                 tags: chips(res?.opponent_serve_profile, res?.opponent_archetype, hand(res?.opponent_handedness)) }} />
      {pOnly.length || oOnly.length ? (
        <View style={[s.cols, { marginBottom: duels.length ? 14 : 0 }]}>
          <SideTiles name={playerName} rows={pOnly} />
          <SideTiles name={opponentName} rows={oOnly} right />
        </View>
      ) : null}
      {/* ONE COLUMN, names restated above: the left value is always the left
          player's and the right the right's (operator 2026-10-23, "this
          appears as if both numbers on the side of the line are for one
          player"). */}
      {duels.length ? (
        <View>
          <View style={s.names}>
            <Text style={[s.who, { maxWidth: '46%' }]} numberOfLines={1}>{playerName}</Text>
            <Text style={[s.who, { maxWidth: '46%', textAlign: 'right' }]} numberOfLines={1}>{opponentName}</Text>
          </View>
          {duels.map(r => (
            <DuelRow key={r.label} label={r.label} a={r} b={oBy.get(r.label)} dir={BETTER[r.label] || 0} />
          ))}
        </View>
      ) : null}
    </Evidence>
  )
}

const s = StyleSheet.create({
  who: { fontFamily: F.condBold, fontSize: 10.5, letterSpacing: 1.1, textTransform: 'uppercase', color: T.muted,
         marginBottom: 6 },
  cols: { flexDirection: 'row', gap: 16, alignItems: 'flex-start' },
  col: { flex: 1, minWidth: 0 },
  line: { flexDirection: 'row', alignItems: 'center', gap: 8, paddingVertical: 5,
          borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: T.glassLine },
  lineK: { flex: 1, fontFamily: F.body, fontSize: 11.5, lineHeight: 14, color: T.muted },
  lineV: { fontFamily: F.condHeavy, fontSize: 16, color: T.white, fontVariant: ['tabular-nums'] },
  names: { flexDirection: 'row', justifyContent: 'space-between', gap: 10, marginBottom: 2 },
})
