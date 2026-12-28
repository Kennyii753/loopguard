"""Command line entry points. All data files are UTF-8."""
import argparse
from contextlib import ExitStack
from dataclasses import asdict
import json
import sys

from .detector import THRESHOLDS, StreamGuard, analyze


def report(result):
    return {**asdict(result), "state": result.state, "should_stop": result.should_stop}


def dump(obj):
    return json.dumps(obj, ensure_ascii=False)


def render(result):
    info = result.evidence
    message = f"{result.score}/100  {result.state}"
    if info:
        message += f"  {info.kind} ×{info.repeats}  {info.fragment!r}"
    if result.should_stop:
        message += f"  stop_at={result.stop_at}"
    return message


def filter_rows(args, options):
    kept = rejected = 0
    with ExitStack() as stack:
        def stream(path, mode, default):
            if path == "-":
                return default
            return stack.enter_context(open(path, mode, encoding="utf-8-sig" if mode == "r" else "utf-8"))

        source = stream(args.input, "r", sys.stdin)
        target = stream(args.output, "x", sys.stdout)
        bad = stream(args.rejected, "x", None) if args.rejected else None
        for number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
                if not isinstance(row, dict) or not isinstance(row.get(args.field), str):
                    raise ValueError(f"expected a string field {args.field!r}")
                prompt = row.get(args.prompt_field) or ""
                if not isinstance(prompt, str):
                    raise ValueError("expected a string prompt")
                result = analyze(row[args.field], prompt=prompt, **options)
            except ValueError as exc:
                raise ValueError(f"line {number}: {exc}") from exc
            if result.should_stop:
                rejected += 1
                if bad:
                    print(dump(dict(line=number, record=row, loopguard=report(result))), file=bad)
            else:
                kept += 1
                print(line.rstrip("\r\n"), file=target)
    print(f"kept={kept} rejected={rejected}", file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="loopguard", description="Detect loops in LLM output.")
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("check", help="score text or standard input")
    check.add_argument("text", nargs="?")
    check.add_argument("--prompt", default="")
    check.add_argument("--json", action="store_true")
    check.add_argument("--fail-on-loop", action="store_true")
    batch = sub.add_parser("filter", help="filter UTF-8 JSON Lines, never overwrite files")
    batch.add_argument("input", help="input file or - for stdin")
    batch.add_argument("-o", "--output", default="-", help="new output file (default stdout)")
    batch.add_argument("--rejected", help="new file for rejected records with diagnostics")
    batch.add_argument("--field", default="response")
    batch.add_argument("--prompt-field", default="prompt")
    proxy = sub.add_parser("proxy", help="start local streaming guard")
    proxy.add_argument("--upstream", default="http://127.0.0.1:11434")
    proxy.add_argument("--port", type=int, default=8088)
    demo = sub.add_parser("demo", help="run a local simulated stream")
    for cmd in (check, batch, proxy, demo):
        cmd.add_argument("--preset", choices=THRESHOLDS, default="balanced")
        cmd.add_argument("--threshold", type=int)
    args = parser.parse_args(argv)
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure") and not stream.isatty():
            stream.reconfigure(encoding="utf-8")
    options = dict(preset=args.preset, threshold=args.threshold)
    try:
        guard = StreamGuard(**options)
        if args.command == "check":
            text = sys.stdin.read() if args.text in (None, "-") else args.text
            result = analyze(text, prompt=args.prompt, **options)
            print(dump(report(result)) if args.json else render(result))
            return int(args.fail_on_loop and result.should_stop)
        if args.command == "filter":
            if args.rejected == "-":
                raise ValueError("--rejected requires a file path")
            filter_rows(args, options)
        if args.command == "proxy":
            from .proxy import serve
            serve(args.upstream, args.port, **options)
        if args.command == "demo":
            for char in "小微想了想，" + "灭火、灭火器、谜语、" * 8:
                result = guard.feed(char)
                print(char, end="", flush=True)
                if result.should_stop:
                    break
            print("\n" + render(result))
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        return 130
    return 0
