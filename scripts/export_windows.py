"""Export one consistent snapshot of payment aggregates without event identifiers."""

import argparse
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

from pulse.stream import exposure


def export(database, target):
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = exposure(db)
    if not rows:
        raise ValueError("No payment windows to export")
    with target.open("x", encoding="utf8") as output:
        for row in rows:
            hour = datetime.fromisoformat(row["hour"]).astimezone(UTC)
            row["hour"] = hour.strftime("%Y-%m-%d %H:%M:%S")
            output.write(json.dumps(row, allow_nan=False) + "\n")
    return len(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--database", type=Path, default=Path("data/generated/payments.sqlite"))
    args = parser.parse_args()
    print(export(args.database, args.target), "windows exported")
