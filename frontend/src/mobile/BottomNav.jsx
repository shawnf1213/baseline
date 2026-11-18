import { motion } from 'framer-motion'
import { T, SAFE_BOTTOM, useIsWide } from './theme'
import { useAccess } from '../components/access'

// PICKS IS FOR MEMBERS (operator 2026-11-17, FREEZE_LOG 100: "if the
// device/account is accessed without a subscription, the picks tab should not
// be visible"). The free look shows every tab but this one; the backend gives a
// preview no posted picks either way.
export const memberTabs = (tabs, member) => (member ? tabs : tabs.filter(t => t.key !== 'picks'))

export const TABS = [
  // The sidebar's six, in its order (2026-10-21). Search moved to the header.
  { key: 'board',    label: 'Props',    icon: 'board' },
  { key: 'project',  label: 'Project',  icon: 'project' },
  { key: 'picks',    label: 'Picks',    icon: 'picks' },
  { key: 'pl',       label: 'P/L',      icon: 'pl' },
  { key: 'research', label: 'Saved',    icon: 'bookmark' },
  { key: 'players',  label: 'Players',  icon: 'players' },
]

export function Icon({ name, active }) {
  const c = active ? T.green : T.muted2
  const p = { width: 23, height: 23, viewBox: '0 0 24 24', fill: 'none', stroke: c, strokeWidth: 2, strokeLinecap: 'round', strokeLinejoin: 'round' }
  switch (name) {
    case 'board': return (<svg {...p}><path d="M4 5h16M4 12h16M4 19h10" /></svg>)
    case 'project': return (<svg {...p}><path d="M4 19V5M4 19h16" /><path d="M8 15l3.5-4.5L15 13l4-5.5" /></svg>)
    case 'picks': return (<svg {...p}><path d="M9 11l2 2 4-4" /><path d="M5 4h14a1 1 0 0 1 1 1v15l-3-2-2 2-3-2-3 2-2-2-3 2V5a1 1 0 0 1 1-1z" /></svg>)
    case 'players': return (<svg {...p}><circle cx="9" cy="8" r="3.2" /><path d="M3.5 19a5.5 5.5 0 0 1 11 0" /><path d="M16 7.5a3 3 0 0 1 0 5.8M20.5 19a5 5 0 0 0-3.5-4.8" /></svg>)
    case 'search': return (<svg {...p}><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3" /></svg>)
    case 'bookmark': return (<svg {...p} fill={active ? T.green : 'none'}><path d="M6 3h12a1 1 0 0 1 1 1v17l-7-4-7 4V4a1 1 0 0 1 1-1z" /></svg>)
    case 'pl': return (<svg {...p}><circle cx="12" cy="12" r="9" /><path d="M15 9.3c-.5-.9-1.6-1.4-3-1.4-1.7 0-3 .9-3 2.1 0 2.9 6 1.5 6 4.4 0 1.2-1.3 2.1-3 2.1-1.5 0-2.6-.6-3.1-1.5M12 6.2v11.6" /></svg>)
    default: return null
  }
}

export default function BottomNav({ active, onChange }) {
  const wide = useIsWide()
  const { member } = useAccess()
  const tabs = memberTabs(TABS, member)

  // ── A BAR PINNED TO THE BOTTOM IS A PHONE IDIOM ────────────────────────────
  // On a large screen it either stretches absurdly or floats as a narrow strip
  // in the middle of nothing, and it puts navigation at the FURTHEST point from
  // where a mouse rests. Desktop gets a fixed left rail with labels beside the
  // icons, which is what the width is for.
  if (wide) {
    return (
      <nav style={{
        position: 'fixed', left: 0, top: 0, bottom: 0, width: 210, zIndex: 1000,
        background: 'rgba(7,7,7,0.70)',
        borderRight: `1px solid ${T.glassLine}`,
        backdropFilter: 'blur(8px)', WebkitBackdropFilter: 'blur(8px)',
        display: 'flex', flexDirection: 'column', gap: 4, padding: '18px 12px 20px',
      }}>
        {/* THE WORDMARK LIVES HERE ON DESKTOP. The rail is z-index 1000 and the
            header 50, so a header spanning the full width had its logo painted
            over by the rail — the top-left corner showed a dark smudge where
            BASELINE should be. In a sidebar layout the mark belongs at the top
            of the rail anyway, and the header now starts where the content
            does. */}
        <div style={{ padding: '4px 14px 22px' }}>
          <img src="/baseline-logo.png" alt="Baseline"
               style={{ height: 24, display: 'block' }} />
        </div>
        {tabs.map(t => {
          const on = active === t.key
          return (
            <button key={t.key} onClick={() => onChange(t.key)} style={{
              display: 'flex', alignItems: 'center', gap: 12, width: '100%',
              minHeight: 46, padding: '0 14px', borderRadius: 11, border: 'none',
              cursor: 'pointer', textAlign: 'left',
              background: on
                ? `linear-gradient(100deg, ${T.green}1F, ${T.green}08)`
                : 'transparent',
              boxShadow: on ? `inset 3px 0 0 ${T.green}` : 'none',
              transition: 'background 140ms ease',
            }}>
              <Icon name={t.icon} active={on} />
              <span style={{
                fontFamily: T.cond, fontWeight: 800, fontSize: 13, letterSpacing: 1.4,
                textTransform: 'uppercase', color: on ? T.green : T.muted2,
              }}>{t.label}</span>
            </button>
          )
        })}
      </nav>
    )
  }

  return (
    <nav style={{
      // Centred and capped so a desktop window gets a nav bar the width of
      // the content, not one stretched edge to edge across the screen.
      position: 'fixed', left: '50%', transform: 'translateX(-50%)',
      bottom: 0, zIndex: 1000, width: '100%', maxWidth: 640,
      background: 'rgba(7,7,7,0.94)', borderTop: `1px solid ${T.glassLine}`,
      paddingBottom: SAFE_BOTTOM,
      display: 'grid', gridTemplateColumns: `repeat(${tabs.length}, 1fr)`,
      backdropFilter: 'blur(8px)', WebkitBackdropFilter: 'blur(8px)',
    }}>
      {tabs.map(t => {
        const on = active === t.key
        return (
          <motion.button key={t.key} onClick={() => onChange(t.key)} whileTap={{ scale: 0.9 }} style={{
            position: 'relative',
            display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 4,
            minHeight: 58, padding: '8px 4px 10px', background: 'transparent', border: 'none',
            cursor: 'pointer', WebkitTapHighlightColor: 'transparent',
          }}>
            <Icon name={t.icon} active={on} />
            {/* Seven across a 375px phone is ~53px a tab, so the labels run a
                touch smaller and tighter than they did at six. */}
            <span style={{
              fontFamily: T.cond, fontWeight: 700, fontSize: 10, letterSpacing: 0.5,
              textTransform: 'uppercase', color: on ? T.green : T.muted2,
              whiteSpace: 'nowrap',
            }}>{t.label}</span>
          </motion.button>
        )
      })}
    </nav>
  )
}
