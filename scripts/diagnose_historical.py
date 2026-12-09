import csv
from collections import Counter
from pathlib import Path

from pulse.intelligence.root_cause import (
    diagnose_root_causes,
)

FEATURES = Path("data/generated/historical_feature_baseline.csv")
DRIVERS = Path("data/generated/historical_revenue_drivers.csv")
OUTPUT = Path("data/generated/historical_root_causes.csv")

METRICS = (
    "sessions",
    "product_views",
    "add_to_cart",
    "checkouts",
    "payment_info_events",
    "purchases",
    "revenue_per_purchase_event_usd",
)


def main() -> None:
    with FEATURES.open(newline="", encoding="utf-8") as file:
        features = {row["date"]: row for row in csv.DictReader(file)}

    with DRIVERS.open(newline="", encoding="utf-8") as file:
        drivers = list(csv.DictReader(file))

    results = []
    distribution = Counter()
    decline_days = 0
    diagnosed_days = 0

    print("\nPULSE | ROOT-CAUSE INTELLIGENCE")
    print("=" * 72)

    for driver in drivers:
        date = driver["date"]
        change = float(driver["revenue_change_usd"])

        if change >= 0:
            continue

        decline_days += 1
        row = features[date]

        actual = {metric: float(row[metric] or "nan") for metric in METRICS}

        expected = {metric: float(row[f"{metric}_expected"] or "nan") for metric in METRICS}

        signals = diagnose_root_causes(actual, expected)

        if signals:
            diagnosed_days += 1

        primary = signals[0].cause if signals else "undetermined"

        distribution[primary] += 1

        print(
            f"{date} | "
            f"Gap: ${abs(change):,.2f} | "
            f"Suspected cause: {primary} | "
            f"Signals: {len(signals)}"
        )

        for rank, signal in enumerate(signals, start=1):
            results.append(
                {
                    "date": date,
                    "revenue_gap_usd": round(abs(change), 2),
                    "financial_driver": driver["primary_driver"],
                    "rank": rank,
                    "suspected_cause": signal.cause,
                    "metric": signal.metric,
                    "actual": signal.actual,
                    "expected": signal.expected,
                    "deviation_pct": round(signal.deviation_pct, 4),
                    "recommendation": signal.recommendation,
                    "evidence_status": "hypothesis",
                }
            )

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    columns = [
        "date",
        "revenue_gap_usd",
        "financial_driver",
        "rank",
        "suspected_cause",
        "metric",
        "actual",
        "expected",
        "deviation_pct",
        "recommendation",
        "evidence_status",
    ]

    with OUTPUT.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=columns)
        writer.writeheader()
        writer.writerows(results)

    print("\nDIAGNOSTIC SUMMARY")
    print("-" * 72)
    print(f"Revenue decline days: {decline_days}")
    print(f"Diagnosed days: {diagnosed_days}")
    print(f"Undetermined days: {decline_days - diagnosed_days}")
    print(f"Total supporting signals: {len(results)}")

    print("\nPRIMARY HYPOTHESIS DISTRIBUTION")

    for cause, count in distribution.most_common():
        print(f"{cause}: {count}")

    print(f"\nOutput file: {OUTPUT}")
    print("Evidence status: INVESTIGATION HYPOTHESES")


if __name__ == "__main__":
    main()
