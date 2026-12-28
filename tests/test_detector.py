from dataclasses import asdict
import json
from pathlib import Path
import random
import shutil
import subprocess
import unittest

from loopguard import StreamGuard, analyze

ROOT = Path(__file__).resolve().parents[1]


def corpus():
    for file in (ROOT / "examples").glob("*.jsonl"):
        for line in file.read_text(encoding="utf8").splitlines():
            case = json.loads(line)
            yield case["response"], case["prompt"]
    yield "🔥 嗯，走吧！" + "灭火、灭火器、谜语、" * 10, ""
    yield "Race car? RACE car! race CAR. The end", ""
    yield "这是一个需要很长很长一段文字来描述的故事，它有起因、经过、转折、结尾。" * 5, ""
    yield "Tell me WHY???? " * 5, "Tell me why"
    yield "", ""
    yield "a" + " " * 200 + "b" * 5 + "1234567890" * 18, ""
    yield "灭火" + "、" * 500 + "消防器材类型包括泡沫和干粉。", ""
    yield ("𠀋a2bcé " * 4) + "👩‍🚀", "𠀋a2bcé"
    yield "a" * 5000, ""
    yield "\x60\x60\x60python\nprint('hi')\n\x60\x60\x60\n" + "go back! " * 4, ""
    yield "数字 00000000000000000000000000000000000000000", ""
    rng = random.Random(514)
    for _ in range(45):
        chunk = "".join(rng.choices("🍊aB妈妈今天天气怎么样  ?~!。\n0123", k=rng.randrange(2, 120)))
        yield "你好 " + chunk * rng.randrange(1, 7) + "。", chunk[:10]


class DetectorTests(unittest.TestCase):
    def test_positions_and_sticky_stop(self):
        guard = StreamGuard()
        result = guard.feed("🧯" + "灭火器谜语" * 4 + "多余内容")
        self.assertEqual(result.stop_at, 16)
        self.assertEqual(result.evidence.period, 5)
        self.assertEqual(result.evidence.start, 1)
        self.assertEqual(result.evidence.end, 16)
        self.assertEqual(result, guard.feed("any more"))
        self.assertEqual(result, guard.finish())

    def test_chunk_boundaries(self):
        rng = random.Random(101)
        for text, prompt in corpus():
            for preset in ("balanced", "strict", "code-friendly"):
                offline = analyze(text, prompt=prompt, preset=preset)
                guard = StreamGuard(prompt=prompt, preset=preset)
                pos = 0
                while pos < len(text):
                    end = pos + rng.randrange(1, 15)
                    guard.feed(text[pos:end])
                    pos = end
                live = guard.finish()
                self.assertEqual(live.stop_at, offline.stop_at, (text, preset))
                self.assertLessEqual(live.score, offline.score)

    def test_profile_and_validation(self):
        self.assertTrue(analyze("abcd" * 3).should_stop)
        self.assertFalse(analyze("abcd" * 3, preset="code-friendly").should_stop)
        for value in (0, -1, 101, 50.2, True):
            with self.assertRaises(ValueError):
                StreamGuard(threshold=value)
        with self.assertRaises(ValueError):
            StreamGuard(preset="unknown")
        self.assertEqual(analyze("").score, 0)

    def test_signals(self):
        with (ROOT / "examples/distill_sample.jsonl").open(encoding="utf-8") as f:
            cases = list(map(json.loads, f))
        for idx, kind in [(0, "ngram"), (2, "template"), (4, "recurrence")]:
            self.assertEqual(analyze(cases[idx]["response"]).evidence.kind, kind)
        self.assertEqual(analyze(cases[4]["response"], prompt=cases[4]["prompt"]).evidence.kind, "echo")

    @unittest.skipUnless(shutil.which("node"), "Node is optional for browser parity")
    def test_browser_matches_python(self):
        inputs = [(s, q, t) for s, q in corpus() for t in (60, 70, 90, 100)]
        script = """
        const detect = require('./docs/detector.js');
        const data = JSON.parse(require('fs').readFileSync(0, 'utf8'));
        console.log(JSON.stringify(data.map(args => {
          const {scores, changes, ...result} = detect(...args);
          return result;
        })));
        """
        out = subprocess.run(["node", "-e", script], cwd=ROOT, check=True, capture_output=True,
                             input=json.dumps(inputs), encoding="utf-8")
        results = json.loads(out.stdout)
        self.assertEqual(len(inputs), len(results))
        for (text, prompt, threshold), actual in zip(inputs, results):
            expected = analyze(text, prompt=prompt, threshold=threshold)
            self.assertEqual(actual, asdict(expected), text)
