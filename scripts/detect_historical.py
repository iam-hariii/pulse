"""Run Pulse against historical revenue observations."""

import csv
from collections import Counter
from pathlib import Path

from pulse.intelligence.anomaly import Severity, detect_anomaly


def main():
    source = Path("data/raw/historical_revenue_baseline.csv")
    counts = Counter()
    flagged_gap = 0.0

    print("\nPULSE | REVENUE ANOMALY INTELLIGENCE")
    print("=" * 60)

    with source.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            result = detect_anomaly(
                actual=float(row["revenue_usd"]),
                expected=float(row["expected_revenue_usd"] or "nan"),
                stddev=float(row["revenue_stddev_usd"] or "nan"),
                baseline_days=int(row["baseline_days"]),
            )

            counts[result.severity.value] += 1

            if result.severity in (
                Severity.WARNING,
                Severity.CRITICAL,
            ):
                flagged_gap += result.revenue_gap_usd

                print(
                    f"{row['date']} | "
                    f"{result.severity.value.upper()} | "
                    f"Z: {result.z_score:.4f} | "
                    f"Deviation: {result.deviation_pct:.2f}% | "
                    f"Gap: ${result.revenue_gap_usd:,.2f}"
                )

    print("\nDETECTION SUMMARY")
    print("-" * 60)

    for severity in Severity:
        print(f"{severity.value}: {counts[severity.value]}")

    print(f"Total flagged revenue gap: ${flagged_gap:,.2f}")


if __name__ == "__main__":
    main()
