import { createContext, useContext } from 'react'

// ── WHAT THE GATE DECIDED, FOR THE CHROME INSIDE THE APP (2026-10-21) ────────
// AuthGate knows whether the reader is a member; the headers inside the app do
// not. A visitor on the free look has no account, so the header shows the way
// to the free trial where a member sees the account button (operator: "when
// someone does not have an account, the account icon should be replaced with a
// 'free trial' button"). Outside a provider — a member, or the legacy password
// gate — nothing changes.
export const AccessContext = createContext({ member: true, previewLeft: null, startTrial: null, busy: false,
                                            features: [] })

export const useAccess = () => useContext(AccessContext)
