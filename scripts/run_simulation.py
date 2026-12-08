"""Run a local business simulation and export JSONL events."""

import argparse
from collections import Counter
from pathlib import Path

from pulse.common.events import EventType
from pulse.simulation.config import SimulationConfig
from pulse.simulation.generator import BusinessEventGenerator


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sessions", type=int, default=10000)
    parser.add_argument("--incident", action="store_true")
    args = parser.parse_args()

    config = SimulationConfig(
        sessions=args.sessions,
        incident_enabled=args.incident,
    )

    generator = BusinessEventGenerator(config)

    output_dir = Path("data/generated")
    output_dir.mkdir(parents=True, exist_ok=True)

    scenario = "incident" if args.incident else "baseline"
    output = output_dir / f"{scenario}.jsonl"

    counts = Counter()
    revenue = 0
    failed_payment_value = 0

    with output.open("w", encoding="utf-8") as file:
        for event in generator.generate():
            file.write(event.model_dump_json() + "\n")
            counts[event.event_type.value] += 1

            if event.event_type == EventType.PAYMENT_SUCCESS:
                revenue += event.amount_minor

            elif event.event_type == EventType.PAYMENT_FAILED:
                failed_payment_value += event.amount_minor

    print(f"\nScenario: {scenario}")
    print(f"Sessions: {config.sessions:,}")
    print(f"Total events: {sum(counts.values()):,}")

    for event_type, count in counts.items():
        print(f"{event_type}: {count:,}")

    print(f"\nRevenue: INR {revenue / 100:,.2f}")
    print(f"Failed payment value: INR {failed_payment_value / 100:,.2f}")
    print(f"Output: {output}")


if __name__ == "__main__":
    main()
