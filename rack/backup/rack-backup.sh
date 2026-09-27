#!/usr/bin/env bash
# Nightly backup of the rack Pi with restic. Installed to /usr/local/sbin/rack-backup
# by Ansible and run by rack-backup.timer. Settings come from /etc/restic/env.
#
# What gets backed up: /opt/homelab (compose files + all service data) and /etc.
# The OS and container images aren't backed up; Ansible rebuilds those.
#
# Restore test:  sudo rack-backup restore-test

set -euo pipefail

# shellcheck source=/dev/null
source /etc/restic/env
export RESTIC_REPOSITORY RESTIC_PASSWORD

COMPOSE=(docker compose --project-directory "${COMPOSE_DIR}")
# Services that keep SQLite databases. Stopped for a few seconds so the copy is
# consistent. AdGuard and Unbound keep running, so DNS never drops.
DB_SERVICES=(uptime-kuma beszel ntfy diun)

notify() {  # title, tags, message
  curl -fsS -m 10 -H "Title: $1" -H "Tags: $2" -d "$3" \
    "${NTFY_URL}/${NTFY_TOPIC}" >/dev/null 2>&1 || true
}

fail() {
  notify "rack backup FAILED" "warning" "$1"
  echo "ERROR: $1" >&2
  exit 1
}

restore_test() {
  local target
  target=$(mktemp -d /tmp/restore-test.XXXXXX)
  restic restore latest --target "$target" --include /opt/homelab/compose
  echo "Restored into $target:"
  find "$target" -maxdepth 4 | head -20
  test -f "$target/opt/homelab/compose/compose.yaml" || fail "restore test: compose.yaml missing"
  echo "Restore test passed. Clean up with: rm -rf $target"
}

mountpoint -q "${BACKUP_MOUNT}" || fail "Backup drive is not mounted at ${BACKUP_MOUNT}."

if [[ "${1:-}" == "restore-test" ]]; then
  restore_test
  exit 0
fi

# First run: create the repository
restic cat config >/dev/null 2>&1 || restic init

"${COMPOSE[@]}" stop "${DB_SERVICES[@]}"
trap '"${COMPOSE[@]}" start "${DB_SERVICES[@]}" >/dev/null 2>&1 || true' EXIT

restic backup --tag rack --exclude-caches /opt/homelab /etc \
  || fail "restic backup exited with an error."

"${COMPOSE[@]}" start "${DB_SERVICES[@]}"
trap - EXIT

# Keep 7 daily, 4 weekly, 6 monthly snapshots
restic forget --prune --keep-daily 7 --keep-weekly 4 --keep-monthly 6 \
  || fail "restic forget/prune failed."
restic check || fail "restic check found a problem with the repository."

latest=$(restic snapshots latest --json | jq -r '.[0].short_id')
size=$(du -sh "${RESTIC_REPOSITORY}" | cut -f1)
notify "rack backup ok" "floppy_disk" "Snapshot ${latest}. Repository size ${size}."
