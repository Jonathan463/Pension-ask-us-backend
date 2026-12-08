# Connect Pension Ask Us to Grafana Cloud

## Current state

Alloy v1.22.0 is installed in this chat workspace. A native collector configuration and an importable application dashboard are prepared in the backend's `monitoring/grafana-cloud` directory. The configuration passed Alloy validation. A local-only receiver test confirmed metric delivery and log filtering: two allowed application events were delivered and two raw/unknown events were dropped. No Grafana Cloud account was created, no Cloud token is configured, and no telemetry has been sent to Grafana Cloud.

The local API, frontend and Ollama are running. The authenticated metrics endpoint now works using a privately generated local admin key. The key is stored in `monitoring/grafana-cloud/local-settings.json` with owner-only permissions and is ignored by Git. The real backend `.env` was not modified. Keep the private profile out of screenshots, source control and shared archives.

## 1. Create your account

Open https://grafana.com/auth/sign-up/create-user and create a Grafana Cloud account. Choose the free plan and create your stack. Record its browser URL, such as `https://your-stack.grafana.net`. You can share that browser URL in chat; do not share a write token.

Grafana Cloud free-tier limits and retention apply. Check usage after connecting. Do not activate a paid subscription unless you intend to pay for it.

## 2. Get connection details from your Cloud stack

In the Cloud Portal/Connections onboarding, find the details for sending Prometheus metrics and Loki logs. Copy:

- Metrics remote-write URL, ending in `/api/prom/push`.
- Metrics instance/user ID.
- Logs push URL, ending in `/loki/api/v1/push`.
- Logs instance/user ID (this may differ from the metrics ID).
- A Cloud Access Policy token restricted to your stack, with `metrics:write` and `logs:write`. Dashboard administration access is not needed for the collector.

Use the send-data connection details, not the Grafana browser URL as a write endpoint. This helper supports the standard HTTPS `*.grafana.net` write endpoints. If Cloud supplies a different official endpoint, review the validator before changing its host restrictions.

## 3. Enter the connection privately in Terminal

```sh
cd /Users/uhadmin/PycharmProjects/pension-ask-us
.venv/bin/python monitoring/grafana-cloud/cloud.py configure
```

The helper prompts for the public endpoints and IDs, then asks for the token without echoing it. It stores them in the owner-only, Git-ignored local profile. It does not execute the file as shell code and does not send anything during configuration. Do not paste the token into chat, a shell command or a tracked `.env.example`.

Validate the configuration:

```sh
.venv/bin/python monitoring/grafana-cloud/cloud.py validate
```

## 4. Start the collector

```sh
.venv/bin/python monitoring/grafana-cloud/cloud.py run
```

Leave this Terminal running. Logs print to that terminal; the local Alloy interface is http://127.0.0.1:12345. Tokens are passed through the process environment, not command-line arguments. Collector state/checkpoints are stored in the ignored `.alloy-data` directory. The service will not survive a reboot until an OS service is configured.

The collector scrapes metrics every 30 seconds, probes API liveness/readiness, the frontend root and the Ollama version endpoint, and forwards approved application JSON logs. It pushes outbound to Cloud; Cloud does not need direct network access to your laptop. Do not expose admin or Ollama ports publicly.

The log pipeline starts at the end of the file on a fresh state; it does not backfill the old log history. After starting it, refresh the frontend and ask a question to generate fresh events. Only `http_request` and `generation_fallback` JSON events are forwarded. Raw debug lines, exception traces and unknown events are filtered out. Questions, generated answers and rejected numerical values are not captured by these application event formats. Request IDs remain log fields, not high-cardinality stream labels.

## 5. Import the dashboard

In your Grafana Cloud stack, use Dashboards → New/Import and upload `dashboard.json` from `monitoring/grafana-cloud`, or the supplied `pension-grafana-dashboard.json` output. Choose your stack's Prometheus metrics data source and Loki logs data source when prompted. Keep Environment set to `local`.

The dashboard includes:

- API liveness and index readiness; frontend and Ollama HTTP availability.
- Metrics scrape availability, indexed chunks and indexed/failed pages.
- Question traffic, 5xx ratio, p95 answer latency and RAG stage latency.
- Fallback events by provider/reason, retrieval misses and token throughput.
- Ingestion coverage and searchable HTTP/fallback logs.

Allow a few scrape intervals. Rate panels need at least two samples and some question traffic. Token panels need completed model replies. Empty panels do not prove the application is healthy; check the scrape and probe panels first. Request-ID filtering on the dashboard narrows the log panels.

Useful Explore checks:

```promql
up{service="pension-ask-us",environment="local",job="pension-api"}
```

```promql
probe_success{service="pension-ask-us",environment="local"}
```

```logql
{service="pension-ask-us",environment="local"}
```

## Troubleshooting

- Scrape fails with 401: backend and collector keys differ.
- Scrape fails with 503: the backend was started without an admin key. Use the launcher below.
- Cloud writes return 401/403: check the correct instance IDs and write-token scopes.
- No logs: verify the private profile's `PENSION_BACKEND_LOG_PATH`, file read access and new JSON events after collector start.
- No new data when the laptop sleeps: local Alloy has stopped reporting. Configure a Cloud no-data/collector-absence alert if required; local probes do not provide an independent external monitor of the laptop itself.

Backend startup with the matching private metrics key, after stopping any existing backend:

```sh
cd /Users/uhadmin/PycharmProjects/pension-ask-us
PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 .venv/bin/python -u monitoring/grafana-cloud/cloud.py backend
```

The backend launcher does not require Cloud credentials. It uses the existing project configuration plus the private admin key. Starting `main.py serve` directly without the same key will disable authenticated metric collection again.

HTTP probes check endpoints only. Ollama version availability does not prove the model can generate a correct answer; frontend HTTP 200 does not prove browser JavaScript works; readiness checks index availability. This setup does not add distributed traces, browser error telemetry or a ground-truth quality evaluator.

For production, install Alloy on the backend host, change target/log paths, set `PENSION_ENVIRONMENT=production` and use a unique stable instance name. Keep secrets in that host's secret store. The current helper is for a native local collector; container deployments need reachable service addresses and suitable log collection.

## Alerts

The dashboard import does not create notification contacts or alert rules. In Grafana Alerting, configure a contact point and rules for API readiness down, failed metrics scrape, high error ratio and fallback spikes. Choose explicit no-data behavior so a stopped collector does not look healthy. Existing backend `monitoring/alerts.yml` is a starting rule reference, not an activated Cloud notification setup.

## Verification performed

Alloy static configuration validation passed. Local transport test: metrics POST received, two permitted application events sent, two raw/unknown lines dropped. Authenticated local `/metrics` returned HTTP 200 and `pension_indexed_chunks 544`. Histogram buckets now extend to 120 seconds so local inference latency is not capped at the old 10-second bucket boundary. Backend regression suite and private-profile tests passed. Dashboard JSON is structurally valid but cannot be imported/verified in your Cloud account until you create the stack.

Official references:

- https://grafana.com/docs/grafana-cloud/
- https://grafana.com/docs/grafana-cloud/send-data/metrics/metrics-prometheus/
- https://grafana.com/docs/alloy/latest/reference/components/prometheus/prometheus.exporter.blackbox/
- https://grafana.com/docs/alloy/latest/reference/components/loki/loki.process/
