"""Overlay warnings that are forwarded into mycelian.log must not repeat on every poll.

* chat.html: FFZ rate limits are warned once per run, not on every backoff step.
* title.html: a run of Twitch API timeouts is warned once, and a reply that only
  arrives after the watchdog gave up is still used (it ends the run).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _extract(src: str, name: str) -> str:
    start = re.search(r"function %s\(" % name, src).start()
    depth = 0
    i = src.index("{", start)
    while True:
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[start : i + 1]
        i += 1


def _node(script: str):
    proc = subprocess.run(
        ["node", "-e", script], capture_output=True, text=True, encoding="utf-8", timeout=30
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


# --------------------------------------------------------------------------- chat FFZ poll

FFZ_HARNESS = r"""
var FFZ_POLL_BASE_MS = 10000, FFZ_POLL_MAX_MS = 30000, FFZ_POLL_COOLDOWN_MS = 60000;
var FFZ_POLL_EASE_AFTER = 30;
var ffzPollDelay = FFZ_POLL_BASE_MS, ffzPollFloor = FFZ_POLL_BASE_MS, ffzPollSuccessStreak = 0;
var ffzRateLimitedUntil = 0, ffzRateLimitWarned = false;
var warns = [], debug = [];
var console = { warn: function (m) { warns.push(m); } };
function chatLog() { debug.push(Array.prototype.join.call(arguments, ' ')); }
%FUNCS%
for (var i = 0; i < 5; i++) noteFfzRateLimit();
var afterRun = warns.length;
noteFfzPollOk();
noteFfzRateLimit();
process.stdout.write(JSON.stringify({ afterRun: afterRun, warns: warns, debug: debug.length,
                                      delay: ffzPollDelay }));
"""


def test_ffz_rate_limit_warns_once_per_run():
    src = (ROOT / "templates" / "chat.html").read_text(encoding="utf-8")
    funcs = "\n".join(_extract(src, n) for n in ("noteFfzRateLimit", "noteFfzPollOk"))
    out = _node(FFZ_HARNESS.replace("%FUNCS%", funcs))
    assert out["afterRun"] == 1, "five rate limits in a row: one warning"
    assert out["debug"] == 4  # the rest go to the debug log
    assert len(out["warns"]) == 2, "a successful poll ends the run; the next one warns again"
    assert "backing off to 30000ms" in out["warns"][0]
    assert out["delay"] == 30000  # backoff itself is unchanged


# --------------------------------------------------------------------------- title API watchdog

TITLE_HARNESS = r"""
var API_WATCHDOG_MS = 30000, TIMED_OUT_API_REQUESTS_KEEP = 8;
var pendingApiRequestId = null, apiTimeoutStreak = 0, apiTimeoutRunReported = false;
var timedOutApiRequests = {};
var now = 1000000;
Date.now = function () { return now; };
var warns = [], logs = [];
var console = { warn: function (m) { warns.push(m); }, log: function (m) { logs.push(m); } };
%FUNCS%
// The watchdog's bookkeeping for one timed-out request (see fetchChannelInfo).
function timeOut(id) {
  rememberTimedOutApiRequest(id, now);
  apiTimeoutStreak += 1;
  if (apiTimeoutStreak >= 2 && !apiTimeoutRunReported) {
    apiTimeoutRunReported = true;
    console.warn('timed out ' + apiTimeoutStreak + ' times in a row');
  }
  now += 60000;
}
for (var i = 1; i <= 6; i++) timeOut('r' + i);
var warnsDuringRun = warns.length;
pendingApiRequestId = 'r7';
var unrelated = claimApiResponse('someone_else');
var late = claimApiResponse('r5');            // 2 polls late, still ours
noteApiReplyArrived(late);
var lateAgain = claimApiResponse('r5');       // used once only
var current = claimApiResponse('r7');
for (var j = 0; j < 20; j++) rememberTimedOutApiRequest('old' + j, now);
process.stdout.write(JSON.stringify({
  warnsDuringRun: warnsDuringRun, warns: warns, logs: logs, unrelated: unrelated, late: late,
  lateAgain: lateAgain, current: current, streak: apiTimeoutStreak,
  reported: apiTimeoutRunReported, kept: Object.keys(timedOutApiRequests).length }));
"""


def test_title_timeout_run_warns_once_and_late_reply_ends_it():
    src = (ROOT / "templates" / "title.html").read_text(encoding="utf-8")
    funcs = "\n".join(
        _extract(src, n)
        for n in ("rememberTimedOutApiRequest", "claimApiResponse", "noteApiReplyArrived")
    )
    out = _node(TITLE_HARNESS.replace("%FUNCS%", funcs))
    assert out["warnsDuringRun"] == 1, "six timeouts in a row: one warning"
    assert out["unrelated"] is None and out["lateAgain"] is None
    assert out["late"] == {"late": True, "waitedMs": 120000}
    assert out["current"] == {"late": False}
    assert out["streak"] == 0 and out["reported"] is False
    assert "arrived 120s after it was requested" in out["warns"][1]
    assert out["kept"] == 8  # bounded


def test_title_watchdog_uses_the_helpers():
    """The watchdog and the response handler are wired to the tested helpers."""
    src = (ROOT / "templates" / "title.html").read_text(encoding="utf-8")
    fetch = _extract(src, "fetchChannelInfo")
    assert "rememberTimedOutApiRequest(pendingApiRequestId" in fetch
    assert "!apiTimeoutRunReported" in fetch
    handler = src[src.index("socket.on('twitch-api-response'"):]
    handler = handler[: handler.index("});") + 3]
    assert "claimApiResponse(" in handler and "noteApiReplyArrived(claim)" in handler
