"""Read-only dcma benchmark; run from backend with its configured Python env.

No writes, DDL, pool, or altered database settings. Includes connection/transaction
startup in latency; reports every sample so scheduling/network spikes stay visible.
"""
import argparse
import json
import statistics
import time
from contextlib import contextmanager

from tuagent.telemetry.contracts import EventArgs
from tuagent.telemetry.mysql import MySQLTelemetrySource, _window_filter

from app.services.device_registry import DEVICES
from app.services.telemetry_service import all_events, overview


class TimedSource:
    def __init__(self):
        self.source = MySQLTelemetrySource()
        self.open_ms = 0.0

    @contextmanager
    def read(self):
        start = time.perf_counter()
        with self.source.read() as db:
            self.open_ms = (time.perf_counter() - start) * 1000
            yield db


def measure(source, operation, runs):
    samples, opening = [], []
    for _ in range(runs):
        start = time.perf_counter()
        operation()
        samples.append(round((time.perf_counter() - start) * 1000, 2))
        opening.append(round(source.open_ms, 2))
    return {"samples_ms": samples, "open_transaction_ms": opening,
            "median_ms": round(statistics.median(samples), 2), "max_ms": max(samples)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=8, choices=range(1, 51))
    args = parser.parse_args()
    source = TimedSource()
    result = {"overview_cold": measure(source, lambda: overview(source), 1)}
    result["overview_warm"] = measure(source, lambda: overview(source), args.runs)
    for device in DEVICES:
        query = EventArgs(table_name=device.table_name, last_seconds=3600)
        result[device.device_id] = measure(source, lambda query=query: all_events(source, query), args.runs)
    with source.read() as db, db._connection.cursor(db._cursors.DictCursor) as cursor:
        now = time.time_ns() // 1_000_000
        predicate, params = _window_filter(now - 3600_000, now)
        cursor.execute(
            "EXPLAIN SELECT id, timestamp, fault_code, alarm_code FROM sim_normal "
            f"WHERE {predicate} ORDER BY CAST(timestamp AS UNSIGNED), id", params,
        )
        result["explain_1h"] = [
            {key: row[key] for key in ("type", "key", "rows", "Extra")} for row in cursor.fetchall()
        ]
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
