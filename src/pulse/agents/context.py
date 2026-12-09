"""Validated evidence contracts for AI-assisted incident analysis."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from pulse.intelligence.anomaly import Severity
from pulse.intelligence.priority import Priority


class ContextModel(BaseModel):
    """Common validation policy for incident context models."""

    model_config = ConfigDict(
        frozen=True,
        extra="forbid",
        allow_inf_nan=False,
        str_strip_whitespace=True,
    )


class FinancialContext(ContextModel):
    expected_revenue_usd: float = Field(gt=0)
    actual_revenue_usd: float = Field(ge=0)
    revenue_gap_usd: float = Field(ge=0)
    revenue_gap_pct: float = Field(ge=0, le=100)

    @model_validator(mode="after")
    def validate_gap(self):
        expected_gap = max(
            self.expected_revenue_usd - self.actual_revenue_usd,
            0.0,
        )

        expected_pct = expected_gap / self.expected_revenue_usd * 100

        if abs(self.revenue_gap_usd - expected_gap) > 0.02:
            raise ValueError("Revenue gap does not reconcile")

        if abs(self.revenue_gap_pct - expected_pct) > 0.02:
            raise ValueError("Revenue gap percentage does not reconcile")

        return self


class StatisticalEvidence(ContextModel):
    metric: str = Field(min_length=1)
    actual: float = Field(ge=0)
    expected: float = Field(ge=0)
    stddev: float = Field(ge=0)
    deviation_pct: float | None = None
    z_score: float | None = None


class RevenueDriverContext(ContextModel):
    traffic_impact_usd: float
    purchase_rate_impact_usd: float
    purchase_value_impact_usd: float
    revenue_change_usd: float

    primary_driver: Literal[
        "traffic",
        "purchase_rate",
        "purchase_value",
        "none",
    ]

    reconciliation_error: float

    @model_validator(mode="after")
    def validate_attribution(self):
        total = (
            self.traffic_impact_usd + self.purchase_rate_impact_usd + self.purchase_value_impact_usd
        )

        if abs(total - self.revenue_change_usd) > 0.02:
            raise ValueError("Revenue attribution does not reconcile")

        if abs(self.reconciliation_error) > 0.02:
            raise ValueError("Excessive attribution reconciliation error")

        return self


class DiagnosticHypothesis(ContextModel):
    rank: int = Field(ge=1)
    suspected_cause: str = Field(min_length=1)
    metric: str = Field(min_length=1)
    actual: float = Field(ge=0)
    expected: float = Field(gt=0)
    deviation_pct: float = Field(ge=-100, le=0)
    recommendation: str = Field(min_length=1)

    evidence_status: Literal["INVESTIGATION_HYPOTHESIS"] = "INVESTIGATION_HYPOTHESIS"


class ResponseContext(ContextModel):
    owner: str = Field(min_length=1)
    response_minutes: int = Field(gt=0)
    recommended_actions: tuple[str, ...] = Field(min_length=1)
    verification_metric: str = Field(min_length=1)
    escalation: str = Field(min_length=1)
    requires_human_approval: Literal[True] = True


class IncidentContext(ContextModel):
    schema_version: Literal["1.0"] = "1.0"

    incident_id: str = Field(min_length=1)
    observation_date: date

    source_type: Literal[
        "historical",
        "synthetic",
        "live",
    ]

    source_name: str = Field(min_length=1)

    severity: Severity
    priority: Priority
    baseline_days: int = Field(ge=2)

    financial: FinancialContext
    statistical_evidence: tuple[StatisticalEvidence, ...] = Field(min_length=1)

    revenue_drivers: RevenueDriverContext | None = None
    hypotheses: tuple[DiagnosticHypothesis, ...] = ()

    response: ResponseContext

    evidence_status: Literal[
        "INVESTIGATION_HYPOTHESIS",
        "UNDETERMINED",
    ]

    limitations: tuple[str, ...] = Field(min_length=1)

    execution_mode: Literal["ADVISORY_ONLY"] = "ADVISORY_ONLY"

    @model_validator(mode="after")
    def validate_incident(self):
        if self.priority not in (
            Priority.P0,
            Priority.P1,
            Priority.P2,
        ):
            raise ValueError("Incident must have an actionable priority")

        if self.severity not in (
            Severity.WARNING,
            Severity.CRITICAL,
        ):
            raise ValueError("Incident must have actionable severity")

        ranks = [hypothesis.rank for hypothesis in self.hypotheses]

        if ranks != list(range(1, len(ranks) + 1)):
            raise ValueError("Hypothesis ranks must be sequential")

        metrics = [evidence.metric for evidence in self.statistical_evidence]

        if len(metrics) != len(set(metrics)):
            raise ValueError("Duplicate statistical evidence metrics")

        if self.hypotheses:
            if self.evidence_status != "INVESTIGATION_HYPOTHESIS":
                raise ValueError("Hypothesis evidence status mismatch")
        elif self.evidence_status != "UNDETERMINED":
            raise ValueError("Missing diagnostic hypotheses")

        if self.revenue_drivers is not None:
            expected_change = (
                self.financial.actual_revenue_usd - self.financial.expected_revenue_usd
            )

            if abs(self.revenue_drivers.revenue_change_usd - expected_change) > 0.02:
                raise ValueError("Financial driver context mismatch")

        return self
