"""Tests for historical incident evidence assembly."""

import csv
from pathlib import Path

import pytest

from pulse.agents.historical import (
    FEATURE_METRICS,
    LIMITATIONS,
    SOURCE_NAME,
    build_historical_contexts,
    build_hypotheses,
    build_statistical_evidence,
    index_by_date,
    optional_float,
    read_csv,
    require_match,
)
from pulse.intelligence.anomaly import Severity
from pulse.intelligence.priority import Priority

DAY = "2020-12-20"

BASELINE_FILE = "raw/historical_revenue_baseline.csv"
FEATURE_FILE = "generated/historical_feature_baseline.csv"
DRIVER_FILE = "generated/historical_revenue_drivers.csv"
CAUSE_FILE = "generated/historical_root_causes.csv"
RECOMMENDATION_FILE = "generated/historical_recommendations.csv"


def write_csv(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)

    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(
            file,
            fieldnames=list(rows[0]),
        )
        writer.writeheader()
        writer.writerows(rows)


def replace_value(path, field, value):
    rows = read_csv(path)
    rows[0][field] = value
    write_csv(path, rows)


@pytest.fixture
def historical_data(tmp_path):
    data = tmp_path / "data"

    baseline = {
        "date": DAY,
        "revenue_usd": 4000,
        "expected_revenue_usd": 10000,
        "revenue_stddev_usd": 2000,
        "revenue_deviation_pct": -60,
        "revenue_z_score": -3,
        "baseline_days": 14,
    }

    features = {
        "date": DAY,
        "revenue_usd": 4000,
        "revenue_usd_expected": 10000,
        "baseline_days": 14,
    }

    for metric in FEATURE_METRICS:
        features[metric] = 50
        features[f"{metric}_expected"] = 100
        features[f"{metric}_stddev"] = 20
        features[f"{metric}_deviation_pct"] = -50
        features[f"{metric}_z_score"] = -2.5

    drivers = {
        "date": DAY,
        "expected_revenue_usd": 10000,
        "actual_revenue_usd": 4000,
        "traffic_impact_usd": -2000,
        "purchase_rate_impact_usd": -4500,
        "purchase_value_impact_usd": 500,
        "revenue_change_usd": -6000,
        "primary_driver": "purchase_rate",
        "reconciliation_error": 0,
    }

    causes = {
        "date": DAY,
        "rank": 1,
        "suspected_cause": "payment_progression_weakness",
        "metric": "payment_info_events/checkouts",
        "actual": 0.15,
        "expected": 0.30,
        "deviation_pct": -50,
        "recommendation": "Investigate payment progression.",
        "evidence_status": "hypothesis",
        "revenue_gap_usd": 6000,
    }

    recommendations = {
        "date": DAY,
        "severity": "critical",
        "priority": "P0",
        "revenue_gap_usd": 6000,
        "revenue_gap_pct": 60,
        "suspected_cause": "payment_progression_weakness",
        "owner": "Payments Engineering",
        "response_minutes": 15,
        "recommended_actions": ("Investigate payment errors. | Review telemetry."),
        "verification_metric": "payment_info_events/checkouts",
        "escalation": "Notify incident leadership.",
        "requires_human_approval": "True",
        "evidence_status": "INVESTIGATION_HYPOTHESIS",
    }

    write_csv(data / BASELINE_FILE, [baseline])
    write_csv(data / FEATURE_FILE, [features])
    write_csv(data / DRIVER_FILE, [drivers])
    write_csv(data / CAUSE_FILE, [causes])
    write_csv(data / RECOMMENDATION_FILE, [recommendations])

    return data


# CSV ingestion


def test_read_csv(tmp_path):
    path = tmp_path / "sample.csv"
    write_csv(path, [{"date": DAY, "value": 100}])

    assert read_csv(path) == [{"date": DAY, "value": "100"}]


def test_read_csv_with_bom(tmp_path):
    path = tmp_path / "sample.csv"
    path.write_text(
        "date,value\n2020-12-20,100\n",
        encoding="utf-8-sig",
    )

    assert read_csv(path)[0]["date"] == DAY


def test_empty_csv(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_text("date,value\n", encoding="utf-8")

    with pytest.raises(ValueError, match="Empty dataset"):
        read_csv(path)


def test_missing_csv(tmp_path):
    with pytest.raises(FileNotFoundError):
        read_csv(tmp_path / "missing.csv")


def test_index_by_date():
    rows = [
        {"date": "2020-12-20", "value": "100"},
        {"date": "2020-12-21", "value": "200"},
    ]

    indexed = index_by_date(rows)

    assert len(indexed) == 2
    assert indexed[DAY]["value"] == "100"


def test_duplicate_observation_date():
    rows = [
        {"date": DAY},
        {"date": DAY},
    ]

    with pytest.raises(
        ValueError,
        match="Duplicate observation date",
    ):
        index_by_date(rows)


# Numeric conversion and reconciliation


@pytest.mark.parametrize("value", [None, "", " ", "   "])
def test_optional_float_missing(value):
    assert optional_float(value) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("0", 0.0),
        ("100", 100.0),
        ("-50.25", -50.25),
        (" 12.5 ", 12.5),
    ],
)
def test_optional_float_numeric(value, expected):
    assert optional_float(value) == expected


def test_optional_float_invalid():
    with pytest.raises(ValueError):
        optional_float("invalid")


def test_require_match_exact():
    require_match(100, 100, "Revenue")


def test_require_match_within_tolerance():
    require_match(100, 100.01, "Revenue")


def test_require_match_custom_tolerance():
    require_match(100, 100.5, "Revenue", tolerance=1)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (100, 101),
        (float("nan"), 100),
        (100, float("nan")),
        (float("inf"), 100),
        (100, float("inf")),
    ],
)
def test_require_match_invalid(first, second):
    with pytest.raises(ValueError, match="Revenue mismatch"):
        require_match(first, second, "Revenue")


# Statistical evidence


def test_complete_statistical_evidence(historical_data):
    baseline = read_csv(historical_data / BASELINE_FILE)[0]
    features = read_csv(historical_data / FEATURE_FILE)[0]

    evidence = build_statistical_evidence(
        baseline,
        features,
    )

    assert len(evidence) == len(FEATURE_METRICS) + 1
    assert evidence[0].metric == "revenue_usd"
    assert evidence[0].actual == 4000
    assert evidence[0].expected == 10000
    assert evidence[0].z_score == -3


@pytest.mark.parametrize(
    "field",
    ["sessions", "sessions_expected", "sessions_stddev"],
)
def test_missing_feature_evidence(historical_data, field):
    baseline = read_csv(historical_data / BASELINE_FILE)[0]
    features = read_csv(historical_data / FEATURE_FILE)[0]

    features[field] = ""

    evidence = build_statistical_evidence(
        baseline,
        features,
    )

    assert "sessions" not in {item.metric for item in evidence}


def test_optional_statistical_fields(historical_data):
    baseline = read_csv(historical_data / BASELINE_FILE)[0]
    features = read_csv(historical_data / FEATURE_FILE)[0]

    baseline["revenue_deviation_pct"] = ""
    baseline["revenue_z_score"] = ""

    features["sessions_deviation_pct"] = ""
    features["sessions_z_score"] = ""

    evidence = build_statistical_evidence(
        baseline,
        features,
    )

    assert evidence[0].deviation_pct is None
    assert evidence[0].z_score is None

    sessions = next(item for item in evidence if item.metric == "sessions")

    assert sessions.deviation_pct is None
    assert sessions.z_score is None


# Diagnostic hypotheses


@pytest.mark.parametrize(
    "status",
    [
        "hypothesis",
        "investigation_hypothesis",
        "INVESTIGATION_HYPOTHESIS",
        " hypothesis ",
    ],
)
def test_supported_diagnostic_status(historical_data, status):
    rows = read_csv(historical_data / CAUSE_FILE)
    rows[0]["evidence_status"] = status

    hypotheses = build_hypotheses(rows)

    assert len(hypotheses) == 1
    assert hypotheses[0].evidence_status == ("INVESTIGATION_HYPOTHESIS")


def test_invalid_diagnostic_status(historical_data):
    rows = read_csv(historical_data / CAUSE_FILE)
    rows[0]["evidence_status"] = "CONFIRMED"

    with pytest.raises(
        ValueError,
        match="Unexpected diagnostic status",
    ):
        build_hypotheses(rows)


def test_undetermined_hypothesis_excluded(historical_data):
    rows = read_csv(historical_data / CAUSE_FILE)
    rows[0]["suspected_cause"] = "undetermined"

    assert build_hypotheses(rows) == ()


def test_hypotheses_sorted_by_rank(historical_data):
    first = read_csv(historical_data / CAUSE_FILE)[0]
    second = first.copy()
    second["rank"] = "2"
    second["suspected_cause"] = "traffic_decline"

    hypotheses = build_hypotheses([second, first])

    assert [item.rank for item in hypotheses] == [1, 2]


# Complete historical integration


def test_build_historical_contexts(historical_data):
    contexts = build_historical_contexts(historical_data)

    assert len(contexts) == 1

    context = contexts[0]

    assert context.incident_id == "PULSE-HIST-20201220"
    assert context.observation_date.isoformat() == DAY
    assert context.source_type == "historical"
    assert context.source_name == SOURCE_NAME
    assert context.priority == Priority.P0
    assert context.severity == Severity.CRITICAL
    assert context.baseline_days == 14

    assert context.financial.revenue_gap_usd == 6000
    assert context.financial.revenue_gap_pct == 60

    assert context.revenue_drivers is not None
    assert context.revenue_drivers.primary_driver == ("purchase_rate")

    assert context.hypotheses[0].suspected_cause == ("payment_progression_weakness")

    assert context.response.owner == "Payments Engineering"
    assert context.response.response_minutes == 15
    assert len(context.response.recommended_actions) == 2
    assert context.response.requires_human_approval is True

    assert context.limitations == LIMITATIONS
    assert context.execution_mode == "ADVISORY_ONLY"
    assert context.evidence_status == ("INVESTIGATION_HYPOTHESIS")


@pytest.mark.parametrize("priority", ["P0", "P1", "P2"])
def test_actionable_priorities(historical_data, priority):
    replace_value(
        historical_data / RECOMMENDATION_FILE,
        "priority",
        priority,
    )

    contexts = build_historical_contexts(historical_data)

    assert len(contexts) == 1
    assert contexts[0].priority == Priority(priority)


@pytest.mark.parametrize("priority", ["P3", "UNASSESSED"])
def test_non_actionable_observations_skipped(
    historical_data,
    priority,
):
    replace_value(
        historical_data / RECOMMENDATION_FILE,
        "priority",
        priority,
    )

    assert build_historical_contexts(historical_data) == []


def test_multiple_incidents_sorted(historical_data):
    second_day = "2020-12-21"

    for filename in (
        BASELINE_FILE,
        FEATURE_FILE,
        DRIVER_FILE,
        CAUSE_FILE,
        RECOMMENDATION_FILE,
    ):
        path = historical_data / filename
        first = read_csv(path)[0]
        second = first.copy()
        second["date"] = second_day

        write_csv(path, [second, first])

    contexts = build_historical_contexts(historical_data)

    assert [context.observation_date.isoformat() for context in contexts] == [DAY, second_day]


@pytest.mark.parametrize(
    ("filename", "message"),
    [
        (
            RECOMMENDATION_FILE,
            "Recommendation and baseline dates do not match",
        ),
        (
            FEATURE_FILE,
            "Feature and revenue baseline dates do not match",
        ),
        (
            DRIVER_FILE,
            "Unmatched revenue driver dates",
        ),
        (
            CAUSE_FILE,
            "Unmatched diagnostic dates",
        ),
    ],
)
def test_unmatched_dataset_dates(
    historical_data,
    filename,
    message,
):
    replace_value(
        historical_data / filename,
        "date",
        "2020-12-31",
    )

    with pytest.raises(ValueError, match=message):
        build_historical_contexts(historical_data)


def test_missing_revenue_attribution(historical_data):
    other_day = "2020-12-21"

    for filename in (
        BASELINE_FILE,
        FEATURE_FILE,
        RECOMMENDATION_FILE,
    ):
        path = historical_data / filename
        first = read_csv(path)[0]
        second = first.copy()
        second["date"] = other_day
        write_csv(path, [first, second])

    replace_value(
        historical_data / DRIVER_FILE,
        "date",
        other_day,
    )

    with pytest.raises(
        ValueError,
        match="Missing revenue attribution",
    ):
        build_historical_contexts(historical_data)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        (
            "revenue_usd",
            5000,
            "Actual revenue on",
        ),
        (
            "revenue_usd_expected",
            11000,
            "Expected revenue on",
        ),
        (
            "baseline_days",
            15,
            "Baseline window mismatch",
        ),
    ],
)
def test_feature_baseline_reconciliation(
    historical_data,
    field,
    value,
    message,
):
    replace_value(
        historical_data / FEATURE_FILE,
        field,
        value,
    )

    with pytest.raises(ValueError, match=message):
        build_historical_contexts(historical_data)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        (
            "expected_revenue_usd",
            11000,
            "Expected driver revenue mismatch",
        ),
        (
            "actual_revenue_usd",
            5000,
            "Actual driver revenue mismatch",
        ),
    ],
)
def test_driver_revenue_reconciliation(
    historical_data,
    field,
    value,
    message,
):
    replace_value(
        historical_data / DRIVER_FILE,
        field,
        value,
    )

    with pytest.raises(ValueError, match=message):
        build_historical_contexts(historical_data)


def test_primary_hypothesis_mismatch(historical_data):
    replace_value(
        historical_data / RECOMMENDATION_FILE,
        "suspected_cause",
        "traffic_decline",
    )

    with pytest.raises(
        ValueError,
        match="Primary hypothesis mismatch",
    ):
        build_historical_contexts(historical_data)


def test_unsupported_recommendation_cause(historical_data):
    replace_value(
        historical_data / CAUSE_FILE,
        "suspected_cause",
        "undetermined",
    )

    with pytest.raises(
        ValueError,
        match="Unsupported recommendation cause",
    ):
        build_historical_contexts(historical_data)


def test_diagnostic_revenue_gap_mismatch(historical_data):
    replace_value(
        historical_data / CAUSE_FILE,
        "revenue_gap_usd",
        5000,
    )

    with pytest.raises(
        ValueError,
        match="Diagnostic revenue gap",
    ):
        build_historical_contexts(historical_data)


def test_undetermined_incident(historical_data):
    replace_value(
        historical_data / CAUSE_FILE,
        "suspected_cause",
        "undetermined",
    )

    replace_value(
        historical_data / RECOMMENDATION_FILE,
        "suspected_cause",
        "undetermined",
    )

    replace_value(
        historical_data / RECOMMENDATION_FILE,
        "evidence_status",
        "UNDETERMINED",
    )

    context = build_historical_contexts(historical_data)[0]

    assert context.hypotheses == ()
    assert context.evidence_status == "UNDETERMINED"


def test_human_approval_cannot_be_disabled(historical_data):
    replace_value(
        historical_data / RECOMMENDATION_FILE,
        "requires_human_approval",
        "False",
    )

    with pytest.raises(
        ValueError,
        match="Human approval must be required",
    ):
        build_historical_contexts(historical_data)


def test_response_actions_normalized(historical_data):
    replace_value(
        historical_data / RECOMMENDATION_FILE,
        "recommended_actions",
        " Review logs. |  | Validate telemetry. ",
    )

    context = build_historical_contexts(historical_data)[0]

    assert context.response.recommended_actions == (
        "Review logs.",
        "Validate telemetry.",
    )


def test_historical_context_deterministic(historical_data):
    first = build_historical_contexts(historical_data)
    second = build_historical_contexts(historical_data)

    assert first == second
    assert first[0].model_dump_json() == (second[0].model_dump_json())


def test_default_data_directory(historical_data, monkeypatch):
    monkeypatch.chdir(historical_data.parent)

    contexts = build_historical_contexts()

    assert len(contexts) == 1
