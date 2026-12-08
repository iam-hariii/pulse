"""Profile historical ecommerce data for Pulse."""

import csv
from datetime import date, timedelta
from pathlib import Path
from statistics import mean, median, stdev

DATA_PATH = Path("data/raw/historical_daily_metrics.csv")


def main():
    with DATA_PATH.open(encoding="utf-8-sig") as file:
        rows = list(csv.DictReader(file))

    if not rows:
        raise ValueError("Historical dataset is empty")

    dates = [date.fromisoformat(row["date"]) for row in rows]

    if len(dates) != len(set(dates)):
        raise ValueError("Duplicate dates detected")

    expected_dates = {
        min(dates) + timedelta(days=i) for i in range((max(dates) - min(dates)).days + 1)
    }

    if set(dates) != expected_dates:
        raise ValueError("Missing dates detected")

    revenue = [float(row["revenue_usd"]) for row in rows]

    sessions = sum(int(row["sessions"]) for row in rows)
    events = sum(int(row["total_events"]) for row in rows)
    purchases = sum(int(row["purchases"]) for row in rows)
    checkouts = sum(int(row["checkouts"]) for row in rows)

    total_revenue = sum(revenue)

    print("\nPULSE | HISTORICAL BUSINESS INTELLIGENCE")
    print("=" * 48)

    print(f"Date range: {min(dates)} to {max(dates)}")
    print(f"Days analysed: {len(rows)}")
    print(f"Total events: {events:,}")
    print(f"Session start events: {sessions:,}")
    print(f"Checkout events: {checkouts:,}")
    print(f"Purchase events: {purchases:,}")

    print("\nREVENUE INTELLIGENCE")
    print("-" * 48)

    print(f"Total recorded revenue: ${total_revenue:,.2f}")
    print(f"Average daily revenue: ${mean(revenue):,.2f}")
    print(f"Median daily revenue: ${median(revenue):,.2f}")
    print(f"Highest daily revenue: ${max(revenue):,.2f}")
    print(f"Lowest daily revenue: ${min(revenue):,.2f}")
    print(f"Revenue standard deviation: ${stdev(revenue):,.2f}")

    if purchases:
        print(f"Revenue per purchase event: ${total_revenue / purchases:,.2f}")

    if checkouts:
        print(f"Purchase-to-checkout ratio: {purchases / checkouts * 100:.2f}%")

    if mean(revenue) > 0:
        volatility = stdev(revenue) / mean(revenue) * 100
        print(f"Revenue volatility (CV): {volatility:.2f}%")

    print("\nDATA QUALITY")
    print("-" * 48)
    print("Duplicate dates: 0")
    print("Missing dates: 0")
    print("Date continuity: PASSED")


if __name__ == "__main__":
    main()
