
import unittest
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from log_generator import build_log_line, build_log_record


SCRIPT = Path(__file__).with_name("log_generator.py")


class TestLogGenerator(unittest.TestCase):

    # Проверка структуры JSON-события
    def test_log_record(self):
        record = build_log_record("standard")

        fields = [
            "timestamp",
            "service",
            "mode",
            "level",
            "message",
            "status_code",
            "latency_ms",
            "request_id"
        ]

        for field in fields:
            self.assertIn(field, record)

        self.assertEqual(record["service"], "python-service")
        self.assertEqual(record["mode"], "standard")

    # Проверка соответствия уровня HTTP-коду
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

    # В errors создаются ошибки высокого уровня и несколько форматов строк
    def test_error_records_and_formats(self):
        valid_line = build_log_line("errors", 0)
        malformed_line = build_log_line("errors", 1)
        text_line = build_log_line("errors", 2)

        record = json.loads(valid_line)

        self.assertIn(record["level"], ["ERROR", "CRITICAL"])
        self.assertGreaterEqual(record["status_code"], 500)

        with self.assertRaises(json.JSONDecodeError):
            json.loads(malformed_line)

        self.assertTrue(text_line.startswith("UNEXPECTED_FORMAT"))

    # Проверка обычного и стрессового режимов
    def test_generation_modes(self):
        for mode in ["standard", "stress"]:
            with self.subTest(mode=mode):
                with tempfile.TemporaryDirectory() as directory:
                    subprocess.run(
                        [
                            sys.executable,
                            str(SCRIPT),
                            "--mode", mode,
                            "--log-dir", directory,
                            "--max-events", "3"
                        ],
                        check=True,
                        capture_output=True,
                        timeout=10
                    )

                    log_file = Path(directory) / "python.log"

                    lines = log_file.read_text(
                        encoding="utf-8"
                    ).splitlines()

                    self.assertEqual(len(lines), 3)

                    for line in lines:
                        record = json.loads(line)
                        self.assertEqual(record["mode"], mode)

                    self.assertTrue(
                        (Path(directory) / "generator.log").exists()
                    )

    # Проверка молчаливого режима
    def test_silent_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            app_log = Path(directory) / "python.log"
            app_log.write_text("test\n", encoding="utf-8")

            before = app_log.read_bytes()

            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--mode", "silent",
                    "--log-dir", directory,
                    "--duration", "1"
                ],
                check=True,
                capture_output=True,
                timeout=10
            )

            self.assertEqual(before, app_log.read_bytes())

    # Проверка режима ошибок через интерфейс командной строки
    def test_errors_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--mode", "errors",
                    "--log-dir", directory,
                    "--max-events", "6"
                ],
                check=True,
                capture_output=True,
                timeout=10
            )

            lines = (Path(directory) / "python.log").read_text(
                encoding="utf-8"
            ).splitlines()

            valid_records = []
            invalid_lines = []

            for line in lines:
                try:
                    valid_records.append(json.loads(line))
                except json.JSONDecodeError:
                    invalid_lines.append(line)

            self.assertEqual(len(lines), 6)
            self.assertTrue(valid_records)
            self.assertTrue(invalid_lines)
            self.assertTrue(
                any(line.startswith("UNEXPECTED_FORMAT") for line in lines)
            )
            self.assertTrue(
                all(
                    record["level"] in ["ERROR", "CRITICAL"]
                    for record in valid_records
                )
            )

    # Demo параллельно запускает три сервиса и меняет их поведение по этапам.
    def test_demo_scenario(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--scenario", "demo",
                    "--log-dir", directory,
                    "--duration", "1",
                    "--max-events", "6"
                ],
                check=True,
                capture_output=True,
                timeout=10
            )

            journal = (Path(directory) / "generator.log").read_text(
                encoding="utf-8"
            )

            expected_switches = [
                "python-service -> standard",
                "java-service -> silent",
                "nginx-service -> stress",
                "python-service -> silent",
                "java-service -> errors",
                "nginx-service -> standard",
                "python-service -> stress",
                "java-service -> standard",
                "nginx-service -> errors",
            ]

            for switch in expected_switches:
                self.assertIn(f"Переключение сценария: {switch}", journal)

            self.assertIn("Demo-сценарий завершён", journal)

            root = Path(directory)
            for service in ["python", "java", "nginx"]:
                lines = (root / f"{service}.log").read_text(
                    encoding="utf-8"
                ).splitlines()
                self.assertTrue(lines)

            error_lines = []
            for service in ["java", "nginx"]:
                error_lines.extend(
                    (root / f"{service}.log").read_text(
                        encoding="utf-8"
                    ).splitlines()
                )
            self.assertTrue(
                any(line.startswith("UNEXPECTED_FORMAT") for line in error_lines)
            )

    # Проверка ограничения размера файла
    def test_file_size_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--mode", "stress",
                    "--log-dir", directory,
                    "--max-file-mib", "1"
                ],
                check=True,
                capture_output=True,
                timeout=10
            )

            log_file = Path(directory) / "python.log"

            self.assertGreater(log_file.stat().st_size, 0)
            self.assertLessEqual(
                log_file.stat().st_size, 1024 * 1024
            )

            journal = Path(directory) / "generator.log"

            self.assertIn(
                "достигнут максимальный размер файла",
                journal.read_text(encoding="utf-8")
            )

    def test_three_services_and_mode_change(self):
        with tempfile.TemporaryDirectory() as directory:
            subprocess.run([sys.executable, str(SCRIPT), "--service", "all",
                            "--java-mode", "silent", "--nginx-mode", "stress",
                            "--change", "java:1:standard", "--duration", "3",
                            "--max-events", "2", "--rate", "10",
                            "--log-dir", directory], check=True, timeout=8)
            root = Path(directory)
            journal = (root / "generator.log").read_text(encoding="utf-8")
            for name, mode in (("python", "standard"), ("java", "standard"),
                               ("nginx", "stress")):
                lines = (root / f"{name}.log").read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(lines), 2)
                for line in lines:
                    event = json.loads(line)
                    self.assertEqual(event["service"], f"{name}-service")
                    self.assertEqual(event["mode"], mode)
                self.assertIn(f"Запуск {name}-service", journal)
                self.assertIn(f"Остановка {name}-service", journal)
            self.assertIn("Смена режима java-service: silent -> standard", journal)

    # Проверка неправильных параметров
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
            ["--max-file-mib", "0"]
        ]

        for args in arguments:
            with self.subTest(args=args):
                result = subprocess.run(
                    [sys.executable, str(SCRIPT)] + args,
                    capture_output=True,
                    timeout=10
                )

                self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
