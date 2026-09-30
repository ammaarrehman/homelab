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
RECOVERY.md       what to do when the network or the boot drive fails
HARDWARE_CHECKS.md  build-day checks that a container can't do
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

From the LAN, only DNS (53), SSH (22, key only) and mDNS (5353) are reachable. The web UIs listen on 127.0.0.1 and are published to the tailnet with `tailscale serve`, each on its own HTTPS port with a real certificate:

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

DNS is set per device, because I don't manage the router. Each device lists the Pi first and AdGuard's public DNS (`94.140.14.14`) second, so a Pi reboot doesn't take the device offline. Some operating systems send queries to the second server even when the first is up. AdGuard's public servers block ads and trackers too, so those queries still get basic filtering, though not my own rules or local recursion.

Tested in the container: `example.com` resolves through Unbound, `doubleclick.net` returns `0.0.0.0`, a DNSSEC-signed domain gets the `ad` flag, and `dnssec-failed.org` gets SERVFAIL.

## Build day

Needs: the Pi with an NVMe drive (or a microSD card to start), the 64GB USB flash drive for backups, and the Mac.

1. **Secrets (Mac).** `cp rack/ansible/secrets.example.yml rack/ansible/secrets.yml`, then fill it in. The file explains how to generate each value. `secrets.yml` is gitignored. Save `restic_password` somewhere safe too, because the backups can't be opened without it.
2. **Flash (hands).** Raspberry Pi Imager 2.0.6 or newer, Raspberry Pi OS Lite (64-bit). In the customization screen: hostname `rack`, user `ammaar`, a password (only for a keyboard plugged into the Pi; SSH stays key-only), SSH with public-key only, paste `~/.ssh/id_ed25519.pub`. See `cloud-init/user-data.example` for what this produces.
3. **Boot (hands).** Plug in Ethernet, the screen and a keyboard, then power. Wait a minute, then from the Mac: `ssh ammaar@rack.local`. Run the "Before the network change" part of [HARDWARE_CHECKS.md](HARDWARE_CHECKS.md).
4. **Collections (Mac, once).** `cd rack/ansible && ansible-galaxy collection install -r requirements.yml`
5. **Dry run, then apply (Mac).** `ansible-playbook site.yml --check --diff`, then `ansible-playbook site.yml --tags all,upgrade` (the first run also upgrades every package).
6. **Tailscale login (Pi, once).** `sudo tailscale up --ssh --hostname rack --accept-dns=false`, open the link, and approve the device. In the admin console's Machines list, open the menu for rack and choose **Disable key expiry**, because otherwise the Pi drops off the tailnet after 180 days. Turn on HTTPS certificates (DNS page). Put the `rack.<tailnet>.ts.net` name in `secrets.yml`, then re-run `ansible-playbook site.yml --tags tailscale,stack`.
7. **Static IP (Mac, keyboard on the Pi).** Check you can log in at the Pi's keyboard first (Ctrl+Alt+F2). Then `ansible-playbook site.yml --tags network`. The session drops and reconnects on 192.168.86.2. Reboot twice and check the address stays (see [RECOVERY.md](RECOVERY.md) if it doesn't come back).
8. **Beszel agent.** Open Beszel, create the admin account, Add System with host `/beszel_socket/beszel.sock`, copy the key into `secrets.yml`, then `ansible-playbook site.yml --tags stack`.
9. **Backup drive (hands).** Plug the USB flash drive into the Pi and format it there as ext4 (this erases it). Run `lsblk -o NAME,SIZE,MODEL,LABEL`, find the 64GB drive, and confirm the device name before going on. Then `sudo mkfs.ext4 -L RACKBACKUP /dev/sdX1`, with sdX1 replaced by that name. Run `ansible-playbook site.yml --tags backup`, then on the Pi: `sudo rack-backup && sudo rack-backup restore-test`. Uptime Kuma has to be set up (step 10, choosing SQLite) before the restore test can pass.
10. **Phone.** Install ntfy, add the server `https://rack.<tailnet>.ts.net:8083`, and subscribe to the topic. Open Uptime Kuma, choose SQLite in its setup screen, then add monitors plus an ntfy notification pointing at `http://ntfy/<topic>`.
11. **Outside check (optional).** Make two checks on Healthchecks.io (free), `rack-backup` and `rack-heartbeat`, with email alerts. Put their ping URLs in `secrets.yml` and run `--tags backup`. That way something off the Pi notices when the Pi itself is down.
12. **Point devices at it.** For each device: DNS 1 = `192.168.86.2`, DNS 2 = `94.140.14.14`.
13. **Finish** the rest of [HARDWARE_CHECKS.md](HARDWARE_CHECKS.md).

Running the playbook a second time should report `changed=0`. That's the check that the Pi matches the repo.

## Day to day

| Task | Command (from `rack/ansible` on the Mac) |
|---|---|
| Apply any change in this folder | `ansible-playbook site.yml` |
| Redeploy containers only | `ansible-playbook site.yml --tags stack` |
| Update an image (after a Diun alert) | Bump the tag in `compose/compose.yaml`, commit, `--tags stack` |
| Upgrade everything, including Docker (monthly) | `ansible-playbook site.yml --tags upgrade` |
| Run a backup now | `ssh rack sudo rack-backup` |
| Prove a restore works | `ssh rack sudo rack-backup restore-test` |

## Design choices

- **Tailscale serve instead of a reverse proxy.** Tailscale only issues a certificate for the machine name, not for subdomains like `grafana.rack...`. Separate HTTPS ports on one name need no extra container. A reverse proxy with my own domain is a later project.
- **No web UI for Docker (Dockge, Portainer).** Changes made in a web UI on the Pi drift from Git. The repo is the only place the stack gets changed.
- **Pinned image tags plus Diun, no auto-updates.** Watchtower is archived, and auto-updating can break a service overnight. Diun sends an alert when a new version exists, and I update on purpose.
- **Two dashboard pages.** `/panel` is laid out for the 1280x400 rack screen with no scrolling. `/rack` is the full view, with the DNS graph and the container list, for a laptop or phone.
- **Kiosk runs as its own user.** The browser user has no sudo and isn't in the docker group, which would effectively make it root.
- **AdGuard and Unbound use host networking.** AdGuard sees real client IPs, and both talk over 127.0.0.1 exactly like the v1 bare-metal install.
- **Backups stop the database containers for a few seconds.** A copy of a SQLite file taken mid-write can be corrupt. DNS and ntfy keep running, so a failure alert still gets out. Containers use `restart: always`, so one stopped by the backup still comes back if the Pi reboots mid-backup.
- **Backups prove themselves.** Each night `restic check` re-reads a seventh of the stored data, and every Sunday a restore test restores the data and runs SQLite's integrity check on the databases.
- **The dashboard has no Docker socket.** Anything holding the socket, even read-only, can control the host. Dozzle, Diun and the Beszel agent still need it; putting a read-only socket proxy in front of them is a later project.
- **The Pi uses public DNS for itself.** It can still pull updates and images when AdGuard is down.

## Not done yet

- Deployed to the real Pi (everything above was tested in a container)
- Off-site copy of the backups (Backblaze B2 with `restic copy`; the first 10GB is free)
- A timed rebuild from scratch (RECOVERY.md, case 2) on a spare microSD card
- Screenshots of the live touchscreen
