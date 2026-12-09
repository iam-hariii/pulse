"""Estimate financial exposure for historical anomalies."""

import csv
from collections import Counter
from pathlib import Path

from pulse.intelligence.anomaly import Severity, detect_anomaly
from pulse.intelligence.impact import estimate_impact


def main():
    source = Path("data/raw/historical_revenue_baseline.csv")
    totals = Counter()
    incidents = 0

    print("\nPULSE | FINANCIAL EXPOSURE INTELLIGENCE")
    print("=" * 70)

    with source.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            actual = float(row["revenue_usd"])
            expected = float(row["expected_revenue_usd"] or "nan")
            stddev = float(row["revenue_stddev_usd"] or "nan")
            days = int(row["baseline_days"])

            anomaly = detect_anomaly(actual, expected, stddev, days)

            if anomaly.severity not in (
                Severity.WARNING,
                Severity.CRITICAL,
            ):
                continue

            impact = estimate_impact(actual, expected)
            incidents += 1

            totals["gap"] += impact.observed_gap_usd
            totals["conservative"] += impact.conservative_recovery_usd
            totals["moderate"] += impact.moderate_recovery_usd
            totals["optimistic"] += impact.optimistic_recovery_usd

            print(
                f"{row['date']} | "
                f"{anomaly.severity.value.upper()} | "
                f"Gap: ${impact.observed_gap_usd:,.2f} | "
                f"Decline: {impact.gap_pct:.2f}%"
            )

    print("\nFINANCIAL EXPOSURE SUMMARY")
    print("-" * 70)
    print(f"Flagged observations: {incidents}")
    print(f"Observed revenue gap: ${totals['gap']:,.2f}")

    print("\nHYPOTHETICAL RECOVERY SCENARIOS")
    print("-" * 70)

    print(f"25% recovery: ${totals['conservative']:,.2f}")
    print(f"50% recovery: ${totals['moderate']:,.2f}")
    print(f"75% recovery: ${totals['optimistic']:,.2f}")


if __name__ == "__main__":
    main()
