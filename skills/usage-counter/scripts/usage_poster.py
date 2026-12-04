#!/usr/bin/env python3
"""Post this machine's usage transfer files to the usage ledger's receiver (the Mac's hourly job).

    python3 usage_poster.py --machine NAME --receiver URL --outbox DIR --data-dir DIR
                            [--token-file FILE] [--no-counter] [--keep-days 60]

One run: run the usage counter (``--auth-mode subscription``) and the status-line logger's
``--flush`` into the outbox, then post each outbox file, oldest name first, to
``<receiver>/v1/files`` with curl, and prune old posted files.

- **201 with the file's own SHA-256:** the file moves to ``<data-dir>/posted/`` (its time set
  to the post, so the 60 days count from then).
- **400 or 413:** the receiver will never take it; it moves to ``<data-dir>/rejected/``, kept,
  and the run goes on.
- **Anything else** (no answer, 401, 429, 507, 5xx, a code the receiver does not send, or a 201
  for other bytes): the file stays in the outbox, the run stops, and the next hour tries again.
  A 401 adds one line saying the receiver refused the token; a code outside the receiver's table
  (FORMAT.md, Receiver answers) adds one line naming it. A file is never deleted until it has
  been posted; posted files are deleted ``--keep-days`` after their post.
- Every attempt appends one line to ``<data-dir>/sent-log.jsonl``: file, SHA-256, time, HTTP
  status (0 when there was no answer), outcome, and the receiver's stored name.

The token comes from ``--token-file`` (a file only its owner can read: mode 0600 or tighter) or
else from the login keychain, item service ``usage-receiver``, account ``<machine>``. It reaches
curl on stdin (``-H @-``), never on a command line, and is never printed.

Standard library only, Python 3.9 or later. Exit: 0 every file posted (or none waiting, or
another run holds the lock) · 1 something to look at (a file left waiting or rejected, no token,
the counter failed) · 2 bad arguments.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import ipaddress
import json
import os
import re
import stat
import subprocess
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
KEYCHAIN_SERVICE = "usage-receiver"
MACHINE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,30}$")
TOKEN_RE = re.compile(r"^[\x21-\x39\x3b-\x7e]{32,}$")  # printable ASCII, no space, no ':'
NAME_RE = re.compile(r"^\d{8}T\d{6}\.\d{3}Z-[0-9a-f]{8,32}\.jsonl$")
POSTED, RETRY, REJECTED, MISMATCH = "posted", "retry", "rejected", "mismatch"
PERMANENT = (400, 413)
RETRIED = (401, 429, 507)  # with any 5xx and no answer: the rest of the receiver's table (FORMAT.md)
CURL_MAX_TIME = 120


def utc_now() -> str:
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + ".%03dZ" % (int(t * 1000) % 1000)


def say(text: str) -> None:
    print("%s usage-poster: %s" % (utc_now(), text), flush=True)


# ---------------------------------------------------------------- pure


def outcome(status: int, answer, sha: str) -> str:
    """What a post's answer means for the file."""
    if status == 201:
        ok = isinstance(answer, dict) and answer.get("sha256") == sha
        return POSTED if ok else MISMATCH
    if status in PERMANENT:
        return REJECTED
    return RETRY


def waiting(names) -> list:
    """The outbox names to post, in order: transfer-file names only, never a dot-name."""
    return sorted(n for n in names if NAME_RE.match(n))


TAILNET = ipaddress.ip_network("100.64.0.0/10")


def receiver_problem(url: str) -> str | None:
    """None if the token may be sent to url: https anywhere; plain http only to loopback, a tailnet
    name (``*.ts.net``) or a tailnet address (100.64.0.0/10), where the host, or WireGuard while
    Tailscale is up, carries it."""
    if not re.match(r"^https?://[^\s/]+(/[^\s]*)?$", url):
        return "--receiver must be an http:// or https:// URL"
    try:
        parts = urllib.parse.urlsplit(url)
        host = (parts.hostname or "").lower()
        parts.port  # urlsplit checks the port only when it is read: an invalid one raises here
    except ValueError:  # an unbalanced bracket, an invalid port or host, or NFKC trouble
        return "--receiver must be an http:// or https:// URL that can be parsed"
    if parts.scheme == "https":
        return None
    if not parts.username and parts.password is None:
        if host == "localhost" or host.endswith(".ts.net"):
            return None
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (ip.is_loopback or ip in TAILNET):
            return None
    return ("--receiver must be https:// unless its host is loopback, a tailnet name (*.ts.net) or an address "
            "in 100.64.0.0/10: plain http would carry the token in clear")


def token_problem(token) -> str | None:
    if not token:
        return "it is empty"
    if not TOKEN_RE.match(token):
        return "it is not one line of at least 32 printable characters with no space or ':'"
    return None


# ---------------------------------------------------------------- I/O


def read_token(args) -> tuple:
    """(token, None) or (None, why not). The why never includes the token."""
    if args.token_file:
        try:
            st = os.stat(args.token_file)
        except OSError:
            return None, "the token file %s cannot be read" % args.token_file
        if not stat.S_ISREG(st.st_mode) or st.st_mode & 0o077 or st.st_uid != os.getuid():
            return None, ("the token file %s must be a file you own with mode 0600 (it is %o)"
                          % (args.token_file, stat.S_IMODE(st.st_mode)))
        try:
            with open(args.token_file, encoding="ascii") as fh:
                token = fh.read(4096).strip()
        except (OSError, UnicodeDecodeError):
            return None, "the token file %s cannot be read" % args.token_file
        where = "the token file %s" % args.token_file
    else:
        try:
            r = subprocess.run([args.security, "find-generic-password", "-s", KEYCHAIN_SERVICE, "-a", args.machine,
                                "-w"], capture_output=True, text=True, check=False, timeout=60)
        except (OSError, subprocess.TimeoutExpired) as e:  # a missing tool, or a prompt nobody answers
            return None, "the keychain could not be read (%s)" % e.__class__.__name__
        if r.returncode != 0:
            return None, ("no keychain item for service %s, account %s (security exited %d)"
                          % (KEYCHAIN_SERVICE, args.machine, r.returncode))
        token = r.stdout.strip()
        where = "the keychain item %s/%s" % (KEYCHAIN_SERVICE, args.machine)
    why = token_problem(token)
    return (None, "%s holds no usable token: %s" % (where, why)) if why else (token, None)


def post(path: str, url: str, token: str, curl: str) -> tuple:
    """(HTTP status, parsed JSON answer or None). Status 0: no answer. ``-q``, which curl honours only
    as its first argument, keeps a ~/.curlrc out (one with trace-ascii would write the token);
    ``--noproxy '*'`` keeps http_proxy and its kin from carrying the token off the tailnet."""
    cmd = [curl, "-q", "--noproxy", "*", "-sS", "--max-time", str(CURL_MAX_TIME), "--connect-timeout", "15", "-H", "@-",
           "-H", "Content-Type: application/x-ndjson", "--data-binary", "@" + path,
           "-w", "\n%{http_code}", url.rstrip("/") + "/v1/files"]
    try:
        r = subprocess.run(cmd, input="Authorization: Bearer %s\n" % token, capture_output=True, text=True,
                           check=False, timeout=CURL_MAX_TIME + 30)
    except (OSError, subprocess.TimeoutExpired):  # no curl, or it hung past its own --max-time: no answer
        return 0, None
    body, _, code = r.stdout.rpartition("\n")
    status = int(code) if r.returncode == 0 and code.isdigit() else 0
    try:
        answer = json.loads(body) if body else None
    except ValueError:
        answer = None
    return status, answer


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def log_attempt(data_dir: str, entry: dict) -> None:
    with open(os.path.join(data_dir, "sent-log.jsonl"), "a", encoding="ascii") as fh:
        fh.write(json.dumps(entry, ensure_ascii=True, separators=(",", ":")) + "\n")


def move(src: str, folder: str, touch: bool) -> None:
    os.makedirs(folder, exist_ok=True)
    dest = os.path.join(folder, os.path.basename(src))
    if os.path.exists(dest):  # the same name posted before: keep both
        dest += ".%d" % int(time.time() * 1000)
    os.rename(src, dest)
    if touch:
        os.utime(dest, None)


def post_all(args, token: str) -> bool:
    """Post every waiting file; True when nothing was left waiting or rejected."""
    clean = True
    for name in waiting(os.listdir(args.outbox)):
        path = os.path.join(args.outbox, name)
        sha = sha256(path)
        status, answer = post(path, args.receiver, token, args.curl)
        result = outcome(status, answer, sha)
        stored = answer.get("stored") if isinstance(answer, dict) and isinstance(answer.get("stored"), str) else None
        log_attempt(args.data_dir, {"file": name, "sha256": sha, "time_utc": utc_now(), "http_status": status,
                                    "outcome": result, "stored": stored})
        say("%s: %s (HTTP %d)" % (name, result, status))
        if status == 401:
            say("the receiver refused the token (HTTP 401): it was removed or replaced there, so nothing will "
                "post until the keychain item or token file holds the token the receiver now issues")
        elif result == RETRY and status and status not in RETRIED and not 500 <= status <= 599:
            say("HTTP %d is not an answer the receiver sends (FORMAT.md, Receiver answers); %s is kept for the "
                "next run" % (status, name))
        if result == POSTED:
            move(path, os.path.join(args.data_dir, "posted"), touch=True)
        elif result == REJECTED:
            move(path, os.path.join(args.data_dir, "rejected"), touch=False)
            clean = False
        else:
            return False
    return clean


def prune(data_dir: str, keep_days: int, now: float) -> int:
    folder = os.path.join(data_dir, "posted")
    if not os.path.isdir(folder):
        return 0
    n = 0
    for name in os.listdir(folder):
        p = os.path.join(folder, name)
        if os.path.isfile(p) and now - os.stat(p).st_mtime > keep_days * 86400:
            os.unlink(p)
            n += 1
    return n


def run_tool(args, script: str, extra: list) -> bool:
    cmd = [args.python, "-I", os.path.join(HERE, script)] + extra
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=1800)
    except (OSError, subprocess.TimeoutExpired) as e:
        say("%s did not run: %s" % (script, e.__class__.__name__))
        return False
    for line in (r.stdout + r.stderr).strip().splitlines()[-5:]:
        say("  " + line)
    if r.returncode != 0:
        say("%s exited %d" % (script, r.returncode))
    return r.returncode == 0


# ---------------------------------------------------------------- main


def parse_args(argv):
    p = argparse.ArgumentParser(prog="usage_poster.py", description=__doc__.split("\n")[0])
    p.add_argument("--machine", required=True)
    p.add_argument("--receiver", required=True)
    p.add_argument("--outbox", required=True)
    p.add_argument("--data-dir", required=True)
    p.add_argument("--token-file")
    p.add_argument("--no-counter", action="store_true")
    p.add_argument("--keep-days", type=int, default=60)
    p.add_argument("--curl", default="/usr/bin/curl")
    p.add_argument("--security", default="/usr/bin/security")
    p.add_argument("--python", default=sys.executable)
    args = p.parse_args(argv)
    if not MACHINE_RE.match(args.machine):
        p.error("--machine must be 1 to 31 letters, digits, '_' or '-', starting with a letter or digit")
    why = receiver_problem(args.receiver)
    if why:
        p.error(why)
    if args.keep_days < 1:
        p.error("--keep-days must be 1 or more")
    return args


def main(argv=None) -> int:
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except SystemExit as e:
        return 2 if e.code else 0
    os.makedirs(args.data_dir, exist_ok=True)
    os.makedirs(args.outbox, exist_ok=True)
    lock = open(os.path.join(args.data_dir, "poster.lock"), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        say("another run holds the lock; nothing done")
        return 0
    try:
        ok = True
        if not args.no_counter:
            ok &= run_tool(args, "usage_counter.py", ["--machine", args.machine, "--outbox", args.outbox,
                                                      "--auth-mode", "subscription"])
            ok &= run_tool(args, "statusline_logger.py", ["--flush", "--machine", args.machine, "--outbox",
                                                          args.outbox, "--spool",
                                                          os.path.join(args.data_dir, "spool", "readings.jsonl")])
        token, why = read_token(args)
        if token is None:
            say("nothing posted: " + why)
            ok = False
        else:
            ok &= post_all(args, token)
        pruned = prune(args.data_dir, args.keep_days, time.time())
        if pruned:
            say("pruned %d posted file(s) older than %d days" % (pruned, args.keep_days))
        return 0 if ok else 1
    finally:
        lock.close()


if __name__ == "__main__":
    sys.exit(main())
