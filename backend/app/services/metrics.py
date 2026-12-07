from contextlib import ExitStack, contextmanager
from time import monotonic

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram
from tuagent.telemetry.contracts import TelemetryError


class Metrics:
    """One bounded registry per application/worker. All durations are seconds."""

    def __init__(self, runs):
        self.registry = CollectorRegistry()
        opts = {"namespace": "tuagent", "registry": self.registry}
        latency = {
            **opts,
            "buckets": (0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60, 180),
        }
        Gauge("active_runs", "Runs currently executing", **opts).set_function(
            lambda: len(runs.by_id)
        )
        self.runs = Counter(
            "runs", "Finished runs", ["status", "error_code", "model"], **opts
        )
        self.tokens = Counter(
            "tokens", "Reported model tokens", ["model", "direction"], **opts
        )
        self.cost = Counter(
            "estimated_cost_usd", "Estimated run cost in USD", ["model"], **opts
        )
        self.ttft = Histogram(
            "llm_ttft_seconds", "Time to first model event", ["model"], **latency
        )
        self.turn = Histogram(
            "llm_turn_duration_seconds", "Model stream duration", ["model"], **latency
        )
        self.tool = Histogram(
            "tool_duration_seconds",
            "Tool execution time",
            ["tool_name", "is_error"],
            **latency,
        )
        self.connect = Histogram(
            "telemetry_db_connect_seconds", "Open read-only snapshot", **latency
        )
        self.query = Histogram(
            "telemetry_query_seconds",
            "Read operation including streaming",
            ["op"],
            **latency,
        )
        self.timeouts = Counter(
            "telemetry_query_timeouts", "Telemetry query timeouts", **opts
        )

    def finished(self, run, status, error_code, usage, trace):
        model = run.metric_model
        self.runs.labels(status, error_code or "none", model).inc()
        inputs, outputs = usage["input_tokens"], usage["output_tokens"]
        self.tokens.labels(model, "input").inc(inputs)
        self.tokens.labels(model, "output").inc(outputs)
        if run.price is not None:
            self.cost.labels(model).inc(float(run.price.estimate(inputs, outputs)))
        tools = {tool.name for tool in run.agent.tool_executor().declarations()}
        for turn in trace.get("turns", ()):
            for key, metric in (
                ("ttft_ms", self.ttft),
                ("model_duration_ms", self.turn),
            ):
                if turn.get(key) is not None:
                    metric.labels(model).observe(turn[key] / 1000)
            for tool in turn["tools"]:
                if tool["start"] is not None:
                    name = tool["name"] if tool["name"] in tools else "unknown"
                    self.tool.labels(
                        name, str(bool(tool["error_code"])).lower()
                    ).observe(tool["duration_ms"] / 1000)


class TimedTelemetrySource:
    """Wrap the shared read-only MySQL source used by both Web and agent tools."""

    def __init__(self, source, metrics):
        self.source = source
        self.metrics = metrics

    @contextmanager
    def read(self):
        try:
            with ExitStack() as stack:
                with self.metrics.connect.time():
                    reader = stack.enter_context(self.source.read())
                yield _TimedReader(reader, self.metrics.query)
        except TelemetryError as exc:
            if exc.status == "query_timeout":
                self.metrics.timeouts.inc()
            raise


class _TimedReader:
    def __init__(self, reader, histogram):
        self.reader = reader
        self.expected_source_sha256 = reader.expected_source_sha256
        self.histogram = histogram

    def metadata(self, *args, **kwargs):
        with self.histogram.labels("metadata").time():
            return self.reader.metadata(*args, **kwargs)

    def samples(self, *args, **kwargs):
        # Exclude time the consumer spends processing rows between cursor reads.
        elapsed = 0.0
        started = monotonic()
        try:
            for row in self.reader.samples(*args, **kwargs):
                elapsed += monotonic() - started
                try:
                    yield row
                finally:
                    started = monotonic()
        finally:
            self.histogram.labels("samples").observe(elapsed + (monotonic() - started))

    def history_page(self, *args, **kwargs):
        with self.histogram.labels("history_page").time():
            return self.reader.history_page(*args, **kwargs)
