"""Evaluate bounded selections on bundled historical cases with no automatic retries."""

import argparse
import asyncio
import json
import os
from pathlib import Path
from time import perf_counter

from pydantic import SecretStr

from pulse.agents.investigation import baseline, investigate
from pulse.agents.providers.gemini import GeminiLLMProvider
from scripts.evaluate_ai import sample, usage_summary


async def evaluate(provider, limit, *, delay=0, skip=0):
    if not 1 <= limit <= 11:
        raise ValueError("Select between one and eleven incidents")
    cases = sorted(sample(), key=lambda c: c.financial.revenue_gap_usd, reverse=True)
    if skip < 0 or skip + limit > len(cases):
        raise ValueError("Requested range exceeds the bundled cases")
    records = []
    for case in cases[skip : skip + limit]:
        if records and delay:
            await asyncio.sleep(delay)
        reference = baseline(case)
        start = perf_counter()
        result = await investigate(case, provider)
        ok = result["mode"] == provider.name.value and "fallback" not in result
        records.append(
            {
                "incident_id": case.incident_id,
                "seconds": round(perf_counter() - start, 3),
                "accepted": ok,
                "fallback": result.get("fallback"),
                "rank": result["hypothesis"]["rank"] if ok else None,
                "action_index": case.response.recommended_actions.index(result["action"]) + 1
                if ok
                else None,
                "matches_rules": (
                    result["hypothesis"] == reference["hypothesis"]
                    and result["action"] == reference["action"]
                )
                if ok
                else None,
                "usage": result.get("usage"),
            }
        )
        if result.get("fallback") in {
            "ProviderAuthenticationError",
            "ProviderRateLimitError",
            "ProviderUnavailableError",
            "ProviderConfigurationError",
        }:
            break
    return {
        "model": provider.model,
        "skipped": skip,
        "requested_limit": limit,
        "attempted": len(records),
        "accepted": sum(r["accepted"] for r in records),
        "matches_rules": sum(r["matches_rules"] is True for r in records),
        "usage": usage_summary(records),
        "cases": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True)
    parser.add_argument("--send-samples", type=int, choices=range(1, 12), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--skip", type=int, default=0, help="Skip this many cases in descending gap order"
    )
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Choose a new report file")
    provider = GeminiLLMProvider(
        args.model, SecretStr(os.environ["PULSE_LLM_GEMINI_API_KEY"]), allow_external_requests=True
    )
    result = asyncio.run(evaluate(provider, args.send_samples, delay=15, skip=args.skip))
    with args.output.open("x", encoding="utf8") as file:
        json.dump(result, file, indent=2)
    print(json.dumps(result))
    if result["accepted"] != args.send_samples:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
