# Pulse

**Revenue incident review for ecommerce teams**

Pulse shows where revenue fell below a rolling baseline, ranks possible
explanations and records what a reviewer decides to investigate. The sample
includes 11 historical incidents and a separate synthetic payment stream.

[Watch the 29-second demo](docs/media/pulse-demo.webm) · [Explore the architecture](docs/architecture.md) · [Read the case study](docs/case-study.md) · [Check release readiness](docs/release-readiness.md)

![Pulse dashboard showing the estimated historical gap, forecast, payment simulation and incident queue](docs/media/dashboard.png)

## Try the demo

From a fresh checkout with Docker Compose v2, run

```sh
docker compose up --build -d --wait api
```

Open [Pulse on localhost](http://127.0.0.1:8765). Stop with
`docker compose down`. The demo keeps reviews in a local volume. It has no
sign-in and must stay on loopback. For shared review, follow the
[protected setup](docs/operations.md#protected-single-host-review).

1. Select December 20. Actual revenue was $1,399 against an expected $7,721.14.
2. Inspect the payment hypothesis and choose what evidence to request.
3. Record an approval with a reason. No payment system is changed.
4. Move the recovery slider. It models a separate INR scenario using synthetic
   failures. The $42,702.94 total is an estimated historical USD gap.

## Develop on Windows

Use Python 3.11 and a fresh checkout. Fixture extraction replaces matching
files. The default replay requires no cloud credentials or paid model calls.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev,ai]"
.\.venv\Scripts\python.exe -m zipfile -e fixtures/sample.zip .
.\.venv\Scripts\python.exe -m scripts.build
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pulse.api
```

For a standalone sample open the generated `Pulse.html`. File mode keeps
reviews in browser storage. Server mode writes to SQLite. Stop the development
server with Ctrl+C before starting Docker on the same port.

## Engineering evidence

| Question | Result | Evidence |
| --- | --- | --- |
| Can repeated messages inflate event totals? | 100,000 redeliveries recognized in the local benchmark | [Measurements and limits](benchmarks/README.md) |
| How fast are repeated reads? | 36 ms p95 at 16 clients on an unchanged local database | [Raw results](benchmarks/optimized.json) |
| Can an invalid model choice change the review? | 132 scripted offline checks cover valid selections and fallback | [Evaluation](docs/operations.md#offline-ai-evaluation) |
| Can deployment recover from an unprotected candidate? | The isolated CI drill restored the original image | [Release procedure](docs/runbooks/release.md) |

## Documentation

- [HTTP API and worked examples](docs/api.md)
- [Operating guide and replay procedures](docs/operations.md)
- [Terraform and private host setup](infrastructure/terraform/README.md)
- [Monitoring, alerting and recovery](docs/runbooks/reliability.md)
- [Portfolio and interview guide](docs/portfolio.md)

**Release status** — Pre-release. The application and recovery drills have
run locally and in CI. Temporary Pub/Sub checks passed. The [Gemini evaluation](docs/gemini-evaluation.md) covered all 11 samples. See the [cloud options](docs/cloud-options.md) and [remaining release gates](docs/release-readiness.md) before staging.
