"""Summarize a single environment's selected interval of Pulse JSON logs."""

import argparse
import json
from pathlib import Path


def summarize(lines, environment):
    total = errors = slow = 0
    for line in lines:
        row = json.loads(line)
        if (
            row.get("service") != "pulse"
            or row.get("environment") != environment
            or row.get("event") != "request"
            or row["route"] == "/health"
        ):
            continue
        status = row["status"]
        if 400 <= status < 500:
            continue
        total += 1
        if status >= 500:
            errors += 1
        elif row["duration_ms"] > 1000:
            slow += 1
    successful = total - errors
    return {
        "eligible": total,
        "server_errors": errors,
        "slow_successes": slow,
        "availability": successful / total if total else None,
        "within_one_second": (successful - slow) / successful if successful else None,
        "availability_target_met": errors * 1000 <= total if total else None,
        "latency_target_met": slow * 20 <= successful if successful else None,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--environment", required=True)
    args = parser.parse_args()
    with args.file.open(encoding="utf8") as lines:
        print(json.dumps(summarize(lines, args.environment)))
