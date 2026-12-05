import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import serve_demo as demo


class LiveDemoTests(unittest.TestCase):
    def test_live_snapshot_never_substitutes_final_test_records(self):
        uid = next(iter(demo.CASES))
        key = "a" * 32
        with TemporaryDirectory() as tmp, patch.object(demo, "LIVE", Path(tmp)):
            folder = Path(tmp) / key
            demo.write_json(folder / "request.json", {"input": demo.ROWS[uid]})
            with patch.object(demo, "running", return_value={"id": key}), patch.object(
                demo, "dataset_reference", side_effect=AssertionError("Reference read before completion")
            ):
                state = demo.snapshot(key, uid)
                self.assertEqual(state["state"], "running")
                self.assertIsNone(state["baseline"])
                self.assertIsNone(state["reference"])
                self.assertEqual(state["events"], [])
                demo.write_json(folder / "A.json", {"prediction": ["123", "million"]})
                self.assertEqual(demo.snapshot(key, uid)["baseline"], ["123", "million"])
            self.assertEqual(demo.snapshot(key, uid)["state"], "failed")
            other = next(q for q in demo.CASES if q != uid)
            with self.assertRaises(FileNotFoundError):
                demo.source(key, other)

    def test_recorded_reinspection_and_original_outcomes_are_preserved(self):
        uid = "16dc9955cb35073dea8cd55be34d3991"
        record = demo.snapshot("recorded", uid)
        self.assertEqual(record["mode"], "recorded")
        self.assertEqual(record["baseline"], ["73.67", "percent"])
        self.assertEqual(record["result"]["prediction"], record["reference"])
        regions = [event["box"] for event in record["events"] if "box" in event]
        self.assertEqual(len(regions), 2)
        self.assertNotEqual(*regions)
        self.assertEqual(record["events"][-1]["calculator"]["prediction"], record["reference"])
