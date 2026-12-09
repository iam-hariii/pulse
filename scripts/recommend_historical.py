"""Generate evidence-based historical business recommendations."""

import csv
from collections import Counter
from pathlib import Path

from pulse.intelligence.anomaly import Severity, detect_anomaly
from pulse.intelligence.impact import estimate_impact
from pulse.intelligence.priority import (
    BusinessPriority,
    Priority,
    classify_priority,
)
from pulse.intelligence.recommendation import generate_recommendation
from pulse.intelligence.root_cause import RootCauseSignal

BASELINE_SOURCE = Path("data/raw/historical_revenue_baseline.csv")

CAUSE_SOURCE = Path("data/generated/historical_root_causes.csv")

OUTPUT = Path("data/generated/historical_recommendations.csv")


def load_primary_causes() -> dict[str, RootCauseSignal]:
    causes: dict[str, RootCauseSignal] = {}

    with CAUSE_SOURCE.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            if row["rank"] != "1":
                continue

            if row["suspected_cause"] == "undetermined":
                continue

            date = row["date"]

            if date in causes:
                raise ValueError(f"Duplicate primary cause: {date}")

            causes[date] = RootCauseSignal(
                cause=row["suspected_cause"],
                metric=row["metric"],
                actual=float(row["actual"]),
                expected=float(row["expected"]),
                deviation_pct=float(row["deviation_pct"]),
                recommendation=row["recommendation"],
            )

    return causes


def main():
    causes = load_primary_causes()

    rows = []
    counts = Counter()
    owners = Counter()
    flagged_gap = 0.0
    seen_dates = set()

    print("\nPULSE | BUSINESS RECOMMENDATION INTELLIGENCE")
    print("=" * 90)

    with BASELINE_SOURCE.open(encoding="utf-8-sig", newline="") as file:
        for row in csv.DictReader(file):
            date = row["date"]

            if date in seen_dates:
                raise ValueError(f"Duplicate date: {date}")

            seen_dates.add(date)

            actual = float(row["revenue_usd"])
            expected = float(row["expected_revenue_usd"] or "nan")
            stddev = float(row["revenue_stddev_usd"] or "nan")
            days = int(row["baseline_days"])

            anomaly = detect_anomaly(actual, expected, stddev, days)

            if anomaly.severity == Severity.INSUFFICIENT_DATA:
                priority = BusinessPriority(
                    Priority.UNASSESSED,
                    "Validate baseline data",
                )
                gap = None
                gap_pct = None
            else:
                impact = estimate_impact(actual, expected)

                gap = impact.observed_gap_usd
                gap_pct = impact.gap_pct

                priority = classify_priority(
                    anomaly.severity,
                    gap,
                    gap_pct,
                )

            recommendation = generate_recommendation(
                priority,
                causes.get(date),
            )

            counts[recommendation.priority] += 1

            actionable = recommendation.priority in (
                Priority.P0,
                Priority.P1,
                Priority.P2,
            )

            if actionable:
                owners[recommendation.owner] += 1
                flagged_gap += gap or 0.0

                print(
                    f"{date} | "
                    f"{recommendation.priority.value} | "
                    f"${gap:,.2f} | "
                    f"{recommendation.owner} | "
                    f"{recommendation.response_minutes} min"
                )

            if priority.priority == Priority.UNASSESSED:
                evidence_status = "INSUFFICIENT_DATA"
            elif not actionable:
                evidence_status = "ROUTINE_MONITORING"
            elif date not in causes:
                evidence_status = "UNDETERMINED"
            else:
                evidence_status = "INVESTIGATION_HYPOTHESIS"

            rows.append(
                {
                    "date": date,
                    "severity": anomaly.severity.value,
                    "priority": recommendation.priority.value,
                    "revenue_gap_usd": gap,
                    "revenue_gap_pct": gap_pct,
                    "suspected_cause": recommendation.suspected_cause,
                    "owner": recommendation.owner,
                    "response_minutes": recommendation.response_minutes,
                    "recommended_actions": " | ".join(recommendation.actions),
                    "evidence": recommendation.evidence,
                    "verification_metric": recommendation.verification_metric,
                    "escalation": recommendation.escalation,
                    "requires_human_approval": (recommendation.requires_human_approval),
                    "evidence_status": evidence_status,
                }
            )

    if not rows:
        raise ValueError("No historical observations found")

    unmatched_dates = set(causes) - seen_dates

    if unmatched_dates:
        raise ValueError(f"Unmatched diagnostic dates: {sorted(unmatched_dates)}")

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)

    print("\nRECOMMENDATION SUMMARY")
    print("-" * 90)

    for priority in Priority:
        print(f"{priority.value:>10} | Days: {counts[priority]}")

    print("\nACTIONABLE RECOMMENDATIONS BY TEAM")
    print("-" * 90)

    for owner, count in owners.most_common():
        print(f"{owner}: {count}")

    print(f"\nHistorical observations: {len(rows)}")
    print(f"Actionable recommendations: {sum(owners.values())}")
    print(f"Total flagged revenue gap: ${flagged_gap:,.2f}")
    print(f"Output file: {OUTPUT}")
    print("Execution mode: ADVISORY ONLY")
    print("Human approval: REQUIRED")


if __name__ == "__main__":
    main()
