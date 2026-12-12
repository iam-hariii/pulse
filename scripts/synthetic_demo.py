"""Generate independent demo inputs in a fresh build directory."""

from datetime import date, timedelta
from pathlib import Path

from pulse.agents.context import IncidentContext


def generate(root):
    raw = root / "data/raw"
    generated = root / "data/generated"
    raw.mkdir(parents=True, exist_ok=True)
    generated.mkdir(parents=True, exist_ok=True)
    start = date(2026, 1, 1)
    gaps = {35: 250, 45: 400, 55: 150}
    action = "Compare checkout success by region and device."
    with (
        (raw / "historical_daily_metrics.csv").open("x", encoding="utf8") as daily,
        (generated / "historical_incident_contexts.jsonl").open("x", encoding="utf8") as contexts,
    ):
        daily.write("date,revenue_usd\n")
        for i in range(63):
            day = start + timedelta(days=i)
            gap = gaps.get(i, 0)
            actual = 1000 - gap
            daily.write(f"{day},{actual}\n")
            if not gap:
                continue
            case = IncidentContext.model_validate(
                {
                    "incident_id": f"PULSE-DEMO-{day:%Y%m%d}",
                    "observation_date": day,
                    "source_type": "synthetic",
                    "source_name": "Pulse synthetic checkout",
                    "severity": "warning",
                    "priority": "P2",
                    "baseline_days": 7,
                    "financial": {
                        "expected_revenue_usd": 1000,
                        "actual_revenue_usd": actual,
                        "revenue_gap_usd": gap,
                        "revenue_gap_pct": gap / 10,
                    },
                    "statistical_evidence": [
                        {
                            "metric": "revenue_usd",
                            "actual": actual,
                            "expected": 1000,
                            "stddev": 0,
                            "deviation_pct": -gap / 10,
                        }
                    ],
                    "hypotheses": [
                        {
                            "rank": 1,
                            "suspected_cause": "checkout_friction",
                            "metric": "revenue_usd",
                            "actual": actual,
                            "expected": 1000,
                            "deviation_pct": -gap / 10,
                            "recommendation": action,
                        }
                    ],
                    "response": {
                        "owner": "Checkout",
                        "response_minutes": 60,
                        "recommended_actions": [action],
                        "verification_metric": "revenue_usd",
                        "escalation": "Escalate to the incident lead if the gap persists.",
                    },
                    "evidence_status": "INVESTIGATION_HYPOTHESIS",
                    "limitations": [
                        "Simulated revenue and independent payment replay. No observed loss."
                    ],
                }
            )
            contexts.write(case.model_dump_json() + "\n")


if __name__ == "__main__":
    generate(Path.cwd())
