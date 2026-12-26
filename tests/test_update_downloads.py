"""Update downloads against a real local web server: retries, parts and their fallbacks."""

import asyncio
import hashlib
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import aiohttp
import pytest

from modules import update_sync as us


class _Server:
    def __init__(self, body: bytes):
        self.body = body
        self.ranges = True
        self.failures = []  # one per request: a status, or "drop" to cut the body short
        self.requests = []
        self.lock = threading.Lock()


@pytest.fixture
def server():
    state = _Server(bytes(range(256)) * 4096)  # 1 MB

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):
            wanted = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range") or "")
            with state.lock:
                state.requests.append(self.headers.get("Range"))
                failure = state.failures.pop(0) if state.failures else None
            if isinstance(failure, int):
                self.send_response(failure)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            body, total = state.body, len(state.body)
            if wanted and state.ranges:
                start, end = int(wanted[1]), int(wanted[2])
                body = body[start : end + 1]
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
            else:
                self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if failure == "drop":
                self.wfile.write(body[: len(body) // 2])
                self.close_connection = True
                return
            self.wfile.write(body)

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    state.url = f"http://127.0.0.1:{httpd.server_port}/f.bin"
    yield state
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture(autouse=True)
def _fast(monkeypatch):
    monkeypatch.setattr(us, "_RETRY_DELAYS", (0.0, 0.0, 0.0))
    monkeypatch.setattr(us, "LARGE_FILE_PART_BYTES", 256 * 1024)


def _fetch(server, dest, *, large, sha=None, cancel=None):
    got = []
    sha = sha or hashlib.sha256(server.body).hexdigest()

    async def go():
        async with aiohttp.ClientSession() as session:
            args = (session, server.url, dest, sha, got.append, cancel)
            if large:
                await us._download_large_file(*args, len(server.body), asyncio.Semaphore(4))
            else:
                await us._download_file(*args)

    asyncio.run(go())
    return sum(got)


@pytest.mark.parametrize("large", [False, True])
@pytest.mark.parametrize("failures", [[], [503], [429, 500], ["drop"], ["drop", 502, "drop"]])
def test_recovers_and_reports_each_byte_once(server, tmp_path, large, failures):
    server.failures = list(failures)
    assert _fetch(server, tmp_path / "f.bin", large=large) == len(server.body)
    assert (tmp_path / "f.bin").read_bytes() == server.body
    assert [p.name for p in tmp_path.iterdir()] == ["f.bin"]


def test_large_file_is_fetched_in_parts(server, tmp_path):
    _fetch(server, tmp_path / "f.bin", large=True)
    assert len(server.requests) == 4 and all(server.requests)


def test_server_without_ranges_gets_a_plain_download(server, tmp_path):
    server.ranges = False
    assert _fetch(server, tmp_path / "f.bin", large=True) == len(server.body)
    assert (tmp_path / "f.bin").read_bytes() == server.body
    assert server.requests[-1] is None


@pytest.mark.parametrize("large", [False, True])
def test_gives_up_after_repeated_failures(server, tmp_path, large):
    server.failures = [503] * 100
    with pytest.raises(us.UpdateSyncError, match="503"):
        _fetch(server, tmp_path / "f.bin", large=large)
    assert list(tmp_path.iterdir()) == []


def test_missing_file_is_not_retried(server, tmp_path):
    server.failures = [404]
    with pytest.raises(us.MissingReleaseFile):
        _fetch(server, tmp_path / "f.bin", large=False)
    assert len(server.requests) == 1


@pytest.mark.parametrize("large", [False, True])
def test_wrong_content_never_reaches_the_staging_folder(server, tmp_path, large):
    with pytest.raises(us.UpdateSyncError, match="did not match"):
        _fetch(server, tmp_path / "f.bin", large=large, sha="0" * 64)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("large", [False, True])
def test_cancel(server, tmp_path, large):
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(us.UpdateCancelled):
        _fetch(server, tmp_path / "f.bin", large=large, cancel=cancel)
    assert list(tmp_path.iterdir()) == []


def test_unreachable_server_has_a_plain_message(server, tmp_path):
    server.url = "http://127.0.0.1:9/f.bin"
    with pytest.raises(us.UpdateSyncError, match="connection to GitHub was lost while downloading f.bin"):
        _fetch(server, tmp_path / "f.bin", large=False)


def test_retry_after_is_respected_up_to_a_limit():
    assert us._status_error(429, "m", {"Retry-After": "7"}).retry_after == 7
    assert us._status_error(429, "m", {"Retry-After": "9999"}).retry_after == us._RETRY_AFTER_MAX
    assert us._status_error(503, "m", {"Retry-After": "Wed, 21 Oct"}).retry_after == 0
    assert not isinstance(us._status_error(403, "m"), us._RetryableDownload)
