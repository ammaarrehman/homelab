# Homelab

Networking and infrastructure projects built on two Raspberry Pi 5 devices, plus an AWS static-site lab provisioned with Terraform. Each project keeps its writeup, configuration examples, and screenshots.

## Status

**v1 was retired in September 2026.** Its DNS pair and monitoring writeups are historical, not a claim that those services are running today. The last documented state is offline during the rebuild; this refresh did not include a live hardware audit.

- **Hardware:** two Raspberry Pi 5 devices. The architecture notes preserve the capacities recorded for v1; current capacities were not reverified.
- **v2 rack build, in progress:** one always-on Pi managed with Ansible, with Compose services and backup/recovery tooling on the [`v2-rack` branch](https://github.com/ammaarrehman/homelab/tree/v2-rack/rack). Those files have not been merged into `main`; their presence does not establish deployment.
- **Second Pi, planned:** a portable security learning kit.

The [architecture notes](ARCHITECTURE.md) distinguish the v1 deployment from the rebuild. DNS was configured per device because I do not administer the household router.

## Projects

### [High Availability DNS](ha-dns/)
Historical v1: AdGuard Home on both Pis behind a keepalived floating IP. Service-aware health checks moved the IP when DNS stopped answering; failover and failback were tested in both directions. AdGuardHome-sync replicated configuration every 10 minutes.
**keepalived, VRRP, AdGuard Home, Docker**

### [Home Network DNS Filtering](dns-filtering/)
Where the lab started: per-device AdGuard Home filtering and experiments with Unbound. In the final documented v1 configuration, AdGuard forwarded to public DNS-over-HTTPS; installed Unbound was not the active upstream. The original recursive-resolution setup is historical.
**Raspberry Pi, Linux, AdGuard Home, DNS, Unbound**

### [Self-Hosted Uptime Monitoring](uptime-monitoring/uptime-monitoring-README.md)
Uptime Kuma in Docker tracked service availability and response health during v1. The dashboard screenshots record that deployment.
**Docker, Monitoring, Linux**

### [Remote Access with Tailscale](remote-access/remote-access-README.md)
Tailscale provided remote administration without opening inbound ports on the router. This writeup documents v1, not verified current remote access.
**Tailscale, WireGuard, Networking**

### [Metrics Monitoring with Prometheus and Grafana](monitoring-stack/monitoring-stack-README.md)
A v1 Docker Compose stack collected host and container metrics with Prometheus, node-exporter, and cAdvisor, and displayed them in Grafana.
**Docker Compose, Prometheus, Grafana**

### [Static Site on AWS with Terraform](terraform-aws-static-site/terraform-aws-README.md)
A private S3 bucket served over HTTPS through CloudFront with Origin Access Control. Terraform defines the infrastructure; deployment and teardown are documented. This is a separate cloud lab, not a currently verified live demo.
**Terraform, AWS, S3, CloudFront**

### [Homelab Dashboard with Homepage](homepage/)
Historical v1: a config-driven Docker dashboard for service links, status, and Pi system stats. The v2 dashboard is separate work on `v2-rack`.
**Docker, Homepage, YAML**

## Roadmap

- Finish and verify the rack Pi rebuild on real hardware before merging `v2-rack`.
- Record the deployed configuration and recovery checks after build day.
- Build out the portable Pi security learning kit.

## About

Built by Ammaar Rehman, a Howard Community College student admitted to the University of Maryland, College Park for Spring 2027, Information Systems at the Robert H. Smith School of Business. I use this lab to learn Linux, networking, and infrastructure by building and documenting them.
