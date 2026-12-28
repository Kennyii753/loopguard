"""Incremental repetition signals, measured in Unicode code points."""

from collections import deque
from dataclasses import dataclass
import re

THRESHOLDS = {"strict": 60, "balanced": 70, "code-friendly": 90}
PERIOD = 96
BOUNDARY = "。！？!?\n.;；"
PREFIX = re.compile(r"^(?:第[一二三四五六七八九十\d]+|\d+)")


@dataclass(frozen=True)
class Evidence:
    kind: str
    fragment: str
    repeats: int
    period: int
    start: int
    end: int


@dataclass(frozen=True)
class Result:
    score: int
    threshold: int
    stop_at: int | None
    evidence: Evidence | None

    @property
    def should_stop(self) -> bool:
        return self.stop_at is not None

    @property
    def state(self) -> str:
        if self.should_stop:
            return "stop"
        return "watch" if self.score >= 30 else "ok"


def _normalize(text):
    return "".join(c.lower()[0] for c in text if c.isalnum())


def _bigrams(text):
    return {text[i:i + 2] for i in range(len(text) - 1)}


class StreamGuard:
    """Use one instance per response. feed() latches at the first crossing."""

    def __init__(self, *, prompt="", preset="balanced", threshold=None):
        if preset not in THRESHOLDS:
            raise ValueError("unknown preset")
        self.threshold = THRESHOLDS[preset] if threshold is None else threshold
        if type(self.threshold) is not int or not 1 <= self.threshold <= 100:
            raise ValueError("threshold must be an integer between 1 and 100")
        self._prompt = _normalize(prompt)[:PERIOD + 1]
        self._pos = 0
        self._best = Result(0, self.threshold, None, None)
        self._tail = ""
        self._positions = deque(maxlen=6 * PERIOD)
        self._matches = {}
        self._raw = ""
        self._fenced = False
        self._sentence = ""
        self._previous = set()
        self._similar = 1
        self._sentence_start = 0
        self._group_start = 0
        self._echoes = deque(maxlen=5)
        self._phrases = {}

    def _record(self, score, kind, text, count, start, period=0):
        if score <= self._best.score:
            return
        crossed = self._best.stop_at
        if crossed is None and score >= self.threshold:
            crossed = self._pos
        self._best = Result(score, self.threshold, crossed,
                            Evidence(kind, text[:96], count, period, start, self._pos))

    def _finish_sentence(self):
        text = PREFIX.sub("", self._sentence)
        self._sentence = ""
        grams = _bigrams(text) if len(text) >= 10 else set()
        if grams and 10 * len(grams & self._previous) >= 3 * (len(grams) + len(self._previous)):
            self._similar += 1
            n = self._similar
            self._record(min(100, 35 + 25 * (n - 2)), "template", text, n,
                         self._group_start)
        else:
            self._similar = 1
            self._group_start = self._sentence_start
        self._sentence_start = self._pos
        self._previous = grams

    def _periods(self, c):
        # For each period p keep the length of the matching suffix at offset p.
        # Only offsets where the preceding symbol equals c can extend a run.
        matches = {}
        index = self._tail.rfind(c)
        while index >= 0:
            p = len(self._tail) - index
            length = self._matches.get(p, 0) + 1
            matches[p] = length
            if length % p == 0:
                n = 1 + length // p
                target = 10 if p == 1 else 5 if p == 2 else 4 if p == 3 else 3
                score = min(100, 76 + 15 * (n - target)) if n >= target else 45 * n // target
                if score > self._best.score and (n >= 3 or p >= 4):
                    piece = (self._tail + c)[-p:]
                    if not piece.isdecimal():
                        start = self._positions[-min(len(self._positions), n * p)]
                        self._record(score, "ngram", piece, n, start, p)
            index = self._tail.rfind(c, 0, index)
        self._matches = matches
        self._tail = (self._tail + c)[-PERIOD:]

    def _recurrence(self):
        # Count non-overlapping occurrences in a bounded region. An anchor
        # alone is weak evidence, so require both frequency and density.
        i = len(self._positions)
        if 4 <= len(self._prompt) <= PERIOD and self._tail.endswith(self._prompt):
            k = len(self._prompt)
            if not self._echoes or self._positions[-k] >= self._echoes[-1][1]:
                self._echoes.append((self._positions[-k], self._pos))
                while self._pos - self._echoes[0][1] > min(512, 12 * k):
                    self._echoes.popleft()
                n = len(self._echoes)
                if n > 1:
                    self._record(min(100, 40 + 35 * (n - 2)), "echo", self._prompt,
                                 n, self._echoes[0][0])
        if i < 6 or self._pos - self._positions[-6] > 192:
            return
        if self._pos % 128 == 0 or len(self._phrases) > 384:
            self._phrases = {s: hits for s, hits in self._phrases.items()
                             if hits[-1][1] > self._pos - 192}
        key = self._tail[-6:]
        hits = self._phrases.setdefault(key, deque(maxlen=7))
        if hits and self._positions[-6] < hits[-1][1]:
            return
        hits.append((self._positions[-6], self._pos))
        while hits and self._pos - hits[0][0] > 192:
            hits.popleft()
        n = len(hits)
        if n >= 3 and self._pos - hits[0][0] <= n * 18 and not key.isdecimal():
            self._record(min(100, 35 + 20 * (n - 3)), "recurrence", key, n, hits[0][0])

    def _advance(self, c):
        self._pos += 1
        self._raw = (self._raw + c)[-3:]
        if self._raw.endswith("\x60\x60\x60"):
            self._fenced = not self._fenced
            self._raw = ""
        if self._fenced or c in "|{}=\x60":
            self._matches.clear()
            self._tail = ""
            self._positions.clear()
            self._phrases.clear()
            self._echoes.clear()
            self._previous.clear()
            self._sentence = ""
            self._sentence_start = self._pos
            return
        if c in BOUNDARY:
            if self._sentence:
                self._finish_sentence()
            return
        if not c.isalnum():
            return
        c = c.lower()[0]
        self._positions.append(self._pos - 1)
        self._periods(c)
        self._sentence = (self._sentence + c)[-512:]
        self._recurrence()

    def feed(self, chunk: str) -> Result:
        for c in chunk:
            if self._best.should_stop:
                break
            self._advance(c)
        return self._best

    def finish(self) -> Result:
        """Flush a final sentence without punctuation at end of stream."""
        if self._sentence and not self._best.should_stop:
            self._finish_sentence()
        return self._best


def analyze(text: str, *, prompt="", preset="balanced", threshold=None) -> Result:
    """Report the peak over the full response and the first crossing offset."""
    guard = StreamGuard(prompt=prompt, preset=preset, threshold=threshold)
    for c in text:
        guard._advance(c)
        if guard._best.score == 100:
            break
    if guard._sentence:
        guard._finish_sentence()
    return guard._best
