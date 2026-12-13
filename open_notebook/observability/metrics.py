"""In-process counters and the Prometheus text exposition for ``GET /metrics``.

Hand-rolled on purpose: the exposition format is a few lines of text and the
project does not otherwise need a metrics dependency. Counters live in this
process only, so the model-call counters here cover calls made by the API
process; calls made by the worker are reported from the ``usage_event`` table
by the endpoint (see ``api/metrics.py``).
"""

import os
import threading
from typing import Any, Dict, Iterable, List, Optional, Tuple

METRICS_ENV = "OPEN_NOTEBOOK_METRICS_ENABLED"
_ON_VALUES = frozenset({"1", "true", "yes", "on"})

# Upper bounds, in seconds, of the request-latency histogram buckets.
LATENCY_BUCKETS: Tuple[float, ...] = (
    0.01,
    0.05,
    0.1,
    0.25,
    0.5,
    1.0,
    2.5,
    5.0,
    10.0,
    30.0,
    60.0,
    120.0,
)

LabelKey = Tuple[Tuple[str, str], ...]


def metrics_enabled() -> bool:
    return os.environ.get(METRICS_ENV, "").strip().lower() in _ON_VALUES


def _key(labels: Dict[str, Any]) -> LabelKey:
    return tuple(sorted((k, str(v)) for k, v in labels.items()))


class _Registry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.counters: Dict[str, Dict[LabelKey, float]] = {}
        # name -> labels -> (bucket counts, sum, count)
        self.histograms: Dict[str, Dict[LabelKey, Tuple[List[int], float, int]]] = {}

    def inc(self, name: str, labels: Dict[str, Any], amount: float = 1.0) -> None:
        with self._lock:
            series = self.counters.setdefault(name, {})
            key = _key(labels)
            series[key] = series.get(key, 0.0) + amount

    def observe(self, name: str, labels: Dict[str, Any], value: float) -> None:
        with self._lock:
            series = self.histograms.setdefault(name, {})
            key = _key(labels)
            buckets, total, count = series.get(
                key, ([0] * len(LATENCY_BUCKETS), 0.0, 0)
            )
            buckets = list(buckets)
            for index, bound in enumerate(LATENCY_BUCKETS):
                if value <= bound:
                    buckets[index] += 1
            series[key] = (buckets, total + value, count + 1)

    def snapshot(
        self,
    ) -> Tuple[
        Dict[str, Dict[LabelKey, float]],
        Dict[str, Dict[LabelKey, Tuple[List[int], float, int]]],
    ]:
        with self._lock:
            counters = {name: dict(series) for name, series in self.counters.items()}
            histograms = {
                name: dict(series) for name, series in self.histograms.items()
            }
        return counters, histograms

    def reset(self) -> None:
        with self._lock:
            self.counters.clear()
            self.histograms.clear()


registry = _Registry()


def observe_http_request(
    method: str, path: str, status: int, duration_seconds: float
) -> None:
    labels = {"method": method, "path": path, "status": status}
    registry.inc("open_notebook_http_requests_total", labels)
    registry.observe(
        "open_notebook_http_request_duration_seconds",
        {"method": method, "path": path},
        duration_seconds,
    )


def observe_model_call(event: Any) -> None:
    """Count one recorded event (called by the recorder for every event)."""
    status = "blocked" if event.blocked else ("ok" if event.success else "error")
    registry.inc(
        "open_notebook_model_calls_total",
        {
            "kind": event.kind,
            "feature": event.feature or "unknown",
            "provider": event.provider or "unknown",
            "status": status,
        },
    )
    for direction, tokens in (
        ("input", event.input_tokens),
        ("output", event.output_tokens),
    ):
        if tokens:
            registry.inc(
                "open_notebook_model_tokens_total",
                {"provider": event.provider or "unknown", "direction": direction},
                float(tokens),
            )


_HELP = {
    "open_notebook_http_requests_total": (
        "counter",
        "HTTP requests handled by the API, by method, route and status.",
    ),
    "open_notebook_http_request_duration_seconds": (
        "histogram",
        "HTTP request latency in seconds, by method and route.",
    ),
    "open_notebook_model_calls_total": (
        "counter",
        "Model calls made by this API process (worker calls are in "
        "open_notebook_usage_events).",
    ),
    "open_notebook_model_tokens_total": (
        "counter",
        "Provider-reported tokens for model calls made by this API process.",
    ),
}


def _escape(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _labels(pairs: Iterable[Tuple[str, str]]) -> str:
    rendered = ",".join(f'{name}="{_escape(value)}"' for name, value in pairs)
    return f"{{{rendered}}}" if rendered else ""


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def render_gauge(
    name: str, help_text: str, samples: Iterable[Tuple[Dict[str, Any], float]]
) -> List[str]:
    lines = [f"# HELP {name} {help_text}", f"# TYPE {name} gauge"]
    for labels, value in samples:
        lines.append(f"{name}{_labels(_key(labels))} {_number(value)}")
    return lines


def render_metrics(extra_lines: Optional[List[str]] = None) -> str:
    """Render every in-process metric, then ``extra_lines``, as exposition text."""
    counters, histograms = registry.snapshot()
    lines: List[str] = []

    for name in sorted(counters):
        kind, help_text = _HELP.get(name, ("counter", name))
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} {kind}")
        for key in sorted(counters[name]):
            lines.append(f"{name}{_labels(key)} {_number(counters[name][key])}")

    for name in sorted(histograms):
        _, help_text = _HELP.get(name, ("histogram", name))
        lines.append(f"# HELP {name} {help_text}")
        lines.append(f"# TYPE {name} histogram")
        for key in sorted(histograms[name]):
            buckets, total, count = histograms[name][key]
            for bound, bucket_count in zip(LATENCY_BUCKETS, buckets):
                bucket_labels = _labels((*key, ("le", _number(bound))))
                lines.append(f"{name}_bucket{bucket_labels} {bucket_count}")
            lines.append(f"{name}_bucket{_labels((*key, ('le', '+Inf')))} {count}")
            lines.append(f"{name}_sum{_labels(key)} {repr(float(total))}")
            lines.append(f"{name}_count{_labels(key)} {count}")

    if extra_lines:
        lines.extend(extra_lines)
    return "\n".join(lines) + "\n"
