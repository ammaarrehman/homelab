# Metrics monitoring with Prometheus and Grafana (retired)

I ran Prometheus, Grafana, node-exporter and cAdvisor in Docker. Prometheus scraped host and container metrics, and Grafana charted resource usage over time. Docker service names gave the scraper stable targets inside the Compose network. The [current rack deployment](../ARCHITECTURE.md) does not run this stack.
