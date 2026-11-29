# Homelab architecture

One 8 GB Raspberry Pi 5 runs Raspberry Pi OS Desktop on NVMe. It drives a 1280×400 HDMI touchscreen with USB touch. The second device is an independent 8 GB Raspberry Pi 5. It is powered off and has no role in rack operations or DNS recovery.

## DNS path

```text
Client configured to use the Pi
            |
   AdGuard Home on the LAN (UDP/TCP 53)
            |
   Unbound on loopback (port 5335)
            |
   Root, TLD and authoritative nameservers
```

AdGuard filters requests and forwards them to local Unbound. Unbound resolves recursively and validates DNSSEC with its root trust anchor. AdGuard starts after Unbound. A fresh query sent through AdGuard incremented Unbound’s query counter. A signed answer returned the authenticated-data flag, and invalid signatures returned SERVFAIL.

DNS is configured per device. The Pi has separate host-set Ethernet addresses for management and DNS. They overlap the router's reported DHCP pool. A duplicate-address probe only checks for a conflict at that moment. Clients using this resolver lose DNS when the Pi is offline.

## Management and recovery

OpenSSH and Tailscale support administration. The Pi runs the stock Wayland desktop and has Docker Engine, Compose and Buildx available. [Rack Panel](dashboard/) is served on loopback. A separate local timer aggregates SMART and DNS facts without sending raw query data to the browser. The earlier Homepage, HA services and monitoring stack are retired. The original microSD is stored offline for recovery.

The NVMe migration audit verified the boot and root mounts, the new kernel, persistent addresses, DNS and the touchscreen. It also restored missing manual pages from matching distribution archives. For a network problem, test the local resolver and then repeat the query from a client to distinguish service health from LAN reachability.
