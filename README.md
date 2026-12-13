# Pulse

**Revenue incident review for ecommerce teams**

Pulse shows where revenue fell below a rolling baseline, ranks possible
explanations and records what a reviewer decides to investigate. Docker generates three synthetic incidents and a separate simulated payment stream. The recording and Windows research replay use 11 historical cases.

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

1. Select February 15. Simulated revenue was $600 against an expected $1,000.
2. Inspect the checkout hypothesis and record a decision with a reason.
3. Move the recovery slider to model a separate INR scenario.

Use a fresh Compose project for this version if you have an older volume.
Run `docker compose -p pulse-synthetic up --build -d --wait api` on a free
port 8765. Retain the old volume for its matching version and review history.

## License

Original Pulse code is [MIT licensed](LICENSE). Read the [scope and exclusions](NOTICE).
The historical archive and media are excluded. Use the synthetic container
for demonstrations. See the [distribution review](docs/offline-review.md).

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

**Release status** — [Version history](CHANGELOG.md) and [published releases](https://github.com/iam-hariii/pulse/releases). The application and recovery drills have
run locally and in CI. The [Mumbai staging rehearsal](docs/mumbai-staging.md) covered protected API traffic, message replay, backup recovery and alert delivery. The [Gemini evaluation](docs/gemini-evaluation.md) covered all 11 samples. See the [cloud options](docs/cloud-options.md) and [remaining release gates](docs/release-readiness.md) before staging.
