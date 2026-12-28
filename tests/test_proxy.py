import io
import json
import threading
import unittest
from contextlib import contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from loopguard import StreamGuard
from loopguard.proxy import make_server, relay


@contextmanager
def running(server):
    with server:
        thread = threading.Thread(target=server.serve_forever, args=(0.025,), daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(3)


def encode(event):
    return json.dumps(event, ensure_ascii=False).encode()


def stream_event(path, part):
    if path.startswith("/v1"):
        choice = {"index": 0}
        choice.update({"text": part} if path == "/v1/completions" else {"delta": {"content": part}})
        return b"data: " + encode({"choices": [choice], "model": "mock", "id": "one"}) + b"\r\n\r\n"
    event = {"model": "mock", "done": False}
    event.update({"response": part} if path == "/api/generate" else {"message": {"content": part}})
    return encode(event) + b"\n"


class MockLLM(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.auth = self.headers.get("Authorization")
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(401 if data.get("model") == "bad" else 200)
        sse = self.path.startswith("/v1")
        self.send_header("Content-Type", "text/event-stream" if sse else "application/x-ndjson")
        self.end_headers()
        if data.get("model") == "bad" or data.get("stream") is False:
            self.wfile.write(b'{"data":"unchanged"}')
            return
        if self.path not in {"/v1/chat/completions", "/v1/completions", "/api/chat", "/api/generate"}:
            return
        if sse:
            self.wfile.write(b": ping\r\n\r\ndata: {\"choices\":\r\ndata: []}\r\n\r\n")
        self.wfile.write(stream_event(self.path, "开始"))
        if data.get("model") == "normal":
            self.wfile.write(b"data: [DONE]\n\n" if sse else b'{"done":true}\n')
            return
        if not self.server.release.wait(3):
            return
        self.wfile.write(stream_event(self.path, "灭火、灭火器、谜语、" * 6 + "NEVER_FORWARD"))
        # Keep the generator alive until the proxy disconnects.
        self.connection.settimeout(3)
        try:
            if self.connection.recv(1) == b"":
                self.server.aborted.set()
        except ConnectionResetError:
            self.server.aborted.set()
        except TimeoutError:
            pass


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.up = self.enter_server(ThreadingHTTPServer(("127.0.0.1", 0), MockLLM))
        self.up.aborted = threading.Event()
        self.up.release = threading.Event()
        self.base = f"http://127.0.0.1:{self.up.server_port}"
        self.proxy = self.enter_server(make_server(self.base, 0))

    def enter_server(self, server):
        ctx = running(server)
        instance = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)
        return instance

    def request(self, path, body, server=None):
        conn = HTTPConnection("127.0.0.1", (server or self.proxy).server_port, timeout=5)
        self.addCleanup(conn.close)
        conn.request("POST", path, encode(body), {"Authorization": "Bearer dummy"})
        return conn.getresponse()

    def test_disconnect_and_partial_event(self):
        for path in ("/v1/chat/completions", "/v1/completions", "/api/chat", "/api/generate"):
            with self.subTest(path=path):
                self.up.aborted.clear()
                self.up.release.clear()
                sse = path.startswith("/v1")
                response = self.request(path, {"stream": True} if sse else {})
                self.assertEqual(response.status, 200)
                if sse:
                    self.assertEqual(response.readline(), b": ping\n")
                    for _ in range(4):
                        response.readline()
                self.assertIn("开始".encode(), response.readline())
                self.up.release.set()
                self.assertTrue(self.up.aborted.wait(2), "proxy did not close the upstream")
                raw = response.read()
                self.assertNotIn(b"NEVER_FORWARD", raw)
                self.assertEqual(self.up.auth, "Bearer dummy")
                if sse:
                    self.assertTrue(raw.endswith(b"data: [DONE]\n\n"))
                    chunk, final = [json.loads(line[6:]) for line in raw.splitlines()
                                    if line.startswith(b"data: {")]
                    self.assertEqual(final["choices"][0]["finish_reason"], "length")
                    choice = chunk["choices"][0]
                    text = choice["text"] if "text" in choice else choice["delta"]["content"]
                else:
                    chunk, final = map(json.loads, raw.splitlines())
                    self.assertTrue(final["done"])
                    text = chunk["response"] if "response" in chunk else chunk["message"]["content"]
                expected = StreamGuard().feed("开始" + "灭火、灭火器、谜语、" * 6)
                self.assertEqual(len(text) + 2, expected.stop_at)
                self.assertEqual(final["loopguard"]["stop_at"], expected.stop_at)

    def test_regular_completion_and_v1_base(self):
        server = self.enter_server(make_server(self.base + "/v1", 0))
        raw = self.request("/v1/chat/completions", {"stream": True, "model": "normal"}, server).read()
        self.assertIn("开始".encode(), raw)
        self.assertEqual(raw.count(b"[DONE]"), 1)
        self.assertNotIn(b"loopguard", raw)
        self.assertTrue(self.request("/api/chat", {"model": "normal"}).read().endswith(b'{"done":true}\n'))

    def test_nonstream_and_errors(self):
        for payload, status in (({"stream": False}, 200), ({"model": "bad", "stream": True}, 401)):
            res = self.request("/api/chat", payload)
            self.assertEqual(res.status, status)
            self.assertEqual(res.read(), b'{"data":"unchanged"}')
        self.assertEqual(self.request("/other", {}).status, 404)
        self.assertEqual(self.request("/api/chat", {"n": 2}).status, 400)
        self.assertEqual(self.request("/api/chat", []).status, 400)


class ProtocolTests(unittest.TestCase):
    def test_tool_calls_and_usage_are_not_visible_text(self):
        event = {"choices": [{"delta": {"tool_calls": [{"function": {"arguments": "x" * 80}}],
                                        "reasoning_content": "a" * 90}}]}
        raw = (b"data: " + encode(event) + b'\n\ndata: {"choices":[],"usage":{"total_tokens":50}}'
               b'\n\ndata: [DONE]\n\n')
        result = io.BytesIO()
        relay(io.BytesIO(raw), result.write, "/v1/chat/completions", StreamGuard())
        self.assertEqual(result.getvalue(), raw)

    def test_trigger_in_first_and_last_chunk(self):
        event = {"done": True, "done_reason": "stop", "response": "abcde" * 12}
        result = io.BytesIO()
        relay(io.BytesIO(encode(event)), result.write, "/api/generate", StreamGuard())
        first, last = map(json.loads, result.getvalue().splitlines())
        self.assertEqual(first, {"done": False, "response": "abcde" * 3})
        self.assertTrue(last["done"])
        self.assertEqual(last["done_reason"], "length")

    def test_sentence_without_final_punctuation(self):
        response = "。".join("要提高工作效率就需要制定清晰的" + x + "来提高效率"
                            for x in ["计划", "流程", "目标", "规范"])
        raw = stream_event("/api/generate", response) + b'{"done":true}\n'
        output = io.BytesIO()
        relay(io.BytesIO(raw), output.write, "/api/generate", StreamGuard())
        final = json.loads(output.getvalue().splitlines()[-1])
        self.assertEqual(final["loopguard"]["kind"], "template")

    def test_downstream_disconnect(self):
        def disconnected(data):
            raise BrokenPipeError

        source = io.BytesIO(stream_event("/api/generate", "A" * 50))
        with self.assertRaises(BrokenPipeError):
            relay(source, disconnected, "/api/generate", StreamGuard())
        self.assertTrue(source.closed)
