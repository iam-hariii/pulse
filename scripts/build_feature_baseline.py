"""Build leakage-free historical business feature baselines."""

import csv
from datetime import date, timedelta
from itertools import pairwise
from pathlib import Path

from pulse.intelligence.baseline import calculate_baseline

METRICS = (
    "sessions",
    "product_views",
    "add_to_cart",
    "checkouts",
    "payment_info_events",
    "purchases",
    "revenue_usd",
    "revenue_per_purchase_event_usd",
)

WINDOW = 14


def main():
    source = Path("data/raw/historical_daily_metrics.csv")
    destination = Path("data/generated/historical_feature_baseline.csv")

    destination.parent.mkdir(parents=True, exist_ok=True)

    with source.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))

    rows.sort(key=lambda row: row["date"])

    dates = [date.fromisoformat(row["date"]) for row in rows]

    if not dates:
        raise ValueError("Empty historical dataset")

    if len(set(dates)) != len(dates):
        raise ValueError("Duplicate historical dates")

    for previous, current in pairwise(dates):
        if current - previous != timedelta(days=1):
            raise ValueError("Missing historical dates")

    histories = {metric: [] for metric in METRICS}

    fields = ["date", "baseline_days"]

    for metric in METRICS:
        fields.extend(
            [
                metric,
                f"{metric}_expected",
                f"{metric}_stddev",
                f"{metric}_deviation_pct",
                f"{metric}_z_score",
            ]
        )

    completed = 0
    warmup = 0

    with destination.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()

        for row in rows:
            output = {
                "date": row["date"],
                "baseline_days": min(len(histories["sessions"]), WINDOW),
            }

            for metric in METRICS:
                actual = float(row[metric])

                baseline = calculate_baseline(
                    actual,
                    histories[metric],
                    WINDOW,
                )

                output[metric] = baseline.actual
                output[f"{metric}_expected"] = baseline.expected
                output[f"{metric}_stddev"] = baseline.stddev
                output[f"{metric}_deviation_pct"] = baseline.deviation_pct
                output[f"{metric}_z_score"] = baseline.z_score

                histories[metric].append(actual)

            writer.writerow(output)

            if output["baseline_days"] >= WINDOW:
                completed += 1
            else:
                warmup += 1

    print("\nPULSE | MULTIVARIATE BASELINE INTELLIGENCE")
    print("=" * 65)
    print(f"Historical observations: {len(rows)}")
    print(f"Business metrics: {len(METRICS)}")
    print(f"Rolling window: {WINDOW} days")
    print(f"Warmup observations: {warmup}")
    print(f"Baseline-ready observations: {completed}")
    print(f"Metric evaluations: {len(rows) * len(METRICS)}")
    print(f"Baseline-ready metric evaluations: {completed * len(METRICS)}")
    print(f"Output columns: {len(fields)}")
    print(f"Output file: {destination}")
    print("Date continuity: PASSED")
    print("Duplicate dates: 0")
    print("Current-day leakage: EXCLUDED")


if __name__ == "__main__":
    main()
