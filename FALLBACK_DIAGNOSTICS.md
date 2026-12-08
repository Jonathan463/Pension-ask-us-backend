# Fallback diagnostics update — 17 November 2026

The previous generic “temporarily unavailable” banner is replaced with reason-specific messages. The API includes `fallback_reason` alongside `generation_mode`. Successful model replies return a null reason. Older backends or unknown future reasons receive a neutral message, rather than an incorrect claim that the model is offline.

Reasons distinguish model busy, unreachable, missing model, timeout, provider errors, empty/incomplete/malformed responses, unsupported numbers/dates, rejected answer scope, missing displayed tables and unexpected internal errors. Model generation fallbacks continue to return source evidence. Structured rate tables, deterministic rate selection, supporting citations and email sharing remain available independently of model generation.

Backend fallback events are JSON with `event`, `provider`, `reason`, `request_id`, exception class and duration. Numeric validation events include the quantity kind, not the rejected value. Incomplete responses include an allowlisted finish reason. No question text, generated answer, exception message, credentials or rejected financial figures are logged by these events. The request ID matches the HTTP `X-Request-ID` header.

To watch locally:

```sh
cd /Users/uhadmin/Documents/Codex/2026-11-16/i-x20/work/logs
tail -f backend.log
```

Look for new JSON events containing `"event": "generation_fallback"` and `"reason"`. Earlier log entries remain in their old format; their causes cannot be retrospectively distinguished.

The existing total fallback counter is retained. New Prometheus series:

```promql
sum by (provider, reason) (increase(pension_generation_fallback_reason_total[1h]))
```

Counters record fallback events at the model or response-contract stage, not necessarily distinct failed HTTP requests. Keep request IDs in logs, not metric labels. The existing admin-key requirement for `/metrics` is unchanged.

## Numeric comparison

The validator now compares typed values using Decimal/date canonicalisation. It accepts equivalent currency grouping/decimal formatting, percent/per-cent spelling, ISO versus UK textual/slash dates, Unicode spacing, and basic spelled-out duration values. It ignores list enumeration markers and does not use digits inside URLs as evidence. It preserves signs and distinguishes currencies, percentages and durations.

Examples that now agree: £30,000.00 versus £30000; 8.30 per cent versus 8.3%; 1 April 2026 versus 2026-04-01; six months versus 6 months.

It still rejects changed figures/dates, partial numeric substring matches, adding a percentage unit to an unrelated number, changing months to years, malformed numeric formats and unsupported negative values. It does not infer currency from a bare number, round rates, convert durations or derive pension entitlement. User-supplied amounts may be restated, but a percentage merely suggested in the question cannot prove a contribution rate.

Numerical presence is not proof of complete claim support: this validator does not establish whether the model attached a supported number to the correct person, threshold or rule. The structured contribution-table selection remains deterministic, and member/employer scope checks are retained. Broader language-level groundedness needs reviewed domain evals. This update does not guarantee every valid numeric paraphrase will be accepted.

## Verification

126 backend tests, 48 frontend tests and the TypeScript/Vite build passed. Coverage includes failure classification, request-ID correlation, content-free logs, metrics, numeric-format equivalence, incorrect rates/units/dates, per-request state isolation, table preservation and email disclosure.

A live Ollama contribution question returned `generation_mode=model`, `fallback_reason=null`, two sources and one dated table. The backend is ready with 544 indexed chunks. Refresh http://127.0.0.1:5173/ and ask again; existing displayed answers are not regenerated automatically.
