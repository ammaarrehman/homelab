# Rack Pi (v2)

**Status:** built and tested in a Debian Trixie arm64 container on the Mac. Not yet deployed to the Pi.

This folder rebuilds the rack Raspberry Pi 5 from a blank drive. The Pi runs 24/7 and does five jobs: DNS filtering with a local recursive resolver, a dashboard on the rack touchscreen, uptime and system monitoring, phone alerts, and nightly backups. Everything it needs is in this folder except the secrets, which stay on the Mac.

The previous two-Pi setup (keepalived HA DNS) is preserved at the [`v1` tag](https://github.com/ammaarrehman/homelab/tree/v1).

## Layout

```
rack/
  cloud-init/     first-boot settings (user, SSH key, hostname)
  ansible/        everything after first boot: packages, hardening, Docker, services, kiosk, backups
  compose/        the container stack, deployed to /opt/homelab/compose on the Pi
  backup/         nightly restic backup script
```

## What runs where

```
Google Wifi (192.168.86.1, DHCP pool .20 and up)
  |
TP-Link switch
  |
Rack Pi 5 "rack"  192.168.86.2 (below the DHCP pool)
  Host: Raspberry Pi OS Lite (Trixie), UFW, fail2ban, Tailscale, restic, watchdog
  Touchscreen: 7.84" 1280x400 HDMI, labwc + Chromium kiosk (user "kiosk") -> Glance /panel
  Docker:
    unbound       127.0.0.1:5335   recursive resolver, DNSSEC
    adguardhome   :53 LAN, :3000   filtering, upstream = Unbound
    glance        127.0.0.1:8080   dashboard
    uptime-kuma   127.0.0.1:3001   up/down checks
    beszel        127.0.0.1:8090   CPU, RAM, disk, temperature history
    dozzle        127.0.0.1:8082   container logs
    ntfy          127.0.0.1:8083   phone alerts
    diun          (no port)        tells me when a newer image version exists
```

Only DNS is reachable from the LAN. The web UIs listen on 127.0.0.1 and are published to the tailnet with `tailscale serve`, each on its own HTTPS port with a real certificate:

| Service | Tailnet address |
|---|---|
| Glance (full page) | `https://rack.<tailnet>.ts.net/rack` |
| AdGuard Home | `https://rack.<tailnet>.ts.net:3443` |
| Uptime Kuma | `https://rack.<tailnet>.ts.net:3001` |
| Beszel | `https://rack.<tailnet>.ts.net:8090` |
| Dozzle | `https://rack.<tailnet>.ts.net:8082` |
| ntfy | `https://rack.<tailnet>.ts.net:8083` |

## DNS path

```
device -> AdGuard (filtering) -> Unbound (recursive, DNSSEC) -> root servers
                              \-> Quad9 DoH only if Unbound stops answering
```

DNS is set per device, because I don't manage the router. Each device lists the Pi first and a public resolver second, so a Pi reboot doesn't take the device offline. The tradeoff: some operating systems send queries to the second resolver even when the first is up, and those queries skip filtering.

Tested in the container: `example.com` resolves through Unbound, `doubleclick.net` returns `0.0.0.0`, a DNSSEC-signed domain gets the `ad` flag, and `dnssec-failed.org` gets SERVFAIL.

## Build day

Needs: the Pi with an NVMe drive (or a microSD card to start), the 64GB USB flash drive for backups, and the Mac.

1. **Secrets (Mac).** `cp rack/ansible/secrets.example.yml rack/ansible/secrets.yml`, then fill it in. The file explains how to generate each value. `secrets.yml` is gitignored. Save `restic_password` somewhere safe too, because the backups can't be opened without it.
2. **Flash (hands).** Raspberry Pi Imager 2.0.6 or newer, Raspberry Pi OS Lite (64-bit). In the customization screen: hostname `rack`, user `ammaar`, SSH with public-key only, paste `~/.ssh/id_ed25519.pub`. See `cloud-init/user-data.example` for what this produces.
3. **Boot (hands).** Plug in Ethernet and power. Wait a minute, then from the Mac: `ssh ammaar@rack.local`.
4. **Collections (Mac, once).** `cd rack/ansible && ansible-galaxy collection install -r requirements.yml`
5. **Dry run, then apply (Mac).** `ansible-playbook site.yml --check --diff`, then `ansible-playbook site.yml`.
6. **Tailscale login (Pi, once).** `sudo tailscale up --ssh --hostname rack`, open the link, and approve the device. In the Tailscale admin console, turn on HTTPS certificates (DNS page). Put the `rack.<tailnet>.ts.net` name in `secrets.yml`, then re-run `ansible-playbook site.yml --tags tailscale,stack`.
7. **Static IP (Mac).** `ansible-playbook site.yml --tags network`. The session drops and reconnects on 192.168.86.2.
8. **Beszel agent.** Open Beszel, create the admin account, Add System with host `/beszel_socket/beszel.sock`, copy the key into `secrets.yml`, then `ansible-playbook site.yml --tags stack`.
9. **Backup drive (hands).** Label the USB flash drive `RACKBACKUP` and plug it into the Pi. Run `ansible-playbook site.yml --tags backup`, then on the Pi: `sudo rack-backup && sudo rack-backup restore-test`.
10. **Phone.** Install ntfy, add the server `https://rack.<tailnet>.ts.net:8083`, and subscribe to the topic. In Uptime Kuma, add monitors plus an ntfy notification pointing at `http://ntfy/<topic>`.
11. **Point devices at it.** For each device: DNS 1 = `192.168.86.2`, DNS 2 = `9.9.9.9`.

Running the playbook a second time should report `changed=0`. That's the check that the Pi matches the repo.

## Day to day

| Task | Command (from `rack/ansible` on the Mac) |
|---|---|
| Apply any change in this folder | `ansible-playbook site.yml` |
| Redeploy containers only | `ansible-playbook site.yml --tags stack` |
| Update an image (after a Diun alert) | Bump the tag in `compose/compose.yaml`, commit, `--tags stack` |
| Run a backup now | `ssh rack sudo rack-backup` |
| Prove a restore works | `ssh rack sudo rack-backup restore-test` |

## Design choices

- **Tailscale serve instead of a reverse proxy.** Tailscale only issues a certificate for the machine name, not for subdomains like `grafana.rack...`. Separate HTTPS ports on one name need no extra container. A reverse proxy with my own domain is a later project.
- **No web UI for Docker (Dockge, Portainer).** Changes made in a web UI on the Pi drift from Git. The repo is the only place the stack gets changed.
- **Pinned image tags plus Diun, no auto-updates.** Watchtower is archived, and auto-updating can break a service overnight. Diun sends an alert when a new version exists, and I update on purpose.
- **Two dashboard pages.** `/panel` is laid out for the 1280x400 rack screen with no scrolling. `/rack` is the full view, with the DNS graph and the container list, for a laptop or phone.
- **Kiosk runs as its own user.** The browser user has no sudo and isn't in the docker group, which would effectively make it root.
- **AdGuard and Unbound use host networking.** AdGuard sees real client IPs, and both talk over 127.0.0.1 exactly like the v1 bare-metal install.
- **Backups stop the database containers for a few seconds.** A copy of a SQLite file taken mid-write can be corrupt. DNS keeps running during the backup.
- **The Pi uses public DNS for itself.** It can still pull updates and images when AdGuard is down.

## Not done yet

- Deployed to the real Pi (everything above was tested in a container)
- Off-site copy of the backups
- Screenshots of the live touchscreen
