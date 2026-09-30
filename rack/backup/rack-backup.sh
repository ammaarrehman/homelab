#!/usr/bin/env bash
# Nightly backup of the rack Pi with restic. Installed to /usr/local/sbin/rack-backup
# by Ansible and run by rack-backup.timer. Settings come from /etc/restic/env.
#
# What gets backed up: /opt/homelab (compose files + all service data) and /etc.
# The OS and container images aren't backed up; Ansible rebuilds those.
#
#   sudo rack-backup                 # back up, prune, check part of the data
#   sudo rack-backup restore-test    # restore the latest snapshot and check the data in it

# -E so the ERR trap below also fires inside functions
set -Eeuo pipefail

# shellcheck source=/dev/null
source /etc/restic/env
export RESTIC_REPOSITORY RESTIC_PASSWORD

COMPOSE=(docker compose --project-directory "${COMPOSE_DIR}")
# Services that keep SQLite databases. Stopped for a few seconds so the copy is
# consistent. ntfy keeps running so a failure alert can still get out, and AdGuard
# and Unbound keep running, so DNS never drops.
DB_SERVICES=(uptime-kuma beszel diun)

notify() {  # title, tags, message
  curl -fsS -m 10 -H "Title: $1" -H "Tags: $2" -d "$3" \
    "${NTFY_URL}/${NTFY_TOPIC}" >/dev/null 2>&1 || true
}

# Optional check-in with Healthchecks.io, which emails me if the pings stop.
# "" = success, "/fail" = failure. Does nothing when HC_PING_URL is empty.
hc_ping() {
  [[ -n "${HC_PING_URL:-}" ]] || return 0
  curl -fsS -m 10 --retry 3 "${HC_PING_URL}$1" >/dev/null 2>&1 || true
}

fail() {
  trap - ERR
  "${COMPOSE[@]}" start "${DB_SERVICES[@]}" >/dev/null 2>&1 || true
  notify "rack backup FAILED" "warning" "$1"
  hc_ping /fail
  echo "ERROR: $1" >&2
  exit 1
}
# Anything that fails without its own handling still sends an alert
trap 'fail "unexpected error on line ${LINENO}"' ERR

restore_test() {
  local target base db
  target=$(mktemp -d /var/tmp/restore-test.XXXXXX)   # /tmp is in RAM on Trixie
  restic restore latest --target "$target" \
    --include /opt/homelab/compose --include /opt/homelab/data >/dev/null
  base="$target/opt/homelab"
  test -f "$base/compose/compose.yaml" || fail "restore test: compose.yaml missing"
  test -s "$base/data/adguardhome/conf/AdGuardHome.yaml" \
    || fail "restore test: AdGuard config missing or empty"
  for db in "$base/data/uptime-kuma/kuma.db" "$base/data/beszel/data.db"; do
    test -f "$db" || fail "restore test: ${db#"$target"} missing"
    [[ "$(sqlite3 "$db" 'PRAGMA integrity_check;')" == "ok" ]] \
      || fail "restore test: ${db#"$target"} failed integrity_check"
  done
  rm -rf "$target"
  notify "rack restore test ok" "white_check_mark" "Config present, databases pass integrity_check."
  echo "Restore test passed."
}

mountpoint -q "${BACKUP_MOUNT}" || fail "Backup drive is not mounted at ${BACKUP_MOUNT}."

if [[ "${1:-}" == "restore-test" ]]; then
  restore_test
  exit 0
fi

# First run: create the repository. Checks for the file, not `restic cat config`,
# so a wrong password is reported as an error instead of looking like a new repo.
[[ -f "${RESTIC_REPOSITORY}/config" ]] || restic init

"${COMPOSE[@]}" stop "${DB_SERVICES[@]}"
trap '"${COMPOSE[@]}" start "${DB_SERVICES[@]}" >/dev/null 2>&1 || true' EXIT

# Left out: AdGuard's query log and downloaded filter lists (large, rebuilt on their
# own) and ntfy's message cache (live SQLite, and only holds recent pushes).
restic backup --tag rack --exclude-caches \
  --exclude '/opt/homelab/data/adguardhome/work/data/querylog.json*' \
  --exclude '/opt/homelab/data/adguardhome/work/data/filters' \
  --exclude '/opt/homelab/data/ntfy/cache.db*' \
  /opt/homelab /etc \
  || fail "restic backup exited with an error."

"${COMPOSE[@]}" start "${DB_SERVICES[@]}"
trap - EXIT

# Keep 7 daily, 4 weekly, 6 monthly snapshots
restic forget --prune --keep-daily 7 --keep-weekly 4 --keep-monthly 6 \
  || fail "restic forget/prune failed."
# Plain `restic check` only checks the structure. Also re-read one seventh of the
# stored data each night (slice = day of the week), so all of it is read every week.
restic check --read-data-subset="$(date +%u)/7" \
  || fail "restic check found a problem with the repository."

latest=$(restic snapshots --latest 1 --json | jq -r '.[-1].short_id')
size=$(du -sh "${RESTIC_REPOSITORY}" | cut -f1)
notify "rack backup ok" "floppy_disk" "Snapshot ${latest}. Repository size ${size}."
hc_ping ""
