# Recovery

What to do when the rack Pi breaks. Both cases need a keyboard plugged into the Pi, and the password set in Imager (step 2 of the build day). That password works only at the keyboard, not over SSH.

To get a console: press Ctrl+Alt+F2 and log in as `ammaar`. Ctrl+Alt+F1 goes back to the dashboard.

## 1. The network didn't come back

Symptoms: after `--tags network` or a reboot, `ssh rack.local` and `ssh 192.168.86.2` both time out, and the dashboard may show errors.

At the Pi's console:

```bash
ip -br addr show eth0          # what address does it have, if any?
ls -l /etc/netplan/            # 60-rack-lan.yaml should be there and not 0 bytes
sudo netplan generate          # prints any error in the netplan files
```

If `60-rack-lan.yaml` is empty or broken, rerun the playbook once the Pi has any address. To go back to how the Pi was before the static IP (DHCP from the router):

```bash
sudo cp /root/netplan-backup/*.yaml /etc/netplan/
sudo rm /etc/netplan/60-rack-lan.yaml
sudo netplan apply
```

Then find its DHCP address (`ip -br addr`) and SSH in from the Mac. There's an open Raspberry Pi bug where netplan files written by NetworkManager end up empty ([trixie-feedback #99](https://github.com/raspberrypi/trixie-feedback/issues/99)). That's why the address lives in a file Ansible owns, and why LAN settings should never be changed with `nmcli`.

## 2. The boot drive died (or a fresh start)

The OS and container images aren't in the backups; Ansible rebuilds them. The backups hold `/opt/homelab` (service data) and `/etc`.

1. Flash a new card or drive and do build-day steps 1 to 7 from [README.md](README.md). Use the same `secrets.yml`, since it holds the restic password.
2. Plug in the backup drive, then run `ansible-playbook site.yml --tags backup`.
3. On the Pi, stop the stack and restore the service data over the empty one:

   ```bash
   cd /opt/homelab/compose && sudo docker compose down
   sudo bash -c 'set -a; source /etc/restic/env; restic snapshots'
   sudo bash -c 'set -a; source /etc/restic/env; restic restore latest --target / --include /opt/homelab/data'
   ```

4. From the Mac: `ansible-playbook site.yml --tags stack`. AdGuard, Uptime Kuma, Beszel and ntfy come back with their old settings and history.
5. Check: `sudo rack-backup restore-test`, and the dashboard shows the services up.

Time this once on a spare microSD card, and write the time here:

| Date | From blank card to DNS answering | Notes |
|---|---|---|
| (not done yet) | | |
