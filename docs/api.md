# Pulse HTTP API

Use the [setup instructions](../README.md) to start a fresh demo at
`http://127.0.0.1:8765`. The protected overlay uses HTTP Basic with the
account name and generated token over HTTPS or a private tunnel. Keep
credentials out of URLs. The demo bypasses role checks.

| Method and path | Protected access | Successful result |
| --- | --- | --- |
| GET /health | Public | 200 with status ok. Process liveness only. |
| GET / | Viewer, reviewer | 200 HTML dashboard |
| GET /api/session | Viewer, reviewer | 200 account name and role |
| GET /api/windows | Viewer, reviewer | 200 array of UTC payment aggregates by tenant, region, currency and stream |
| GET /api/reviews | Viewer, reviewer | 200 decisions and outcomes for this incident snapshot, in insertion order |
| POST /api/reviews | Reviewer | 201 saved decision with timestamp, authentication flag, metric and delta |
| POST /api/events | Producer | 200 counts for inserted, duplicates and rejected. Inspect the counts even on success. |

Writes require exactly `Content-Type: application/json` and `X-Pulse: local`
with a body of 1 to 65,536 bytes. The latter header is a request convention.
Only protected mode authenticates callers. Unknown fields are rejected.

## Submit a synthetic event

```json
{
  "schema_version": "1.0",
  "event_id": "8d773e76-8a81-4635-834c-00fae56a26d9",
  "event_type": "payment_failed",
  "timestamp": "2026-01-05T10:00:00Z",
  "tenant_id": "demo-shop",
  "customer_id": "synthetic-customer",
  "session_id": "synthetic-session",
  "channel": "web",
  "region": "IN",
  "currency": "INR",
  "amount_minor": 12500
}
```

An identical resend increments duplicates. Changing the amount under the
same tenant and event ID produces a rejection. See the [event contract](../src/pulse/common/events.py)
for the allowed fields. Ingestion requires explicit schema version, ID,
timezone-aware timestamp, uppercase currency and integer minor units.

## Review the December 20 incident

Use a fresh demo or sign in as the reviewer named alex. These examples write
persistent decisions. Submit the first body once and retain the exact action.

```json
{
  "id": "PULSE-HIST-20201220",
  "reviewer": "alex",
  "action": "Investigate payment form errors.",
  "note": "Compare form errors against checkout tracking.",
  "state": "Approved"
}
```

Use Rejected instead to close the incident without measurement. Only an
approved action can receive one Measured entry. The numbers below illustrate
the contract with synthetic values. They are not observed business outcomes.

```json
{
  "id": "PULSE-HIST-20201220",
  "reviewer": "alex",
  "action": "Investigate payment form errors.",
  "note": "Illustrative ratios from equal-length observation windows.",
  "state": "Measured",
  "before": 0.16,
  "after": 0.20
}
```

Both numbers must be finite and nonnegative. Delta is after minus before.
Use the same metric and comparable observation periods. No action executes.

## Failure handling

| Status | Caller response |
| --- | --- |
| 400 | Check body size, headers, fields, incident ID and allowed action. |
| 401 | Supply valid credentials. |
| 403 | Check the account role and reviewer name. |
| 404 | Check the route and method in demo mode. Protected mode denies unlisted routes. |
| 409 | Reload history. A decision exists or the transition is invalid. |
| 429 | Respect Retry-After. Protected mode limits accounts to 120 requests and failed logins to 20 per peer per minute. |
| 503 | Storage is busy. Wait for Retry-After and read history before resubmitting a review. |
