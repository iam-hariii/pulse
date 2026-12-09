"""Classify historical revenue anomalies by business priority."""

import csv
from collections import Counter
from pathlib import Path

from pulse.intelligence.anomaly import Severity, detect_anomaly
from pulse.intelligence.impact import estimate_impact
from pulse.intelligence.priority import Priority, classify_priority


def main():
    source = Path("data/raw/historical_revenue_baseline.csv")

    counts = Counter()
    financial_gaps = Counter()

    print("\nPULSE | BUSINESS PRIORITY INTELLIGENCE")
    print("=" * 90)

    with source.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            actual = float(row["revenue_usd"])
            expected = float(row["expected_revenue_usd"] or "nan")
            stddev = float(row["revenue_stddev_usd"] or "nan")
            days = int(row["baseline_days"])

            anomaly = detect_anomaly(actual, expected, stddev, days)

            if anomaly.severity == Severity.INSUFFICIENT_DATA:
                counts[Priority.UNASSESSED] += 1
                continue

            impact = estimate_impact(actual, expected)

            result = classify_priority(
                anomaly.severity,
                impact.observed_gap_usd,
                impact.gap_pct,
            )

            counts[result.priority] += 1

            if result.priority == Priority.P3:
                continue

            financial_gaps[result.priority] += impact.observed_gap_usd

            print(
                f"{row['date']} | "
                f"{result.priority.value} | "
                f"{anomaly.severity.value.upper()} | "
                f"${impact.observed_gap_usd:,.2f} | "
                f"{result.recommended_action}"
            )

    print("\nBUSINESS PRIORITY SUMMARY")
    print("-" * 90)

    for priority in Priority:
        print(
            f"{priority.value:>10} | "
            f"Days: {counts[priority]:>2} | "
            f"Flagged gap: "
            f"${financial_gaps[priority]:,.2f}"
        )

    print(f"\nTotal flagged revenue gap: ${sum(financial_gaps.values()):,.2f}")


if __name__ == "__main__":
    main()
