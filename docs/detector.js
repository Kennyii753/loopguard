// Browser twin of src/loopguard/detector.py. Offsets are Unicode code points.
function detect(input, prompt = "", threshold = 70) {
  const chars = Array.from(input);
  const alnum = c => /[\p{L}\p{N}]/u.test(c);
  const lower = c => Array.from(c.toLowerCase())[0];
  const numeric = s => /^\p{Nd}+$/u.test(s);
  const question = Array.from(prompt).filter(alnum).map(lower);
  const scores = [0], changes = [];
  let score = 0, stop_at = null, evidence = null, pos = 0;
  let tail = [], positions = [], matches = [], raw = "", fenced = false;
  let sentence = [], previous = new Set(), similar = 1, sentenceStart = 0, groupStart = 0;
  const echoes = [], phrases = new Map();

  function record(value, kind, text, repeats, start, period = 0) {
    if (value <= score) return;
    score = Math.min(100, value);
    if (stop_at == null && score >= threshold) stop_at = pos;
    evidence = {kind, fragment: Array.from(text).slice(0, 96).join(""), repeats, period, start, end: pos};
    changes.push({pos, evidence});
  }
  function finishSentence() {
    const text = sentence.join("").replace(/^(?:第[一二三四五六七八九十\p{Nd}]+|\p{Nd}+)/u, "");
    const letters = Array.from(text), grams = new Set();
    if (letters.length >= 10) {
      for (let i = 1; i < letters.length; i++) grams.add(letters[i-1] + letters[i]);
    }
    let common = 0;
    for (const gram of grams) if (previous.has(gram)) common++;
    if (grams.size && 10 * common >= 3 * (grams.size + previous.size)) {
      similar++;
      record(35 + 25 * (similar - 2), "template", text, similar, groupStart);
    } else {
      similar = 1;
      groupStart = sentenceStart;
    }
    sentenceStart = pos;
    previous = grams;
    sentence = [];
  }
  function advance(symbol) {
    raw = (raw + symbol).slice(-3);
    if (raw === "\x60\x60\x60") {
      fenced = !fenced;
      raw = "";
    }
    if (fenced || "|{}=\x60".includes(symbol)) {
      matches = []; tail = []; positions = []; sentence = [];
      phrases.clear(); echoes.length = 0; previous.clear(); sentenceStart = pos;
      return;
    }
    if ("。！？!?\n.;；".includes(symbol)) {
      if (sentence.length) finishSentence();
      return;
    }
    if (!alnum(symbol)) return;
    const c = lower(symbol);
    positions.push(pos-1);
    if (positions.length > 576) positions.shift();
    const next = [];
    for (let p = 1; p <= tail.length; p++) {
      if (tail.at(-p) !== c) continue;
      const length = (matches[p] || 0) + 1;
      next[p] = length;
      if (length % p) continue;
      const n = 1 + length / p, target = [0, 10, 5, 4][p] || 3;
      const value = n >= target ? 76 + 15*(n-target) : Math.floor(45*n/target);
      if (value > score && (n >= 3 || p >= 4)) {
        const piece = tail.concat(c).slice(-p).join("");
        if (!numeric(piece)) record(value, "ngram", piece, n, positions.at(-Math.min(positions.length,n*p)), p);
      }
    }
    matches = next;
    tail.push(c);
    if (tail.length > 96) tail.shift();
    sentence.push(c);
    if (sentence.length > 512) sentence.shift();
    const k = question.length;
    if (k >= 4 && k <= 96 && tail.length >= k && question.every((x,i) => tail.at(i-k) === x)
        && (!echoes.length || positions.at(-k) >= echoes.at(-1)[1])) {
      echoes.push([positions.at(-k), pos]);
      while (echoes.length > 5 || pos - echoes[0][1] > Math.min(512,12*k)) echoes.shift();
      if (echoes.length > 1) record(40+35*(echoes.length-2), "echo", question.join(""), echoes.length, echoes[0][0]);
    }
    if (positions.length < 6 || pos - positions.at(-6) > 192) return;
    if (pos % 128 === 0 || phrases.size > 384) {
      for (const [key, hits] of phrases) if (hits.at(-1)[1] <= pos-192) phrases.delete(key);
    }
    const key = tail.slice(-6).join("");
    if (!phrases.has(key)) phrases.set(key, []);
    const hits = phrases.get(key);
    if (hits.length && positions.at(-6) < hits.at(-1)[1]) return;
    hits.push([positions.at(-6), pos]);
    while (hits.length > 7 || (hits.length && pos-hits[0][0] > 192)) hits.shift();
    const n = hits.length;
    if (n >= 3 && pos - hits[0][0] <= n*18 && !numeric(key))
      record(35+20*(n-3), "recurrence", key, n, hits[0][0]);
  }
  for (const c of chars) {
    pos++;
    if (score < 100) advance(c);
    scores.push(score);
  }
  if (sentence.length && score < 100) finishSentence();
  scores[pos] = score;
  return {score, threshold, stop_at, evidence, scores, changes};
}
if (typeof module !== "undefined") module.exports = detect;
