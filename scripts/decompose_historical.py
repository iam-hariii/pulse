"""Decompose historical revenue changes into business drivers."""

import csv
from collections import Counter
from pathlib import Path

from pulse.intelligence.decomposition import (
    RevenueSnapshot,
    decompose_revenue,
)

INPUT = Path("data/generated/historical_feature_baseline.csv")
OUTPUT = Path("data/generated/historical_revenue_drivers.csv")


def main():
    with INPUT.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(file))

    results = []
    drivers = Counter()
    skipped = 0
    declined = 0
    max_error = 0.0

    totals = {
        "traffic": 0.0,
        "purchase_rate": 0.0,
        "purchase_value": 0.0,
    }

    print("\nPULSE | REVENUE DRIVER INTELLIGENCE")
    print("=" * 78)

    for row in rows:
        if int(row["baseline_days"]) < 14:
            skipped += 1
            continue

        actual = RevenueSnapshot(
            sessions=float(row["sessions"]),
            purchases=float(row["purchases"]),
            revenue=float(row["revenue_usd"]),
        )

        expected = RevenueSnapshot(
            sessions=float(row["sessions_expected"]),
            purchases=float(row["purchases_expected"]),
            revenue=float(row["revenue_usd_expected"]),
        )

        result = decompose_revenue(actual, expected)

        max_error = max(
            max_error,
            abs(result.reconciliation_error),
        )

        results.append(
            {
                "date": row["date"],
                "expected_revenue_usd": result.expected_revenue,
                "actual_revenue_usd": result.actual_revenue,
                "revenue_change_usd": result.revenue_change,
                "traffic_impact_usd": result.traffic_impact,
                "purchase_rate_impact_usd": result.purchase_rate_impact,
                "purchase_value_impact_usd": result.purchase_value_impact,
                "primary_driver": result.primary_driver,
                "reconciliation_error": result.reconciliation_error,
            }
        )

        if result.revenue_change >= 0:
            continue

        declined += 1
        drivers[result.primary_driver] += 1

        totals["traffic"] += result.traffic_impact
        totals["purchase_rate"] += result.purchase_rate_impact
        totals["purchase_value"] += result.purchase_value_impact

        print(
            f"{row['date']} | "
            f"Change: ${result.revenue_change:,.2f} | "
            f"Driver: {result.primary_driver}"
        )

    if not results:
        raise ValueError("No baseline-ready observations")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=list(results[0]),
        )
        writer.writeheader()
        writer.writerows(results)

    print("\nDECOMPOSITION SUMMARY")
    print("-" * 78)
    print(f"Historical observations: {len(rows)}")
    print(f"Decomposed observations: {len(results)}")
    print(f"Warmup observations skipped: {skipped}")
    print(f"Revenue decline observations: {declined}")

    print("\nPRIMARY DRIVER DISTRIBUTION")
    print("-" * 78)

    for driver, count in drivers.most_common():
        print(f"{driver}: {count}")

    print("\nSIGNED IMPACT ON REVENUE DECLINE DAYS")
    print("-" * 78)

    for driver, impact in totals.items():
        print(f"{driver}: ${impact:,.2f}")

    print(f"Net revenue change: ${sum(totals.values()):,.2f}")
    print(f"\nMaximum reconciliation error: {max_error:.10f}")
    print(f"Output file: {OUTPUT}")

    if max_error > 1e-6:
        raise ValueError("Revenue reconciliation failed")

    print("Financial reconciliation: PASSED")


if __name__ == "__main__":
    main()
