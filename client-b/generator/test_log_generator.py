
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

    # Текущий demo последовательно прогоняет режимы одного сервиса.
    # После #8 сценарий будет расширен до трёх параллельных сервисов.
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

            for mode in ["standard", "silent", "stress", "errors"]:
                self.assertIn(
                    f"Переключение сценария: python-service -> {mode}",
                    journal
                )

            self.assertIn("Demo-сценарий завершён", journal)

            lines = (Path(directory) / "python.log").read_text(
                encoding="utf-8"
            ).splitlines()

            self.assertTrue(
                any(line.startswith("UNEXPECTED_FORMAT") for line in lines)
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

    # Проверка неправильных параметров
    def test_invalid_arguments(self):
        arguments = [
            ["--duration", "-5"],
            ["--mode", "test"],
            ["--scenario", "test"],
            ["--scenario", "demo", "--rate", "1"],
            ["--scenario", "demo", "--mode", "standard"],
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
