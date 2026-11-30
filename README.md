# Raspberry Pi homelab

A single Raspberry Pi 5 runs per-device DNS filtering and a local recursive resolver. I built this lab to practice Linux administration, understand DNS behavior, and verify changes on real hardware.

## Deployed

- [DNS filtering and validation](dns-filtering/) uses AdGuard Home and local Unbound. I verified the resolver chain from a LAN client over UDP and TCP.
- [Remote administration](remote-access/remote-access-README.md) uses Tailscale and OpenSSH.
- The Pi boots from NVMe and drives a 1280×400 touchscreen. [Rack Panel](dashboard/) is a loopback-only touchscreen dashboard with live host and DNS telemetry and an hour of in-memory history. Docker tooling is installed for future work.

The [architecture](ARCHITECTURE.md) explains the design and its limits.

## Earlier projects

| Project | What I tested |
| --- | --- |
| [High-availability DNS](ha-dns/) | Retired Keepalived deployment. Tested failover and failback after a DNS service failure. |
| [Uptime monitoring](uptime-monitoring/uptime-monitoring-README.md) | Retired Uptime Kuma deployment. Checked DNS, HTTP and connectivity. |
| [Metrics monitoring](monitoring-stack/monitoring-stack-README.md) | Retired Prometheus and Grafana deployment. Scraped host and container metrics. |
| [Homepage dashboard](homepage/) | Retired Docker dashboard with Chromium kiosk startup. |
| [AWS static-site lab](terraform-aws-static-site/terraform-aws-README.md) | Separate Terraform lab. Served a private S3 origin through CloudFront. |

The earlier Ansible and Compose rack proposal was tested in a container and was never deployed on the rack. The previous deployment files remain in Git history.
