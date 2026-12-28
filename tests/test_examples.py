"""Tests for the bundled example corpora."""

import json
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
for candidate in (ROOT / "src", ROOT):
    if candidate.is_dir() and str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from loopguard import analyze


REGRESSION_PATH = ROOT / "examples" / "regression.jsonl"
DISTILL_PATH = ROOT / "examples" / "distill_sample.jsonl"

DISTILL_EXPECTED_STOP = {
    "sample-001": True,
    "sample-002": False,
    "sample-003": True,
    "sample-004": False,
    "sample-005": True,
    "sample-006": False,
}


def load_jsonl(path):
    with path.open("r", encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


class RegressionExamplesTest(unittest.TestCase):
    def test_regression_corpus_has_at_least_ten_valid_cases(self):
        cases = load_jsonl(REGRESSION_PATH)

        self.assertGreaterEqual(len(cases), 10)
        for index, case in enumerate(cases, start=1):
            with self.subTest(case=index):
                self.assertEqual(
                    set(case), {"prompt", "response", "expected_stop"}
                )
                self.assertIsInstance(case["prompt"], str)
                self.assertTrue(case["prompt"].strip())
                self.assertIsInstance(case["response"], str)
                self.assertTrue(case["response"].strip())
                self.assertIs(type(case["expected_stop"]), bool)

    def test_regression_corpus_contains_stop_and_continue_cases(self):
        expected_values = [
            case["expected_stop"] for case in load_jsonl(REGRESSION_PATH)
        ]

        self.assertIn(True, expected_values)
        self.assertIn(False, expected_values)

    def test_regression_examples_match_expected_stop(self):
        cases = load_jsonl(REGRESSION_PATH)

        for index, case in enumerate(cases, start=1):
            with self.subTest(case=index, expected_stop=case["expected_stop"]):
                result = analyze(case["response"], prompt=case["prompt"])
                self.assertIs(result.should_stop, case["expected_stop"])


class DistillExamplesTest(unittest.TestCase):
    def test_distill_examples_match_expected_stop(self):
        cases = load_jsonl(DISTILL_PATH)
        cases_by_id = {case["id"]: case for case in cases}

        self.assertEqual(len(cases), len(cases_by_id))
        self.assertEqual(set(cases_by_id), set(DISTILL_EXPECTED_STOP))

        for sample_id, expected_stop in DISTILL_EXPECTED_STOP.items():
            with self.subTest(sample=sample_id):
                case = cases_by_id[sample_id]
                result = analyze(case["response"], prompt=case["prompt"])
                self.assertIs(result.should_stop, expected_stop)


if __name__ == "__main__":
    unittest.main()
