# Rack Panel

Rack Panel is a local status display for a Raspberry Pi with a 1280×400 touchscreen. It is designed to look like the front panel of a piece of rack hardware: dot-matrix readouts, monochrome, and four full-height soft keys on the right edge for the overview, resolver, machine and checks views. Swiping left or right also changes views. On a desktop browser every view is shown at once. The HTML, CSS, JavaScript and fonts are served from the Pi. There is no front-end build, CDN, account or externally hosted telemetry.

Healthy readings are drawn in plain white. Amber marks something degraded and red marks something offline. When a check fails, the artwork window shrinks and the problems take its place.

## Screenshots

Captured from the deployed panel. The artwork in the window is my own local choice and is not part of this repository.

![Overview on the 1280×400 touchscreen](screenshots/overview-1280x400.png)

| | |
| --- | --- |
| ![Resolver view](screenshots/resolver-1280x400.png) | ![Machine view](screenshots/machine-1280x400.png) |
| ![Checks view](screenshots/checks-1280x400.png) | ![Ambient mode](screenshots/ambient-1280x400.png) |

With the artwork disabled, the window is removed and the layout closes up:

![Overview without artwork](screenshots/no-artwork-1280x400.png)

On a desktop browser every view is open at once:

![Desktop layout at 1440×900](screenshots/desktop-1440x900.png)

## Why a custom panel

| Option | Fit for this rack |
| --- | --- |
| Custom panel | Python and static assets run on the Pi's ARM64 OS without an image registry or build step. The short layout, SMART reading, DNSSEC probes and stale-data behavior are tested together. I maintain the collectors and interface. |
| [Glance](https://github.com/glanceapp/glance/releases) | Maintained Go application with ARM64 releases and configurable columns and widgets. A good fit for feeds and status links. This panel would still need a custom telemetry adapter and layout work. |
| [Homepage](https://gethomepage.dev/installation/) | Maintained with official Docker and source installation paths, an AdGuard integration and flexible configuration. It is geared toward collections of service widgets. Combining its widget data with live Unbound validation and SMART needs additional integration. |
| [Dashy](https://docs.dashy.to/) | Supports service checks, theming and authentication. Its broad widget and app launcher surface adds features this screen does not use. |

## Views

| View | Contents |
| --- | --- |
| Overview | CPU, SoC temperature, memory and Ethernet with a one-hour dot-matrix history, plus a summary of the DNS path |
| Resolver | The path from clients through AdGuard Home and Unbound to the root servers, probe latency over the last hour, DNSSEC test results and query log counts |
| Machine | Line charts for CPU, temperature, memory and Ethernet, root filesystem use and NVMe health |
| Checks | Every health check with its state and reason |

## Telemetry

The dashboard reads CPU utilization and temperature, memory, uptime, root filesystem capacity and Ethernet counters. An Ethernet link and default route do not prove internet reachability. The Tailscale indicator reports the Pi's own backend and online state, not connectivity from a remote viewing device.

AdGuard and Unbound are probed directly for a signed answer and an intentionally invalid DNSSEC reply. Unbound's active forwarding, stub and authority configuration is checked separately. The numbers at the bottom of the resolver panel show requests and filtered results persisted to the AdGuard log during the last hour, excluding the dashboard's own loopback probes. Logs can be buffered, so the counts are not a live query counter. A plus sign indicates a partial window. Probe latency is measured locally.

A small root systemd timer reads NVMe SMART, resolver settings and a bounded part of the DNS log. It writes only aggregate metrics to a temporary runtime file. The web process runs as the dedicated `rack-panel` user and cannot read AdGuard's configuration or query log. It has no Docker socket access. It serves only known paths, does no request-driven sampling, and binds to IPv4 loopback. Neither piece is a dependency of DNS. An unavailable probe or stale sampler shows an explicit state.

### History

The web process keeps one hour of history in memory as ten-second buckets: average CPU, memory and Ethernet rates, peak SoC temperature and probe latency, and the worst resolver state. Nothing is written to disk, so a restart starts a new history. A bucket with no sample stays empty, and the charts leave that time blank instead of drawing across it. The probe latency is recorded only when a probe actually ran, every 15 seconds. The dot matrices show one column per minute. When a new minute starts, the columns slide one place to the left. Values are never animated or interpolated.

### Backup

Backup shows **Unconfigured** by default. After an independent backup job has been installed and a restore tested, it can write a readable JSON status file with `{"result":"success","at":1795990000}`, where `at` is the job's completion time in Unix seconds. Point `backup_file` in the local configuration at this file. The dashboard also accepts `failed` and marks success older than 36 hours stale.

## Artwork

The panel can show a personal image or animation in the window beside the readouts. The installer copies `dashboard/local/artwork.webp`, `.gif` or `.png` to `/var/lib/rack-panel/artwork` if one exists. The `dashboard/local/` folder is ignored by Git, so personal or copyrighted artwork stays on your machine and the Pi.

- To replace the artwork, copy a new GIF, WebP or PNG over `/var/lib/rack-panel/artwork`. The open panel picks up the new file within a few seconds.
- To disable it, set `"artwork": null` in `/etc/rack-panel/config.json` and restart `rack-panel.service`, or delete the file.
- The server accepts a file up to 8 MiB, reads its type from the file contents rather than its name, and serves it only at `/artwork`. If the file is missing or invalid, the window is hidden and the layout closes up.

Tapping the artwork or the clock opens ambient mode: the artwork, a large clock, the SoC temperature, the DNS probe time and the check count. Any tap returns. Set `"ambient_minutes"` to a number from 1 to 1440 to enter ambient mode after that many minutes without input. A failing check always returns the panel to the full view.

## Install on Raspberry Pi OS

This deployment expects Python 3, PyYAML, dig, smartctl, unbound-control, curl, systemd, and Chromium. Verify your local service paths against [config.example.json](config.example.json). Unbound's normal control socket must be accessible to the local collector. The example assumes AdGuard on local DNS port 53 and Unbound on loopback port 5335. The installer preserves existing local configuration.

```sh
sudo sh dashboard/install.sh
systemctl is-active rack-panel.service rack-panel-facts.timer
curl -fsS http://127.0.0.1:8743/api/metrics
```

The installer enables the dashboard and telemetry timer. Kiosk autostart is a separate step. From the graphical account on the Pi, load the supplied user unit and preview it:

```sh
systemctl --user daemon-reload
systemctl --user start rack-panel-kiosk.service
```

This unit expects Wayland on `wayland-0`. Chromium runs as the logged-in desktop user, with its sandbox and a dedicated browser profile. The kiosk does not use desktop D-Bus portals. This keeps Chromium under the user service for crash recovery. Close it with **Alt+F4** or run `systemctl --user stop rack-panel-kiosk.service` to return to the existing desktop.

After verifying the preview and the exit path, you can enable kiosk at graphical login:

```sh
install -d ~/.config/autostart
install -m 0644 /opt/rack-panel/rack-panel-kiosk.desktop ~/.config/autostart/
```

To restore the regular login behavior, remove that one launcher and stop the user service. To stop background telemetry as well, use `sudo systemctl disable --now rack-panel.service rack-panel-facts.timer`.

## View privately from a Mac

Use SSH local forwarding with your established key and trusted host key. Keep the Mac-side port the same because the dashboard validates the HTTP Host header.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8743:127.0.0.1:8743 "$PI_SSH_ALIAS"
```

Open `http://127.0.0.1:8743/` on the Mac. Direct LAN access is intentionally disabled. Tailscale can carry that SSH tunnel when the viewer has a working route and access permission. A tailnet HTTPS proxy would require a separate access policy and a deliberate change to Host-header handling. This deployment creates no proxy or public endpoint.

## Resource use

Measured on the Pi over two minutes after installation. The web process used 18.8 MiB PSS and 0.74% of one core, up from 17.5 MiB and 0.70% before the history and artwork were added. The Chromium kiosk used 496 MiB PSS and 6.6% of one core. About 4% of one core is the animated artwork: with the artwork removed the kiosk measured 2.3%. The previous design measured 0.96%. The kiosk memory after a fresh start is not directly comparable with a browser that has run for hours.

## Fonts

[Doto](https://github.com/oliverlalan/Doto) and [Martian Mono](https://github.com/evilmartians/mono) are included in `web/fonts/` under the SIL Open Font License. Their license files are next to them.

## Checks

Run `python3 -m unittest discover -s dashboard` from the repository root. The tests cover history buckets and gaps, artwork validation and replacement, the Host header check, the security headers and the known routes. On the Pi, verify both units, the loopback listener and the aggregate metric response. Check overview and details at 1280×400 and at a desktop viewport. To test rendered failure states without interrupting household DNS, substitute degraded or stale API responses at the browser test boundary.
