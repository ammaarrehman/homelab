# Homelab agent instructions

- Read [Architecture](ARCHITECTURE.md) for the deployed design. Re-audit the live rack before applying a plan.
- Ask before rebooting or interrupting DNS. Preserve working management access and a recovery path before making changes.
- The second Pi is powered off and independent. Do not contact or configure it as part of rack maintenance.
- Keep credentials, real network addresses, private notes, query logs and infrastructure state outside the public tree. Explain changes and how they were tested.
- Describe DNS as per-device. Keep deployed, retired and planned work distinct. Use plain language and avoid em dashes.
- Publish only authorized changes over HTTPS. Do not force-push. Keep earlier projects in Git history.
- At a session handoff, review Git status and preserve unfinished work. Keep local maintenance notes in the ignored `HANDOFF.md`.
