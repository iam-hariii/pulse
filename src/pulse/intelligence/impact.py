"""Financial exposure and recovery scenario estimation."""

from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class FinancialImpact:
    observed_gap_usd: float
    gap_pct: float
    projected_exposure_usd: float
    conservative_recovery_usd: float
    moderate_recovery_usd: float
    optimistic_recovery_usd: float


def estimate_impact(
    actual_revenue: float,
    expected_revenue: float,
    duration_hours: float = 24.0,
    projection_hours: float = 24.0,
) -> FinancialImpact:
    values = (
        actual_revenue,
        expected_revenue,
        duration_hours,
        projection_hours,
    )

    if not all(isfinite(value) for value in values):
        raise ValueError("Inputs must be finite")

    if actual_revenue < 0 or expected_revenue <= 0:
        raise ValueError("Invalid revenue values")

    if duration_hours <= 0 or projection_hours <= 0:
        raise ValueError("Invalid duration")

    gap = max(expected_revenue - actual_revenue, 0.0)
    gap_pct = gap / expected_revenue * 100

    hourly_gap = gap / duration_hours
    exposure = hourly_gap * projection_hours

    return FinancialImpact(
        observed_gap_usd=round(gap, 2),
        gap_pct=round(gap_pct, 2),
        projected_exposure_usd=round(exposure, 2),
        conservative_recovery_usd=round(gap * 0.25, 2),
        moderate_recovery_usd=round(gap * 0.50, 2),
        optimistic_recovery_usd=round(gap * 0.75, 2),
    )
