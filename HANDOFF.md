# Handoff

Last updated 2026-09-30 by Claude Code. For the next agent (Claude Code or Codex) with no memory of earlier sessions.

## Done

- `rack/` on branch `v2-rack`: the v2 rack Pi build (Ansible, Compose, backups, kiosk). Pushed, not merged to `main`. `main` is still v1 (tag `v1`).
- A second-opinion review (`ai-homelab-roadmap/planning/REVIEW.md`) was checked against the code and a Debian Trixie test container. Applied: static IP through an Ansible-owned netplan file, backup alerts that can't get lost, `restart: always`, a weekly restore test with SQLite integrity checks, `restic check --read-data-subset`, Tailscale `--accept-dns=false` and auto-update, no Docker socket for Glance, kiosk tap and pinch lockout, screen off after a night reboot, full upgrades only with `--tags upgrade`, AdGuard log retention of 7 days, optional Healthchecks.io pings, a console password in cloud-init, and `rack/RECOVERY.md` plus `rack/HARDWARE_CHECKS.md`.
- Tested in the container: two playbook runs (the second with `changed=0`), the network task (on the container's own IP), backup, restore test, failure alerts over ntfy, the restart policy, and a fail2ban ban.
- Not applied from the review, on purpose: fail2ban removal (it banned correctly in the test), the SSH `IdentitiesOnly` change (the Mac has one key), and `ansible-vault` (optional, Ammaar's call).

## Next

1. Build day needs the Pi powered on with a fresh microSD. Follow `rack/README.md`, then `rack/HARDWARE_CHECKS.md`.
2. After build day: merge `v2-rack` into `main`, then rewrite the root README and ARCHITECTURE.md for v2. Keep or redirect the portfolio links to `tree/main/ha-dns` and the other v1 paths.
3. Later: an off-site copy with B2 and `restic copy`, a timed rebuild (RECOVERY.md case 2), a socket proxy for Dozzle, Diun and the Beszel agent, and Ansible for the portable Pi.

## Open questions for Ammaar

- Public wording fix (2026-09-30): edits are drafted but uncommitted in `~/projects/ammaarrehman/README.md` and in the portfolio's `index.html` and `js/world.js`. Waiting for Ammaar's OK before committing and pushing. Commit only those files: both repos have unrelated uncommitted work, and `art/palette.json` must stay untouched. v1's AdGuard forwarded to public DoH, so never call v1 recursive.
