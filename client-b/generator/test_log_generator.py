import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from log_generator import INSTANCES, build_log_line, build_log_record, build_text_line


SCRIPT = Path(__file__).with_name("log_generator.py")
NGINX_REGEX = re.compile(
    r"^(?P<timestamp>\S+ \S+) (?P<level>[A-Z]+) \[(?P<service>[^:]+):(?P<instance>[^\]]+)\] (?P<details>.+)$"
)


class TestLogGenerator(unittest.TestCase):

    def test_log_record(self):
        record = build_log_record("standard", "python", "api")

        fields = [
            "timestamp",
            "service",
            "instance",
            "mode",
            "level",
            "message",
            "status_code",
            "latency_ms",
            "request_id",
        ]

        for field in fields:
            self.assertIn(field, record)

        self.assertEqual(record["service"], "python-service")
        self.assertEqual(record["instance"], "api")
        self.assertEqual(record["mode"], "standard")

    def test_log_level(self):
        for _ in range(100):
            record = build_log_record("standard")
            status = record["status_code"]

            if status >= 500:
                self.assertEqual(record["level"], "ERROR")
            elif status >= 400:
                self.assertEqual(record["level"], "WARNING")
            else:
                self.assertEqual(record["level"], "INFO")

    def test_nginx_text_format(self):
        record = build_log_record("standard", "nginx", "proxy")
        line = build_text_line(record)
        match = NGINX_REGEX.match(line)
        self.assertIsNotNone(match)
        self.assertEqual(match.group("service"), "nginx-service")
        self.assertEqual(match.group("instance"), "proxy")

    def test_error_records_and_formats(self):
        valid_line = build_log_line("errors", 0, "python", "gateway")
        malformed_line = build_log_line("errors", 1, "python", "gateway")
        text_line = build_log_line("errors", 2, "python", "gateway")

        record = json.loads(valid_line)
        self.assertIn(record["level"], ["ERROR", "CRITICAL"])
        self.assertGreaterEqual(record["status_code"], 500)

        with self.assertRaises(json.JSONDecodeError):
            json.loads(malformed_line)

        self.assertTrue(text_line.startswith("UNEXPECTED_FORMAT"))

    def test_generation_modes(self):
        for mode in ("standard", "stress"):
            with self.subTest(mode=mode):
                with tempfile.TemporaryDirectory() as directory:
                    subprocess.run(
                        [
                            sys.executable,
                            str(SCRIPT),
                            "--mode", mode,
                            "--log-dir", directory,
                            "--duration", "5",
                            "--max-events", "3",
                            "--rate", "10",
                        ],
                        check=True,
                        capture_output=True,
                        timeout=10,
                    )

                    for instance in INSTANCES["python"]:
                        log_file = Path(directory) / f"python_{instance}.log"
                        lines = log_file.read_text(encoding="utf-8").splitlines()
                        self.assertEqual(len(lines), 3)
                        for line in lines:
                            record = json.loads(line)
                            self.assertEqual(record["instance"], instance)
                            self.assertEqual(record["mode"], mode)

    def test_silent_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--mode", "silent",
                    "--log-dir", directory,
                    "--duration", "1",
                ],
                check=True,
                capture_output=True,
                timeout=10,
            )

            for instance in INSTANCES["python"]:
                log_file = Path(directory) / f"python_{instance}.log"
                self.assertEqual(log_file.stat().st_size, 0)

    def test_errors_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--mode", "errors",
                    "--log-dir", directory,
                    "--duration", "5",
                    "--max-events", "6",
                ],
                check=True,
                capture_output=True,
                timeout=10,
            )

            log_file = Path(directory) / "python_gateway.log"
            lines = log_file.read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(lines), 6)
            self.assertTrue(any(line.startswith("UNEXPECTED_FORMAT") for line in lines))

    def test_demo_scenario(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--scenario", "demo",
                    "--log-dir", directory,
                    "--duration", "1",
                    "--max-events", "6",
                ],
                check=True,
                capture_output=True,
                timeout=15,
            )

            journal = (Path(directory) / "generator.log").read_text(encoding="utf-8")
            self.assertIn("Demo-сценарий завершён", journal)

            root = Path(directory)
            for service, inst_list in INSTANCES.items():
                for instance in inst_list:
                    lines = (root / f"{service}_{instance}.log").read_text(
                        encoding="utf-8"
                    ).splitlines()
                    self.assertTrue(lines)

    def test_file_size_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--mode", "stress",
                    "--log-dir", directory,
                    "--max-file-mib", "1",
                ],
                check=True,
                capture_output=True,
                timeout=15,
            )

            for instance in INSTANCES["python"]:
                log_file = Path(directory) / f"python_{instance}.log"
                self.assertGreater(log_file.stat().st_size, 0)
                self.assertLessEqual(log_file.stat().st_size, 1024 * 1024)

            journal = (Path(directory) / "generator.log").read_text(encoding="utf-8")
            self.assertIn("достигнут максимальный размер файла", journal)

    def test_three_services_six_instances_and_mode_change(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--service", "all",
                    "--java-mode", "silent",
                    "--nginx-mode", "stress",
                    "--change", "java:1:standard",
                    "--duration", "3",
                    "--max-events", "2",
                    "--rate", "10",
                    "--log-dir", directory,
                ],
                check=True,
                capture_output=True,
                timeout=10,
            )

            root = Path(directory)
            journal = (root / "generator.log").read_text(encoding="utf-8")

            for service, mode in (("python", "standard"), ("java", "standard"), ("nginx", "stress")):
                for instance in INSTANCES[service]:
                    lines = (root / f"{service}_{instance}.log").read_text(
                        encoding="utf-8"
                    ).splitlines()
                    self.assertEqual(len(lines), 2)
                    for line in lines:
                        if service == "nginx":
                            self.assertIsNotNone(NGINX_REGEX.match(line))
                        else:
                            event = json.loads(line)
                            self.assertEqual(event["service"], f"{service}-service")
                            self.assertEqual(event["instance"], instance)
                            self.assertEqual(event["mode"], mode)
                    self.assertIn(f"Запуск {service}-{instance}", journal)
                    self.assertIn(f"Остановка {service}-{instance}", journal)

            self.assertIn("Смена режима java-auth: silent -> standard", journal)
            self.assertIn("Смена режима java-billing: silent -> standard", journal)

    def test_invalid_arguments(self):
        arguments = [
            ["--duration", "-5"],
            ["--mode", "test"],
            ["--scenario", "test"],
            ["--scenario", "demo", "--rate", "1"],
            ["--scenario", "demo", "--mode", "standard"],
            ["--scenario", "demo", "--service", "all"],
            ["--rate", "-10"],
            ["--max-events", "0"],
            ["--max-file-mib", "0"],
        ]

        for args in arguments:
            with self.subTest(args=args):
                result = subprocess.run(
                    [sys.executable, str(SCRIPT)] + args,
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
