"""Explainable revenue driver decomposition."""

from dataclasses import dataclass
from itertools import permutations
from math import isfinite, prod


@dataclass(frozen=True)
class RevenueSnapshot:
    """Aggregated business metrics for one observation."""

    sessions: float
    purchases: float
    revenue: float

    def __post_init__(self):
        values = (self.sessions, self.purchases, self.revenue)

        if any(not isfinite(value) or value < 0 for value in values):
            raise ValueError("Metrics must be finite and non-negative")

        if self.sessions == 0 and self.purchases > 0:
            raise ValueError("Purchases without sessions")

        if self.purchases == 0 and self.revenue > 0:
            raise ValueError("Revenue without purchases")


@dataclass(frozen=True)
class RevenueDecomposition:
    """Signed financial contributions of revenue drivers."""

    expected_revenue: float
    actual_revenue: float
    revenue_change: float
    traffic_impact: float
    purchase_rate_impact: float
    purchase_value_impact: float
    reconciliation_error: float
    primary_driver: str


def decompose_revenue(
    actual: RevenueSnapshot,
    expected: RevenueSnapshot,
) -> RevenueDecomposition:
    """Allocate revenue changes using exact Shapley attribution."""

    if expected.sessions <= 0 or expected.purchases <= 0:
        raise ValueError("Expected sessions and purchases must be positive")

    expected_rate = expected.purchases / expected.sessions
    expected_value = expected.revenue / expected.purchases

    actual_rate = actual.purchases / actual.sessions if actual.sessions > 0 else expected_rate

    actual_value = actual.revenue / actual.purchases if actual.purchases > 0 else expected_value

    baseline = (
        expected.sessions,
        expected_rate,
        expected_value,
    )

    observed = (
        actual.sessions,
        actual_rate,
        actual_value,
    )

    contributions = [0.0, 0.0, 0.0]

    orders = list(permutations(range(3)))

    for order in orders:
        state = list(baseline)

        for index in order:
            before = prod(state)
            state[index] = observed[index]
            after = prod(state)

            contributions[index] += after - before

    traffic, rate, value = (contribution / len(orders) for contribution in contributions)

    change = actual.revenue - expected.revenue

    drivers = {
        "traffic": traffic,
        "purchase_rate": rate,
        "purchase_value": value,
    }

    primary = min(drivers, key=lambda name: drivers[name])

    if drivers[primary] >= -1e-9:
        primary = "none"

    return RevenueDecomposition(
        expected_revenue=expected.revenue,
        actual_revenue=actual.revenue,
        revenue_change=change,
        traffic_impact=traffic,
        purchase_rate_impact=rate,
        purchase_value_impact=value,
        reconciliation_error=change - sum(contributions) / len(orders),
        primary_driver=primary,
    )
