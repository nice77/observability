import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event

from terminal_status import (
    InstanceStatus,
    StatusReporter,
    StatusMonitor,
    format_size,
)


class TestTerminalStatus(unittest.TestCase):

    def make_status(self, events=100, mode="standard"):
        return InstanceStatus(
            service="python",
            instance="api",
            mode=mode,
            events=events,
            size_bytes=2048,
            file_name="python_api.log",
        )

    def test_format_size(self):
        self.assertEqual(format_size(0), "0.0 B")
        self.assertEqual(format_size(1024), "1.0 KiB")
        self.assertEqual(format_size(2048), "2.0 KiB")
        self.assertEqual(format_size(1024 ** 2), "1.0 MiB")
        self.assertEqual(format_size(1024 ** 3), "1.0 GiB")

    def test_status_fields(self):
        reporter = StatusReporter()
        output = reporter.render([self.make_status()], now=1)

        self.assertIn("python", output)
        self.assertIn("api", output)
        self.assertIn("standard", output)
        self.assertIn("python_api.log", output)
        self.assertIn("2.0 KiB", output)

    def test_write_rate(self):
        reporter = StatusReporter()

        reporter.render([self.make_status(100)], now=1)
        output = reporter.render(
            [self.make_status(300)],
            now=3,
        )

        row = output.splitlines()[2]
        rate = row.split("|")[3].strip()

        self.assertEqual(rate, "100.0")

    def test_silent_mode(self):
        reporter = StatusReporter()

        reporter.render([self.make_status(100)], now=1)
        output = reporter.render(
            [self.make_status(100, "silent")],
            now=2,
        )

        row = output.splitlines()[2]

        self.assertIn("silent", row)
        self.assertEqual(row.split("|")[3].strip(), "0.0")

    def test_counter_reset(self):
        reporter = StatusReporter()

        reporter.render([self.make_status(100)], now=1)
        output = reporter.render(
            [self.make_status(10)],
            now=2,
        )

        row = output.splitlines()[2]

        self.assertEqual(row.split("|")[3].strip(), "-")

    def test_no_ansi_codes(self):
        reporter = StatusReporter()
        output = reporter.render([self.make_status()], now=1)

        self.assertNotIn("\x1b", output)

    def test_six_instances(self):
        instances = {
            "python": ("api", "gateway"),
            "java": ("auth", "billing"),
            "nginx": ("web", "proxy"),
        }

        statuses = [
            InstanceStatus(
                service=service,
                instance=instance,
                mode="standard",
                events=10,
                size_bytes=1024,
                file_name=f"{service}_{instance}.log",
            )
            for service, names in instances.items()
            for instance in names
        ]

        reporter = StatusReporter()
        output = reporter.render(statuses, now=1)

        self.assertEqual(len(output.splitlines()), 8)

        for status in statuses:
            self.assertIn(status.file_name, output)


class TestStatusMonitor(unittest.TestCase):

    def make_status(self, events=10):
        return InstanceStatus(
            service="python",
            instance="api",
            mode="standard",
            events=events,
            size_bytes=1024,
            file_name="python_api.log",
        )

    def test_update(self):
        monitor = StatusMonitor(lambda message: None)

        monitor.update(self.make_status(10))
        monitor.update(self.make_status(20))

        statuses = monitor.snapshot()

        self.assertEqual(len(statuses), 1)
        self.assertEqual(statuses[0].events, 20)

    def test_empty_status(self):
        messages = []
        monitor = StatusMonitor(messages.append)

        monitor.publish()

        self.assertEqual(messages, [])

    def test_monitor_loop(self):
        stop = Event()
        messages = []

        def writer(message):
            messages.append(message)
            stop.set()

        monitor = StatusMonitor(writer)
        monitor.update(self.make_status())
        monitor.run(stop)

        self.assertEqual(len(messages), 1)
        self.assertIn("GENERATOR STATUS", messages[0])

    def test_terminal_and_journal(self):
        from log_generator import write_generator_log

        with TemporaryDirectory() as directory:
            journal = Path(directory) / "generator.log"
            output = StringIO()

            monitor = StatusMonitor(
                lambda message: write_generator_log(
                    journal,
                    message,
                )
            )

            monitor.update(self.make_status())

            with redirect_stdout(output):
                monitor.publish(now=1)

            saved = journal.read_text(encoding="utf-8")

            self.assertEqual(output.getvalue(), saved)
            self.assertIn("GENERATOR STATUS", saved)
            self.assertIn("python_api.log", saved)
            self.assertNotIn("\x1b", saved)

    def test_concurrent_updates(self):
        monitor = StatusMonitor(lambda message: None)

        instances = (
            ("python", "api"),
            ("python", "gateway"),
            ("java", "auth"),
            ("java", "billing"),
            ("nginx", "web"),
            ("nginx", "proxy"),
        )

        def worker(pair):
            service, instance = pair

            for events in range(1, 1001):
                monitor.update(
                    InstanceStatus(
                        service=service,
                        instance=instance,
                        mode="stress",
                        events=events,
                        size_bytes=events * 256,
                        file_name=f"{service}_{instance}.log",
                    )
                )

        with ThreadPoolExecutor(max_workers=6) as executor:
            list(executor.map(worker, instances))

        statuses = monitor.snapshot()

        self.assertEqual(len(statuses), 6)
        self.assertEqual(
            sum(status.events for status in statuses),
            6000,
        )

        for status in statuses:
            self.assertEqual(status.events, 1000)
            self.assertEqual(status.size_bytes, 256000)


if __name__ == "__main__":
    unittest.main()