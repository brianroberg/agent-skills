"""Tests for ``skills/usage-counter/scripts/usage_poster.py``: the Mac's hourly job. It runs the
counter and the status-line logger's flush, then posts each outbox file to the receiver with
curl, keeps a sent-log, retries a failure next hour and prunes posted files after 60 days.

Everything here is fake: a receiver on localhost (tests/usage_fakes.py), a security
executable standing in for the keychain, a python that records its arguments. The token is
synthetic. Real curl does the posting.
"""

import ast
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import time

import pytest

from tests import usage_fakes as fakes
from tests.conftest import SKILLS_DIR

SCRIPT = SKILLS_DIR / "usage-counter" / "scripts" / "usage_poster.py"
TOKEN = "synthetic-poster-token-" + "f" * 30
MACHINE = "test-mac"


class Rig:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        self.data = tmp_path / "data"
        self.outbox = self.data / "outbox"
        self.outbox.mkdir(parents=True)
        self.token_file = tmp_path / "token"
        self.token_file.write_text(TOKEN + "\n")
        self.token_file.chmod(0o600)
        self.receiver = fakes.FakeReceiver(MACHINE, token=TOKEN)
        self.curl = fakes.curl_spy(self.bin)
        self.python = fakes.write_exe(self.bin / "python", f"""
printf '%s\\n' "$*" >> "{self.bin}/python.calls"
exit "${{FAKE_PYTHON_EXIT:-0}}"
""")

    def args(self, *extra, token=True, url=None):
        a = ["--machine", MACHINE, "--receiver", url or self.receiver.url, "--outbox", str(self.outbox),
             "--data-dir", str(self.data), "--curl", str(self.curl), "--python", str(self.python)]
        if token:
            a += ["--token-file", str(self.token_file)]
        return a + list(extra)

    def run(self, *extra, env=None, **kw):
        full_env = {"PATH": "/usr/bin:/bin", "HOME": str(self.tmp)}
        full_env.update(env or {})
        return subprocess.run([sys.executable, "-I", str(SCRIPT), *self.args(*extra, **kw)], capture_output=True,
                              text=True, env=full_env, timeout=120, check=False)

    def put(self, name, body=None):
        p = self.outbox / name
        p.write_bytes(body if body is not None else fakes.transfer_file(MACHINE))
        return p

    def sent_log(self):
        p = self.data / "sent-log.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def names(self, folder):
        d = self.data / folder
        return sorted(p.name for p in d.iterdir()) if d.exists() else []


@pytest.fixture
def rig(tmp_path):
    r = Rig(tmp_path)
    yield r
    r.receiver.close()


A, B, C = ("20261203T150000.000Z-0000000a.jsonl", "20261203T150001.000Z-0000000b.jsonl",
           "20261203T150002.000Z-0000000c.jsonl")


# ── posting ──


def test_each_outbox_file_is_posted_in_name_order_and_moved_to_posted_with_a_sent_log_line(rig):
    for n in (B, A):
        rig.put(n)
    r = rig.run()
    assert r.returncode == 0, r.stderr
    assert [q["path"] for q in rig.receiver.requests] == ["/v1/files", "/v1/files"]
    assert [q["body"] for q in rig.receiver.requests] == [(rig.data / "posted" / n).read_bytes() for n in (A, B)]
    assert rig.names("outbox") == [] and rig.names("posted") == [A, B]
    log = rig.sent_log()
    assert [e["file"] for e in log] == [A, B]
    body = fakes.transfer_file(MACHINE)
    assert log[0]["sha256"] == hashlib.sha256(body).hexdigest() and log[0]["http_status"] == 201
    assert log[0]["outcome"] == "posted" and log[0]["stored"] == f"{MACHINE}/stored-1.jsonl"
    assert log[0]["time_utc"].endswith("Z")


def test_the_token_goes_to_curl_on_stdin_never_on_its_command_line_or_in_any_output(rig):
    rig.put(A)
    r = rig.run()
    assert rig.receiver.requests[0]["auth"] == f"Bearer {TOKEN}"
    argv = "\n".join(fakes.calls(rig.bin, "curl"))
    assert argv and TOKEN not in argv and "@-" in argv
    everything = r.stdout + r.stderr + (rig.data / "sent-log.jsonl").read_text()
    assert TOKEN not in everything


def test_curl_does_not_read_a_curlrc(rig):
    # review P2: a ~/.curlrc with trace-ascii would write the Authorization header to disk
    trace = rig.tmp / "trace.txt"
    (rig.tmp / ".curlrc").write_text('trace-ascii = "%s"\n' % trace)
    rig.put(A)
    assert rig.run().returncode == 0
    assert not trace.exists()
    assert fakes.calls(rig.bin, "curl")[0].startswith("-q ")  # one call; its -w value holds a newline


def test_curl_does_not_send_the_post_through_a_proxy(rig):
    # round-2 finding R2P2: with http_proxy set, a plain-http post (and its token) went to the proxy,
    # which can be off the tailnet; here the proxy is a dead port, so a proxied post would fail
    rig.put(A)
    r = rig.run(env={"http_proxy": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "ALL_PROXY": "http://127.0.0.1:9"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert rig.names("posted") == [A] and len(rig.receiver.requests) == 1


def test_dot_names_and_other_files_are_not_posted(rig):
    rig.put("." + A + ".tmp")
    rig.put("notes.txt")
    rig.put(A)
    assert rig.run().returncode == 0
    assert len(rig.receiver.requests) == 1 and rig.names("outbox") == ["." + A + ".tmp", "notes.txt"]


def test_an_empty_outbox_posts_nothing_and_succeeds(rig):
    r = rig.run()
    assert r.returncode == 0 and rig.receiver.requests == [] and rig.sent_log() == []


# ── failures: retried next hour, never deleted ──


@pytest.mark.parametrize("status", [401, 404, 429, 500, 502, 503, 507])
def test_a_failed_post_keeps_the_file_and_stops_the_run(rig, status):
    rig.put(A)
    rig.put(B)
    rig.receiver.script = [status]
    r = rig.run()
    assert r.returncode == 1 and TOKEN not in r.stdout + r.stderr  # review P6
    # round-2 finding R2T2: only a code outside the receiver's table (404 here) is named as such
    assert ("is not an answer the receiver sends" in r.stdout) == (status == 404)
    assert len(rig.receiver.requests) == 1 and rig.names("outbox") == [A, B] and rig.names("posted") == []
    assert [(e["file"], e["http_status"], e["outcome"]) for e in rig.sent_log()] == [(A, status, "retry")]
    assert rig.run().returncode == 0  # the next hour
    assert rig.names("outbox") == [] and rig.names("posted") == [A, B]


def test_a_401_says_in_one_plain_line_that_the_receiver_refused_the_token(rig):
    # review P1, the receiver's table as its owner gave it on 2026-12-04: a 401 that recurs means
    # the token was removed, so each run's log says so in one plain line
    rig.put(A)
    rig.receiver.script = [401]
    r = rig.run()
    assert r.returncode == 1 and rig.names("outbox") == [A]
    assert len([x for x in r.stdout.splitlines() if "refused the token" in x]) == 1
    assert TOKEN not in r.stdout + r.stderr


@pytest.mark.parametrize("status", [403, 404, 409, 422])
def test_a_code_the_receiver_does_not_send_keeps_the_file_and_is_named_in_the_log(rig, status):
    # review P1: only 400 and 413 reject a file; any code outside the receiver's table is retried
    rig.put(A)
    rig.receiver.script = [status]
    r = rig.run()
    assert r.returncode == 1 and rig.names("outbox") == [A] and rig.names("rejected") == []
    assert "HTTP %d is not an answer the receiver sends" % status in r.stdout


def test_an_unreachable_receiver_keeps_every_file(rig):
    rig.put(A)
    r = rig.run(url="http://127.0.0.1:9")  # the discard port: nothing listens
    assert r.returncode == 1 and rig.names("outbox") == [A] and TOKEN not in r.stdout + r.stderr
    (e,) = rig.sent_log()
    assert (e["http_status"], e["outcome"]) == (0, "retry")


def test_a_201_whose_hash_does_not_match_keeps_the_file_and_stops(rig):
    rig.put(A)
    rig.put(B)
    rig.receiver.script = [(201, {"stored": f"{MACHINE}/x.jsonl", "sha256": "0" * 64, "bytes": 1})]
    r = rig.run()
    assert r.returncode == 1 and TOKEN not in r.stdout + r.stderr
    assert rig.names("outbox") == [A, B] and rig.sent_log()[0]["outcome"] == "mismatch"


@pytest.mark.parametrize("status", [400, 413])
def test_a_file_the_receiver_will_never_take_moves_to_rejected_and_the_run_goes_on(rig, status):
    rig.put(A)
    rig.put(B)
    rig.receiver.script = [status]
    r = rig.run()
    assert r.returncode == 1 and TOKEN not in r.stdout + r.stderr  # something needs a look
    assert rig.names("rejected") == [A] and rig.names("posted") == [B] and rig.names("outbox") == []
    assert rig.sent_log()[0]["outcome"] == "rejected"


def test_a_lost_answer_means_the_file_is_posted_again_and_the_receiver_holds_two_copies(rig):
    """The receiver stored the file but its 201 never arrived (here: a 500 after storing). The
    poster cannot tell, so it posts again next hour; the ingester stores the records once."""
    rig.put(A)
    rig.receiver.script = [500]
    assert rig.run().returncode == 1
    assert rig.run().returncode == 0
    assert [b for _, b in rig.receiver.stored] == [fakes.transfer_file(MACHINE)] * 2
    assert rig.names("posted") == [A]


# ── the token ──


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o620])
def test_a_token_file_open_to_group_or_others_is_refused_and_nothing_is_posted(rig, mode):
    rig.put(A)
    rig.token_file.chmod(mode)
    r = rig.run()
    assert r.returncode == 1 and "0600" in r.stdout + r.stderr and rig.receiver.requests == []
    assert TOKEN not in r.stdout + r.stderr


@pytest.mark.parametrize("content", ["", "short\n", "has:colon-" + "x" * 40, "has space " + "x" * 40])
def test_a_token_file_that_holds_no_usable_token_is_refused(rig, content):
    rig.put(A)
    rig.token_file.write_text(content)
    r = rig.run()
    assert r.returncode == 1 and rig.receiver.requests == []
    assert (content.strip() or "\0") not in r.stdout + r.stderr


def test_the_token_comes_from_the_keychain_when_no_file_is_named(rig):
    rig.put(A)
    sec = fakes.fake_security(rig.bin, TOKEN, MACHINE)
    r = rig.run("--security", str(sec), token=False)
    assert r.returncode == 0, r.stdout + r.stderr
    assert rig.names("posted") == [A]
    assert fakes.calls(rig.bin, "security") == [f"find-generic-password -s usage-receiver -a {MACHINE} -w"]


def test_no_keychain_item_means_nothing_is_posted(rig):
    rig.put(A)
    sec = fakes.fake_security(rig.bin, None, MACHINE)
    r = rig.run("--security", str(sec), token=False)
    assert r.returncode == 1 and rig.receiver.requests == [] and rig.names("outbox") == [A]
    assert "keychain" in r.stdout + r.stderr


# ── the counter and the logger run first ──


def test_a_security_tool_that_cannot_run_means_nothing_posted_not_a_traceback(rig):
    # review P3
    rig.put(A)
    r = rig.run("--security", str(rig.tmp / "no-such-security"), token=False)
    assert r.returncode == 1 and "nothing posted" in r.stdout and "Traceback" not in r.stderr
    assert rig.names("outbox") == [A]


def _poster_module():
    import importlib.util
    spec = importlib.util.spec_from_file_location("usage_poster_inproc", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_a_keychain_or_curl_timeout_is_no_token_or_no_answer(rig, monkeypatch):
    # review P3: under launchd an unanswered keychain prompt hits the timeout
    m = _poster_module()

    def timeout(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))

    monkeypatch.setattr(m.subprocess, "run", timeout)
    args = m.parse_args(rig.args(token=False))
    token, why = m.read_token(args)
    assert token is None and "TimeoutExpired" in why
    assert m.post(str(rig.put(A)), rig.receiver.url, TOKEN, str(rig.curl)) == (0, None)


def test_it_runs_the_counter_then_the_loggers_flush_before_posting(rig):
    rig.run()
    counter, flush = fakes.calls(rig.bin, "python")
    scripts = SCRIPT.parent
    assert counter == (f"-I {scripts}/usage_counter.py --machine {MACHINE} --outbox {rig.outbox} "
                       "--auth-mode subscription")
    assert flush == (f"-I {scripts}/statusline_logger.py --flush --machine {MACHINE} --outbox {rig.outbox} "
                     f"--spool {rig.data}/spool/readings.jsonl")


def test_a_failed_counter_run_does_not_stop_the_posting(rig):
    rig.put(A)
    r = rig.run(env={"FAKE_PYTHON_EXIT": "3"})
    assert r.returncode == 1 and rig.names("posted") == [A]
    assert "usage_counter.py exited 3" in r.stdout


def test_no_counter_skips_both(rig):
    rig.run("--no-counter")
    assert fakes.calls(rig.bin, "python") == []


# ── pruning ──


def test_posted_files_are_pruned_60_days_after_their_post_and_nothing_else_is(rig):
    old = time.time() - 61 * 86400
    for folder, name in (("posted", A), ("posted", B), ("rejected", C), ("outbox", C)):
        p = rig.data / folder / name
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(fakes.transfer_file(MACHINE))
        if name != B:
            os.utime(p, (old, old))
    (rig.data / "posted" / B).touch()
    rig.receiver.script = [503]
    rig.run()
    assert rig.names("posted") == [B] and rig.names("rejected") == [C] and rig.names("outbox") == [C]


def test_a_file_moved_to_posted_starts_its_60_days_at_the_post(rig):
    p = rig.put(A)
    old = time.time() - 90 * 86400
    os.utime(p, (old, old))
    rig.run()
    assert rig.names("posted") == [A]
    assert time.time() - (rig.data / "posted" / A).stat().st_mtime < 60


# ── one run at a time ──


def test_a_run_that_finds_the_lock_held_does_nothing(rig):
    rig.put(A)
    rig.data.mkdir(exist_ok=True)
    with open(rig.data / "poster.lock", "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        r = rig.run()
    assert r.returncode == 0 and "another run" in r.stdout and rig.receiver.requests == []


# ── arguments ──


# review P4, the rule the receiver's owner gave on 2026-12-04: the token goes in clear only where
# WireGuard (the tailnet) or loopback carries it
HTTP_OK = ["http://127.0.0.1:8080", "http://localhost:9", "http://[::1]:9", "http://docker-3.tail1234.ts.net:8000",
           "http://100.64.0.1:8000", "http://100.127.255.254/", "https://example.com/ledger"]
HTTP_REFUSED = ["http://example.com", "http://192.168.1.10:8000", "http://100.128.0.1", "http://100.63.255.255",
                "http://10.0.0.1", "http://evil-ts.net", "http://ts.net.example.com", "http://u@example.com",
                # round-2 finding R2P1: urlsplit raises on these; the scripts must still exit 2
                "http://[100.64.0.1", "http://100.64.0.1]", "https://[::1",
                # round-2 finding R2T1: a tailnet host with userinfo, which only the userinfo guard refuses
                "http://u@100.64.0.1", "http://:@100.64.0.1"]


@pytest.mark.parametrize("url", HTTP_OK)
def test_plain_http_is_taken_to_loopback_and_the_tailnet_and_https_anywhere(url):
    assert _poster_module().receiver_problem(url) is None


@pytest.mark.parametrize("url", HTTP_REFUSED)
def test_plain_http_anywhere_else_is_refused(rig, url):
    rig.put(A)
    r = rig.run(url=url)
    assert r.returncode == 2 and "https://" in r.stderr and rig.receiver.requests == []


@pytest.mark.parametrize("bad", [["--machine", "bad name"], ["--receiver", "ftp://x"], ["--keep-days", "0"]])
def test_bad_arguments_exit_2(rig, bad):
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), *rig.args(), *bad], capture_output=True, text=True,
                       timeout=60, check=False)
    assert r.returncode == 2


def test_poster_is_python_39_syntax_and_standard_library_only():
    src = SCRIPT.read_text()
    tree = ast.parse(src, feature_version=(3, 9))
    assert "from __future__ import annotations" in src
    for node in ast.walk(tree):
        names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                 else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])
        for n in names:
            assert n.split(".")[0] in sys.stdlib_module_names or n == "__future__", n
    for bad in ("fromisoformat", "datetime.UTC", "strict="):
        assert bad not in src, bad
