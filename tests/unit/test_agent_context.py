"""Tests for validated AI incident context contracts."""

from copy import deepcopy
from datetime import date

import pytest
from pydantic import ValidationError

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


@pytest.fixture
def financial_data():
    return {
        "expected_revenue_usd": 10000.0,
        "actual_revenue_usd": 4000.0,
        "revenue_gap_usd": 6000.0,
        "revenue_gap_pct": 60.0,
    }


@pytest.fixture
def driver_data():
    return {
        "traffic_impact_usd": -2000.0,
        "purchase_rate_impact_usd": -4500.0,
        "purchase_value_impact_usd": 500.0,
        "revenue_change_usd": -6000.0,
        "primary_driver": "purchase_rate",
        "reconciliation_error": 0.0,
    }


@pytest.fixture
def hypothesis_data():
    return {
        "rank": 1,
        "suspected_cause": "payment_progression_weakness",
        "metric": "payment_info_events/checkouts",
        "actual": 0.15,
        "expected": 0.30,
        "deviation_pct": -50.0,
        "recommendation": "Investigate payment progression.",
    }


@pytest.fixture
def evidence_data():
    return {
        "metric": "revenue_usd",
        "actual": 4000.0,
        "expected": 10000.0,
        "stddev": 2000.0,
        "deviation_pct": -60.0,
        "z_score": -3.0,
    }


@pytest.fixture
def response_data():
    return {
        "owner": "Payments Engineering",
        "response_minutes": 15,
        "recommended_actions": (
            "Investigate payment errors.",
            "Review payment telemetry.",
        ),
        "verification_metric": "payment_info_events/checkouts",
        "escalation": "Notify incident leadership.",
        "requires_human_approval": True,
    }


@pytest.fixture
def incident_data(
    financial_data,
    driver_data,
    hypothesis_data,
    evidence_data,
    response_data,
):
    return {
        "incident_id": "PULSE-TEST-001",
        "observation_date": "2020-12-20",
        "source_type": "historical",
        "source_name": "test_dataset",
        "severity": Severity.CRITICAL,
        "priority": Priority.P0,
        "baseline_days": 14,
        "financial": financial_data,
        "statistical_evidence": (evidence_data,),
        "revenue_drivers": driver_data,
        "hypotheses": (hypothesis_data,),
        "response": response_data,
        "evidence_status": "INVESTIGATION_HYPOTHESIS",
        "limitations": ("Diagnostic signals are not proven causes.",),
    }


# Financial validation


def test_valid_financial_context(financial_data):
    context = FinancialContext(**financial_data)

    assert context.revenue_gap_usd == 6000.0
    assert context.revenue_gap_pct == 60.0


def test_financial_gap_mismatch(financial_data):
    financial_data["revenue_gap_usd"] = 5000.0

    with pytest.raises(
        ValidationError,
        match="Revenue gap does not reconcile",
    ):
        FinancialContext(**financial_data)


def test_financial_percentage_mismatch(financial_data):
    financial_data["revenue_gap_pct"] = 50.0

    with pytest.raises(
        ValidationError,
        match="Revenue gap percentage does not reconcile",
    ):
        FinancialContext(**financial_data)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("expected_revenue_usd", 0),
        ("expected_revenue_usd", -100),
        ("actual_revenue_usd", -1),
        ("revenue_gap_usd", -1),
        ("revenue_gap_pct", -1),
        ("revenue_gap_pct", 101),
        ("actual_revenue_usd", float("nan")),
        ("expected_revenue_usd", float("inf")),
    ],
)
def test_invalid_financial_values(financial_data, field, value):
    financial_data[field] = value

    with pytest.raises(ValidationError):
        FinancialContext(**financial_data)


def test_revenue_above_expectation():
    context = FinancialContext(
        expected_revenue_usd=1000,
        actual_revenue_usd=1200,
        revenue_gap_usd=0,
        revenue_gap_pct=0,
    )

    assert context.revenue_gap_usd == 0


def test_complete_revenue_decline():
    context = FinancialContext(
        expected_revenue_usd=1000,
        actual_revenue_usd=0,
        revenue_gap_usd=1000,
        revenue_gap_pct=100,
    )

    assert context.revenue_gap_pct == 100


# Statistical evidence


def test_valid_statistical_evidence(evidence_data):
    evidence = StatisticalEvidence(**evidence_data)

    assert evidence.metric == "revenue_usd"
    assert evidence.z_score == -3.0


def test_optional_statistical_values():
    evidence = StatisticalEvidence(
        metric="sessions",
        actual=100,
        expected=0,
        stddev=0,
    )

    assert evidence.deviation_pct is None
    assert evidence.z_score is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("metric", ""),
        ("metric", "   "),
        ("actual", -1),
        ("expected", -1),
        ("stddev", -1),
        ("z_score", float("inf")),
        ("deviation_pct", float("nan")),
    ],
)
def test_invalid_statistical_evidence(evidence_data, field, value):
    evidence_data[field] = value

    with pytest.raises(ValidationError):
        StatisticalEvidence(**evidence_data)


# Revenue attribution


def test_valid_revenue_drivers(driver_data):
    context = RevenueDriverContext(**driver_data)

    assert context.primary_driver == "purchase_rate"
    assert context.revenue_change_usd == -6000.0


def test_revenue_attribution_mismatch(driver_data):
    driver_data["traffic_impact_usd"] = -1000.0

    with pytest.raises(
        ValidationError,
        match="Revenue attribution does not reconcile",
    ):
        RevenueDriverContext(**driver_data)


@pytest.mark.parametrize("error", [0.5, -0.5])
def test_excessive_reconciliation_error(driver_data, error):
    driver_data["reconciliation_error"] = error

    with pytest.raises(
        ValidationError,
        match="Excessive attribution reconciliation error",
    ):
        RevenueDriverContext(**driver_data)


@pytest.mark.parametrize(
    "driver",
    ["traffic", "purchase_rate", "purchase_value", "none"],
)
def test_supported_primary_drivers(driver_data, driver):
    driver_data["primary_driver"] = driver

    context = RevenueDriverContext(**driver_data)

    assert context.primary_driver == driver


def test_unknown_primary_driver(driver_data):
    driver_data["primary_driver"] = "unknown"

    with pytest.raises(ValidationError):
        RevenueDriverContext(**driver_data)


# Diagnostic hypotheses


def test_valid_hypothesis(hypothesis_data):
    hypothesis = DiagnosticHypothesis(**hypothesis_data)

    assert hypothesis.rank == 1
    assert hypothesis.evidence_status == "INVESTIGATION_HYPOTHESIS"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("rank", 0),
        ("suspected_cause", ""),
        ("metric", ""),
        ("actual", -1),
        ("expected", 0),
        ("deviation_pct", -101),
        ("deviation_pct", 1),
        ("recommendation", ""),
        ("evidence_status", "CONFIRMED"),
    ],
)
def test_invalid_hypothesis(hypothesis_data, field, value):
    hypothesis_data[field] = value

    with pytest.raises(ValidationError):
        DiagnosticHypothesis(**hypothesis_data)


# Response and approval safety


def test_valid_response(response_data):
    response = ResponseContext(**response_data)

    assert response.owner == "Payments Engineering"
    assert response.response_minutes == 15
    assert response.requires_human_approval is True


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("owner", ""),
        ("response_minutes", 0),
        ("response_minutes", -1),
        ("recommended_actions", ()),
        ("verification_metric", ""),
        ("escalation", ""),
        ("requires_human_approval", False),
    ],
)
def test_invalid_response(response_data, field, value):
    response_data[field] = value

    with pytest.raises(ValidationError):
        ResponseContext(**response_data)


# Complete incident context


def test_valid_incident_context(incident_data):
    context = IncidentContext(**incident_data)

    assert context.schema_version == "1.0"
    assert context.incident_id == "PULSE-TEST-001"
    assert context.observation_date == date(2020, 12, 20)
    assert context.priority == Priority.P0
    assert context.severity == Severity.CRITICAL
    assert context.execution_mode == "ADVISORY_ONLY"
    assert context.response.requires_human_approval is True


@pytest.mark.parametrize(
    "source_type",
    ["historical", "synthetic", "live"],
)
def test_supported_source_types(incident_data, source_type):
    incident_data["source_type"] = source_type

    context = IncidentContext(**incident_data)

    assert context.source_type == source_type


@pytest.mark.parametrize(
    "priority",
    [Priority.P0, Priority.P1, Priority.P2],
)
def test_actionable_priorities(incident_data, priority):
    incident_data["priority"] = priority

    context = IncidentContext(**incident_data)

    assert context.priority == priority


@pytest.mark.parametrize(
    "priority",
    [Priority.P3, Priority.UNASSESSED],
)
def test_non_actionable_priority(incident_data, priority):
    incident_data["priority"] = priority

    with pytest.raises(
        ValidationError,
        match="Incident must have an actionable priority",
    ):
        IncidentContext(**incident_data)


@pytest.mark.parametrize(
    "severity",
    [Severity.WARNING, Severity.CRITICAL],
)
def test_actionable_severity(incident_data, severity):
    incident_data["severity"] = severity

    context = IncidentContext(**incident_data)

    assert context.severity == severity


@pytest.mark.parametrize(
    "severity",
    [Severity.NORMAL, Severity.INSUFFICIENT_DATA],
)
def test_non_actionable_severity(incident_data, severity):
    incident_data["severity"] = severity

    with pytest.raises(
        ValidationError,
        match="Incident must have actionable severity",
    ):
        IncidentContext(**incident_data)


def test_sequential_hypothesis_ranks(incident_data):
    second = deepcopy(incident_data["hypotheses"][0])
    second["rank"] = 2

    incident_data["hypotheses"] += (second,)

    context = IncidentContext(**incident_data)

    assert [item.rank for item in context.hypotheses] == [1, 2]


@pytest.mark.parametrize("rank", [1, 3, 5])
def test_invalid_hypothesis_ranks(incident_data, rank):
    second = deepcopy(incident_data["hypotheses"][0])
    second["rank"] = rank

    incident_data["hypotheses"] += (second,)

    with pytest.raises(
        ValidationError,
        match="Hypothesis ranks must be sequential",
    ):
        IncidentContext(**incident_data)


def test_duplicate_evidence_metrics(incident_data):
    evidence = deepcopy(incident_data["statistical_evidence"][0])

    incident_data["statistical_evidence"] += (evidence,)

    with pytest.raises(
        ValidationError,
        match="Duplicate statistical evidence metrics",
    ):
        IncidentContext(**incident_data)


def test_hypothesis_status_mismatch(incident_data):
    incident_data["evidence_status"] = "UNDETERMINED"

    with pytest.raises(
        ValidationError,
        match="Hypothesis evidence status mismatch",
    ):
        IncidentContext(**incident_data)


def test_missing_diagnostic_hypotheses(incident_data):
    incident_data["hypotheses"] = ()

    with pytest.raises(
        ValidationError,
        match="Missing diagnostic hypotheses",
    ):
        IncidentContext(**incident_data)


def test_undetermined_incident(incident_data):
    incident_data["hypotheses"] = ()
    incident_data["evidence_status"] = "UNDETERMINED"

    context = IncidentContext(**incident_data)

    assert context.hypotheses == ()
    assert context.evidence_status == "UNDETERMINED"


def test_optional_revenue_drivers(incident_data):
    incident_data["revenue_drivers"] = None

    context = IncidentContext(**incident_data)

    assert context.revenue_drivers is None


def test_financial_driver_mismatch(incident_data):
    incident_data["revenue_drivers"]["traffic_impact_usd"] = -1000
    incident_data["revenue_drivers"]["revenue_change_usd"] = -5000

    with pytest.raises(
        ValidationError,
        match="Financial driver context mismatch",
    ):
        IncidentContext(**incident_data)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("incident_id", ""),
        ("observation_date", "invalid-date"),
        ("source_name", ""),
        ("source_type", "unknown"),
        ("baseline_days", 1),
        ("statistical_evidence", ()),
        ("limitations", ()),
        ("schema_version", "2.0"),
        ("execution_mode", "AUTONOMOUS"),
        ("evidence_status", "CONFIRMED"),
    ],
)
def test_invalid_incident_fields(incident_data, field, value):
    incident_data[field] = value

    with pytest.raises(ValidationError):
        IncidentContext(**incident_data)


# Common model safety


def test_extra_fields_forbidden(incident_data):
    incident_data["unexpected_field"] = "unexpected"

    with pytest.raises(ValidationError):
        IncidentContext(**incident_data)


def test_context_is_immutable(incident_data):
    context = IncidentContext(**incident_data)

    with pytest.raises(ValidationError):
        context.incident_id = "MODIFIED"


def test_nested_context_is_immutable(incident_data):
    context = IncidentContext(**incident_data)

    with pytest.raises(ValidationError):
        context.financial.actual_revenue_usd = 9999


def test_whitespace_normalization(incident_data):
    incident_data["incident_id"] = "  PULSE-TEST-001  "

    context = IncidentContext(**incident_data)

    assert context.incident_id == "PULSE-TEST-001"


def test_json_serialization_roundtrip(incident_data):
    original = IncidentContext(**incident_data)

    serialized = original.model_dump_json()

    restored = IncidentContext.model_validate_json(serialized)

    assert restored == original


def test_deterministic_serialization(incident_data):
    first = IncidentContext(**incident_data)
    second = IncidentContext(**incident_data)

    assert first.model_dump_json() == second.model_dump_json()


def test_serialized_advisory_safety(incident_data):
    context = IncidentContext(**incident_data)

    payload = context.model_dump(mode="json")

    assert payload["execution_mode"] == "ADVISORY_ONLY"
    assert payload["response"]["requires_human_approval"] is True
    assert payload["evidence_status"] == "INVESTIGATION_HYPOTHESIS"
    assert payload["hypotheses"][0]["evidence_status"] == ("INVESTIGATION_HYPOTHESIS")
