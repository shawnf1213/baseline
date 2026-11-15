#!/usr/bin/env bash
# ONE-COMMAND ROLLBACKS for the FREEZE_LOG 82 release (2026-11-03).
#
#     scripts/rollback.sh <change>        e.g.  scripts/rollback.sh slip-band-rule
#     scripts/rollback.sh list
#
# Each change ships behind an env switch. A rollback sets that switch on the
# service(s) that read it (railway variables --skip-deploys, so nothing restarts
# half-configured), then redeploys those services one at a time through
# scripts/deploy.sh (which still refuses the 14:30-15:30 ET window). Never run
# two of these at once.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BOT=(-p a98a6b90-31b0-4044-b729-cff66387ffe9 -s 40eec350-2998-4423-b6b8-6160ecb673ed -e production)
BE=(-p ac937057-cffe-4d0e-bee1-1546cdb054d1 -s fc24dfe5-5a75-455c-aad6-bf02b08a0860 -e production)

usage() {
  cat <<'EOF'
changes (what the rollback restores):
  nfl-v4            NFL boards back on v3 from v4 (NFL_LIVE_VERSION=2026.11.03-nfl-v3)              bot + backend
  nfl-v3            NFL boards back on v1 from v3, the fixed v2 (NFL_LIVE_VERSION=2026.10.25-nfl-v1)  bot + backend
  nfl-v2            NFL boards on the unfixed v2 (NFL_LIVE_VERSION=2026.10.26-nfl-v2) — not advised  bot + backend
  nfl-snap-grading  the old stat-table DNP rule (NFL_SNAP_GRADING=0)                    bot
  slip-band-rule    the old slips, every board play slip-eligible (SLIP_BAND_RULE=0)    bot
  nba-calibrated    NBA posts the framework confidence again (NBA_CONF_CALIBRATED=0)    bot + backend
  nba-role-flux     NBA role flux no longer scored as rotation risk (NBA_ROLE_FLUX=0)   bot + backend
  pp-shared-fetch   per-caller PrizePicks fetches, no cache/retry (PP_SHARED=0)         bot + backend
  pp-fixed-timers   45-minute NBA/NFL refreshes counted from start (PP_FIXED_TIMERS=0)  bot
  closing-lines     stop writing NBA/NFL closing lines (CLOSING_LINES=0)                bot
  tennis-bp-elastic WTA Break Points Won back on the assumed scale (BP_SCEN_ELASTIC=0)  backend
access (FREEZE_LOG 83, "remove all blocks"):
  role-removal      the sync removes the role from recent Stripe lapses (SUB_SYNC_REVOKE=1 + SUB_REVOKE_GRACE_DAYS=14)  bot + backend
  past-due-strict   a declined charge costs access at once (PAST_DUE_ACCESS=0)              backend
  role-fail-closed  a failed Discord lookup refuses the member (ROLE_LAST_KNOWN=0)          backend
EOF
}

setvar() {   # setvar <bot|backend> KEY=VALUE
  if [ "$1" = bot ]; then railway variables --set "$2" --skip-deploys "${BOT[@]}"
  else railway variables --set "$2" --skip-deploys "${BE[@]}"; fi
  echo "set $2 on $1"
}

change="${1:-}"
case "$change" in
  nfl-v2)           setvar bot NFL_LIVE_VERSION=2026.10.26-nfl-v2; setvar backend NFL_LIVE_VERSION=2026.10.26-nfl-v2; svcs="backend bot" ;;
  nfl-v4)           setvar bot NFL_LIVE_VERSION=2026.11.03-nfl-v3; setvar backend NFL_LIVE_VERSION=2026.11.03-nfl-v3; svcs="backend bot" ;;
  nba-role-flux)    setvar bot NBA_ROLE_FLUX=0; setvar backend NBA_ROLE_FLUX=0; svcs="backend bot" ;;
  nfl-v3)           setvar bot NFL_LIVE_VERSION=2026.10.25-nfl-v1; setvar backend NFL_LIVE_VERSION=2026.10.25-nfl-v1; svcs="backend bot" ;;
  nfl-snap-grading) setvar bot NFL_SNAP_GRADING=0; svcs="bot" ;;
  slip-band-rule)   setvar bot SLIP_BAND_RULE=0; svcs="bot" ;;
  nba-calibrated)   setvar bot NBA_CONF_CALIBRATED=0; setvar backend NBA_CONF_CALIBRATED=0; svcs="backend bot" ;;
  pp-shared-fetch)  setvar bot PP_SHARED=0; setvar backend PP_SHARED=0; svcs="backend bot" ;;
  pp-fixed-timers)  setvar bot PP_FIXED_TIMERS=0; svcs="bot" ;;
  closing-lines)    setvar bot CLOSING_LINES=0; svcs="bot" ;;
  tennis-bp-elastic) setvar backend BP_SCEN_ELASTIC=0; svcs="backend" ;;
  role-removal)     setvar bot SUB_SYNC_REVOKE=1; setvar backend SUB_REVOKE_GRACE_DAYS=14; svcs="backend bot" ;;
  past-due-strict)  setvar backend PAST_DUE_ACCESS=0; svcs="backend" ;;
  role-fail-closed) setvar backend ROLE_LAST_KNOWN=0; svcs="backend" ;;
  list|"")          usage; exit 0 ;;
  *)                echo "unknown change: $change"; usage; exit 2 ;;
esac
for s in $svcs; do
  echo "deploying $s ..."
  bash "$here/deploy.sh" "$s"
done
echo "rollback '$change' done — check the startup lines in the logs."
