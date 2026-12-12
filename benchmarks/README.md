# Payment window performance

A single local comparison on Windows, Python 3.11.9 and SQLite 3.45.1.
The baseline used the API from d676dd6 and the same benchmark script as
the optimized run. Each process used a new temporary SQLite database.

| Concurrent clients | Requests | Baseline p95 | Cached p95 | Cached successes/s |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 12 | 490.01 ms | 3.59 ms | 380.58 |
| 4 | 48 | 2,152.03 ms | 9.98 ms | 544.20 |
| 8 | 96 | 2,622.15 ms | 20.82 ms | 491.50 |
| 16 | 192 | 4,684.56 ms | 36.01 ms | 498.58 |

All 348 measured requests in each run returned the expected 1,229 windows.
The optimized run served all 348 within one second, versus 21 before.
Each run also had one cold request outside this table (648 ms before,
213 ms after). One cold measurement cannot establish a trend.

## Reproduce

From the repository root in the project virtual environment, run

    python -m scripts.benchmark --events 100000 --repeats 12
    python -m pytest -q tests/unit/test_benchmark.py tests/unit/test_worker.py

The benchmark cycles through the incident fixture and replaces IDs with
deterministic UUIDs. This increases volume while keeping window cardinality
fixed. Input preparation is excluded. Transactions contain 100 events.
The optimized run inserted 100,000 events in 14.047 seconds (7,119/s)
and recognized 100,000 redeliveries in 10.997 seconds. The original run
inserted 7,529/s. The ingestion code is unchanged. Both runs verified the
stored count and SQLite integrity. Ingestion percentiles are per batch.

Each viewer has a separate temporary identity. A single synchronous WSGI
server handles loopback HTTP. Clients wait for each response before sending
the next request. Time includes opening a connection and reading the body.
The client verifies each response hash after timing. Percentiles use nearest
rank. The success rate per second includes client verification overhead.

The API reuses one serialized response up to 4 MiB while SQLite is unchanged.
Authentication and throttling still run for each request. Local writes or
commits by the worker invalidate the cached result. A separate test checks
visibility during 100 transactions containing 10,000 writes. Existing worker
tests inject lost acknowledgements and a database lock.

These short, sequential runs measure repeated reads with no ongoing writes.
They do not establish sustained mixed-traffic throughput, cloud costs,
network latency, managed Pub/Sub capacity or a monthly service objective.
Compare [baseline](baseline.json) and [optimized](optimized.json) for raw data.
