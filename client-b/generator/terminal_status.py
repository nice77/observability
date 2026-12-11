import time
from dataclasses import dataclass
from threading import Lock

@dataclass(frozen=True)
class InstanceStatus:
    service: str
    instance: str
    mode: str
    events: int
    size_bytes: int
    file_name: str
    running: bool = True


def format_size(size_bytes):
    size = float(size_bytes)

    for unit in ("B", "KiB", "MiB", "GiB"):
        if size < 1024 or unit == "GiB":
            return f"{size:.1f} {unit}"
        size /= 1024


class StatusReporter:
    def __init__(self):
        self._previous = {}
        self._previous_time = None

    def render(self, statuses, now=None):
        now = time.monotonic() if now is None else now

        elapsed = (
            now - self._previous_time
            if self._previous_time is not None
            else 0
        )

        rows = [
            ("Service", "Instance", "Mode", "Events/s", "Size", "File", "State")
        ]

        current = {}

        for status in statuses:
            key = (status.service, status.instance)
            previous = self._previous.get(key)

            rate = "-"

            if status.running and previous is not None and elapsed > 0:
                delta = status.events - previous

                if delta >= 0:
                    rate = f"{delta / elapsed:.1f}"

            current[key] = status.events

            rows.append((
                status.service,
                status.instance,
                status.mode,
                rate,
                format_size(status.size_bytes),
                status.file_name,
                "RUNNING" if status.running else "STOPPED",
            ))

        self._previous = current
        self._previous_time = now

        widths = [
            max(len(value) for value in column)
            for column in zip(*rows)
        ]

        lines = [
            " | ".join(
                value.ljust(width)
                for value, width in zip(row, widths)
            )
            for row in rows
        ]

        separator = "-+-".join("-" * width for width in widths)
        lines.insert(1, separator)

        return "\n".join(lines)

class StatusMonitor:
    def __init__(self, writer):
        self._statuses = {}
        self._lock = Lock()
        self._publish_lock = Lock()
        self._reporter = StatusReporter()
        self._writer = writer

    def update(self, status):
        key = (status.service, status.instance)

        with self._lock:
            self._statuses[key] = status

    def snapshot(self):
        with self._lock:
            return [
                self._statuses[key]
                for key in sorted(self._statuses)
            ]

    def publish(self, now=None):
        with self._publish_lock:
            statuses = self.snapshot()

            if not statuses:
                return

            table = self._reporter.render(statuses, now=now)
            self._writer("GENERATOR STATUS\n" + table)

    def run(self, stop, interval=1.0):
        if interval <= 0:
            raise ValueError("Interval must be positive")

        while not stop.is_set():
            self.publish()
            stop.wait(interval)