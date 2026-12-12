# Pulse · Cloud engineering portfolio

## Project summary

Pulse helps a reviewer decide what to investigate when ecommerce revenue
drops. It combines a historical replay with a synthetic payment stream,
preserves review history and tests recovery when messages arrive twice.
The local application runs without a cloud account.

## Resume bullets

- Built a Python and SQLite payment pipeline that ingested 100,000 synthetic
  events and recognized 100,000 redeliveries without increasing the stored count.
- Reduced local p95 latency for repeated payment-window reads from 4.68 s
  to 36 ms at 16 concurrent clients by caching responses until a database change.
- Tested Pub/Sub delivery with temporary Google Cloud resources and verified
  duplicate handling, dead-letter forwarding, replay and cleanup.
- Automated Terraform mock plans, container scanning and a protected API
  rollback drill in GitHub Actions. Verified restoration of the original image.

Use the [benchmark conditions](../benchmarks/README.md) alongside performance
claims. A production rollout and sustained managed load test remain pending.

## Two-minute demo

| Time | Show | Explain |
| --- | --- | --- |
| 0–25 s | [Dashboard](media/dashboard.png) | Separate the observed USD gap from the simulated INR recovery scenario. |
| 25–55 s | [December 20 investigation](case-study.md) | Distinguish payment problems from missing instrumentation. |
| 55–80 s | [Review and measurement](api.md) | Show who can approve, how a duplicate decision is handled and why approval executes nothing. |
| 80–105 s | [Architecture](architecture.md) | Trace a redelivery through commit, acknowledgement and replay. |
| 105–120 s | [Release drill](runbooks/release.md) | Explain why a healthy but unprotected API failed promotion. |

A [short recorded walkthrough](media/pulse-demo.webm) covers the dashboard
portion. To re-record in a fresh checkout, build the sample, make Playwright
Core and its matching Chromium and FFmpeg binaries available, then run
`node scripts/record_demo.cjs`. This replaces the two media files.

## Interview questions

**What happens if the worker commits and then loses the acknowledgement?**

The broker may redeliver. The database key includes stream, tenant and ID.
Matching payloads count as duplicates and conflicting ones are rejected.
Publishing a dead letter can repeat independently of the database commit.

**Why did the latency improvement look so large?**

The benchmark repeatedly requested the same 1,229 windows. The server
avoided both aggregation and JSON encoding on cache hits. The cold request
still took 213 ms. Frequent writes could reduce the hit rate substantially.

**What would you change for separate customer organizations?**

Enforce tenant isolation in authorization and every data access path before
onboarding customers. Replace the single-host database when availability
or write concurrency requires it. Measure that replacement under mixed load.

**How would you decide whether Gemini adds value?**

Ask reviewers to label a held-out set, compare model and rules selections
blindly, and report agreement, unsupported choices, fallback rate, latency
and cost. The existing scripted scenarios test response handling only.
