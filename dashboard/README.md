# Rack Panel

Rack Panel is a local status display for a Raspberry Pi with a 1280×400 screen. It has an overview and a touch-accessible detail view. The HTML, CSS and JavaScript are served locally. There is no front-end build, CDN, account or externally hosted telemetry.

## Why a custom panel

| Option | Fit for this rack |
| --- | --- |
| Custom panel | Python and static assets run on the Pi's ARM64 OS without an image registry or build step. The short layout, SMART reading, DNSSEC probes and stale-data behavior are tested together. I maintain the collectors and interface. |
| [Glance](https://github.com/glanceapp/glance/releases) | Maintained Go application with ARM64 releases and configurable columns and widgets. A good fit for feeds and status links. This panel would still need a custom telemetry adapter and layout work. |
| [Homepage](https://gethomepage.dev/installation/) | Maintained with official Docker and source installation paths, an AdGuard integration and flexible configuration. It is geared toward collections of service widgets. Combining its widget data with live Unbound validation and SMART needs additional integration. |
| [Dashy](https://docs.dashy.to/) | Supports service checks, theming and authentication. Its broad widget and app launcher surface adds features this screen does not use. |

## Telemetry

The dashboard reads CPU utilization and temperature, memory, uptime, root filesystem capacity and Ethernet counters. An Ethernet link and default route do not prove internet reachability. The Tailscale indicator reports the Pi's own backend and online state, not connectivity from a remote viewing device.

AdGuard and Unbound are probed directly for a signed answer and an intentionally invalid DNSSEC reply. Unbound's active forwarding, stub and authority configuration is checked separately. The numbers at the bottom of the resolver panel show requests and filtered results persisted to the AdGuard log during the last hour, excluding the dashboard's own loopback probes. Logs can be buffered, so the counts are not a live query counter. A plus sign indicates a partial window. Probe latency is measured locally.

A small root systemd timer reads NVMe SMART, resolver settings and a bounded part of the DNS log. It writes only aggregate metrics to a temporary runtime file. The web process runs as the dedicated `rack-panel` user and cannot read AdGuard's configuration or query log. It has no Docker socket access. It serves only known paths, does no request-driven sampling, and binds to IPv4 loopback. Neither piece is a dependency of DNS. An unavailable probe or stale sampler shows an explicit state.

Backup shows **Unconfigured** by default. After an independent backup job has been installed and a restore tested, it can write a readable JSON status file with `{"result":"success","at":1795990000}`, where `at` is the job's completion time in Unix seconds. Point `backup_file` in the local configuration at this file. The dashboard also accepts `failed` and marks success older than 36 hours stale.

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

## Checks

Run `python3 -m unittest discover -s dashboard` from the repository root. On the Pi, verify both units, the loopback listener and the aggregate metric response. Check overview and details at 1280×400 and at a desktop viewport. To test rendered failure states without interrupting household DNS, substitute degraded or stale API responses at the browser test boundary.
