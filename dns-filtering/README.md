# Per-device DNS filtering and recursive resolution

AdGuard Home serves filtered DNS for clients configured to use the rack Pi. It forwards to Unbound over loopback. Unbound follows DNS referrals and checks DNSSEC with the root trust anchor.

## Verify the resolver chain

On the Pi, use `dig @127.0.0.1 -p 5335 cloudflare.com A +dnssec` to reach Unbound directly. From a LAN client, set `DNS_ADDRESS` to the Pi’s DNS address and repeat the checks through AdGuard.

```sh
dig @"$DNS_ADDRESS" cloudflare.com A +dnssec
dig @"$DNS_ADDRESS" cloudflare.com A +dnssec +tcp
dig @"$DNS_ADDRESS" dnssec-failed.org A +dnssec
```

Expect the `ad` flag for the signed name and `SERVFAIL` for the invalid one. A successful query through each service independently does not establish forwarding. I checked the actual upstream and confirmed that an uncached AdGuard query reached Unbound.

The [earlier HA deployment](../ha-dns/) used public DNS-over-HTTPS in its final documented configuration. See [Architecture](../ARCHITECTURE.md) for the current layout.
