# High-availability DNS (retired)

The earlier deployment used two AdGuard Home hosts behind a floating DNS address. Keepalived lowered a node’s priority when its local DNS health check failed. I tested failover and failback. AdGuardHome-sync replicated filtering configuration.

The final documented upstream was public DNS-over-HTTPS. The earlier deployment files and test evidence remain in Git history. The second Pi is an independent 8 GB device, powered off and outside the [current deployment](../ARCHITECTURE.md).
