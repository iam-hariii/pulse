"""Compare revenue anomaly detection thresholds."""

import csv
from itertools import product
from math import isfinite
from pathlib import Path


def flagged(actual, expected, stddev, z_limit, drop_limit):
    z_score = (actual - expected) / stddev
    decline = (expected - actual) / expected * 100

    return z_score <= z_limit and decline >= drop_limit


def main():
    source = Path("data/raw/historical_revenue_baseline.csv")
    observations = []

    with source.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            actual = float(row["revenue_usd"])
            expected = float(row["expected_revenue_usd"] or "nan")
            stddev = float(row["revenue_stddev_usd"] or "nan")
            days = int(row["baseline_days"])

            if (
                days >= 14
                and all(isfinite(value) for value in (actual, expected, stddev))
                and actual >= 0
                and expected > 0
                and stddev > 0
            ):
                observations.append((actual, expected, stddev))

    eligible = [
        (actual, expected, stddev)
        for actual, expected, stddev in observations
        if actual > 0 and not flagged(actual, expected, stddev, -1.5, 30)
    ]

    z_limits = (-0.5, -0.75, -1.0, -1.25, -1.5, -2.0)
    drop_limits = (20, 30, 40, 50)
    results = []

    for z_limit, drop_limit in product(z_limits, drop_limits):
        historical_alerts = sum(
            flagged(
                actual,
                expected,
                stddev,
                z_limit,
                drop_limit,
            )
            for actual, expected, stddev in observations
        )

        alert_rate = historical_alerts / len(observations) * 100

        rates = []

        for drop in (30, 50, 70, 90):
            detected = sum(
                flagged(
                    actual * (1 - drop / 100),
                    expected,
                    stddev,
                    z_limit,
                    drop_limit,
                )
                for actual, expected, stddev in eligible
            )

            rates.append(detected / len(eligible) * 100)

        sensitivity = sum(rates) / len(rates)
        score = sensitivity - 2 * alert_rate

        results.append(
            (
                score,
                z_limit,
                drop_limit,
                alert_rate,
                *rates,
            )
        )

    results.sort(reverse=True)

    print("\nPULSE | THRESHOLD CALIBRATION")
    print("=" * 80)
    print(f"Historical observations: {len(observations)}")
    print(f"Injection observations: {len(eligible)}")
    print(f"Configurations tested: {len(results)}")

    print("\nZ limit | Drop limit | Alert rate | D30 | D50 | D70 | D90 | Score")
    print("-" * 80)

    for result in results:
        score, z, drop, alerts, d30, d50, d70, d90 = result

        print(
            f"{z:>7.2f} | "
            f"{drop:>9}% | "
            f"{alerts:>9.2f}% | "
            f"{d30:>5.1f}% | "
            f"{d50:>5.1f}% | "
            f"{d70:>5.1f}% | "
            f"{d90:>5.1f}% | "
            f"{score:>6.2f}"
        )


if __name__ == "__main__":
    main()
