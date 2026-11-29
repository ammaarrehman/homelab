# Remote administration with Tailscale

Tailscale runs on the rack Pi and supplies a private tailnet address. OpenSSH handles shell logins. I used WireGuard-based connectivity through Tailscale to administer the Pi without configuring router port forwarding. A live test needs a client connected to the tailnet; ordinary LAN SSH is a separate access path.

Unbound is bound to loopback. See [Architecture](../ARCHITECTURE.md) for how the resolver and management services fit together.
