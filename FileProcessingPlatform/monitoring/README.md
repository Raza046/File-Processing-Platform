# MFP monitoring add-on

1. Copy this folder to `./monitoring/` beside your existing docker-compose.yml.
2. Append `compose-services.yml` services after your existing `flower` service (do not add a second `services:`).
3. Add these names under your existing top-level `volumes:`: `grafana_data:`, `prometheus_data:`, `loki_data:`, `tempo_data:`, `pyroscope_data:`.
4. In `.env`, set `GRAFANA_ADMIN_PASSWORD` and `POSTGRES_EXPORTER_DSN`. Example DSN (adapt credentials/database name): `postgresql://monitor_user:password@db:5432/appdb?sslmode=disable`. Prefer a restricted monitoring role; URL-encode reserved characters.
5. Enable RabbitMQ Prometheus plugin: add `command: sh -c 'rabbitmq-plugins enable --offline rabbitmq_prometheus && rabbitmq-server'` to your existing `rabbitmq:` service. It exposes metrics internally on port 15692.
6. `docker compose config` then `docker compose up -d`.
7. Open http://localhost:3000, login with Grafana credentials, and check Connections > Data sources. In Prometheus, check http://localhost:9090/targets.
8. The blackbox target assumes your backend implements `/health/`; otherwise change/remove it.
9. Django metrics need django-prometheus setup and `/metrics`; traces need OpenTelemetry instrumentation and OTLP exporter; Pyroscope needs a Python profiling agent/SDK. Those are not activated by Compose alone.
10. Flower's `/metrics` endpoint requires a compatible Flower version/configuration; verify it in Prometheus targets.

SECURITY: This is a local single-host development baseline, not a hardened production deployment. Docker socket access for Alloy and privileged cAdvisor are sensitive. Use a socket proxy/appropriate isolation, restrict monitoring networks, add TLS/auth and retention/backups before deployment. Avoid committing passwords or LocalStack auth tokens.
