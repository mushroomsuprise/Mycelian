"""Update downloads against a real local web server: retries, parts and their fallbacks."""

import asyncio
import gc
import hashlib
import lzma
import random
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


def test_server_without_ranges_gets_a_plain_download(server, tmp_path, caplog):
    server.ranges = False
    assert _fetch(server, tmp_path / "f.bin", large=True) == len(server.body)
    assert (tmp_path / "f.bin").read_bytes() == server.body
    assert server.requests[-1] is None
    gc.collect()  # where asyncio would report errors nobody looked at
    assert "never retrieved" not in caplog.text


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


# ----- files stored packed because GitHub won't take them (Qt's web engine on Linux)


def _stage(server, tmp_path, monkeypatch, entry):
    """A whole update of one file, from the release file list to the staging folder."""
    install = tmp_path / "install"
    install.mkdir(exist_ok=True)
    monkeypatch.setattr(us, "can_apply_updates", lambda: True)
    monkeypatch.setattr(us, "current_platform", lambda: "linux")
    monkeypatch.setattr(us, "install_layout", lambda: (install, None))
    monkeypatch.setattr(us, "local_manifest_path", lambda: tmp_path / "none.json")
    monkeypatch.setattr(us, "release_file_url", lambda owner, repo, sha, path: server.url)

    async def manifest(*args):
        return {"version": "2", "files": [entry]}

    monkeypatch.setattr(us, "_fetch_manifest", manifest)
    state = {}
    staged = asyncio.run(us.stage_release(commit_sha="a" * 40, owner="o", repo="r", state=state))
    return staged, state, install


def _packed_entry(server, raw):
    server.body = lzma.compress(raw)
    return {
        "path": "packaged/linux/runtime/web.so.xz", "install": "runtime/web.so", "action": "replace", "os": "linux",
        "sha256": hashlib.sha256(raw).hexdigest(), "size": len(raw),
        "packed": {"sha256": hashlib.sha256(server.body).hexdigest(), "size": len(server.body)},
    }


@pytest.mark.parametrize("large", [False, True])
def test_packed_file_is_unpacked_and_only_fetched_when_it_changed(server, tmp_path, monkeypatch, large):
    raw = random.Random(1).randbytes(700_000) + b"0" * 2_000_000
    entry = _packed_entry(server, raw)
    if large:
        monkeypatch.setattr(us, "LARGE_FILE_BYTES", 1000)
    staged, state, install = _stage(server, tmp_path, monkeypatch, entry)
    try:
        folder = staged.staging / "files" / "runtime"
        assert (folder / "web.so").read_bytes() == raw
        assert [p.name for p in folder.iterdir()] == ["web.so"]
        assert state["bytes_total"] == state["bytes_done"] == len(server.body)  # what is really downloaded
        assert bool(server.requests[0]) is large
    finally:
        staged.discard()

    (install / "runtime").mkdir()
    (install / "runtime" / "web.so").write_bytes(raw)
    server.requests.clear()
    assert _stage(server, tmp_path, monkeypatch, entry)[0] is None
    assert server.requests == []


@pytest.mark.parametrize("change", [{"sha256": "0" * 64}, {"size": 10}])
def test_unpacked_file_must_match_the_release(server, tmp_path, monkeypatch, change):
    entry = {**_packed_entry(server, b"engine" * 5000), **change}
    with pytest.raises(us.UpdateSyncError, match="did not match"):
        _stage(server, tmp_path, monkeypatch, entry)


def test_damaged_packed_file_is_refused(server, tmp_path, monkeypatch):
    entry = _packed_entry(server, b"engine" * 5000)
    server.body = b"not xz"
    entry["packed"] = {"sha256": hashlib.sha256(server.body).hexdigest(), "size": 6}
    with pytest.raises(us.UpdateSyncError, match="Could not unpack web.so"):
        _stage(server, tmp_path, monkeypatch, entry)


@pytest.mark.parametrize("packed", ["x", {}, {"sha256": "0" * 64}, {"sha256": "0" * 64, "size": -1}])
def test_bad_packed_details_are_refused(packed):
    with pytest.raises(us.UpdateSyncError, match="download is invalid"):
        us._validate_entry({"path": "a", "install": "a", "action": "replace", "sha256": "0" * 64, "size": 1,
                            "packed": packed})
