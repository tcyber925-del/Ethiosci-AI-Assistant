import time
from dataclasses import dataclass, field
from threading import Lock

import structlog

from src.config import settings

logger = structlog.get_logger()

_LabelKey = tuple[tuple[str, str], ...]


def _label_key(labels: dict[str, str] | None) -> _LabelKey:
    if not labels:
        return ()
    return tuple(sorted((str(key), str(value)) for key, value in labels.items()))


def _format_labels(key: _LabelKey) -> str:
    if not key:
        return ""
    parts = []
    for name, value in key:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        parts.append(f'{name}="{escaped}"')
    return "{" + ",".join(parts) + "}"


def _safe_name(name: str) -> str:
    return name.replace(".", "_").replace("-", "_")


@dataclass
class Counter:
    name: str
    _value: int = 0
    _series: dict[_LabelKey, int] = field(default_factory=dict)
    _lock: Lock = field(default_factory=Lock, repr=False)

    def inc(self, labels: dict[str, str] | None = None) -> None:
        key = _label_key(labels)
        merged = labels or {}
        with self._lock:
            self._series[key] = self._series.get(key, 0) + 1
            self._value += 1
            value = self._series[key]
        logger.debug(
            "observability.metric",
            metric=self.name,
            type="counter",
            value=value,
            **merged,
        )


@dataclass
class Gauge:
    name: str
    _value: float = 0.0
    _series: dict[_LabelKey, float] = field(default_factory=dict)
    _lock: Lock = field(default_factory=Lock, repr=False)

    def set(self, value: float, labels: dict[str, str] | None = None) -> None:
        key = _label_key(labels)
        merged = labels or {}
        with self._lock:
            self._series[key] = value
            self._value = value
        logger.debug(
            "observability.metric",
            metric=self.name,
            type="gauge",
            value=value,
            **merged,
        )


@dataclass
class Histogram:
    name: str
    _value: float = 0.0
    _series: dict[_LabelKey, float] = field(default_factory=dict)
    _lock: Lock = field(default_factory=Lock, repr=False)

    def observe(self, value: float, labels: dict[str, str] | None = None) -> None:
        key = _label_key(labels)
        merged = labels or {}
        with self._lock:
            self._series[key] = value
            self._value = value
        logger.debug(
            "observability.metric",
            metric=self.name,
            type="histogram",
            value=value,
            **merged,
        )


class MetricsRegistry:
    def __init__(self):
        self._lock = Lock()
        self._counters: dict[str, Counter] = {}
        self._gauges: dict[str, Gauge] = {}
        self._histograms: dict[str, Histogram] = {}

    def counter(self, name: str) -> Counter:
        with self._lock:
            if name not in self._counters:
                self._counters[name] = Counter(name=name)
            return self._counters[name]

    def gauge(self, name: str) -> Gauge:
        with self._lock:
            if name not in self._gauges:
                self._gauges[name] = Gauge(name=name)
            return self._gauges[name]

    def histogram(self, name: str) -> Histogram:
        with self._lock:
            if name not in self._histograms:
                self._histograms[name] = Histogram(name=name)
            return self._histograms[name]

    def to_dict(self) -> dict:
        with self._lock:
            return {
                **{k: v._value for k, v in self._counters.items()},
                **{k: v._value for k, v in self._gauges.items()},
                **{k: v._value for k, v in self._histograms.items()},
            }

    def prometheus_text(self) -> str:
        lines: list[str] = []
        with self._lock:
            counters = list(self._counters.items())
            gauges = list(self._gauges.items())
            histograms = list(self._histograms.items())
        for name, c in counters:
            safe = _safe_name(name)
            lines.append(f"# HELP {safe} Counter metric")
            lines.append(f"# TYPE {safe} counter")
            lines.extend(self._snapshot_samples(safe, c))
        for name, g in gauges:
            safe = _safe_name(name)
            lines.append(f"# HELP {safe} Gauge metric")
            lines.append(f"# TYPE {safe} gauge")
            lines.extend(self._snapshot_samples(safe, g))
        for name, h in histograms:
            safe = _safe_name(name)
            lines.append(f"# HELP {safe} Histogram metric")
            lines.append(f"# TYPE {safe} histogram")
            lines.extend(self._snapshot_samples(safe, h))
        return "\n".join(lines) + "\n"

    @classmethod
    def _snapshot_samples(cls, name: str, metric: Counter | Gauge | Histogram) -> list[str]:
        with metric._lock:
            series = dict(metric._series)
            value = metric._value
        return cls._samples(name, series, value)

    @staticmethod
    def _samples(name: str, series: dict[_LabelKey, float], value: float) -> list[str]:
        if not series:
            return [f"{name} {value}"]
        return [
            f"{name}{_format_labels(key)} {sample_value}"
            for key, sample_value in sorted(series.items())
        ]


registry = MetricsRegistry() if settings.observability_metrics_enabled else None


def _r():
    return registry if registry else _NoopRegistry()


class _NoopRegistry:
    class _Noop:
        def inc(self, *a, **kw):
            pass

        def set(self, *a, **kw):
            pass

        def observe(self, *a, **kw):
            pass

    def counter(self, _name):
        return self._Noop()

    def gauge(self, _name):
        return self._Noop()

    def histogram(self, _name):
        return self._Noop()


def inc_counter(name: str, labels: dict | None = None) -> None:
    _r().counter(name).inc(labels)


def set_gauge(name: str, value: float, labels: dict | None = None) -> None:
    _r().gauge(name).set(value, labels)


def observe_histogram(name: str, value: float, labels: dict | None = None) -> None:
    _r().histogram(name).observe(value, labels)


class Timer:
    """Context manager — records duration to histogram."""

    def __init__(self, metric_name: str, labels: dict | None = None):
        self.metric_name = metric_name
        self.labels = labels or {}
        self.start: float = 0.0

    def __enter__(self):
        self.start = time.monotonic()
        return self

    def __exit__(self, *args):
        duration = time.monotonic() - self.start
        observe_histogram(self.metric_name, duration, self.labels)
