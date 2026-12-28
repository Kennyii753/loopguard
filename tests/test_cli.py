from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
import unittest

from loopguard.cli import main


class CliTests(unittest.TestCase):
    def test_stdin(self):
        with patch("sys.stdin", io.StringIO("重复这句话！" * 8)), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["check", "--json", "--fail-on-loop"]), 1)
            self.assertTrue(json.loads(out.getvalue())["should_stop"])

    def test_jsonl_output(self):
        with tempfile.TemporaryDirectory(dir=".") as work:
            good, bad = (Path(work) / name for name in ("good.jsonl", "bad.jsonl"))
            args = ["filter", str(Path(__file__).resolve().parents[1] / "examples/distill_sample.jsonl"),
                    "-o", str(good), "--rejected", str(bad)]
            with redirect_stderr(io.StringIO()):
                self.assertEqual(main(args), 0)
                with self.assertRaises(SystemExit):
                    main(args)
            self.assertEqual([json.loads(s)["id"] for s in good.read_text(encoding="utf8").splitlines()],
                             ["sample-002", "sample-004", "sample-006"])
            self.assertEqual([json.loads(s)["line"] for s in bad.read_text(encoding="utf8").splitlines()],
                             [1, 3, 5])

    def test_malformed(self):
        with patch("sys.stdin", io.StringIO("\n{}\n")), redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit):
                main(["filter", "-"])
            self.assertIn("line 2", err.getvalue())
