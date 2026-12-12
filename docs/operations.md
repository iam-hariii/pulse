# Pulse operating guide

After building, open Pulse.html to explore the prepared sample without installing anything.
Use the local server for persistent incident decisions and refreshed payment windows.

## Run from a fresh checkout in Windows PowerShell

    py -3.11 -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -e ".[dev,ai]"
    .\.venv\Scripts\python.exe -m zipfile -e fixtures/sample.zip .
    .\.venv\Scripts\python.exe -m scripts.build
    .\.venv\Scripts\python.exe -m pulse.api

Open http://127.0.0.1:8765 in your browser. Stop with Ctrl+C.
Run tests with the same Python interpreter using -m pytest -q.
The dashboard smoke test runs with node tests/review.cjs.

The included GA4 aggregate sample and synthetic events are needed for this replay.
The snapshot uses rules. To use a provider, configure PULSE_LLM_ settings per
src/pulse/agents/config.py in your environment, then explicitly run
python -m scripts.build --configured-provider. This may send all 11 contexts
to the selected provider and incur charges. Never commit credentials.
The model can choose only existing action and hypothesis indices.
Fallbacks are recorded in data/generated/analysis.json. No action executes.

## Local API

GET /health, /api/windows and /api/reviews return JSON. The payment panel
refreshes every 15 seconds. POST /api/events accepts a single canonical v1.0
payment simulation event with explicit event ID, timestamp, currency and amount.
Use Content-Type application/json and X-Pulse local for writes.
Rejections are counted and fingerprinted. Retain the source to correct and replay.
Retrying identical IDs is safe. Conflicting payloads are rejected.
POST /api/reviews accepts id, reviewer, action, note and state (Approved or Rejected).
Measured requires the same approved action plus numeric before and after.
Review history is scoped to the incident snapshot. SQLite stores reviewer names and
notes locally. The standalone HTML uses separate browser storage.
Default demo mode has no identity verification. Keep it on loopback.
Use synthetic events only. The API appends to the simulated incident stream.
Use a separate directory for a different experiment to avoid mixing datasets.

## Interpretation

The USD gap measures deviation from rolling expectations. Actual losses are unknown. The
forecast compares last week with a four-week weekday mean, selecting on
the first 32 rolling predictions and reporting the next 32 separately.
The comparison was developed after looking at the full sample. A future
independent period is needed for prospective validation.
The INR scenario uses matched UTC hour, region, tenant and currency.
Excess failures above baseline times average failed amount times assumed
recovery is a scenario, not causal impact. Small groups can be noisy.

## Verification and operations

Only extract the sample into a fresh checkout. Extraction replaces files with matching names.
After building, run python -m scripts.check_http to probe the dashboard, health,
reviews and payment windows on a temporary loopback port.

A Windows Python 3.11 replay inserted 37,960 events in 3.06 seconds
(about 12,405 events/s, including file reads and SQLite writes).
This is one local batch measurement. To repeat, use a fresh checkout and
inspect ingest_seconds in data/generated/analysis.json. Reusing a database
measures duplicate handling. The 32-day holdout MAE was USD 1,610.88
for prior week versus USD 2,304.57 for the weekday mean.

## Private single-host deployment

Use a Linux Compute Engine VM with Docker Compose v2, persistent storage
and existing authorized SSH access. Keep port 8765 closed to inbound traffic.
Run docker compose up -d --build api from the checkout on that VM.
Forward local port 8765 over an authenticated SSH session to 127.0.0.1:8765
on the VM. Anyone with access to the host loopback can submit reviews.
Demo reviewer names are self-reported. Use only for a single trusted operator.

For optional streaming, give the VM service account subscriber access on
one pull subscription and use a VM with the cloud-platform access scope.
Set PULSE_SUBSCRIPTION to projects/PROJECT/subscriptions/SUBSCRIPTION and run
docker compose --profile stream up -d worker. Publish one UTF-8 BusinessEvent
JSON object per message. Use synthetic events for this demo. The worker
commits each batch before acknowledgement. Delivery retries are deduplicated.
SQLite retains rejection fingerprints and reasons. Retain source messages for correction.

Check docker compose ps and docker compose logs worker for restarts and
rejected batches. In Cloud Monitoring track subscription oldest unacked
message age and backlog. Investigate sustained growth by checking subscriber
permissions, available disk and worker logs. Restart failed services with
docker compose --profile stream restart. Stop both services before taking
a disk snapshot. Keep the state volume across upgrades. Do not use down -v.
The sample and dashboard are versioned together. Use a new volume for an
incompatible sample after backing up the previous one.

Remote CI verifies the sample workflow. Live provider quality remains unverified. Rule output is the default. No automated
remediation or production multi-user access is enabled.

## Dead-letter delivery and recovery

Install the optional worker dependency with python -m pip install ".[stream]".
Without PULSE_DEAD_LETTER_TOPIC, rejects are acknowledged after local recording.
For forwarding, configure a separate projects/PROJECT/topics/TOPIC with a
dedicated pull subscription before enabling the worker. Grant the worker
publisher access there. Restrict read access because the topic receives raw
rejected bytes. Never connect the dead-letter topic to the source worker.

The worker commits SQLite first, publishes rejects with reason, SHA-256
fingerprint and source subscription, then acknowledges the batch. A publish
or acknowledgement failure leaves the batch eligible for redelivery. Compose
restarts the worker after a fatal error. Deduplicate repeated dead letters by
source and fingerprint. Monitor the oldest unacknowledged message on both
subscriptions. If forwarding fails, restore topic access before resuming.

Review and correct rejected payloads in a small UTF-8 JSONL file. Preserve
event identity. Resolve conflicting IDs against the source of truth before
replay. Run python -m pulse.replay corrected.jsonl to check the entire file
in memory. Add --publish-to projects/PROJECT/topics/SOURCE to send validated
events. The preflight checks within-file conflicts only. Confirm ingestion
before acknowledging dead letters. Partial publishes can be retried safely
with unchanged events. A replay cannot overwrite an existing event.

With application default credentials, python -m scripts.check_pubsub --project
PROJECT runs a billable synthetic check. It creates two temporary topics and
two subscriptions, tests duplicate handling, forwards malformed bytes and
replays a valid replacement. It deletes its resources on exit and verifies
absence on success. If interrupted, inspect the printed pulse-check prefix.

## Worker retry policy

The worker retries temporary connection failures, timeouts, service unavailability,
throttling and SQLite lock contention after 1, 2 and 4 seconds. A pull deadline
starts a new poll. Other database errors propagate immediately. After retries
are exhausted, Compose can restart the worker. Repeated publication can produce
duplicate dead letters. Use the fingerprint and subscription to reconcile them.

Run python -m pytest tests/unit/test_worker.py -q to exercise a local database
lock and ten simulated lost acknowledgements across the 18,980-event fixture.

## Offline AI evaluation

Run python -m scripts.evaluate_ai from the checkout. The command reads the
bundled incident fixture, runs 12 scripted scenarios for each of 11 incidents
and writes data/generated/ai_evaluation.json. It exits unsuccessfully on
a mismatch. The checks cover selection bounds, JSON validation, evidence
preservation, human approval and fallback behavior. Mock usage is simulated.
These checks cannot measure whether a live model chose the best business action.

To review an existing build without sending requests, run
python -m scripts.evaluate_ai --saved-analysis data/generated/analysis.json
and optionally append --usd-per-million INPUT OUTPUT with your two decimal
USD rates. Estimates cover only reported tokens for the selected model,
including responses rejected after identity validation. Failed calls and
retries can lack usage. Missing usage is counted separately. Cached pricing,
tiering and other charges are outside the estimate. No rates are assumed.

## Google Cloud infrastructure

See the [Terraform runbook](../infrastructure/terraform/README.md) for the private
cloud foundation, optional compute and budget settings, and analytics export.
CI validates the configuration with a mock provider and never applies it.

## Protected single-host review

The default Compose file and python -m pulse.api start a loopback demo.
To require accounts, use the protected overlay on every Compose command.
It uses a separate protected_state volume. Demo history stays in the original
volume. Opening Pulse.html directly still runs an independent offline sample.

Create a private secrets directory outside the image build context rules.
From the checkout with the virtual environment activated, run

    python -c "from pathlib import Path; Path('secrets').mkdir(exist_ok=True)"
    python -m pulse.access alex reviewer secrets/accounts.json
    docker compose -f compose.yaml -f compose.protected.yaml up -d --build --wait api

Save the generated token immediately in a password manager. Use the account
name and token in the browser's HTTP Basic prompt. Never use this over
unencrypted remote HTTP. Keep the port on loopback and tunnel over SSH or
terminate HTTPS at a trusted proxy. Protect the accounts file from writes
and allow container UID 10001 to read it. The file contains token digests.
Generate high-entropy tokens with the command above. To revoke access, remove
the account from the file and recreate the API with the protected overlay
and --force-recreate. The server loads accounts at startup.

| Role | Allowed operations |
| --- | --- |
| viewer | Read all dashboard data and review history |
| reviewer | Viewer access plus decisions and measurements under their own name |
| producer | Submit events only |

Only GET /health is public. GET /api/session returns the signed-in dashboard
identity. Protected mode allows 120 requests per account per minute and 20
failed sign-ins per peer address per minute. Limits reset on process restart
and clients behind a proxy can share a peer address. Use one synchronous
worker. Each successful review and its audit record commit together in SQLite.
Write and denial logs go to stderr. Audit records are local and mutable by
the host administrator. Back up SQLite with its online backup mechanism or
stop both services before snapshotting the volume. This setup assumes a
trusted team with access to the same data across tenants.

## Monitoring and disaster recovery

See the [reliability runbook](runbooks/reliability.md) for application
metrics, opt-in alerting, the SQLite restore drill and incident response.

## Release verification

The [release runbook](runbooks/release.md) covers the protected
API rollback drill, image security report and opt-in private VM release.

## Local performance

See the [benchmark report](../benchmarks/README.md) for reproduction commands,
raw measurements, concurrent database tests and limits of the workload.

## Limited Gemini evaluation

The optional command below sends one bundled historical incident to Gemini.
Run only with explicit data-sharing approval, API quota and a securely
injected PULSE_LLM_GEMINI_API_KEY. The command does not read a .env file.
Choose a supported model ID and a new output filename. Each invocation
makes up to the specified number of generation requests and may incur charges.

    python -m scripts.evaluate_gemini --model MODEL_ID --send-samples 1 --output data/generated/gemini-01.json

The runner sorts incidents by estimated gap and processes at most 11,
pausing 15 seconds between calls. It stops early on rate limits, authentication,
configuration or service availability failures. A partial result exits
nonzero and saves the available metrics. The report contains indices and
usage metadata without credentials, prompts or raw model text.

Compare matches_rules with accepted, and accepted with attempted. A fallback
has no model selection. Agreement with the rules is descriptive. Independent
reviewer labels are still needed to estimate selection accuracy.

Use --skip N to omit the first N incidents in descending revenue gap order. Check the sample and ordering are unchanged before resuming. The limit counts only new attempts. See the [combined results](gemini-evaluation.md).

On 12 December 2026 the one-request smoke test used gemini-3.1-flash-lite
on PULSE-HIST-20201220. Pulse accepted rank 1 and action 1 in 4.318 seconds
without fallback. The rule baseline chose the same payment progression
hypothesis and investigation of payment form errors. Reported usage was
1,671 input and 41 output tokens. No monetary estimate was calculated.
This confirms one end-to-end request. It cannot establish model accuracy,
reliability across incidents or a verified cause.
