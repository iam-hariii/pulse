"""Fixed-cohort comparative anomaly detection backtesting."""

import csv
from pathlib import Path

from pulse.intelligence.anomaly import (
    DEFAULT_POLICY,
    LEGACY_POLICY,
    Severity,
    detect_anomaly,
)

ALERTS = (Severity.WARNING, Severity.CRITICAL)


def main():
    source = Path("data/raw/historical_revenue_baseline.csv")
    observations = []
    historical = []

    with source.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            actual = float(row["revenue_usd"])
            expected = float(row["expected_revenue_usd"] or "nan")
            stddev = float(row["revenue_stddev_usd"] or "nan")
            days = int(row["baseline_days"])

            legacy = detect_anomaly(
                actual,
                expected,
                stddev,
                days,
                LEGACY_POLICY,
            )

            if legacy.severity == Severity.INSUFFICIENT_DATA:
                continue

            historical.append((actual, expected, stddev, days))

            if legacy.severity == Severity.NORMAL and actual > 0:
                observations.append((actual, expected, stddev, days))

    if not observations:
        raise ValueError("No eligible observations")

    print("\nPULSE | FIXED-COHORT BACKTESTING")
    print("=" * 80)
    print(f"Historical observations: {len(historical)}")
    print(f"Fixed injection cohort: {len(observations)}")
    print("Disruption levels: 9")
    print(f"Scenarios per model: {len(observations) * 9}")

    models = (
        ("LEGACY", LEGACY_POLICY),
        ("CALIBRATED", DEFAULT_POLICY),
    )

    for name, policy in models:
        print(f"\n{name} MODEL")
        print("-" * 80)

        historical_alerts = sum(
            detect_anomaly(actual, expected, stddev, days, policy).severity in ALERTS
            for actual, expected, stddev, days in historical
        )

        print(f"Historical alert rate: {historical_alerts / len(historical) * 100:.2f}%")

        preexisting_alerts = sum(
            detect_anomaly(actual, expected, stddev, days, policy).severity in ALERTS
            for actual, expected, stddev, days in observations
        )

        print(f"Pre-injection alerts in cohort: {preexisting_alerts}")

        total_detected = 0
        total_new_alerts = 0

        for drop in range(10, 100, 10):
            warning = 0
            critical = 0
            new_alerts = 0

            for actual, expected, stddev, days in observations:
                before = detect_anomaly(actual, expected, stddev, days, policy)

                result = detect_anomaly(
                    actual * (1 - drop / 100),
                    expected,
                    stddev,
                    days,
                    policy,
                )

                warning += result.severity == Severity.WARNING
                critical += result.severity == Severity.CRITICAL

                if before.severity not in ALERTS and result.severity in ALERTS:
                    new_alerts += 1

            detected = warning + critical
            missed = len(observations) - detected
            rate = detected / len(observations) * 100

            total_detected += detected
            total_new_alerts += new_alerts

            print(
                f"Drop: {drop:>2}% | "
                f"Detected: {detected:>2} | "
                f"Missed: {missed:>2} | "
                f"New alerts: {new_alerts:>2} | "
                f"Rate: {rate:>6.2f}%"
            )

        scenarios = len(observations) * 9

        print(f"\nOverall detection: {total_detected}/{scenarios}")

        print(f"Overall detection rate: {total_detected / scenarios * 100:.2f}%")

        print(f"Newly triggered alerts: {total_new_alerts}")


if __name__ == "__main__":
    main()
