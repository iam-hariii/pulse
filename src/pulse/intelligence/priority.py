"""Business priority classification for revenue anomalies."""

from dataclasses import dataclass
from enum import Enum
from math import isfinite

from pulse.intelligence.anomaly import Severity


class Priority(str, Enum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    UNASSESSED = "UNASSESSED"


@dataclass(frozen=True)
class PriorityPolicy:
    high_gap_usd: float = 5000.0
    severe_decline_pct: float = 80.0

    def __post_init__(self):
        if not isfinite(self.high_gap_usd) or self.high_gap_usd <= 0:
            raise ValueError("Invalid financial threshold")

        if not 0 < self.severe_decline_pct <= 100:
            raise ValueError("Invalid decline threshold")


DEFAULT_PRIORITY_POLICY = PriorityPolicy()


@dataclass(frozen=True)
class BusinessPriority:
    priority: Priority
    recommended_action: str


def classify_priority(
    severity: Severity,
    revenue_gap_usd: float,
    decline_pct: float,
    policy: PriorityPolicy = DEFAULT_PRIORITY_POLICY,
) -> BusinessPriority:
    if (
        not isfinite(revenue_gap_usd)
        or not isfinite(decline_pct)
        or revenue_gap_usd < 0
        or not 0 <= decline_pct <= 100
    ):
        raise ValueError("Invalid business impact inputs")

    if severity == Severity.INSUFFICIENT_DATA:
        return BusinessPriority(
            Priority.UNASSESSED,
            "Validate baseline data",
        )

    if severity == Severity.NORMAL:
        return BusinessPriority(
            Priority.P3,
            "Continue routine monitoring",
        )

    high_gap = revenue_gap_usd >= policy.high_gap_usd

    severe_decline = decline_pct >= policy.severe_decline_pct

    if severity == Severity.CRITICAL and high_gap:
        return BusinessPriority(
            Priority.P0,
            "Investigate immediately",
        )

    if severity == Severity.CRITICAL or high_gap or severe_decline:
        return BusinessPriority(
            Priority.P1,
            "Prioritize urgent investigation",
        )

    return BusinessPriority(
        Priority.P2,
        "Schedule business investigation",
    )
