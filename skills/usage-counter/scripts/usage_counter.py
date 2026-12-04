#!/usr/bin/env python3
"""Count Claude Code usage from the transcripts on this machine and write transfer files.

    python3 usage_counter.py --machine NAME --outbox DIR [--state FILE] [--projects DIR]
                             [--auth-mode subscription|api_key] [--dry-run]

Reads every transcript under the projects folder (``$CLAUDE_CONFIG_DIR/projects`` or
``~/.claude/projects``, subagent transcripts included) and writes the settled messages and
unanswered requests it has not written before as transfer files in the outbox, in the format
``FORMAT.md`` (next to this folder) specifies. Only the fields listed there leave a transcript:
times, ids, model names, enum values and numbers. Every record is checked against that list
before anything is written: a message or unanswered request that fails is set aside (not
written; its id, reasons and time go to a local set-aside file), and if the run's own
counter_run record fails, the run writes nothing.

Standard library only, Python 3.9 or later, so it runs on the Mac's system Python.

Exit codes: 0 done (or the dry run printed its counts) · 2 bad arguments · 3 refused: the run's
counter_run record failed the format check, the state file could not be read, or a file could
not be written.
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import calendar
import json
import os
import re
import secrets
import sys
import time

COUNTER_VERSION = 1
FORMAT_VERSION = 2
PRODUCER = "usage-counter"
SETTLE_SECONDS = 1800
MAX_RECORDS = 2000
MAX_BYTES = 2 * 1024 * 1024
HEADER_ROOM = 1024  # bytes kept free in each part for its header line

# The allow-list: every field a record of each kind may carry, in FORMAT.md's order, with its
# type and whether it may be null. tests/test_usage_counter.py pins these names to FORMAT.md.
ALLOWED = {
    "header": {
        "kind": ("token", False), "format": ("integer", False), "producer": ("token", False),
        "producer_version": ("integer", False), "machine": ("machine", False),
        "sent_utc": ("timestamp", False), "run_utc": ("timestamp", False),
        "part": ("integer", False), "parts": ("integer", False), "records": ("integer", False),
    },
    "message": {
        "kind": ("token", False), "counter_version": ("integer", False),
        "message_id": ("id", False), "request_id": ("id", True), "request_ref": ("id", True),
        "session_id": ("id", True), "alt_session_id": ("id", True), "agent_id": ("id", True),
        "first_ts": ("timestamp", False), "last_ts": ("timestamp", False),
        "request_sent_ts": ("timestamp", True), "query_source": ("token", True),
        "entrypoint": ("token", True), "cc_version": ("token", True),
        "is_sidechain": ("boolean", True), "effort": ("token", True),
        "per_turn_effort": ("token", True), "requested_model": ("token", True),
        "advisor_model": ("token", True), "prompt_cache_requested": ("token", True),
        "stop_reason": ("token", True), "is_api_error_message": ("boolean", True),
        "user_type": ("token", True), "model": ("token", True), "project": ("project", True),
        "usage_raw": ("object", False),
    },
    "unanswered_request": {
        "kind": ("token", False), "counter_version": ("integer", False),
        "request_id": ("id", False), "sent_ts": ("timestamp", False),
        "query_source": ("token", True), "model": ("token", True), "session_id": ("id", True),
        "agent_id": ("id", True), "cc_version": ("token", True), "project": ("project", True),
    },
    "counter_run": {
        "kind": ("token", False), "counter_version": ("integer", False),
        "machine": ("machine", False), "run_utc": ("timestamp", False),
        "files_scanned": ("integer", False), "lines_unparseable": ("integer", False),
        "messages_emitted": ("integer", False), "messages_pending": ("integer", False),
        "messages_set_aside": ("integer", False), "unanswered_set_aside": ("integer", False),
        "unanswered_emitted": ("integer", False), "newest_transcript_ts": ("timestamp", True),
        "auth_mode": ("token", True), "settle_seconds": ("integer", False),
    },
    "reading": {
        "kind": ("token", False), "source": ("token", False), "meter": ("token", False),
        "ts": ("timestamp", False), "resolution_ms": ("integer", False), "pct": ("number", False),
        "resets_at": ("number_or_timestamp", True), "session_id": ("id", True),
        "snapshot": ("object", True),
    },
}

OBJECT_MAX_DEPTH = 6
OBJECT_MAX_ITEMS = 64
OBJECT_MAX_BYTES = 16 * 1024
NUMBER_MAX = 10 ** 15
KEY_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
PROJECT_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MACHINE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")
TS_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})$")


def now_ms() -> int:
    return int(time.time() * 1000)


# ---------------------------------------------------------------- pure: times


def ts_ms(value):
    """Epoch milliseconds for an ISO-8601 timestamp of FORMAT.md's shape, else None.

    Written by hand: the standard library's ISO parser takes a trailing 'Z' only from 3.11.
    """
    if not isinstance(value, str) or len(value) > 40:
        return None
    m = TS_RE.match(value)
    if not m:
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups()[:6])
    if not (1 <= mo <= 12 and 1 <= d <= 31 and h <= 23 and mi <= 59 and s <= 59):
        return None
    if d > calendar.monthrange(y, mo)[1]:
        return None
    frac = int((m.group(7) or "0")[:3].ljust(3, "0"))
    off = m.group(8)
    offset_min = 0 if off == "Z" else (1 if off[0] == "+" else -1) * (int(off[1:3]) * 60 + int(off[4:6]))
    return calendar.timegm((y, mo, d, h, mi, s, 0, 0, 0)) * 1000 + frac - offset_min * 60000


def iso_ms(ms: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(ms // 1000)) + ".%03dZ" % (ms % 1000)


def file_name(ms: int) -> str:
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime(ms // 1000)) + ".%03dZ" % (ms % 1000)
    return "%s-%s.jsonl" % (stamp, secrets.token_hex(4))


def project_name(raw):
    """The transcript's folder under projects/, cut to FORMAT.md's project type."""
    if not raw:
        return None
    name = re.sub(r"[^A-Za-z0-9._-]", "-", raw)[-64:]
    return name or None


# ---------------------------------------------------------------- pure: the allow-list check


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) <= NUMBER_MAX


def _is_text(v, limit):
    return isinstance(v, str) and 1 <= len(v) <= limit and v.isprintable() and not any(c.isspace() for c in v)


def _object_problem(v, depth=1):
    """None if v is an object of FORMAT.md's object type, else a reason (never the value)."""
    if depth > OBJECT_MAX_DEPTH:
        return "nested deeper than %d" % OBJECT_MAX_DEPTH
    if isinstance(v, dict):
        if len(v) > OBJECT_MAX_ITEMS:
            return "more than %d keys" % OBJECT_MAX_ITEMS
        for k, x in v.items():
            if not isinstance(k, str) or not KEY_RE.match(k):
                return "a key that is not 1-64 letters, digits, '_', '.' or '-'"
            why = _leaf_problem(x, depth)
            if why:
                return "%s: %s" % (k, why)
        return None
    return "not an object"


def _leaf_problem(x, depth):
    if x is None or isinstance(x, bool) or _is_number(x) or _is_text(x, 64):
        return None
    if isinstance(x, dict):
        return _object_problem(x, depth + 1)
    if isinstance(x, list):
        if depth + 1 > OBJECT_MAX_DEPTH:  # an array is a level too, as an object is
            return "nested deeper than %d" % OBJECT_MAX_DEPTH
        if len(x) > OBJECT_MAX_ITEMS:
            return "more than %d items" % OBJECT_MAX_ITEMS
        for i, y in enumerate(x):
            why = _leaf_problem(y, depth + 1)
            if why:
                return "[%d]: %s" % (i, why)
        return None
    if isinstance(x, (int, float)):
        return "a number that is not finite or exceeds 10^15"
    return "%s of length %d that is not a token" % (type(x).__name__, len(x) if isinstance(x, str) else 0)


def type_problem(typ, v):
    """None if v is of FORMAT.md's type typ, else a reason that does not quote the value."""
    ok = {
        "integer": lambda: isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= NUMBER_MAX,
        "number": lambda: _is_number(v),
        "boolean": lambda: isinstance(v, bool),
        "token": lambda: _is_text(v, 64),
        "id": lambda: _is_text(v, 128),
        "timestamp": lambda: ts_ms(v) is not None,
        "machine": lambda: isinstance(v, str) and bool(MACHINE_RE.match(v)),
        "project": lambda: isinstance(v, str) and bool(PROJECT_RE.match(v)),
        "number_or_timestamp": lambda: _is_number(v) or ts_ms(v) is not None,
    }
    if typ == "object":
        why = _object_problem(v)
        if why is None and len(json.dumps(v, separators=(",", ":"))) > OBJECT_MAX_BYTES:
            why = "larger than %d bytes" % OBJECT_MAX_BYTES
        return why
    if ok[typ]():
        return None
    return "%s%s is not a %s" % (type(v).__name__, " of length %d" % len(v) if isinstance(v, str) else "", typ)


def check_record(rec):
    """[(field path, reason)] for every way rec breaks the allow-list; empty when it passes."""
    kind = rec.get("kind")
    spec = ALLOWED.get(kind)
    if spec is None:
        return [("kind", "not a record kind")]
    problems = [(k, "a field the allow-list does not name") for k in rec if k not in spec]
    for field, (typ, nullable) in spec.items():
        if field not in rec:
            problems.append((field, "missing"))
            continue
        v = rec[field]
        if v is None:
            if not nullable:
                problems.append((field, "null"))
            continue
        why = type_problem(typ, v)
        if why:
            path, _, rest = why.partition(": ") if typ == "object" and ": " in why else ("", "", why)
            problems.append(((field + "." + path) if path else field, rest))
    return problems


def check_all(records):
    """Violations as printable lines: record number, kind, field path and reason, no values."""
    lines = []
    for i, rec in enumerate(records, 1):
        for path, why in check_record(rec):
            lines.append("record %d (%s): %s: %s" % (i, rec.get("kind"), path, why))
    return lines


# ---------------------------------------------------------------- pure: one transcript


class Message:
    __slots__ = ("mid", "first", "last", "first_idx", "last_idx", "first_ms", "last_ms")

    def __init__(self, mid, idx, line):
        self.mid = mid
        self.first = self.last = line
        self.first_idx = self.last_idx = idx
        self.first_ms = self.last_ms = ts_ms(line.get("timestamp"))

    def add(self, idx, line):
        self.last, self.last_idx, self.last_ms = line, idx, ts_ms(line.get("timestamp"))


class Scan:
    """What one transcript holds that the counter needs: messages by id, api-request lines by
    id, the positions of the api-request lines, the requestRefs seen, and the newest time."""

    def __init__(self, path, project):
        self.path, self.project = path, project
        self.messages = {}
        self.requests = {}
        self.request_positions = []
        self.refs = set()
        self.newest_ms = None
        self.newest_ts = None


def scan_lines(path, project, lines):
    """Build a Scan from (line index, parsed line) pairs."""
    scan = Scan(path, project)
    for idx, d in lines:
        t_ms = ts_ms(d.get("timestamp"))
        if t_ms is not None and (scan.newest_ms is None or t_ms > scan.newest_ms):
            scan.newest_ms, scan.newest_ts = t_ms, d.get("timestamp")
        kind = d.get("type")
        if kind == "api-request" and isinstance(d.get("id"), str):
            scan.requests.setdefault(d["id"], d)
            scan.request_positions.append(idx)
        elif kind == "assistant":
            msg = d.get("message")
            if not isinstance(msg, dict) or not isinstance(msg.get("id"), str):
                continue
            ref = d.get("requestRef")
            if isinstance(ref, str):
                scan.refs.add(ref)
            m = scan.messages.get(msg["id"])
            if m is None:
                scan.messages[msg["id"]] = Message(msg["id"], idx, d)
            else:
                m.add(idx, d)
    return scan


def settled(scan, m, now, settle_ms):
    """A later api-request line in the same file, or a last line at least settle_ms old."""
    later = bisect.bisect_right(scan.request_positions, m.last_idx) < len(scan.request_positions)
    return later or (m.last_ms is not None and now - m.last_ms >= settle_ms)


# ---------------------------------------------------------------- pure: records


def _get(d, key):
    return d.get(key) if isinstance(d, dict) else None


def _not_a_token(x):
    return isinstance(x, str) and not _is_text(x, 64)


def usage_kept(v, depth=1):
    """``message.usage`` with every string value that is not a token dropped, with its key (or, in
    an array, the item). Keys and every other value are kept for the allow-list check to judge, so
    a new token type is not lost (FORMAT.md, the message's usage_raw). Below the object type's
    depth limit nothing is changed: the check refuses that anyway."""
    if depth > OBJECT_MAX_DEPTH:
        return v
    if isinstance(v, dict):
        return {k: usage_kept(x, depth + 1) for k, x in v.items() if not _not_a_token(x)}
    if isinstance(v, list):
        return [usage_kept(x, depth + 1) for x in v if not _not_a_token(x)]
    return v


def message_record(scan, m):
    f, last = m.first, m.last
    req = scan.requests.get(f.get("requestRef")) if isinstance(f.get("requestRef"), str) else None
    return {
        "kind": "message", "counter_version": COUNTER_VERSION, "message_id": m.mid,
        "request_id": f.get("requestId"), "request_ref": f.get("requestRef"),
        "session_id": f.get("sessionId"), "alt_session_id": f.get("session_id"),
        "agent_id": f.get("agentId"), "first_ts": f.get("timestamp"), "last_ts": last.get("timestamp"),
        "request_sent_ts": _get(req, "timestamp"), "query_source": _get(req, "querySource"),
        "entrypoint": f.get("entrypoint"), "cc_version": f.get("version"),
        "is_sidechain": f.get("isSidechain"), "effort": f.get("effort"),
        "per_turn_effort": f.get("perTurnEffort"), "requested_model": f.get("requestedModel"),
        "advisor_model": f.get("advisorModel"), "prompt_cache_requested": f.get("promptCacheRequested"),
        "stop_reason": _get(last.get("message"), "stop_reason"),
        "is_api_error_message": f.get("isApiErrorMessage"), "user_type": f.get("userType"),
        "model": _get(f.get("message"), "model"), "project": project_name(scan.project),
        "usage_raw": usage_kept(_get(last.get("message"), "usage")),
    }


def id_key(mid):
    """How the state file names a message id: the id itself when it is of FORMAT.md's id type, else
    ``sha256:`` and its digest, so an id that holds text is never written anywhere."""
    if _is_text(mid, 128):
        return mid
    return "sha256:" + hashlib.sha256(mid.encode("utf-8", "surrogatepass")).hexdigest()


def set_aside(records, run_ms, id_field="message_id"):
    """(the records that pass the check, set-aside entries for those that do not), for message
    records (by ``message_id``) or unanswered requests (by ``request_id``). An entry holds the id
    (or its digest), the field paths and reasons, and the time; never a value."""
    kept, aside = [], []
    for rec in records:
        problems = check_record(rec)
        if not problems:
            kept.append(rec)
            continue
        key = id_key(rec[id_field])
        aside.append({"ts": iso_ms(run_ms), id_field: None if key.startswith("sha256:") else key,
                      id_field + "_sha256": key[7:] if key.startswith("sha256:") else None,
                      "reason": "; ".join("%s: %s" % pr for pr in problems)[:1000]})
    return kept, aside


def aside_key(entry, id_field):
    return entry[id_field] or "sha256:" + entry[id_field + "_sha256"]


def select(scans, emitted_messages, now, settle_ms):
    """The message records to write, and how many messages are not settled yet.

    An id is written only when every copy of it is settled, from the copy whose requestRef
    resolves in its own file, then the earliest first line, then the path.
    """
    best = {}
    unsettled = set()
    for scan in scans:
        for mid, m in scan.messages.items():
            if id_key(mid) in emitted_messages:
                continue
            if not settled(scan, m, now, settle_ms):
                unsettled.add(mid)
                continue
            linked = isinstance(m.first.get("requestRef"), str) and m.first["requestRef"] in scan.requests
            rank = (0 if linked else 1, m.first_ms if m.first_ms is not None else float("inf"), scan.path)
            if mid not in best or rank < best[mid][0]:
                best[mid] = (rank, scan, m)
    records = [message_record(scan, m) for mid, (rank, scan, m) in sorted(best.items(), key=lambda kv: kv[1][0][1:])
               if mid not in unsettled]
    return records, len(unsettled)


def unanswered_record(scan, d):
    return {
        "kind": "unanswered_request", "counter_version": COUNTER_VERSION, "request_id": d.get("id"),
        "sent_ts": d.get("timestamp"), "query_source": d.get("querySource"),
        "model": _get(d.get("params"), "model"), "session_id": d.get("sessionId"),
        "agent_id": d.get("agentId"), "cc_version": d.get("version"), "project": project_name(scan.project),
    }


def select_unanswered(scans, emitted_requests, now, settle_ms):
    """api-request lines that no requestRef in any scanned transcript points to, once they are
    at least settle_ms old. A later api-request is no sign here: responses do arrive after one."""
    refs = set()
    for scan in scans:
        refs |= scan.refs
    out, seen = [], set()
    for scan in scans:
        for rid, d in scan.requests.items():
            if rid in refs or id_key(rid) in emitted_requests or rid in seen:
                continue
            sent = ts_ms(d.get("timestamp"))
            if sent is not None and now - sent >= settle_ms:
                seen.add(rid)
                out.append(unanswered_record(scan, d))
    return out


def run_record(machine, run_ms, files_scanned, unparseable, n_messages, pending, n_unanswered,
               newest_ts, auth_mode, settle_seconds, n_set_aside=0, n_unanswered_aside=0):
    return {
        "kind": "counter_run", "counter_version": COUNTER_VERSION, "machine": machine,
        "run_utc": iso_ms(run_ms), "files_scanned": files_scanned, "lines_unparseable": unparseable,
        "messages_emitted": n_messages, "messages_pending": pending, "messages_set_aside": n_set_aside,
        "unanswered_set_aside": n_unanswered_aside, "unanswered_emitted": n_unanswered,
        "newest_transcript_ts": newest_ts, "auth_mode": auth_mode, "settle_seconds": settle_seconds,
    }


def dumps(record) -> str:
    return json.dumps(record, ensure_ascii=True, separators=(",", ":"), allow_nan=False)


def split_parts(lines, max_records=None, max_bytes=None):
    """Record lines in groups of at most MAX_RECORDS lines and MAX_BYTES less the header's room
    (newlines included). There is always at least one group, so a quiet run still writes its
    file."""
    max_records = MAX_RECORDS if max_records is None else max_records
    max_bytes = MAX_BYTES - HEADER_ROOM if max_bytes is None else max_bytes
    parts, cur, size = [], [], 0
    for line in lines:
        n = len(line) + 1
        if cur and (len(cur) >= max_records or size + n > max_bytes):
            parts.append(cur)
            cur, size = [], 0
        cur.append(line)
        size += n
    parts.append(cur)
    return parts


def header_record(machine, sent_ms, run_ms, part, parts, records):
    return {"kind": "header", "format": FORMAT_VERSION, "producer": PRODUCER,
            "producer_version": COUNTER_VERSION, "machine": machine, "sent_utc": iso_ms(sent_ms),
            "run_utc": iso_ms(run_ms), "part": part, "parts": parts, "records": records}


# ---------------------------------------------------------------- I/O


def default_projects():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "projects")


def read_lines(path):
    """(index, line) pairs for every line that parses as a JSON object, and the number of
    complete lines that do not. A final line with no newline is a write in progress: used if
    it parses, otherwise skipped without counting it."""
    out, bad = [], 0
    with open(path, "rb") as fh:
        for idx, raw in enumerate(fh):
            complete = raw.endswith(b"\n")
            try:
                d = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError):  # RecursionError: nested too deep
                d = None
            if isinstance(d, dict):
                out.append((idx, d))
            elif complete:
                bad += 1
    return out, bad


def scan_tree(root):
    """Scans of every *.jsonl under root, skipping dot-names and files that cannot be read (one
    line on stderr each, read again next run); the count of unparseable lines; the count of files
    skipped."""
    scans, bad, skipped = [], 0, 0
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not d.startswith("."))
        for name in sorted(filenames):
            if not name.endswith(".jsonl") or name.startswith("."):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, root).split(os.sep)
            try:
                lines, n_bad = read_lines(path)
            except OSError as e:  # unreadable, or deleted by Claude Code's cleanup since the walk
                print("usage-counter: skipped a transcript that could not be read (%s): %s"
                      % (e.__class__.__name__, os.path.relpath(path, root)), file=sys.stderr)
                skipped += 1
                continue
            bad += n_bad
            scans.append(scan_lines(path, rel[0] if len(rel) > 1 else None, lines))
    return scans, bad, skipped


def load_state(path, machine):
    if not os.path.exists(path):
        return {"state_format": 1, "machine": machine, "emitted": {}}
    with open(path, encoding="utf-8") as fh:
        state = json.load(fh)
    if not isinstance(state, dict) or state.get("state_format") != 1 or not isinstance(state.get("emitted"), dict):
        raise ValueError("not a usage-counter state file")
    if state.get("machine") != machine:
        raise ValueError("the state file belongs to another machine name")
    return state


def save_state(path, state):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = os.path.join(os.path.dirname(os.path.abspath(path)), ".%s.tmp" % os.path.basename(path))
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=True, sort_keys=True)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def set_aside_path(state_path):
    """The set-aside list sits beside the state file, outside the outbox (in the assistant's
    container the outbox is the ingester's own inbox folder)."""
    base = state_path[:-5] if state_path.endswith(".json") else state_path
    return base + ".set-aside.jsonl"


def append_set_aside(path, entries):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "a", encoding="ascii") as fh:
        for e in entries:
            fh.write(dumps(e) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def write_file(outbox, body):
    """Write one transfer file: a dot-named temporary, then a rename to a name not in use."""
    while True:
        name = file_name(now_ms())
        final = os.path.join(outbox, name)
        if not os.path.exists(final):
            break
    tmp = os.path.join(outbox, ".%s.tmp" % name)
    with open(tmp, "x", encoding="ascii", newline="\n") as fh:
        fh.write(body)
        fh.flush()
        os.fsync(fh.fileno())
    os.rename(tmp, final)
    return name


def parse_args(argv):
    p = argparse.ArgumentParser(prog="usage_counter.py", description=__doc__.split("\n")[0])
    p.add_argument("--machine", required=True)
    p.add_argument("--outbox", required=True)
    p.add_argument("--state")
    p.add_argument("--projects")
    p.add_argument("--auth-mode", choices=("subscription", "api_key"))
    p.add_argument("--settle-seconds", type=int, default=SETTLE_SECONDS)
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args(argv)


def main(argv=None) -> int:
    try:
        args = parse_args(argv)
    except SystemExit as e:
        return 2 if e.code else 0
    if not MACHINE_RE.match(args.machine):
        print("usage-counter: --machine must be 1-64 letters, digits, '_' or '-', starting with a letter or digit",
              file=sys.stderr)
        return 2
    projects = args.projects or default_projects()
    state_path = args.state or os.path.join(os.path.expanduser("~"), ".local", "state", "usage-counter",
                                            "%s.json" % args.machine)
    run_ms = now_ms()
    try:
        state = load_state(state_path, args.machine)
    except (OSError, ValueError) as e:
        print("usage-counter: cannot use the state file %s: %s" % (state_path, e.__class__.__name__), file=sys.stderr)
        return 3
    done = state["emitted"].setdefault(str(COUNTER_VERSION), {"messages": [], "unanswered": []})
    emitted_messages = set(done["messages"])
    emitted_requests = set(done["unanswered"])
    aside_before = set(done.get("set_aside", []))
    unanswered_aside_before = set(done.get("unanswered_set_aside", []))

    scans, unparseable, skipped = scan_tree(projects) if os.path.isdir(projects) else ([], 0, 0)
    settle_ms = args.settle_seconds * 1000
    messages, pending = select(scans, emitted_messages | aside_before, run_ms, settle_ms)
    messages, aside = set_aside(messages, run_ms)
    unanswered = select_unanswered(scans, emitted_requests | unanswered_aside_before, run_ms, settle_ms)
    if skipped:  # a skipped file may hold the response, and an unanswered request is never taken back
        print("usage-counter: unanswered requests wait for a run that reads every transcript", file=sys.stderr)
        unanswered = []
    unanswered, unanswered_aside = set_aside(unanswered, run_ms, "request_id")
    newest = max((s for s in scans if s.newest_ms is not None), key=lambda s: s.newest_ms, default=None)
    run = run_record(args.machine, run_ms, len(scans), unparseable, len(messages), pending, len(unanswered),
                     newest.newest_ts if newest else None, args.auth_mode, args.settle_seconds, len(aside),
                     len(unanswered_aside))
    records = messages + unanswered + [run]

    violations = check_all([run])
    if violations:
        print("usage-counter: refused, nothing written: %d record field(s) break FORMAT.md" % len(violations),
              file=sys.stderr)
        for line in violations[:50]:
            print("  " + line, file=sys.stderr)
        return 3
    aside_path = set_aside_path(state_path)
    for kind, entries in (("message", aside), ("unanswered_request", unanswered_aside)):
        if entries:
            print("usage-counter: %d %s record(s) break FORMAT.md and %s (%s):"
                  % (len(entries), kind, "would be set aside; this dry run writes nothing" if args.dry_run
                     else "are set aside, not written", aside_path), file=sys.stderr)
            for entry in entries[:50]:
                print("  %s: %s" % (kind, entry["reason"]), file=sys.stderr)

    counts = ("files_scanned=%d lines_unparseable=%d messages_new=%d messages_pending=%d messages_set_aside=%d "
              "unanswered_new=%d unanswered_set_aside=%d" % (len(scans), unparseable, len(messages), pending,
                                                             len(aside), len(unanswered), len(unanswered_aside)))
    if args.dry_run:
        print("usage-counter (dry run, nothing written): " + counts)
        return 0

    parts = split_parts([dumps(r) for r in records])
    try:
        os.makedirs(args.outbox, exist_ok=True)
        names = []
        for k, chunk in enumerate(parts, 1):
            header = dumps(header_record(args.machine, now_ms(), run_ms, k, len(parts), len(chunk)))
            names.append(write_file(args.outbox, header + "\n" + "".join(x + "\n" for x in chunk)))
        if aside or unanswered_aside:
            append_set_aside(aside_path, aside + unanswered_aside)
        done["messages"] = sorted(emitted_messages | {r["message_id"] for r in messages})
        done["unanswered"] = sorted(emitted_requests | {r["request_id"] for r in unanswered})
        done["set_aside"] = sorted(aside_before | {aside_key(e, "message_id") for e in aside})
        done["unanswered_set_aside"] = sorted(unanswered_aside_before
                                              | {aside_key(e, "request_id") for e in unanswered_aside})
        save_state(state_path, state)
    except OSError as e:
        print("usage-counter: could not write: %s" % e.__class__.__name__, file=sys.stderr)
        return 3
    print("usage-counter: %s files_written=%d outbox=%s" % (counts, len(names), args.outbox))
    return 0


if __name__ == "__main__":
    sys.exit(main())
