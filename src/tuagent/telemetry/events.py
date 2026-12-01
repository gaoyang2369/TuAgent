from collections.abc import Callable

from .contracts import PERIOD_MS, EventArgs, TelemetryError
from .data import Coverage, Window, sample_key, sample_time, valid_value
from .mysql import MAX_WINDOW_ROWS, Row, TelemetryReader


_EVENT_LIMIT = 1000


class _EventScan:
    """Incremental event state machine shared by event queries and health scans.

    Reconcile duplicate timestamps before applying transitions. Retain only one
    observation per timestamp, plus bounded event lists (none for health scans).
    """

    def __init__(
        self, args: EventArgs, window: Window, definition: Row, *,
        health_summary: bool = False,
        on_trigger: Callable[[int], None] | None = None,
    ) -> None:
        self.args, self.window, self.definition = args, window, definition
        self.name, self.health_summary = args.code_field, health_summary
        self.on_trigger = on_trigger
        self.prior = None
        self._first = None
        self._code = None
        self._conflict = False
        self._scanned = 0
        self.previous_ms = self.previous_code = None
        self.coverage = Coverage((self.name,))
        self.events: list[Row] = []
        self.changes: list[Row] = []
        self.event_count = self.change_count = self.new_trigger_count = 0
        self.latest_trigger = None
        self.by_code: dict[str, int] = {}
        self.conflicting_times = 0
        self.first_in_window = True
        self.active = None

    def begin(self, code: str, row: Row, boundary: str, *, prior_code: str | None = None) -> Row:
        when = sample_time(row)
        event: Row = {
            "ref": f"{self.args.table_name}/{self.args.profile_version}/{self.name}/{code}/{when['timestamp_ms']}/{when['id']}",
            "code": code, "start_boundary": boundary,
            "crosses_window_start": boundary == "continued_from_before_window",
            "first_observed": when, "last_observed": when,
            "trigger": when if boundary == "observed_trigger" else None, "clear": None,
            "confirmed_duration_in_window_ms": 0,
        }
        if prior_code is not None:
            event["previous_code"] = prior_code
            event["code_change_at"] = when
        return event

    def finish(self, event: Row, boundary: str, *, row: Row | None = None, next_code: str | None = None) -> None:
        if self.args.target_code and event["code"] != self.args.target_code:
            return
        event["end_boundary"] = boundary
        event["crosses_window_end_unknown"] = boundary in ("window_open", "sampling_gap_at_end")
        if boundary == "observed_clear" and row is not None:
            event["clear"] = sample_time(row)
        if next_code is not None and row is not None:
            event["next_code"] = next_code
            event["changed_to_at"] = sample_time(row)
        trigger, clear = event["trigger"], event["clear"]
        event["observed_trigger_to_clear_ms"] = (
            clear["timestamp_ms"] - trigger["timestamp_ms"] if trigger and clear else None
        )
        if trigger is not None:
            self.new_trigger_count += 1
            if self.on_trigger is not None:
                self.on_trigger(trigger["timestamp_ms"])
            if self.health_summary:
                self.by_code[event["code"]] = self.by_code.get(event["code"], 0) + 1
            self.latest_trigger = {"code": event["code"], "trigger": trigger, "ref": event["ref"]}
        self.event_count += 1
        if not self.health_summary and len(self.events) < _EVENT_LIMIT:
            self.events.append(event)

    def add(self, row: Row) -> None:
        self._scanned += 1
        if self._scanned > MAX_WINDOW_ROWS:
            raise TelemetryError("window_row_limit", "Too many rows including the predecessor; use a smaller window")
        ms, _ = sample_key(row)
        if self._first is not None and ms != int(self._first["timestamp"]):
            self._flush()
        valid = valid_value(self.name, row[self.name], self.definition)
        code = row[self.name] if valid else None
        if ms >= self.window.available_start:
            self.coverage.add(ms, {self.name: valid})
        if self._first is None:
            self._first, self._code = row, code
        elif code != self._code:
            self._conflict = True

    def _flush(self) -> None:
        if self._first is not None:
            self._consume(self._first, None if self._conflict else self._code, self._conflict)
        self._first, self._code, self._conflict = None, None, False

    def _consume(self, row: Row, code: str | None, conflict: bool) -> None:
        ms, _ = sample_key(row)
        if ms < self.window.available_start:
            self.prior, self.previous_ms, self.previous_code = row, ms, code
            return
        self.conflicting_times += conflict
        adjacent = self.previous_ms is not None and ms - self.previous_ms == PERIOD_MS
        if self.first_in_window and adjacent and code is not None and self.previous_code is not None and self.previous_code != "0":
            assert self.prior is not None
            self.active = self.begin(self.previous_code, self.prior, "continued_from_before_window")
        self.first_in_window = False

        if not adjacent or self.previous_code is None or code is None:
            if self.active is not None:
                self.finish(self.active, "invalid_code" if adjacent else "sampling_gap")
                self.active = None
            if code is not None and code != "0":
                if self.previous_ms is None:
                    reason = "unknown_missing_predecessor"
                elif not adjacent:
                    reason = "unknown_sampling_gap"
                else:
                    reason = "unknown_invalid_predecessor"
                self.active = self.begin(code, row, reason)
        elif code == self.previous_code:
            if self.active is not None:
                assert self.previous_ms is not None
                self.active["confirmed_duration_in_window_ms"] += ms - max(self.previous_ms, self.window.start_ms)
                self.active["last_observed"] = sample_time(row)
        elif code == "0":
            if self.active is not None:
                self.finish(self.active, "observed_clear", row=row)
                self.active = None
        elif self.previous_code == "0":
            self.active = self.begin(code, row, "observed_trigger")
        else:
            if self.active is not None:
                self.finish(self.active, "code_change", row=row, next_code=code)
            if self.args.target_code in (None, self.previous_code, code):
                self.change_count += 1
                if not self.health_summary and len(self.changes) < _EVENT_LIMIT:
                    self.changes.append({"from": self.previous_code, "to": code, "at": sample_time(row)})
            self.active = self.begin(code, row, "code_change", prior_code=self.previous_code)
        self.previous_ms, self.previous_code = ms, code

    def result(self) -> Row:
        self._flush()
        if self.active is not None:
            assert self.previous_ms is not None
            boundary = "sampling_gap_at_end" if self.previous_ms + PERIOD_MS < self.window.available_end else "window_open"
            self.finish(self.active, boundary)
            self.active = None
        if self.health_summary:
            known_end = (
                self.coverage.points > 0 and self.previous_ms is not None and self.previous_code is not None
                and self.window.end_ms == self.window.available_end and self.window.end_ms - self.previous_ms <= PERIOD_MS
            )
            return {
                "code_field": self.name, "new_trigger_count": self.new_trigger_count, "event_count": self.event_count,
                "by_code": dict(sorted(self.by_code.items(), key=lambda pair: (-pair[1], pair[0]))),
                "latest_confirmed_trigger": self.latest_trigger,
                "active_at_window_end": self.previous_code != "0" if known_end else None,
            }
        return {
            "coverage": self.coverage.result(self.window), "values_are": "stored",
            "code_field": self.name, "target_code": self.args.target_code,
            "events": self.events, "event_count": self.event_count, "new_trigger_count": self.new_trigger_count,
            "latest_confirmed_trigger": self.latest_trigger,
            "conflicting_code_timestamps": self.conflicting_times,
            "code_changes": self.changes, "code_change_count": self.change_count,
            "events_truncated": len(self.events) < self.event_count,
            "code_changes_truncated": len(self.changes) < self.change_count,
            "duration_method": "Sum in-window intervals between adjacent samples carrying the same code.",
        }


def find_events(
    db: TelemetryReader, args: EventArgs, window: Window, definition: Row,
    *, health_summary: bool = False,
) -> Row:
    fields = (args.code_field,)
    scan_start = window.available_start
    if window.available_start < window.available_end:
        prior_rows = list(db.samples(
            args.table_name, fields, window.cutoff_ms, window.available_start,
            limit=1, newest_first=True,
        ))
        if prior_rows:
            scan_start = sample_key(prior_rows[0])[0]
    scan = _EventScan(args, window, definition, health_summary=health_summary)
    for row in db.samples(args.table_name, fields, scan_start, window.available_end):
        scan.add(row)
    return scan.result()
