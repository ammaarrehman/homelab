# Build-day checks

Everything in this folder was tested in a Debian Trixie container on the Mac. These are the things a container can't test. Go in order; anything that fails is a stop.

## Before the network change

- [ ] `cloud-init status --wait` ends with `done`.
- [ ] Keyboard console works: Ctrl+Alt+F2, log in as `ammaar`. Check again once the dashboard is running on tty1.
- [ ] `ip -br link` shows the wired interface is `eth0` (otherwise change `lan_iface` in `group_vars/homelab.yml`).
- [ ] Nothing else has .2: `sudo arping -D -c 3 -I eth0 192.168.86.2` gets no reply. A ping sweep misses devices that ignore ping.

## Network and DNS

- [ ] After `--tags network`, reboot twice. The Pi stays on .2 and `/etc/netplan/60-rack-lan.yaml` isn't empty.
- [ ] From the Mac: `dig @192.168.86.2 example.com` answers, `dig @192.168.86.2 doubleclick.net` gives `0.0.0.0`, and `dig @192.168.86.2 dnssec-failed.org` gives SERVFAIL.
- [ ] AdGuard's query log shows the upstream as `127.0.0.1:5335`, not Quad9.
- [ ] `cat /etc/resolv.conf` on the Pi shows Quad9, not `100.100.100.100`.
- [ ] On each device: Mac `scutil --dns | grep nameserver`, Windows `ipconfig /all`. Only the Pi and `94.140.14.14` appear, with no IPv6 DNS server from the router.
- [ ] `docker stop rack-adguardhome-1`, then check a device still resolves through its second server. Start it again.

## Screen and kiosk

- [ ] The screen shows `/panel` with nothing cut off. If it's sideways (400x1280), it needs a `wlr-randr` rotation in the labwc autostart.
- [ ] Tap all four corners: touch lands where you tap. Tapping a service does nothing, and pinching doesn't zoom.
- [ ] `ls /run/user/$(id -u kiosk)/` shows `wayland-0`, or the night schedule does nothing.
- [ ] `wlopm --off '*'` (as kiosk) turns the backlight fully off, not a lit "No signal" screen.
- [ ] `sudo pkill -x chromium`: the dashboard is back within about 5 seconds.
- [ ] Beszel's CPU graph with the ghost animation running: no core pinned busy.

## Power and heat

- [ ] Which power supply? Without the official 5V/5A supply, the Pi 5 limits all USB devices together to 600mA, which has to cover the screen and the flash drive.
- [ ] With the screen on and a backup running: `vcgencmd get_throttled` stays `throttled=0x0`, and `dmesg | grep -i -e over-current -e undervolt` is empty.
- [ ] Measure the draw at the wall (USB-C meter or smart plug) and put the real number in the README.
- [ ] In the closed rack under load, `vcgencmd measure_temp` stays under about 70°C.

## Watchdog and reboots

- [ ] `ls /dev/watchdog*` exists and `systemctl show -p RuntimeWatchdogUSec` shows 14s.
- [ ] `sudo reboot`: note how long until DNS answers. All containers come back `Up`, the kiosk returns, and every `tailscale serve` URL loads with a valid certificate (the first load on each port can be slow).
- [ ] Dozzle, Beszel's container stats and Diun (`docker logs rack-diun-1`) all show data. Docker 29 dropped old API versions and broke some tools.

## Backups and alerts

- [ ] `lsblk -f` shows ext4 labeled `RACKBACKUP`, and it's mounted after a reboot.
- [ ] `sudo rack-backup` sends an "ok" push. With the drive unplugged, it sends a "FAILED" push.
- [ ] `sudo rack-backup restore-test` passes. `systemctl list-timers | grep rack` shows the backup and restore-test timers.
- [ ] Tailscale key expiry is disabled for rack (admin console, Machines, the menu for rack, **Disable key expiry**), and the Machines page shows "Expiry disabled". Otherwise the Pi drops off the tailnet after 180 days.
- [ ] The phone gets a test push: `curl -d test http://127.0.0.1:8083/<topic>` on the Pi.
- [ ] fail2ban: from a second LAN device, fail an SSH login 6 times, then `sudo fail2ban-client status sshd` shows a ban. (It worked in the container test; a real device is the proof.) `sudo fail2ban-client unban --all` afterwards.

## Optional: off-site copy

- [ ] Backblaze B2 (first 10GB free): make a bucket and an application key limited to it. Then on the Pi, with `B2_ACCOUNT_ID` and `B2_ACCOUNT_KEY` set, `restic -r b2:<bucket>:rack init --from-repo /mnt/backup/restic --copy-chunker-params`, followed by `restic -r b2:<bucket>:rack copy --from-repo /mnt/backup/restic`. Check the syntax against the restic docs first. Restore one file from B2 to prove it works. Automating the weekly copy with a timer is a later step.
