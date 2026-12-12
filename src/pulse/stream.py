"""Durable event replay, dead letters and payment exposure by region."""

import hashlib
import sqlite3
from datetime import UTC

from pulse.common.events import BusinessEvent


def connect(path):
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE IF NOT EXISTS events(
      stream TEXT, tenant TEXT, id TEXT, fingerprint TEXT, hour TEXT,
      region TEXT, currency TEXT, kind TEXT, amount INTEGER,
      PRIMARY KEY(stream,tenant,id));
    CREATE TABLE IF NOT EXISTS rejects(
      stream TEXT, fingerprint TEXT, reason TEXT, PRIMARY KEY(stream,fingerprint));
    """)
    return db


def ingest(db, stream, lines, *, on_reject=None):
    counts = {"inserted": 0, "duplicates": 0, "rejected": 0}
    with db:
        for index, line in enumerate(lines):
            fingerprint = hashlib.sha256(
                line if isinstance(line, bytes) else line.encode()
            ).hexdigest()
            try:
                if isinstance(line, bytes):
                    line = line.decode("utf8")
                event = BusinessEvent.model_validate_json(line)
                if (
                    not {"event_id", "timestamp", "schema_version", "currency", "amount_minor"}
                    <= event.model_fields_set
                ):
                    raise ValueError("missing fields")
                if event.schema_version != "1.0" or event.amount_minor > 2**63 - 1:
                    raise ValueError("unsupported")
            except ValueError:
                reason = "invalid_event"
            else:
                identity = stream, event.tenant_id, str(event.event_id)
                digest = hashlib.sha256(event.model_dump_json().encode()).hexdigest()
                hour = event.timestamp.astimezone(UTC).strftime("%Y-%m-%dT%H:00Z")
                inserted = db.execute(
                    "INSERT OR IGNORE INTO events VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        *identity,
                        digest,
                        hour,
                        event.region,
                        event.currency,
                        event.event_type.value,
                        event.amount_minor,
                    ),
                )
                if inserted.rowcount:
                    counts["inserted"] += 1
                    continue
                old = db.execute(
                    "SELECT fingerprint FROM events WHERE stream=? AND tenant=? AND id=?", identity
                ).fetchone()
                if old[0] == digest:
                    counts["duplicates"] += 1
                    continue
                reason = "identity_conflict"
            counts["rejected"] += 1
            if on_reject is not None:
                on_reject(index, fingerprint, reason)
            db.execute("INSERT OR IGNORE INTO rejects VALUES(?,?,?)", (stream, fingerprint, reason))
    return counts


def exposure(db, recovery=0.25):
    if not 0 <= recovery <= 1:
        raise ValueError("Recovery fraction must be between zero and one")
    results = []
    for tenant, hour, region, currency, stream, total, failed, value in db.execute("""
        SELECT tenant,hour,region,currency,stream,count(*),sum(kind='payment_failed'),
        sum(CASE WHEN kind='payment_failed' THEN amount ELSE 0 END)
        FROM events WHERE kind IN ('payment_failed','payment_success')
        GROUP BY tenant,hour,region,currency,stream ORDER BY tenant,hour,region,currency,stream"""):
        results.append(
            {
                "tenant": tenant,
                "hour": hour,
                "region": region,
                "currency": currency,
                "stream": stream,
                "attempts": total,
                "failed": failed,
                "failed_minor": value,
                "rate": failed / total,
            }
        )
    base = {
        (r["tenant"], r["hour"], r["region"], r["currency"]): r
        for r in results
        if r["stream"] == "baseline"
    }
    for row in results:
        ref = base.get((row["tenant"], row["hour"], row["region"], row["currency"]))
        if row["stream"] == "incident" and ref:
            excess = max(0, row["failed"] - row["attempts"] * ref["rate"])
            row.update(
                baseline_rate=ref["rate"],
                excess_failures=round(excess, 2),
                scenario_minor=round(
                    recovery * excess * row["failed_minor"] / max(1, row["failed"])
                ),
            )
    return results
