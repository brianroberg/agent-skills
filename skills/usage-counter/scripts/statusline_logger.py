#!/usr/bin/env python3
"""Claude Code status line that also logs the weekly meter reading for the usage ledger.

    python3 statusline_logger.py --machine NAME --outbox DIR --spool FILE [--fable-file FILE]
                                 [--roll-seconds N] [--roll-records N] [--log-only]
    python3 statusline_logger.py --flush --machine NAME --outbox DIR --spool FILE

As the status line it reads Claude Code's status JSON on stdin, prints the display, then appends
one ``reading`` record (FORMAT.md, next to this folder) to the spool: the weekly all-models
figure with an allow-listed snapshot of the input. Paths, names and free text are never kept,
and no dollar figure. When the spool's oldest reading is ``--roll-seconds`` old, or it holds
``--roll-records`` readings, the spool is rolled into a transfer file in the outbox.
``--flush`` rolls whatever is spooled, for the hourly poster or a heartbeat.

The status line must never break: the display is printed and flushed before any logging, every
logging failure is swallowed, and the run exits 0. Claude Code blanks the line on a non-zero exit
or no output, and cancels a run when the next update comes, so the spool's lock is waited on for
50 ms at most and a reading that cannot be written is skipped.

Standard library only, Python 3.9 or later, so the Mac's system Python runs it.

Exit codes for --flush: 0 done · 2 bad arguments · 3 the files could not be written (the spool is
kept as it was).
"""
from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usage_counter as uc  # noqa: E402  FORMAT.md's allow-list check, record dumps and file writing

PRODUCER = "statusline-logger"
PRODUCER_VERSION = 1
ROLL_SECONDS = 3600
ROLL_RECORDS = 500
LOCK_WAIT_SECONDS = 0.05
FLUSH_LOCK_WAIT_SECONDS = 10.0
MAX_INPUT_BYTES = 1024 * 1024
MAX_SPOOL_BYTES = 1024 * 1024  # past this a run appends nothing, so a run reads a bounded spool
MAX_FABLE_FILE_BYTES = 4096
SEP = " · "

# What a reading's snapshot keeps: these paths of the status-line input and nothing else, each
# with its type. ``<window>`` is any rate-limit window name that is a FORMAT.md object key, so a
# new meter's figures are kept from the day it appears. A value of another type is dropped. Left
# out on purpose: every path, name and free-text field (cwd, workspace, transcript_path,
# scratchpad_dir, session_name, prompt_id, output_style, model.display_name, the prompt cache's
# ttl and miss causes), and every dollar figure (cost.total_cost_usd, the spend limit's *_usd).
# tests/test_statusline_logger.py pins this table to FORMAT.md's.
SNAPSHOT_FIELDS = {
    "rate_limits.<window>.used_percentage": "number",
    "rate_limits.<window>.resets_at": "number",
    "prompt_cache.warm": "boolean",
    "prompt_cache.caching_observed": "boolean",
    "prompt_cache.expires_at": "number",
    "prompt_cache.requests": "number",
    "prompt_cache.misses": "number",
    "prompt_cache.expected_rebuilds": "number",
    "prompt_cache.hit_ratio": "number",
    "prompt_cache.cache_write_tokens": "number",
    "prompt_cache.miss_recache_tokens": "number",
    "prompt_cache.last_miss_at": "number",
    "prompt_cache.recache_tokens_if_cold": "number",
    "cost.total_duration_ms": "number",
    "cost.total_api_duration_ms": "number",
    "cost.total_lines_added": "number",
    "cost.total_lines_removed": "number",
    "context_window.total_input_tokens": "number",
    "context_window.total_output_tokens": "number",
    "context_window.context_window_size": "number",
    "context_window.current_usage.input_tokens": "number",
    "context_window.current_usage.output_tokens": "number",
    "context_window.current_usage.cache_creation_input_tokens": "number",
    "context_window.current_usage.cache_read_input_tokens": "number",
    "context_window.used_percentage": "number",
    "context_window.remaining_percentage": "number",
    "model.id": "token",
    "version": "token",
    "fast_mode": "boolean",
    "effort.level": "token",
}
WINDOW = "<window>"


def now_ms() -> int:
    return int(time.time() * 1000)


# ---------------------------------------------------------------- pure: the display


def _get(d, *path):
    for key in path:
        if not isinstance(d, dict):
            return None
        d = d.get(key)
    return d


def _number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) <= uc.NUMBER_MAX


def _pct(v) -> str:
    return "%.0f%%" % v


def _pct_half_up(v) -> str:
    """A whole percent with a half rounded up, as jq's round does in the cmux status line."""
    return "%d%%" % math.floor(v + 0.5)


def age_text(age_ms: int) -> str:
    minutes = max(age_ms, 0) // 60000
    if minutes < 1:
        return "<1m ago"
    if minutes < 60:
        return "%dm ago" % minutes
    if minutes < 48 * 60:
        return "%dh ago" % (minutes // 60)
    return "%dd ago" % (minutes // (24 * 60))


def fable_reading(text):
    """(pct, read_at ms) from the usage reader's JSON (``fable_pct``, ``read_at``), else None."""
    try:
        d = json.loads(text)
    except ValueError:
        return None
    pct, read_ms = _get(d, "fable_pct"), uc.ts_ms(_get(d, "read_at"))
    if not _number(pct) or not 0 <= pct <= 100 or read_ms is None:
        return None
    return pct, read_ms


CONTEXT_TOKEN_FIELDS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")


def context_share(data):
    """The tokens in context as a percentage of the model's full window, else None.

    Claude Code's own ``context_window.used_percentage`` is a share of the auto-compact window
    (400k by default on a 1M model), so it is not used, even as a fallback (Brian, 2026-12-04).
    """
    size = _get(data, "context_window", "context_window_size")
    usage = _get(data, "context_window", "current_usage")
    if not _number(size) or size <= 0 or not isinstance(usage, dict):
        return None
    tokens = [usage.get(f) for f in CONTEXT_TOKEN_FIELDS]
    if not all(_number(t) for t in tokens):  # a missing count is no figure, as cmux shows none
        return None
    return sum(tokens) * 100 / size


def display(data, fable, now: int) -> str:
    """Today's three fields (model, Effort, Context), then the week's all-models figure and the
    latest Fable reading with its age, each left out when absent."""
    model = next((v for v in (_get(data, "model", "display_name"), _get(data, "model", "id"))
                  if isinstance(v, str)), "--")
    effort = _get(data, "effort", "level")
    context = context_share(data)
    shown = _pct_half_up(context) if context is not None else "--"
    if shown == "0%":  # all zeros after a compaction, until the next reply: no figure, as cmux shows
        shown = "--"
    parts = [model, "Effort: " + (effort if isinstance(effort, str) else "--"), "Context: " + shown]
    week = _get(data, "rate_limits", "seven_day", "used_percentage")
    if _number(week):
        parts.append("Week: " + _pct(week))
    if fable:
        parts.append("Fable: %s (%s)" % (_pct(fable[0]), age_text(now - fable[1])))
    return SEP.join(parts)


# ---------------------------------------------------------------- pure: the reading


def _fits(typ, v) -> bool:
    if v is None:
        return True
    if typ == "number":
        return _number(v)
    if typ == "boolean":
        return isinstance(v, bool)
    return uc._is_text(v, 64)


def _put(out, path, v):
    for key in path[:-1]:
        out = out.setdefault(key, {})
    out[path[-1]] = v


def build_snapshot(data) -> dict:
    """The allow-listed paths of the input that hold a value of their type; nothing else."""
    out = {}
    for spec, typ in SNAPSHOT_FIELDS.items():
        path = spec.split(".")
        if WINDOW in path:
            i = path.index(WINDOW)
            windows = _get(data, *path[:i])
            names = sorted(k for k in windows if isinstance(k, str) and uc.KEY_RE.match(k)) \
                if isinstance(windows, dict) else []
            concrete = [path[:i] + [name] + path[i + 1:] for name in names]
        else:
            concrete = [path]
        for p in concrete:
            parent = _get(data, *p[:-1]) if len(p) > 1 else data
            if isinstance(parent, dict) and p[-1] in parent and _fits(typ, parent[p[-1]]):
                _put(out, p, parent[p[-1]])
    return out


def reading_record(data, now: int):
    """The reading for this run, or None when the input has no weekly figure (a v1 reading's pct
    is not null): before the session's first response, or on an account with no plan meter."""
    pct = _get(data, "rate_limits", "seven_day", "used_percentage")
    if not _number(pct) or not 0 <= pct <= 100:
        return None
    resets = _get(data, "rate_limits", "seven_day", "resets_at")
    sid = _get(data, "session_id")
    return {"kind": "reading", "source": "statusline", "meter": "all_models", "ts": uc.iso_ms(now),
            "resolution_ms": 1, "pct": pct, "resets_at": resets if _number(resets) else None,
            "session_id": sid if uc._is_text(sid, 128) else None, "snapshot": build_snapshot(data)}


# ---------------------------------------------------------------- the spool


def _lock(fd, wait: float) -> bool:
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.005)


def _read_all(fd) -> bytes:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks = []
    while True:
        b = os.read(fd, 1 << 16)
        if not b:
            return b"".join(chunks)
        chunks.append(b)


def _spooled(raw: bytes):
    """(the reading records that pass FORMAT.md's check, the number of lines dropped). A last
    line with no newline (a write cut off) is dropped, as is any line that is not a reading."""
    lines = raw.split(b"\n")
    tail = lines.pop()
    good, dropped = [], 1 if tail else 0
    for line in lines:
        try:
            rec = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            rec = None
        if isinstance(rec, dict) and rec.get("kind") == "reading" and not uc.check_record(rec):
            good.append(rec)
        else:
            dropped += 1
    return good, dropped


def _due(raw: bytes, now: int, roll_seconds: int, roll_records: int) -> bool:
    if not raw:
        return False
    if raw.count(b"\n") >= roll_records:
        return True
    try:
        first = json.loads(raw.split(b"\n", 1)[0].decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return True
    first_ms = uc.ts_ms(first.get("ts")) if isinstance(first, dict) else None
    return first_ms is None or now - first_ms >= roll_seconds * 1000


def _roll(fd, raw: bytes, machine: str, outbox: str, now: int):
    """Write the spooled readings to the outbox as transfer files, then empty the spool. If a
    write fails the spool is left whole (raises OSError). Returns (readings, dropped, files)."""
    records, dropped = _spooled(raw)
    names = []
    if records:
        parts = uc.split_parts([uc.dumps(r) for r in records])
        os.makedirs(outbox, exist_ok=True)
        for k, chunk in enumerate(parts, 1):
            head = uc.header_record(machine, now, now, k, len(parts), len(chunk))
            head.update(producer=PRODUCER, producer_version=PRODUCER_VERSION)
            names.append(uc.write_file(outbox, uc.dumps(head) + "\n" + "".join(x + "\n" for x in chunk)))
    os.ftruncate(fd, 0)
    return len(records), dropped, len(names)


def _open_spool(path: str) -> int:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    return os.open(path, os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o600)


class SpoolFull(Exception):
    """The spool is at MAX_SPOOL_BYTES and could not be rolled: this run's reading is not logged."""


class RollFailed(Exception):
    """This run's reading is in the spool, but rolling the spool into the outbox failed."""


def _append(fd, line: bytes) -> None:
    if os.write(fd, line) != len(line):  # one write of the whole line
        raise OSError("a short write to the spool")


def log_reading(args, data, now: int) -> None:
    """Append this run's reading to the spool, and roll the spool when it is due. A spool at
    MAX_SPOOL_BYTES (the outbox has kept failing) is rolled first and takes the reading only if
    that works, so a run never reads more than that. Raises on any failure; the caller swallows it."""
    rec = reading_record(data, now)
    if rec is None or uc.check_record(rec):
        return
    line = (uc.dumps(rec) + "\n").encode("ascii")
    fd = _open_spool(args.spool)
    try:
        if not _lock(fd, LOCK_WAIT_SECONDS):
            return
        if os.fstat(fd).st_size + len(line) > MAX_SPOOL_BYTES:
            try:
                _roll(fd, _read_all(fd), args.machine, args.outbox, now)
            except OSError as e:
                raise SpoolFull(e.__class__.__name__) from e
            _append(fd, line)
            return
        _append(fd, line)
        raw = _read_all(fd)
        if _due(raw, now, args.roll_seconds, args.roll_records):
            try:
                _roll(fd, raw, args.machine, args.outbox, now)
            except OSError as e:
                raise RollFailed(e.__class__.__name__) from e
    finally:
        os.close(fd)


def flush(args, now: int, out) -> int:
    try:
        fd = _open_spool(args.spool)
    except OSError as e:
        print("statusline-logger: cannot open the spool: %s" % e.__class__.__name__, file=sys.stderr)
        return 3
    try:
        if not _lock(fd, FLUSH_LOCK_WAIT_SECONDS):
            print("statusline-logger: the spool stayed locked", file=sys.stderr)
            return 3
        n, dropped, files = _roll(fd, _read_all(fd), args.machine, args.outbox, now)
    except OSError as e:
        print("statusline-logger: could not write, the spool is kept: %s" % e.__class__.__name__, file=sys.stderr)
        return 3
    finally:
        os.close(fd)
    out.write(("statusline-logger: flushed readings=%d dropped=%d files_written=%d outbox=%s\n"
               % (n, dropped, files, args.outbox)).encode("utf-8"))
    return 0


# ---------------------------------------------------------------- main


def parse_args(argv):
    p = argparse.ArgumentParser(prog="statusline_logger.py", description=__doc__.split("\n")[0])
    p.add_argument("--machine", required=True)
    p.add_argument("--outbox", required=True)
    p.add_argument("--spool", required=True)
    p.add_argument("--fable-file")
    p.add_argument("--roll-seconds", type=int, default=ROLL_SECONDS)
    p.add_argument("--roll-records", type=int, default=ROLL_RECORDS)
    p.add_argument("--log-only", action="store_true")
    p.add_argument("--flush", action="store_true")
    args = p.parse_args(argv)
    if not uc.MACHINE_RE.match(args.machine) or args.roll_seconds < 1 or args.roll_records < 1:
        p.error("--machine must be a ledger machine name, and the roll limits 1 or more")
    return args


def _read_fable(path):
    if not path:
        return None
    try:
        with open(path, "rb") as fh:
            return fable_reading(fh.read(MAX_FABLE_FILE_BYTES).decode("utf-8"))
    except (OSError, UnicodeDecodeError):
        return None


def _drop_stdout() -> None:
    """Point fd 1 at /dev/null, so the flush at interpreter exit does not fail on the closed pipe."""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 1)
        os.close(devnull)
    except OSError:
        pass


def main(argv=None, stdin=None, now_ms=None, out=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    out = out if out is not None else sys.stdout.buffer
    clock = now_ms or globals()["now_ms"]
    flushing = "--flush" in argv
    try:
        with open(os.devnull, "w") as quiet:
            saved, sys.stderr = sys.stderr, quiet if not flushing else sys.stderr
            try:
                args = parse_args(argv)
            finally:
                sys.stderr = saved
    except SystemExit:
        if flushing:
            print("statusline-logger: bad arguments (see --help)", file=sys.stderr)
            return 2
        args = None
    if flushing:
        return flush(args, clock(), out)

    now = clock()
    try:
        raw = stdin if stdin is not None else sys.stdin.buffer.read(MAX_INPUT_BYTES)
        data = json.loads(raw.decode("utf-8"))
    except Exception:  # noqa: BLE001  any input still gets a display
        data = {}
    if not isinstance(data, dict):
        data = {}
    if args is None or not args.log_only:
        try:
            text = display(data, _read_fable(args.fable_file if args else None), now)
        except Exception:  # noqa: BLE001
            text = SEP.join(["--", "Effort: --", "Context: --"])
        try:
            out.write(text.encode("utf-8"))
            out.flush()
        except OSError:  # Claude Code closed the pipe; the reading is still logged
            if out is sys.stdout.buffer:
                _drop_stdout()
    if args is not None:
        try:
            log_reading(args, data, now)
        except SpoolFull as e:
            print("statusline-logger: reading not logged, the spool is full and the outbox could not be written: %s"
                  % e, file=sys.stderr)
        except RollFailed as e:
            print("statusline-logger: reading spooled, but the outbox could not be written: %s" % e, file=sys.stderr)
        except Exception as e:  # noqa: BLE001  logging must never break the status line
            print("statusline-logger: reading not logged: %s" % e.__class__.__name__, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
