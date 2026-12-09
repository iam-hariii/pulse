"""Evidence-based business response recommendations."""

from dataclasses import dataclass

from pulse.intelligence.priority import BusinessPriority, Priority
from pulse.intelligence.root_cause import RootCauseSignal


@dataclass(frozen=True)
class ActionPlaybook:
    owner: str
    actions: tuple[str, ...]
    verification_metric: str


@dataclass(frozen=True)
class ActionRecommendation:
    priority: Priority
    suspected_cause: str
    owner: str
    response_minutes: int | None
    actions: tuple[str, ...]
    evidence: str
    verification_metric: str
    escalation: str
    requires_human_approval: bool


PLAYBOOKS = {
    "traffic_decline": ActionPlaybook(
        owner="Growth and Marketing",
        actions=(
            "Review acquisition channel performance.",
            "Check campaign delivery and website availability.",
            "Validate traffic tracking instrumentation.",
        ),
        verification_metric="sessions",
    ),
    "product_engagement_weakness": ActionPlaybook(
        owner="Product and UX",
        actions=(
            "Review landing page performance.",
            "Investigate product discovery and page errors.",
            "Validate product view instrumentation.",
        ),
        verification_metric="product_views/sessions",
    ),
    "purchase_intent_weakness": ActionPlaybook(
        owner="Merchandising",
        actions=(
            "Review product pricing and availability.",
            "Investigate add-to-cart functionality.",
            "Evaluate product assortment and promotions.",
        ),
        verification_metric="add_to_cart/product_views",
    ),
    "checkout_friction": ActionPlaybook(
        owner="Checkout Engineering",
        actions=(
            "Review cart and checkout application logs.",
            "Investigate checkout latency and validation errors.",
            "Review recent checkout deployments.",
        ),
        verification_metric="checkouts/add_to_cart",
    ),
    "payment_progression_weakness": ActionPlaybook(
        owner="Payments Engineering",
        actions=(
            "Investigate payment form errors.",
            "Review available payment gateway telemetry.",
            "Validate payment progression instrumentation.",
        ),
        verification_metric="payment_info_events/checkouts",
    ),
    "purchase_completion_weakness": ActionPlaybook(
        owner="Transaction Engineering",
        actions=(
            "Review transaction completion logs.",
            "Investigate payment authorization failures.",
            "Validate purchase event delivery.",
        ),
        verification_metric="purchases/payment_info_events",
    ),
    "purchase_value_decline": ActionPlaybook(
        owner="Commercial Analytics",
        actions=(
            "Review discounts and promotional changes.",
            "Investigate changes in product mix.",
            "Validate recorded purchase revenue.",
        ),
        verification_metric="revenue_per_purchase_event_usd",
    ),
}

DEFAULT_PLAYBOOK = ActionPlaybook(
    owner="Business Operations",
    actions=(
        "Validate data quality and baseline reliability.",
        "Review available business and technical telemetry.",
        "Assign an investigation owner.",
    ),
    verification_metric="revenue_usd",
)

RESPONSE_TARGETS = {
    Priority.P0: 15,
    Priority.P1: 60,
    Priority.P2: 1440,
    Priority.P3: None,
    Priority.UNASSESSED: None,
}

ESCALATION_POLICIES = {
    Priority.P0: "Notify incident lead and business leadership.",
    Priority.P1: "Notify responsible team lead.",
    Priority.P2: "Create an investigation task.",
    Priority.P3: "Continue routine monitoring.",
    Priority.UNASSESSED: "Validate data before escalation.",
}


def generate_recommendation(
    business_priority: BusinessPriority,
    signal: RootCauseSignal | None = None,
) -> ActionRecommendation:
    priority = business_priority.priority

    if priority == Priority.UNASSESSED:
        cause = "insufficient_data"
        playbook = DEFAULT_PLAYBOOK
        evidence = "Insufficient baseline data for assessment."
    elif priority == Priority.P3:
        cause = "normal"
        playbook = ActionPlaybook(
            owner="Business Operations",
            actions=("Continue routine monitoring.",),
            verification_metric="revenue_usd",
        )
        evidence = "No actionable revenue anomaly classified."
    elif signal is None:
        cause = "undetermined"
        playbook = DEFAULT_PLAYBOOK
        evidence = "No supporting diagnostic signal available."
    else:
        cause = signal.cause
        playbook = PLAYBOOKS.get(cause, DEFAULT_PLAYBOOK)
        evidence = (
            f"{signal.metric}: "
            f"actual={signal.actual:.4f}, "
            f"expected={signal.expected:.4f}, "
            f"deviation={signal.deviation_pct:.2f}%."
        )

    return ActionRecommendation(
        priority=priority,
        suspected_cause=cause,
        owner=playbook.owner,
        response_minutes=RESPONSE_TARGETS[priority],
        actions=playbook.actions,
        evidence=evidence,
        verification_metric=playbook.verification_metric,
        escalation=ESCALATION_POLICIES[priority],
        requires_human_approval=True,
    )
