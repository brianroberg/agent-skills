"""Fakes shared by the Mac poster and installer tests: a receiver on localhost that answers
like the usage ledger's, and executables that stand in for macOS's security and launchctl.
No real receiver, keychain or launchd is involved."""

import hashlib
import json
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class FakeReceiver:
    """POST /v1/files answers 201 with the stored name and the body's SHA-256, unless the next
    entry of ``script`` says otherwise: an int status, or (status, body dict). Records every
    request's path, Authorization header and body; stores 201'd bodies under ``machine``."""

    def __init__(self, machine="test-mac", token=None):
        self.machine = machine
        self.token = token
        self.script = []
        self.requests = []
        self.stored = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                fake.requests.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
                step = fake.script.pop(0) if fake.script else 201
                status, payload = step if isinstance(step, tuple) else (step, None)
                if fake.token is not None and self.headers.get("Authorization") != f"Bearer {fake.token}":
                    status, payload = 401, {"detail": "Missing or invalid bearer token"}
                if payload is None:
                    if status == 201 or status == 500:  # 500: stored, but the answer was lost
                        name = f"{fake.machine}/stored-{len(fake.stored) + 1}.jsonl"
                        fake.stored.append((name, body))
                        payload = {"stored": name, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)}
                    else:
                        payload = {"detail": f"status {status}"}
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def write_exe(path: Path, body: str) -> Path:
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def fake_security(folder: Path, token: str | None, machine: str) -> Path:
    """`security find-generic-password -s usage-receiver -a <machine> [-w]`: with -w prints the
    token; without, prints the item's attributes only. Exit 44 (macOS's not found) otherwise.
    Every call's argv is appended to security.calls."""
    found = "1" if token is not None else ""
    return write_exe(folder / "security", f"""
printf '%s\\n' "$*" >> "{folder}/security.calls"
[ "$1" = find-generic-password ] || exit 2
svc=""; acct=""; want=""
shift
while [ $# -gt 0 ]; do
  case "$1" in -s) svc="$2"; shift ;; -a) acct="$2"; shift ;; -w) want=1 ;; esac
  shift
done
if [ -n "{found}" ] && [ "$svc" = usage-receiver ] && [ "$acct" = "{machine}" ]; then
  if [ -n "$want" ]; then printf '%s\\n' '{token or ""}'; else echo 'keychain: "login.keychain-db"'; fi
  exit 0
fi
echo "security: SecKeychainSearchCopyNext: The specified item could not be found in the keychain." >&2
exit 44
""")


def fake_launchctl(folder: Path, fail_on: str = "") -> Path:
    """Appends each call's argv to launchctl.calls; exits 1 for the subcommand named in fail_on."""
    return write_exe(folder / "launchctl", f"""
printf '%s\\n' "$*" >> "{folder}/launchctl.calls"
[ "$1" = "{fail_on}" ] && exit 1
exit 0
""")


def curl_spy(folder: Path) -> Path:
    """A curl that records its argv (one line per call) then runs the real one."""
    real = next(p for p in ("/usr/bin/curl", "/bin/curl", "/usr/local/bin/curl") if os.path.exists(p))
    return write_exe(folder / "curl", f"""
printf '%s\\n' "$*" >> "{folder}/curl.calls"
exec {real} "$@"
""")


def calls(folder: Path, tool: str) -> list:
    p = folder / f"{tool}.calls"
    return p.read_text().splitlines() if p.exists() else []


def transfer_file(machine="test-mac", records=0, producer="usage-counter") -> bytes:
    head = {"kind": "header", "format": 1, "producer": producer, "producer_version": 1, "machine": machine,
            "sent_utc": "2026-12-03T14:59:58.000Z", "run_utc": "2026-12-03T14:59:57.000Z", "part": 1, "parts": 1,
            "records": records}
    return (json.dumps(head) + "\n").encode()
