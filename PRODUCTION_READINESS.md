# Production readiness review — 16 November 2026

Status: hardened development baseline. Not yet approved for public production.
No real `.env`, log contents, or existing index contents were inspected. Existing local changes were preserved. No emails, provider calls, or live NHS ingestion were performed.

## Changes implemented

- Administrative API key required for `/ingest`, `/share`, `/metrics`; missing configuration disables these endpoints. Send `X-Admin-Key` from trusted server-side tooling. Never put this key in a `VITE_` variable or browser bundle.
- CORS now uses an explicit configurable origin list. CORS is not authentication.
- HTTPS source allowlist defaults to two NHSBSA domains. Credentials in URLs, alternate ports, redirects and non-HTML are rejected. Responses are limited to 2 MB. HTTP proxy environment variables are ignored by the fetcher. Enforce an outbound firewall as another layer; configured DNS is still trusted.
- Strict ingestion: any failed/empty source aborts the run. Fetching and embedding happen before mutation. Replacement builds a separate Chroma collection, checks its count, then atomically publishes a local pointer. Failed staging retains the old index. Previous collections remain for rollback.
- `/live` is a lightweight liveness probe; `/ready` returns 503 when the index is empty; `/health` retains the frontend contract. Readiness does not warm the embedder or test external generation/SMTP.
- Structured HTTP request logs use generated request IDs and exclude bodies, query strings, credentials and client identifiers. Metrics cover request counts, latency, retrieval/generation duration, retrieved chunk counts, provider tokens and generation fallback. Correlation IDs are not distributed tracing.
- Retrieval applies `PENSION_MIN_SIMILARITY` (initial value 0.3, uncalibrated). Empty results trigger the existing abstention response. Similarity filtering cannot prove answer relevance or groundedness.
- Provider requests have bounded timeout/retries/output size. Empty generation falls back to extraction; failure metrics and token counts are recorded. Exact cost accounting still requires model pricing and deployment billing integration.
- Request sizes are constrained at schema level; validation errors omit submitted values; server errors omit internal detail. Gateways still need byte limits before JSON parsing.
- Public frontend ingestion controls removed. Public email sharing now opens the user's mail client. The server SMTP endpoint remains for trusted administration. Request timeouts produce a readable error.
- Backend regression tests, isolated real-Chroma persistence tests, frontend timeout regression, and GitHub Actions workflows added.

## Configure and verify

Use `deployment.env.example` as a reference without overwriting existing secrets. Generate a random admin key with at least 32 characters. Update the CORS list with the actual frontend origin. Keep the key in the deployment secret manager.

From the backend directory:

```sh
python -m pip install -r requirements-dev.txt
python -m pytest -q
python main.py ingest
python main.py serve
```

Ingestion now rejects redirects. If an article has moved, verify and configure its final allowed HTTPS URL. A full run fails rather than silently publishing a partial corpus.

Run one API process and one ingestion writer against the local persistent volume. The file pointer is local-process coordination, not a distributed transaction. Do not use multiple workers/replicas or concurrent CLI writers. If indexing via CLI while the API runs, restart the API to load the published pointer. For scale, move indexing to a worker with a distributed lock and use a managed vector database/version alias.

Back up the entire Chroma directory, including the `.active` pointer. Test restores. To roll back, stop the API and writers, restore a prior pointer and matching collection from a tested backup, then restart. Prior collections consume disk; prune them offline only after backup and rollback verification. Atomic pointer replacement is not a guarantee against disk/power failure; validate storage durability in deployment.

From the frontend directory:

```sh
npm ci
npm test
npm run build
```

## Evals without a judge model

`evals/seed.jsonl` contains seven **unreviewed seed cases**, derived from configured source titles plus unsupported queries. They are not validated ground truth. A domain expert should check current article contents and add paraphrases, ambiguous questions, outdated-document cases, adversarial excerpts and unsupported pension scenarios. Keep expected URLs, expected evidence passages, reviewer/date, corpus version and approved reference answers together. Hold out a test set before tuning retrieval.

```sh
python -m evals.run --live --k 4
python -m evals.run --predictions predictions.json --k 4
```

The live command uses the configured embedding model and local index; it does not call an answer model. First use may download the embedding model. Offline predictions are a JSON object mapping every dataset ID to ranked article URLs. The runner emits Recall@k, MRR@k and abstention accuracy, and exits nonzero below recall 0.8 or abstention 0.9 (initial targets, require approval/calibration). Retrieved chunks are deduplicated by URL for scoring; k is the retrieved-chunk budget. CI tests metric correctness; it does **not** establish retrieval quality on the seed dataset.

Next add reviewed evidence-level labels, citation correctness, claim support and completeness checks. Human review is the source of truth. An optional judge model can assist, with sampled human agreement checks; it must not label its own answers as ground truth.

## Monitoring operations

Scrape `/metrics` over a private network/TLS with `X-Admin-Key` set by the monitoring agent. Keep the key out of source control. Load `monitoring/alerts.yml` into Prometheus and configure an alert receiver; the file alone sends no notifications. Tune thresholds under representative traffic. Track no-result rates with the retrieved-chunk histogram and provider usage with token counters.

Reference documentation: [Prometheus histograms](https://prometheus.github.io/client_python/instrumenting/histogram/) and [FastAPI security](https://fastapi.tiangolo.com/tutorial/security/).

## Required before public launch

1. Put TLS, user authentication/authorization, request/concurrency limits and shared rate limits at the gateway. Apply separate admin and public policies. Protect or disable OpenAPI documentation where appropriate. Load-test embedding CPU/memory and establish capacity and latency targets.
2. Complete reviewed retrieval and answer evals on a versioned corpus. Calibrate the threshold and compare chunking, hybrid search and a reranker using held-out results. Do not add complexity until measured improvements justify it.
3. Add source freshness dates/content hashes and scheduled change detection, review pension-rule changes, and reject stale evidence where policy requires. Add an asynchronous ingestion worker and progress/failure reporting if updates outgrow synchronous requests.
4. Add OpenTelemetry spans/exporter for cross-service tracing and backend dashboards, with content/PII capture off by default. Configure retention, access controls and alert delivery. Correlate fallbacks, model/version, tokens and cost.
5. Resolve existing tracked bytecode and Chroma database files in Git; `.gitignore` does not untrack them. Check repository history for secrets using a secret scanner without printing values. Review existing local modifications before committing.
6. Generate and commit a resolved Python dependency lock with hashes and an SBOM, run Python/npm/container vulnerability scans, upgrade affected dependencies, and validate clean container builds. Current dependency bounds are not a reproducible lock. Frontend build success is not a security audit.
7. Exercise backup/restore, staged deployment/rollback and outage handling. Review data retention, privacy notices, personal-data handling and pension-domain suitability with responsible owners. Test prompt injection and citation support; a system prompt alone is not a grounding guarantee.

## Validation performed locally

19 backend tests passed, including real Chroma staged publish/reopen and failed-stage retention. 20 frontend tests passed. TypeScript/Vite production build passed. Tests use temporary stores and mocks; the existing corpus and external provider/SMTP integrations were not exercised. Docker builds, live retrieval quality, cloud monitoring, vulnerability scans and production load tests remain unverified.
