"""Loopback-only OpenAI SSE and Ollama NDJSON streaming proxy."""
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import sys
from urllib.parse import urlsplit

from .detector import StreamGuard

OPENAI = {"/v1/chat/completions", "/v1/completions"}
OLLAMA = {"/api/chat", "/api/generate"}
MAX_BODY = 16 * 1024 * 1024
MAX_EVENT = 2 * 1024 * 1024


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()


def _events(response, sse):
    """Read complete events, including multi-line data and comments."""
    lines = []
    size = 0
    while True:
        line = response.readline(MAX_EVENT + 1)
        size += len(line)
        if size > MAX_EVENT:
            raise ValueError("upstream event too large")
        if not line:
            if lines:
                yield lines
            return
        line = line.rstrip(b"\r\n")
        if line:
            lines.append(line)
        if not line or not sse:
            if lines:
                yield lines
            lines, size = [], 0


def _field(event, path):
    if path in OPENAI:
        choices = event.get("choices")
        if not choices:
            return None, None
        if len(choices) != 1 or choices[0].get("index", 0) != 0:
            raise ValueError("only a single choice is supported")
        choice = choices[0]
        if path == "/v1/completions":
            return choice, "text"
        return choice.get("delta"), "content"
    if path == "/api/chat":
        return event.get("message"), "content"
    return event, "response"


def _end(event, path, result):
    meta = dict(reason="repetition", score=result.score, stop_at=result.stop_at,
                kind=result.evidence.kind)
    if path in OPENAI:
        final = {key: event[key] for key in ("id", "object", "model", "created") if key in event}
        choice = {"index": 0, "finish_reason": "length"}
        choice.update({"delta": {}} if path == "/v1/chat/completions" else {"text": ""})
        final.update(choices=[choice], loopguard=meta)
        return b"data: " + _encode(final) + b"\n\ndata: [DONE]\n\n"
    final = {key: event[key] for key in ("model", "created_at") if key in event}
    if path == "/api/chat":
        final["message"] = {"role": "assistant", "content": ""}
    else:
        final["response"] = ""
    final.update(done=True, done_reason="length", loopguard=meta)
    return _encode(final) + b"\n"


def relay(response, write, path, guard):
    sse = path in OPENAI
    seen = 0
    for lines in _events(response, sse):
        raw = b"\n".join(lines) + (b"\n\n" if sse else b"\n")
        data = (b"\n".join(line[5:].lstrip() for line in lines if line.startswith(b"data:"))
                if sse else lines[0])
        if not data or data.strip() == b"[DONE]":
            write(raw)
            if data.strip() == b"[DONE]":
                return
            continue
        event = json.loads(data)
        obj, key = _field(event, path)
        chunk = obj.get(key) if obj else None
        terminal = (any(c.get("finish_reason") for c in event.get("choices", []))
                    if sse else event.get("done"))
        result = None
        if isinstance(chunk, str) and chunk:
            result = guard.feed(chunk)
        if terminal:
            result = guard.finish()
        if result and result.should_stop:
            # Close before writing to a possibly slow downstream client.
            response.close()
            if chunk:
                obj[key] = chunk[:result.stop_at - seen]
                if sse:
                    event["choices"][0]["finish_reason"] = None
                else:
                    event["done"] = False
                    event.pop("done_reason", None)
                write((b"data: " if sse else b"") + _encode(event) + (b"\n\n" if sse else b"\n"))
            write(_end(event, path, result))
            return
        if isinstance(chunk, str):
            seen += len(chunk)
        write(raw)
        if not sse and event.get("done"):
            return


def _prompt(body):
    for msg in reversed(body.get("messages") or []):
        if isinstance(msg, dict) and msg.get("role") == "user":
            value = msg.get("content")
            return value if isinstance(value, str) else ""
    value = body.get("prompt")
    return value if isinstance(value, str) else ""


def make_server(upstream, port=8088, **options):
    target = urlsplit(upstream)
    if (target.scheme not in {"http", "https"} or not target.hostname or
            target.username is not None or target.query or target.fragment):
        raise ValueError("expected an http(s) upstream base URL without credentials or query")
    connection = HTTPConnection
    if target.scheme == "https":
        from http.client import HTTPSConnection
        connection = HTTPSConnection
    upstream_port = target.port
    base = target.path.rstrip("/")
    StreamGuard(**options)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(120)

        def log_message(self, *args):
            pass  # Never log request content or query strings.

        def do_GET(self):
            if self.path not in {"/v1/models", "/api/tags"}:
                return self.send_error(404)
            self.forward(None, {}, False)

        def do_POST(self):
            if self.path not in OPENAI | OLLAMA:
                return self.send_error(404)
            if "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1:
                return self.send_error(411)
            try:
                size = int(self.headers["Content-Length"])
                if not 0 < size <= MAX_BODY:
                    return self.send_error(413)
                raw = self.rfile.read(size)
                body = json.loads(raw)
                if not isinstance(body, dict) or not isinstance(body.get("messages", []), list):
                    return self.send_error(400)
                stream = body.get("stream", self.path in OLLAMA)
                if not isinstance(stream, bool) or (stream and body.get("n", 1) != 1):
                    return self.send_error(400, "Expected boolean stream and one choice")
            except (ValueError, RecursionError):
                return self.send_error(400)
            self.forward(raw, body, stream)

        def forward(self, raw, body, stream):
            headers = {k: self.headers[k] for k in ("Content-Type", "Authorization", "Accept",
                       "OpenAI-Organization", "OpenAI-Project") if k in self.headers}
            headers["Connection"] = "close"
            path = self.path
            if base.endswith("/v1") and path.startswith("/v1/"):
                path = path[3:]
            conn = connection(target.hostname, upstream_port, timeout=120)
            started = False
            try:
                conn.request(self.command, base + path, raw, headers)
                with conn.getresponse() as upstream_response:
                    self.send_response(upstream_response.status)
                    self.send_header("Content-Type", upstream_response.getheader(
                        "Content-Type", "application/json"))
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "close")
                    self.end_headers()
                    started = True
                    if stream and upstream_response.status == 200:
                        guard = StreamGuard(prompt=_prompt(body), **options)
                        relay(upstream_response, self.wfile.write, self.path, guard)
                    else:
                        while data := upstream_response.read1(65536):
                            self.wfile.write(data)
            except (OSError, HTTPException, ValueError, AttributeError, TypeError, RecursionError):
                if not started:
                    self.send_error(502, "Upstream connection failed")
                else:
                    print("loopguard: interrupted or invalid stream", file=sys.stderr)
            finally:
                conn.close()

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(upstream, port, **options):
    with make_server(upstream, port, **options) as server:
        print(f"loopguard listening at http://127.0.0.1:{server.server_port}", file=sys.stderr)
        server.serve_forever()
