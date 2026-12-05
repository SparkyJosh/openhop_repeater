#!/usr/bin/env bash
# Daily A/B schedule for flood suppression on SparkyPi (run by flood-suppress-ab.timer).
#   Pacific dates Dec 4-16 2026, even: ON   (Dec 4, 6, 8, 10, 12, 14, 16)
#   Pacific dates Dec 5-17 2026, odd:  OFF  (Dec 5, 7, 9, 11, 13, 15, 17)
#   Dec 18 2026: OFF (end of test). Outside Dec 4-18: does nothing.
# Only switches (and restarts openHop) when the setting actually needs to change.
#   fs-schedule.sh --dry-run   shows what it would do, changes nothing
set -euo pipefail
SW=/usr/local/sbin/flood-suppress.sh
START=20261204
END=20261218

d=${FS_TODAY:-$(TZ=America/Los_Angeles date +%Y%m%d)}
if [ "$d" -lt "$START" ] || [ "$d" -gt "$END" ]; then
  echo "$d: outside test window, nothing to do"
  exit 0
fi
day=$((10#${d:6:2}))
if [ "$d" -eq "$END" ] || [ $((day % 2)) -eq 1 ]; then want=off; else want=on; fi

# Capture first: piping into grep -q under pipefail can fail on SIGPIPE.
st=$("$SW" status 2>&1) || true
case "$st" in
  *"ROUNDTRIP_OK flood_suppression={'enabled': True"*) cur=on ;;
  *"ROUNDTRIP_OK"*) cur=off ;;
  *) echo "$d: cannot read current setting:"; echo "$st"; exit 3 ;;
esac
echo "$d: want=$want current=$cur"
[ "${1:-}" = "--dry-run" ] && exit 0
if [ "$cur" = "$want" ]; then
  echo "already $want, no change"
  exit 0
fi
exec "$SW" "$want"
