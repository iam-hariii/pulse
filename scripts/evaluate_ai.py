"""Offline contract evaluation. No provider credentials or network required."""

import argparse
import asyncio
import json
from collections import Counter
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile

from pulse.agents.context import IncidentContext
from pulse.agents.investigation import baseline, investigate
from pulse.agents.providers.mock import MockBehavior, MockLLMProvider


def sample():
    with ZipFile("fixtures/sample.zip") as archive:
        lines = archive.read("data/generated/historical_incident_contexts.jsonl").splitlines()
    return [IncidentContext.model_validate_json(line) for line in lines]


def probes(row):
    valid = {
        "incident_id": row.incident_id,
        "rank": len(row.hypotheses),
        "action": len(row.response.recommended_actions),
    }
    for name, changes in [
        ("valid", {}),
        ("unknown_action", {"action": valid["action"] + 1}),
        ("unknown_rank", {"rank": valid["rank"] + 1}),
        ("wrong_incident", {"incident_id": "different"}),
        ("invented_claim", {"claim": "unsupported"}),
        ("boolean_rank", {"rank": True}),
    ]:
        yield name, MockLLMProvider(response_content=json.dumps(valid | changes))
    yield "duplicate_field", MockLLMProvider(response_content='{"rank":0,' + json.dumps(valid)[1:])
    for behavior in (
        MockBehavior.MALFORMED_JSON,
        MockBehavior.CONTENT_FILTER,
        MockBehavior.TIMEOUT,
        MockBehavior.UNAVAILABLE,
        MockBehavior.RATE_LIMIT,
    ):
        yield behavior.value, MockLLMProvider(behavior=behavior)


def usage_summary(results, rates=None):
    usage = [r["usage"] for r in results if r.get("usage")]
    inputs = sum(u["input_tokens"] for u in usage)
    outputs = sum(u["output_tokens"] for u in usage)
    cost = None
    if rates is not None:
        if any(not rate.is_finite() or rate < 0 for rate in rates):
            raise ValueError("Use finite nonnegative rates")
        if usage:
            cost = str((inputs * rates[0] + outputs * rates[1]) / Decimal(1000000))
    return {
        "input_tokens": inputs,
        "output_tokens": outputs,
        "missing_usage": len(results) - len(usage),
        "reported_usage_estimate_usd": cost,
    }


async def evaluate(rows, rates=None):
    results, failures = [], []
    passed = Counter()
    for row in rows:
        expected = baseline(row)
        for name, provider in probes(row):
            result = await investigate(row, provider)
            results.append(result)
            target = expected.copy()
            if name == "valid":
                target.update(
                    mode="mock",
                    action=row.response.recommended_actions[-1],
                    hypothesis=row.hypotheses[-1].model_dump(mode="json"),
                )
            if all(result.get(k) == v for k, v in target.items()) and ("fallback" in result) == (
                name != "valid"
            ):
                passed[name] += 1
            else:
                failures.append([row.incident_id, name])
    return {
        "mode": "offline_mock",
        "incidents": len(rows),
        "checks": len(results),
        "passed_by_scenario": dict(passed),
        "failures": failures,
        "simulated_usage": usage_summary(results, rates),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--usd-per-million", nargs=2, type=Decimal, metavar=("INPUT", "OUTPUT"))
    parser.add_argument(
        "--saved-analysis", type=Path, help="Summarize a prior build without calling a provider"
    )
    args = parser.parse_args()
    if args.saved_analysis:
        rows = json.loads(args.saved_analysis.read_text(encoding="utf8"))["investigations"]
        groups = {}
        for row in rows:
            key = (row.get("provider"), row.get("model"))
            groups.setdefault(key, []).append(row)
        if args.usd_per_million and sum(bool(k[0]) for k in groups) > 1:
            parser.error("A single price pair cannot cover multiple models")
        print(
            json.dumps(
                [
                    {
                        "provider": p,
                        "model": m,
                        "rows": len(items),
                        "fallbacks": sum("fallback" in r for r in items),
                        "usage": usage_summary(items, args.usd_per_million),
                    }
                    for (p, m), items in groups.items()
                ],
                indent=2,
            )
        )
        return
    report = asyncio.run(evaluate(sample(), args.usd_per_million))
    output = Path("data/generated/ai_evaluation.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(report, indent=2)
    output.write_text(payload, encoding="utf8")
    print(payload)
    if report["failures"] or not report["checks"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
