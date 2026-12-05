#!/usr/bin/env bash
# SparkyPi A/B switch for openHop flood suppression (repeater.flood_suppression).
#
#   sudo ./flood-suppress.sh status   # show setting, check config round-trips cleanly
#   sudo ./flood-suppress.sh on       # enable, restart openHop, log to notes.txt
#   sudo ./flood-suppress.sh off      # disable, restart openHop, log to notes.txt
#
# The config is never printed. Before any change the script checks that loading
# and re-saving the config (the same way openHop's own config manager saves it)
# reproduces the file byte-for-byte; if not, it stops without writing anything.
# Every change keeps a timestamped copy next to the config (same owner/mode).
set -euo pipefail

CFG=/etc/openhop_repeater/config.yaml
PY=/opt/openhop_repeater/venv/bin/python
SVC=openhop-repeater
NOTES=/home/rak/repeater-metrics/notes.txt
MIN_COPIES=2
MIN_SNR_DB=5.0

action=${1:-status}
case "$action" in on|off|status) ;; *) echo "usage: $0 on|off|status" >&2; exit 2;; esac
[ "$(id -u)" -eq 0 ] || { echo "run with sudo" >&2; exit 1; }
[ -f "$CFG" ] || { echo "missing $CFG" >&2; exit 1; }

edit() {  # $1 = check | on | off ; prints a one-line result, never config content
"$PY" -I - "$CFG" "$1" "$MIN_COPIES" "$MIN_SNR_DB" <<'PYEOF'
import os, sys, tempfile, yaml
path, mode, min_copies, min_snr = sys.argv[1], sys.argv[2], int(sys.argv[3]), float(sys.argv[4])

def dump(cfg):
    return yaml.safe_dump(cfg, default_flow_style=False, indent=2, width=1000000,
                          sort_keys=False, allow_unicode=True)

raw = open(path, encoding="utf-8").read()
try:
    cfg = yaml.safe_load(raw)
except yaml.YAMLError as e:
    mark = getattr(e, "problem_mark", None)
    print(f"YAML_ERROR at line {mark.line + 1 if mark else '?'} (not writing)")
    sys.exit(3)
if dump(cfg) != raw:
    a, b = raw.splitlines(), dump(cfg).splitlines()
    n = sum(1 for x, y in zip(a, b) if x != y) + abs(len(a) - len(b))
    print(f"ROUNDTRIP_MISMATCH lines={n} (not writing; config is not in openHop's saved format)")
    sys.exit(3)
fs = (cfg.get("repeater") or {}).get("flood_suppression")
if mode == "check":
    print(f"ROUNDTRIP_OK flood_suppression={fs!r}")
    sys.exit(0)
rep = cfg.setdefault("repeater", {})
cur = rep.get("flood_suppression") if isinstance(rep.get("flood_suppression"), dict) else {}
cur = dict(cur)
cur["enabled"] = mode == "on"
cur.setdefault("min_copies", min_copies)
cur.setdefault("min_snr_db", min_snr)
cur.setdefault("protect_first_hop", True)
rep["flood_suppression"] = cur
st = os.stat(path)
d = os.path.dirname(os.path.realpath(path))
with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=d, prefix=".config-", delete=False) as f:
    tmp = f.name
    f.write(dump(cfg))
    f.flush()
    os.fchown(f.fileno(), st.st_uid, st.st_gid)
    os.fchmod(f.fileno(), st.st_mode & 0o7777)
    os.fsync(f.fileno())
os.replace(tmp, os.path.realpath(path))
print(f"WROTE flood_suppression={cur!r}")
PYEOF
}

if [ "$action" = status ]; then
  edit check
  systemctl is-active "$SVC" || true
  since=$(systemctl show -p ActiveEnterTimestamp --value "$SVC")
  echo "since start ($since): suppressed=$(journalctl -u "$SVC" --since "$since" --no-pager 2>/dev/null | grep -c 'Flood suppressed' || true)"
  exit 0
fi

edit check >/dev/null || { edit check; exit 3; }
stamp=$(date -u +%Y%m%dT%H%M%SZ)
cp -p "$CFG" "$CFG.pre-fs-$stamp"
edit "$action"
systemctl restart "$SVC"
sleep 20
state=$(systemctl is-active "$SVC" || true)
echo "service: $state"
if [ "$state" != active ]; then
  echo "openHop did not come back; restoring previous config" >&2
  cp -p "$CFG.pre-fs-$stamp" "$CFG"
  systemctl restart "$SVC"
  exit 4
fi
label=$( [ "$action" = on ] && echo "ON (min_copies=$MIN_COPIES min_snr_db=$MIN_SNR_DB protect_first_hop)" || echo "OFF" )
if [ -f "$NOTES" ]; then
  echo "$(date -u +%Y-%m-%dT%H:%M:%S+00:00) flood_suppression $label" >> "$NOTES"
  tail -1 "$NOTES"
else
  echo "note: $NOTES not found, nothing logged" >&2
fi
echo "config backup: $CFG.pre-fs-$stamp"
