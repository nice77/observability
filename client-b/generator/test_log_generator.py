
import unittest
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from log_generator import build_log_record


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

    # ++Васильев #8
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
    # --Васильев #8

    # Проверка неправильных параметров
    def test_invalid_arguments(self):
        arguments = [
            ["--duration", "-5"],
            ["--mode", "test"],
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
