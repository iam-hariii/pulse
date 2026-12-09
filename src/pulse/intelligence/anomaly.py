"""Configurable historical revenue anomaly detection."""

from dataclasses import dataclass
from enum import Enum
from math import isfinite


class Severity(str, Enum):
    NORMAL = "normal"
    WARNING = "warning"
    CRITICAL = "critical"
    INSUFFICIENT_DATA = "insufficient_data"


@dataclass(frozen=True)
class DetectionPolicy:
    warning_z: float = -1.25
    critical_z: float = -2.0
    minimum_decline_pct: float = 30.0
    minimum_baseline_days: int = 14

    def __post_init__(self):
        if not (
            isfinite(self.critical_z)
            and isfinite(self.warning_z)
            and self.critical_z < self.warning_z < 0
        ):
            raise ValueError("Invalid Z-score thresholds")

        if not 0 < self.minimum_decline_pct <= 100:
            raise ValueError("Invalid decline threshold")

        if self.minimum_baseline_days < 2:
            raise ValueError("Invalid baseline window")


DEFAULT_POLICY = DetectionPolicy()

LEGACY_POLICY = DetectionPolicy(
    warning_z=-1.5,
)


@dataclass(frozen=True)
class AnomalyResult:
    severity: Severity
    revenue_gap_usd: float
    deviation_pct: float
    z_score: float


def detect_anomaly(
    actual: float,
    expected: float,
    stddev: float,
    baseline_days: int,
    policy: DetectionPolicy = DEFAULT_POLICY,
) -> AnomalyResult:
    if (
        baseline_days < policy.minimum_baseline_days
        or not all(isfinite(value) for value in (actual, expected, stddev))
        or expected <= 0
        or stddev <= 0
        or actual < 0
    ):
        return AnomalyResult(Severity.INSUFFICIENT_DATA, 0.0, 0.0, 0.0)

    gap = max(expected - actual, 0.0)
    deviation = (actual - expected) / expected * 100
    z_score = (actual - expected) / stddev

    significant_decline = deviation <= -policy.minimum_decline_pct

    if z_score <= policy.critical_z and significant_decline:
        severity = Severity.CRITICAL
    elif z_score <= policy.warning_z and significant_decline:
        severity = Severity.WARNING
    else:
        severity = Severity.NORMAL

    return AnomalyResult(
        severity=severity,
        revenue_gap_usd=round(gap, 2),
        deviation_pct=round(deviation, 2),
        z_score=round(z_score, 4),
    )
