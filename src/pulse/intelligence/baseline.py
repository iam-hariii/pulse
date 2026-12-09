"""Rolling historical baselines for business metrics."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite
from statistics import mean, stdev


@dataclass(frozen=True)
class MetricBaseline:
    actual: float
    expected: float | None
    stddev: float | None
    deviation_pct: float | None
    z_score: float | None
    observations: int


def calculate_baseline(
    actual: float,
    history: Sequence[float],
    window: int = 14,
) -> MetricBaseline:
    if window < 2:
        raise ValueError("Window must be at least two")

    if not isfinite(actual) or actual < 0:
        raise ValueError("Invalid actual value")

    values = list(history[-window:])

    if any(not isfinite(value) or value < 0 for value in values):
        raise ValueError("Invalid historical values")

    observations = len(values)

    if observations < window:
        return MetricBaseline(
            actual=actual,
            expected=None,
            stddev=None,
            deviation_pct=None,
            z_score=None,
            observations=observations,
        )

    expected = mean(values)
    deviation = stdev(values)

    deviation_pct = (actual - expected) / expected * 100 if expected > 0 else None

    z_score = (actual - expected) / deviation if deviation > 0 else None

    return MetricBaseline(
        actual=actual,
        expected=expected,
        stddev=deviation,
        deviation_pct=deviation_pct,
        z_score=z_score,
        observations=observations,
    )
