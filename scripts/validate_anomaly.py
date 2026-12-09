"""Chronological validation of revenue anomaly thresholds."""

import csv
from itertools import product
from math import isfinite
from pathlib import Path

from scripts.calibrate_anomaly import flagged


def evaluate(rows, z_limit, drop_limit):
    alerts = sum(
        flagged(actual, expected, stddev, z_limit, drop_limit) for actual, expected, stddev in rows
    )

    alert_rate = 100 * alerts / len(rows)

    eligible = [
        (actual, expected, stddev)
        for actual, expected, stddev in rows
        if actual > 0 and not flagged(actual, expected, stddev, -1.5, 30)
    ]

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

        rate = 100 * detected / len(eligible) if eligible else 0
        rates.append(rate)

    score = sum(rates) / len(rates) - 2 * alert_rate

    return alert_rate, rates, score


def main():
    source = Path("data/raw/historical_revenue_baseline.csv")
    observations = []

    with source.open(encoding="utf-8-sig", newline="") as file:
        rows = sorted(
            csv.DictReader(file),
            key=lambda row: row["date"],
        )

    for row in rows:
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

    split = int(len(observations) * 0.7)
    calibration = observations[:split]
    evaluation = observations[split:]

    candidates = []

    for z_limit, drop_limit in product(
        (-0.5, -0.75, -1.0, -1.25, -1.5, -2.0),
        (20, 30, 40, 50),
    ):
        _, _, score = evaluate(calibration, z_limit, drop_limit)
        candidates.append((score, z_limit, drop_limit))

    best_score, best_z, best_drop = max(
        candidates,
        key=lambda item: (
            item[0],
            -abs(item[2] - 30),
            -abs(item[1] + 1.5),
        ),
    )

    print("\nPULSE | CHRONOLOGICAL VALIDATION")
    print("=" * 65)
    print(f"Calibration observations: {len(calibration)}")
    print(f"Evaluation observations: {len(evaluation)}")
    print(f"Selected Z threshold: {best_z}")
    print(f"Selected decline threshold: {best_drop}%")
    print(f"Calibration score: {best_score:.2f}")

    models = (
        ("ORIGINAL", -1.5, 30),
        ("FULL-DATA CANDIDATE", -1.25, 30),
        ("CALIBRATION-SELECTED", best_z, best_drop),
    )

    for name, z_limit, drop_limit in models:
        alerts, rates, score = evaluate(evaluation, z_limit, drop_limit)

        print(f"\n{name}")
        print("-" * 45)
        print(f"Historical alert rate: {alerts:.2f}%")

        for drop, rate in zip((30, 50, 70, 90), rates, strict=True):
            print(f"Detection at {drop}% drop: {rate:.2f}%")

        print(f"Evaluation score: {score:.2f}")


if __name__ == "__main__":
    main()
