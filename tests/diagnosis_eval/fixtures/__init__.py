"""Read-only snapshots and a temporary rule-based SDK manual index."""

import hashlib
import json
from contextlib import contextmanager
from pathlib import Path

from tuagent.manual.contracts import ManualEdition
from tuagent.manual.index import write_index
from tuagent.manual.parser import Entry, Passage
from tuagent.telemetry.mysql import FIELDS

ROOT = Path(__file__).parent.parent


def load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def digest(name):
    return hashlib.sha256((ROOT / name).read_text(encoding="utf-8").encode()).hexdigest()


class Snapshot:
    def __init__(self):
        self.data = load("fixtures/telemetry.json")
        self.clock_ms = self.data["clock_ms"]
        self.range_reads = []
        fingerprint = digest("fixtures/telemetry.json")
        self.definitions = []
        for field in (*FIELDS, "actual_solution"):
            unit = self.data["units"].get(field)
            self.definitions.append(
                {
                    "field_name": field,
                    "description": field,
                    "quantity_kind": field,
                    "storage_type": "FLOAT" if unit else "VARCHAR",
                    "is_nullable": 1,
                    "stored_unit": unit,
                    "display_unit": unit,
                    "canonical_unit": unit,
                    "scale_factor": 1,
                    "offset_value": 0,
                    "invalid_values": [None],
                    "value_conventions": {},
                    "definition_source": "fixture",
                    "scope_note": "benchmark",
                    "verification_status": "simulation_assumption",
                    "source_sha256": fingerprint,
                }
            )

    @contextmanager
    def read(self):
        yield self

    def metadata(self, table, profile):
        return self.definitions

    def samples(self, table, fields, start_ms, end_ms, *, limit=None, newest_first=False):
        if limit is None:
            self.range_reads.append((table, start_ms, end_ms))
        rows = [r for r in self.data["devices"][table] if start_ms <= r["timestamp"] < end_ms]
        rows.sort(key=lambda r: (r["timestamp"], r["id"]), reverse=newest_first)
        for row in rows[:limit]:
            sample = self.data["defaults"] | row
            yield {key: sample.get(key) for key in ("timestamp", "id", *fields)}


def build_index(directory):
    data = load("fixtures/manual.json")
    entries = [
        Entry(
            row["code"],
            row["title"],
            row["page"],
            passages=[
                Passage("title", row["page"], row["title"]),
                Passage("cause", row["page"], row["cause"]),
            ],
        )
        for row in data["entries"]
    ]
    write_index(
        directory,
        ManualEdition.model_validate(data["edition"]),
        digest("fixtures/manual.json"),
        min(e.page for e in entries),
        max(e.page for e in entries),
        entries,
    )
