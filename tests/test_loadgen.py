import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from benchmark.loadgen import run


@pytest.fixture
def server():
    """前兩個請求回 500，其餘回 200 的本機伺服器。"""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            seen.append(self.path)
            self.send_response(500 if len(seen) <= 2 else 200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *_):
            pass

    s = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}", seen
    s.shutdown()


def test_counts_success_and_failure(server):
    url, seen = server
    ok, failed = run(url, "m", concurrency=1, duration=0.5)
    assert failed == 2
    assert ok == len(seen) - 2 > 0
    assert set(seen) == {"/v1/completions"}


def test_unreachable_server_counts_as_failure():
    ok, failed = run("http://127.0.0.1:1", "m", concurrency=1, duration=0.3)
    assert ok == 0 and failed > 0
