from dataclasses import dataclass
from math import isfinite


@dataclass(frozen=True)
class RootCauseSignal:
    cause: str
    metric: str
    actual: float
    expected: float
    deviation_pct: float
    recommendation: str


STAGES = (
    (
        "traffic_decline",
        "sessions",
        None,
        "Investigate acquisition channels and traffic availability.",
    ),
    (
        "product_engagement_weakness",
        "product_views",
        "sessions",
        "Investigate product discovery and landing page performance.",
    ),
    (
        "purchase_intent_weakness",
        "add_to_cart",
        "product_views",
        "Investigate pricing, inventory and product engagement.",
    ),
    (
        "checkout_friction",
        "checkouts",
        "add_to_cart",
        "Investigate cart and checkout progression.",
    ),
    (
        "payment_progression_weakness",
        "payment_info_events",
        "checkouts",
        "Investigate payment form errors and payment progression.",
    ),
    (
        "purchase_completion_weakness",
        "purchases",
        "payment_info_events",
        "Investigate purchase completion and transaction errors.",
    ),
    (
        "purchase_value_decline",
        "revenue_per_purchase_event_usd",
        None,
        "Investigate discounts, product mix and purchase values.",
    ),
)


def safe_ratio(
    numerator: float,
    denominator: float,
) -> float | None:
    if not isfinite(numerator) or not isfinite(denominator):
        return None

    if numerator < 0 or denominator <= 0:
        return None

    return numerator / denominator


def diagnose_root_causes(
    actual: dict[str, float],
    expected: dict[str, float],
    decline_threshold_pct: float = 20.0,
) -> list[RootCauseSignal]:
    if not isfinite(decline_threshold_pct) or not 0 < decline_threshold_pct <= 100:
        raise ValueError("Invalid decline threshold")

    signals: list[RootCauseSignal] = []

    for cause, metric, denominator, recommendation in STAGES:
        actual_value = actual.get(metric, float("nan"))
        expected_value = expected.get(metric, float("nan"))

        if denominator is not None:
            actual_value = safe_ratio(
                actual_value,
                actual.get(denominator, float("nan")),
            )
            expected_value = safe_ratio(
                expected_value,
                expected.get(denominator, float("nan")),
            )

        if actual_value is None or expected_value is None:
            continue

        relative = safe_ratio(actual_value, expected_value)

        if relative is None:
            continue

        deviation = (relative - 1) * 100

        if deviation <= -decline_threshold_pct:
            signals.append(
                RootCauseSignal(
                    cause=cause,
                    metric=(metric if denominator is None else f"{metric}/{denominator}"),
                    actual=actual_value,
                    expected=expected_value,
                    deviation_pct=deviation,
                    recommendation=recommendation,
                )
            )

    return sorted(
        signals,
        key=lambda signal: signal.deviation_pct,
    )
