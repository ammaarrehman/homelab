# Handoff

Updated 2026-11-02 by Codex for the personal GitHub identity refresh.

## Done

- Root README distinguishes both Raspberry Pi 5 devices, retired v1, and the planned v2 rack/portable split.
- Architecture and project entry points mark v1 as historical. Final v1 AdGuard upstream is public DoH; installed Unbound is not described as the active upstream.
- No configuration, screenshot, or deployment changed. No live Pi audit was performed.
- Changes are isolated on `refresh/personal-identity`, based on `main`. The original `v2-rack` checkout and untracked build log are untouched.

## Next

- Publish only after the CLI identity is verified as `ammaarrehman`; see the external identity-refresh report for validation and publication status.
- Continue build day from `v2-rack` and verify real hardware before describing v2 as running or merging it into `main`.
- Reconcile this documentation commit when `v2-rack` is eventually merged.

## Open questions

- Current deployed state remains unverified. Do not infer deployment from Ansible or Compose files.
