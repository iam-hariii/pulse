"""Build validated AI incident contexts from historical evidence."""

import csv
from collections import defaultdict
from pathlib import Path

from pulse.agents.context import (
    DiagnosticHypothesis,
    FinancialContext,
    IncidentContext,
    ResponseContext,
    RevenueDriverContext,
    StatisticalEvidence,
)
from pulse.intelligence.anomaly import Severity
from pulse.intelligence.priority import Priority

FEATURE_METRICS = (
    "sessions",
    "product_views",
    "add_to_cart",
    "checkouts",
    "payment_info_events",
    "purchases",
    "revenue_per_purchase_event_usd",
)

ACTIONABLE_PRIORITIES = {
    Priority.P0,
    Priority.P1,
    Priority.P2,
}

SOURCE_NAME = "bigquery-public-data.ga4_obfuscated_sample_ecommerce"

LIMITATIONS = (
    "Historical obfuscated ecommerce sample data.",
    "Revenue gaps are baseline-relative estimates, not audited losses.",
    "Diagnostic signals are investigation hypotheses, not proven causes.",
    "Event-count ratios are not verified session-level conversion rates.",
    "Payment gateway and application telemetry are unavailable.",
    "Recommendations require human approval before execution.",
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = list(csv.DictReader(file))

    if not rows:
        raise ValueError(f"Empty dataset: {path}")

    return rows


def index_by_date(
    rows: list[dict[str, str]],
) -> dict[str, dict[str, str]]:
    indexed = {}

    for row in rows:
        day = row["date"]

        if day in indexed:
            raise ValueError(f"Duplicate observation date: {day}")

        indexed[day] = row

    return indexed


def optional_float(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None

    return float(value)


def require_match(
    first: float,
    second: float,
    label: str,
    tolerance: float = 0.02,
) -> None:
    from math import isfinite

    if not isfinite(first) or not isfinite(second) or abs(first - second) > tolerance:
        raise ValueError(f"{label} mismatch: {first} versus {second}")


def build_statistical_evidence(
    baseline: dict[str, str],
    features: dict[str, str],
) -> tuple[StatisticalEvidence, ...]:
    evidence = [
        StatisticalEvidence(
            metric="revenue_usd",
            actual=float(baseline["revenue_usd"]),
            expected=float(baseline["expected_revenue_usd"]),
            stddev=float(baseline["revenue_stddev_usd"]),
            deviation_pct=optional_float(baseline["revenue_deviation_pct"]),
            z_score=optional_float(baseline["revenue_z_score"]),
        )
    ]

    for metric in FEATURE_METRICS:
        actual = optional_float(features[metric])
        expected = optional_float(features[f"{metric}_expected"])
        stddev = optional_float(features[f"{metric}_stddev"])

        if actual is None or expected is None or stddev is None:
            continue

        evidence.append(
            StatisticalEvidence(
                metric=metric,
                actual=actual,
                expected=expected,
                stddev=stddev,
                deviation_pct=optional_float(features[f"{metric}_deviation_pct"]),
                z_score=optional_float(features[f"{metric}_z_score"]),
            )
        )

    return tuple(evidence)


def build_hypotheses(
    rows: list[dict[str, str]],
) -> tuple[DiagnosticHypothesis, ...]:
    hypotheses = []

    for row in rows:
        if row["suspected_cause"] == "undetermined":
            continue

        if row["evidence_status"].strip().lower() not in (
            "hypothesis",
            "investigation_hypothesis",
        ):
            raise ValueError(f"Unexpected diagnostic status: {row['evidence_status']}")

        hypotheses.append(
            DiagnosticHypothesis(
                rank=int(row["rank"]),
                suspected_cause=row["suspected_cause"],
                metric=row["metric"],
                actual=float(row["actual"]),
                expected=float(row["expected"]),
                deviation_pct=float(row["deviation_pct"]),
                recommendation=row["recommendation"],
            )
        )

    return tuple(sorted(hypotheses, key=lambda item: item.rank))


def build_revenue_drivers(
    row: dict[str, str],
    financial: FinancialContext,
) -> RevenueDriverContext:
    require_match(
        float(row["expected_revenue_usd"]),
        financial.expected_revenue_usd,
        "Expected driver revenue",
    )

    require_match(
        float(row["actual_revenue_usd"]),
        financial.actual_revenue_usd,
        "Actual driver revenue",
    )

    return RevenueDriverContext(
        traffic_impact_usd=float(row["traffic_impact_usd"]),
        purchase_rate_impact_usd=float(row["purchase_rate_impact_usd"]),
        purchase_value_impact_usd=float(row["purchase_value_impact_usd"]),
        revenue_change_usd=float(row["revenue_change_usd"]),
        primary_driver=row["primary_driver"],
        reconciliation_error=float(row["reconciliation_error"]),
    )


def build_response(
    row: dict[str, str],
) -> ResponseContext:
    approval = row["requires_human_approval"].strip().lower()

    if approval != "true":
        raise ValueError("Human approval must be required")

    actions = tuple(
        action.strip() for action in row["recommended_actions"].split(" | ") if action.strip()
    )

    return ResponseContext(
        owner=row["owner"],
        response_minutes=int(row["response_minutes"]),
        recommended_actions=actions,
        verification_metric=row["verification_metric"],
        escalation=row["escalation"],
        requires_human_approval=True,
    )


def build_historical_contexts(
    data_dir: Path = Path("data"),
) -> list[IncidentContext]:
    raw = data_dir / "raw"
    generated = data_dir / "generated"

    baselines = index_by_date(read_csv(raw / "historical_revenue_baseline.csv"))

    features = index_by_date(read_csv(generated / "historical_feature_baseline.csv"))

    drivers = index_by_date(read_csv(generated / "historical_revenue_drivers.csv"))

    recommendations = index_by_date(read_csv(generated / "historical_recommendations.csv"))

    causes = defaultdict(list)

    for row in read_csv(generated / "historical_root_causes.csv"):
        causes[row["date"]].append(row)

    if set(recommendations) != set(baselines):
        raise ValueError("Recommendation and baseline dates do not match")

    if set(features) != set(baselines):
        raise ValueError("Feature and revenue baseline dates do not match")

    if set(drivers) - set(baselines):
        raise ValueError("Unmatched revenue driver dates")

    if set(causes) - set(baselines):
        raise ValueError("Unmatched diagnostic dates")

    contexts = []

    for day, recommendation in sorted(recommendations.items()):
        priority = Priority(recommendation["priority"])

        if priority not in ACTIONABLE_PRIORITIES:
            continue

        if day not in drivers:
            raise ValueError(f"Missing revenue attribution for {day}")

        baseline = baselines[day]
        feature = features[day]

        require_match(
            float(baseline["revenue_usd"]),
            float(feature["revenue_usd"]),
            f"Actual revenue on {day}",
        )

        require_match(
            float(baseline["expected_revenue_usd"]),
            float(feature["revenue_usd_expected"]),
            f"Expected revenue on {day}",
        )

        if int(baseline["baseline_days"]) != int(feature["baseline_days"]):
            raise ValueError(f"Baseline window mismatch on {day}")

        financial = FinancialContext(
            expected_revenue_usd=float(baseline["expected_revenue_usd"]),
            actual_revenue_usd=float(baseline["revenue_usd"]),
            revenue_gap_usd=float(recommendation["revenue_gap_usd"]),
            revenue_gap_pct=float(recommendation["revenue_gap_pct"]),
        )

        hypotheses = build_hypotheses(causes[day])

        if hypotheses:
            if recommendation["suspected_cause"] != hypotheses[0].suspected_cause:
                raise ValueError(f"Primary hypothesis mismatch on {day}")
        elif recommendation["suspected_cause"] != "undetermined":
            raise ValueError(f"Unsupported recommendation cause on {day}")

        for cause in causes[day]:
            require_match(
                float(cause["revenue_gap_usd"]),
                financial.revenue_gap_usd,
                f"Diagnostic revenue gap on {day}",
            )

        context = IncidentContext(
            incident_id=f"PULSE-HIST-{day.replace('-', '')}",
            observation_date=day,
            source_type="historical",
            source_name=SOURCE_NAME,
            severity=Severity(recommendation["severity"]),
            priority=priority,
            baseline_days=int(baseline["baseline_days"]),
            financial=financial,
            statistical_evidence=build_statistical_evidence(
                baseline,
                feature,
            ),
            revenue_drivers=build_revenue_drivers(
                drivers[day],
                financial,
            ),
            hypotheses=hypotheses,
            response=build_response(recommendation),
            evidence_status=recommendation["evidence_status"],
            limitations=LIMITATIONS,
        )

        contexts.append(context)

    return contexts
