# Linked-document RAG implementation — 16 November 2026

## What changed

The API returns one answer, which can use up to two relevant supporting documents. It no longer restricts the answer to one article. Outgoing article links are stored with their destination, label and section and can bring an already-indexed supporting document into context even when it did not appear in the vector top-k. No new pages are fetched during a user question.

Ingestion now follows body links within approved NHSBSA domains and pension paths, subject to robots.txt, depth and page limits. Navigation menus are excluded. Defaults: one hop, up to 100 fetched pages, 0.2 seconds between page fetches. Configure `PENSION_CRAWL_MAX_DEPTH`, `PENSION_CRAWL_MAX_PAGES`, `PENSION_CRAWL_DELAY_SECONDS`. The official contribution-rate page is also an explicit required seed so its failure cannot silently produce a successful rebuild.

Headings, link destinations, content hashes and fetch timestamps are retained. HTML tables are extracted separately; each table chunk repeats its headers, caption and explicit effective date. A table can span several chunks but rows are not split. Metadata survives Chroma persistence. Existing records without metadata remain readable, but a full rebuild is needed for structural evidence selection.

The old question-specific string truncation is removed. Member questions exclude sections explicitly labelled employer contributions. Supporting documents and sections are selected using transparent keyword overlap plus vector candidates and link relationships; this is not a learned reranker or a full BM25/vector hybrid implementation.

## Contribution-table behavior

The member contribution table is selected from explicit dated table metadata. Current questions use the latest effective start date not after today among the available tables. Questions containing a year select the table effective by 1 April of that year; explicit ISO dates are also accepted. The response preserves all six official rows for the selected period. It does not establish an expiry date not given by the source, or certify that a later change has not occurred.

For an explicit pound-denominated annual pensionable-pay amount, code selects the matching inclusive band. It does not ask Ollama to calculate the rate. Monthly/weekly wording is not assumed annual. Missing or unrecognised formats produce no selected rate rather than a guess. Salary extraction is intentionally narrow: it is not a general payroll calculator, does not annualise practitioner earnings or distinguish several amounts in one question. Multi-year comparisons and fiscal-year phrasing need further handling before production use.

The model explains the surrounding rules; table rows are rendered directly from indexed source data. Numerical table values are withheld from the explanation prompt so the model cannot casually rewrite them. The browser and email body include the full dated table and source links. Numeric support checks remain a conservative safeguard rather than a proof of factual grounding. Tiny local models still need reviewed answer-quality evals.

Official source: https://www.nhsbsa.nhs.uk/member-hub/cost-being-scheme

## Coverage and operations

The completed rebuild indexed 79 pages and 544 chunks. All required seeds succeeded. The prior collection remains available under the existing staged-publication design. The server was restarted to load the published collection.

The latest ingestion report lives beside the Chroma directory as `ingestion-report.json`. It includes indexed, failed and skipped URLs, parent links, skip reasons and publication status. Required-source failure blocks publication and preserves the prior index. Optional discovered-page failures are visible in the report but do not block a usable rebuild.

`GET /coverage` returns the report with the same server-side `X-Admin-Key` required by `/metrics`. With no configured admin key these admin endpoints remain disabled. No admin key or real `.env` was changed for this work. `/metrics` now exposes `pension_ingestion_pages{status="indexed|failed|skipped"}`; scraping reloads the latest persisted report so a CLI ingestion is visible after the API restarts. These gauges reflect the latest attempt, not necessarily the currently published index if an attempt failed.

Normal development logs:

```sh
cd /Users/uhadmin/Documents/Codex/2026-11-16/i-x20/work/logs
tail -f backend.log
```

The crawl log is `linked-ingestion.log`; Ollama uses `ollama.log`. The application remains at http://127.0.0.1:5173/.

## Validation

Regression tests cover link discovery, canonicalisation, table boundaries and metadata, effective-date selection, salary-band boundaries, member/employer separation, report creation, protected endpoints, failed-source retention, and frontend table/email contents. Live checks cover current contribution rates, a £30,000 annual pensionable-pay example, historical 2025 rates and unrelated questions. See the accompanying live-test JSON for final results. No emails were sent.

## Remaining limits

- The crawl is bounded, not exhaustive. Skipped depth-limit URLs must be reviewed before expanding scope.
- PDF/Word/Excel targets are recorded as unsupported, not silently treated as indexed. Add dedicated document parsers and their extraction tests before claiming that coverage.
- Sitemap discovery, scheduled refresh, semantic change review, distributed crawl coordination, robust redirects and conditional HTTP requests are not implemented in this milestone.
- The index records fetch timestamps/content hashes but does not schedule freshness checks or enforce a per-topic stale-evidence policy.
- Corpus snapshots, full structured source archives and a reproducible corpus manifest should be added for a deployment-grade eval process.
- Retrieval fusion and learned reranking should be compared on reviewed held-out questions before being adopted; the existing metric-test suite is not a pension-domain quality certification.
- Ollama remains a locally hosted, single-generation-slot service. Concurrent model requests may fall back to source evidence. Production needs capacity/load tests and deliberate queuing policy.

These changes close the demonstrated linked-rate-page gap without claiming complete pension coverage or production approval.

## Final verification results

46 backend tests, 23 frontend tests and the production build passed. All four live checks passed for structured evidence (current 2026 table, £30,000 annual pensionable pay → 8.3%, historical 2025 table, and unrelated-question abstention). Current and salary examples used model generation in the final four-case run; the historical case fell back to source evidence. This is explicitly labelled in the UI. Exact table values and date selection remain available independently of model success.

The model-free baseline comparison on seven unreviewed seed questions found Recall@4 of 1.0 for semantic, IDF-weighted keyword overlap and URL-level RRF. MRR was 1.0 / 0.9 / 1.0 respectively; retrieval abstention accuracy was 0.5 for all three. These weak seed labels do not establish answer quality or production thresholds. No hybrid/reranker was adopted without a demonstrated improvement. See `retrieval-baseline-comparison.json`.

The salary selector now requires exactly one amount explicitly described as annual pensionable pay. It leaves ambiguous/net/monthly or multi-amount questions unmatched. Source numbers, dates and table rows are preserved; no automated email was sent.

Browser automation could not reconnect during the final UI verification. The frontend table and email contents were verified through component tests and the production build; live API calls verified the structured responses. Refresh the running app and submit your question again to test the updated page.
