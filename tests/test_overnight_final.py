from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from overnight_final import run_with_retries, watch


class OvernightFinalTests(unittest.TestCase):
    def test_resume_after_connection_failure_preserves_first_answer(self):
        worker = """
import sys
from pathlib import Path
first = Path(sys.argv[1]) / "first.json"
second = first.with_name("second.json")
if not first.exists():
    first.write_text("first response, including abstentions")
    sys.exit("Connection reset by peer")
second.write_text("resumed")
"""
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            delays = []
            run_with_retries([sys.executable, "-c", worker, tmp], directory,
                             snapshot=lambda: len(list(directory.glob("*.json"))),
                             sleep=delays.append, interval=0.05)
            self.assertEqual([30], delays)
            self.assertEqual("first response, including abstentions", (directory / "first.json").read_text())
            self.assertEqual("resumed", (directory / "second.json").read_text())
            self.assertEqual(2, len(list(directory.glob("attempt-*.log"))))

    def test_stalled_worker_is_stopped(self):
        with TemporaryDirectory() as tmp:
            message = watch([sys.executable, "-c", "import time; time.sleep(60)"],
                            Path(tmp) / "stall.log", snapshot=lambda: 0, stall_after=0.1, interval=0.05)
            self.assertIn("No checkpoint", message)

    def test_invalid_frozen_inputs_are_not_retried(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            with self.assertRaisesRegex(RuntimeError, "Manifest hash mismatch"):
                run_with_retries([sys.executable, "-c", "raise ValueError('Manifest hash mismatch')"],
                                 directory, snapshot=lambda: 0, sleep=self.fail, interval=0.05)
            self.assertEqual(1, len(list(directory.glob("attempt-*.log"))))

    def test_persistent_failure_stops_after_three_attempts(self):
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            delays = []
            with self.assertRaisesRegex(RuntimeError, "Repeated failure at the same checkpoint"):
                run_with_retries([sys.executable, "-c", "raise TimeoutError('timed out')"], directory,
                                 snapshot=lambda: 0, sleep=delays.append, interval=0.05)
            self.assertEqual([30, 60], delays)
            self.assertEqual(3, len(list(directory.glob("attempt-*.log"))))
