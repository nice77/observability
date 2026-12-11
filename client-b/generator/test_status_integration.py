import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from terminal_status import format_size


SCRIPT = Path(__file__).with_name("log_generator.py")


class TestStatusIntegration(unittest.TestCase):

    def test_generator_monitoring(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)

            result = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT),
                    "--service", "all",
                    "--python-mode", "standard",
                    "--java-mode", "silent",
                    "--nginx-mode", "stress",
                    "--change", "java:2:standard",
                    "--duration", "4",
                    "--max-events", "3",
                    "--rate", "10",
                    "--log-dir", directory,
                ],
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
                env={
                    **os.environ,
                    "PYTHONIOENCODING": "utf-8",
                },
                timeout=15,
            )

            journal = (root / "generator.log").read_text(
                encoding="utf-8"
            )

            self.assertEqual(result.stdout, journal)
            self.assertNotIn("\x1b", journal)

            tables = journal.split("GENERATOR STATUS")

            self.assertGreaterEqual(len(tables), 3)
            self.assertIn("silent", tables[1])

            expected = {
                "python_api.log": "standard",
                "python_gateway.log": "standard",
                "java_auth.log": "standard",
                "java_billing.log": "standard",
                "nginx_web.log": "stress",
                "nginx_proxy.log": "stress",
            }

            rows = {}

            for line in tables[-1].splitlines():
                columns = [
                    value.strip()
                    for value in line.split("|")
                ]

                if len(columns) == 7:
                    if columns[5] in expected:
                        rows[columns[5]] = columns

            self.assertEqual(set(rows), set(expected))

            for name, mode in expected.items():
                with self.subTest(instance=name):
                    file = root / name
                    row = rows[name]

                    self.assertTrue(file.is_file())
                    self.assertGreater(file.stat().st_size, 0)
                    self.assertEqual(row[2], mode)
                    self.assertEqual(row[3], "-")
                    self.assertEqual(
                        row[4],
                        format_size(file.stat().st_size),
                    )
                    self.assertEqual(row[6], "STOPPED")


if __name__ == "__main__":
    unittest.main()
