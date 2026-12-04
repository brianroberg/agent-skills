"""Tests for ``skills/usage-counter/scripts/statusline_logger.py``: the status line that also logs
the weekly meter reading (FORMAT.md, kind ``reading``).

Every status-line input here is synthetic, built from the field names and types Claude Code
sends (seen 2026-12-03 in the assistant's container, names and types only). Fields the logger
must drop carry ``PLANTED`` markers, short and without spaces, so that a pass shows the
allow-list dropped them, not that a type check refused them for holding a sentence.
"""

import ast
import fcntl
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import time

import pytest

from tests.conftest import SKILLS_DIR

SCRIPTS = SKILLS_DIR / "usage-counter" / "scripts"
SCRIPT = SCRIPTS / "statusline_logger.py"
FORMAT = SKILLS_DIR / "usage-counter" / "FORMAT.md"
MARK = "PLANTED"
NOW_MS = 1796307785123  # 2026-12-03T14:23:05.123Z
SID = "00000000-0000-4000-8000-0000000000aa"


@pytest.fixture(scope="module")
def mod():
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("statusline_logger", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def status_input(**over):
    d = {
        "session_id": SID,
        "transcript_path": f"/{MARK}/transcript.jsonl",
        "cwd": f"/{MARK}cwd",
        "scratchpad_dir": f"/{MARK}/scratch",
        "prompt_id": f"{MARK}PROMPT",
        "session_name": f"{MARK}NAME",
        "effort": {"level": "xhigh"},
        "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"},
        "workspace": {"current_dir": f"/{MARK}dir", "project_dir": f"/{MARK}dir", "added_dirs": [],
                      "repo": {"host": "github.com", "owner": f"{MARK}OWNER", "name": f"{MARK}REPO"}},
        "version": "2.1.335",
        "output_style": {"name": f"{MARK}STYLE"},
        "cost": {"total_cost_usd": 12.34, "total_duration_ms": 5000, "total_api_duration_ms": 4000,
                 "total_lines_added": 3, "total_lines_removed": 1},
        "context_window": {"total_input_tokens": 100, "total_output_tokens": 50, "context_window_size": 1000000,
                           "current_usage": {"input_tokens": 1, "output_tokens": 2, "cache_creation_input_tokens": 3,
                                             "cache_read_input_tokens": 4},
                           "used_percentage": 34, "remaining_percentage": 66},
        "exceeds_200k_tokens": False,
        "prompt_cache": {"warm": True, "caching_observed": True, "ttl": "1h", "expires_at": 1796309000,
                         "requests": 908, "misses": 2, "expected_rebuilds": 1, "hit_ratio": 0.97,
                         "cache_write_tokens": 1234, "miss_recache_tokens": 56, "last_miss_at": None,
                         "last_miss_cause": f"{MARK}CAUSE", "miss_causes": {f"{MARK}KEY": 1},
                         "recache_tokens_if_cold": 7890},
        "fast_mode": False,
        "thinking": {"enabled": True},
        "rate_limits": {"seven_day": {"used_percentage": 85, "resets_at": 1796310000},
                        "spend_limit": {"used_percentage": 10, "resets_at": 1796310000, "used_usd": 5.5,
                                        "limit_usd": 50, "period": f"{MARK}PERIOD"}},
        "brand_new_field": f"{MARK}NEW",
    }
    d.update(over)
    return d


class Rig:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.outbox = tmp_path / "outbox"
        self.spool = tmp_path / "spool" / "readings.jsonl"
        self.fable = tmp_path / "fable-latest.json"

    def args(self, *extra, machine="test-machine"):
        return ["--machine", machine, "--outbox", str(self.outbox), "--spool", str(self.spool),
                "--fable-file", str(self.fable), *extra]

    def run(self, data, *extra, env=None, stdin_bytes=None, timeout=20):
        raw = stdin_bytes if stdin_bytes is not None else json.dumps(data).encode()
        full_env = {"PATH": "/usr/bin:/bin"}
        full_env.update(env or {})
        start = time.monotonic()
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), *self.args(*extra)], input=raw, capture_output=True,
                           env=full_env, timeout=timeout, check=False)
        return r, time.monotonic() - start

    def call(self, mod, data, *extra, now=NOW_MS):
        """main() in this process, with the clock given; returns (exit code, what it printed)."""
        out = io.BytesIO()
        code = mod.main(self.args(*extra), stdin=json.dumps(data).encode(), now_ms=lambda: now, out=out)
        return code, out.getvalue().decode()

    def spooled(self):
        return [json.loads(x) for x in self.spool.read_text().splitlines()] if self.spool.exists() else []

    def files(self):
        return sorted(self.outbox.iterdir()) if self.outbox.exists() else []

    def everything_written(self):
        blobs = [p.read_text() for p in self.files()]
        if self.spool.exists():
            blobs.append(self.spool.read_text())
        return "".join(blobs)


@pytest.fixture
def rig(tmp_path):
    return Rig(tmp_path)


# ── the contract with FORMAT.md ──


def snapshot_table():
    text = FORMAT.read_text()
    start = text.index("## The status-line snapshot")
    end = text.find("\n## ", start + 1)
    section = text[start:end if end > 0 else len(text)]
    return dict(re.findall(r"^\| `([^`]+)` \| (\w+) \|", section, re.MULTILINE))


def test_format_md_and_the_snapshot_allow_list_name_the_same_paths(mod):
    assert snapshot_table() == mod.SNAPSHOT_FIELDS


def test_the_snapshot_drops_no_dollar_figure_by_accident(mod):
    assert not [p for p in mod.SNAPSHOT_FIELDS if "usd" in p.lower() or "cost_" in p]


# ── the display ──


def test_the_display_keeps_todays_three_fields_and_adds_the_week_and_fable(mod, rig):
    rig.fable.write_text(json.dumps({"all_models_pct": 84, "fable_pct": 87, "read_at": "2026-12-03T14:09:05+00:00",
                                     "fable_resets": "2026-12-10T15:00:00+00:00"}))
    assert rig.call(mod, status_input(context_window=FULL_WINDOW)) == (
        0, "Opus 5.5 · Effort: xhigh · Context: 16% · Week: 85% · Fable: 87% (14m ago)")
    r, _ = rig.run(status_input(context_window=FULL_WINDOW))  # the same through the real interface: stdin to stdout
    assert r.returncode == 0 and r.stdout.decode().startswith("Opus 5.5 · Effort: xhigh · Context: 16% · Week: 85% ")


# The numbers Claude Code sent on 2026-12-04: 157,098 tokens in a 1,000,000 window. Its own
# used_percentage (39) is a share of the 400k auto-compact window, which the display ignores.
FULL_WINDOW = {"context_window_size": 1000000, "used_percentage": 39,
               "current_usage": {"input_tokens": 2, "output_tokens": 8, "cache_creation_input_tokens": 1792,
                                 "cache_read_input_tokens": 155304}}


def test_context_is_a_share_of_the_models_full_window_not_the_auto_compact_window(rig):
    r, _ = rig.run({"context_window": FULL_WINDOW})
    assert r.stdout.decode() == "-- · Effort: -- · Context: 16%"
    half = {"context_window_size": 200000, "used_percentage": 99,
            "current_usage": {"input_tokens": 10, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 99990}}
    r, _ = rig.run({"context_window": half})
    assert r.stdout.decode() == "-- · Effort: -- · Context: 50%"


@pytest.mark.parametrize("size,cache_read,shown", [(1000000, 165000, "17%"), (200000, 5000, "3%"),
                                                    (1000000, 5000, "1%")])
def test_context_rounds_a_half_up_as_the_cmux_status_line_does(rig, size, cache_read, shown):
    # Python's %.0f rounds a half to the even number; jq's round, in the cmux script, rounds it up (review L4)
    window = {"context_window_size": size, "used_percentage": 99,
              "current_usage": {"input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0,
                                "cache_read_input_tokens": cache_read}}
    r, _ = rig.run({"context_window": window})
    assert r.stdout.decode() == "-- · Effort: -- · Context: " + shown


def test_context_shows_no_figure_rather_than_one_on_another_base(rig):
    for window in ({"context_window_size": 1000000, "current_usage": None, "used_percentage": 39},
                   {"current_usage": FULL_WINDOW["current_usage"], "used_percentage": 39},
                   {"context_window_size": 0, "current_usage": FULL_WINDOW["current_usage"], "used_percentage": 39},
                   {"context_window_size": 1000000, "current_usage": {"input_tokens": "many"}, "used_percentage": 39},
                   # a missing count leaves the figure out, as the cmux status line does (review L3)
                   {"context_window_size": 1000000, "used_percentage": 39,
                    "current_usage": {"input_tokens": 400000, "output_tokens": 8}},
                   # all zeros after a compaction, and a share that rounds to 0, show no figure (review L2)
                   {"context_window_size": 1000000, "used_percentage": 0,
                    "current_usage": {"input_tokens": 0, "output_tokens": 0, "cache_creation_input_tokens": 0,
                                      "cache_read_input_tokens": 0}},
                   {"context_window_size": 1000000, "used_percentage": 1,
                    "current_usage": {"input_tokens": 4000, "output_tokens": 0, "cache_creation_input_tokens": 0,
                                      "cache_read_input_tokens": 0}}):
        r, _ = rig.run({"context_window": window})
        assert r.stdout.decode() == "-- · Effort: -- · Context: --", window


def test_fields_that_are_absent_show_as_todays_status_line_shows_them(rig):
    r, _ = rig.run({"model": {"id": "claude-x"}})
    assert r.stdout.decode() == "claude-x · Effort: -- · Context: --"
    r, _ = rig.run({})
    assert r.stdout.decode() == "-- · Effort: -- · Context: --"


@pytest.mark.parametrize("body", ['{"fable_pct": 87}', '{"fable_pct": "87", "read_at": "2026-12-03T14:00:00Z"}',
                                  '{"fable_pct": 187, "read_at": "2026-12-03T14:00:00Z"}', "not json", ""])
def test_a_fable_file_that_is_absent_or_malformed_leaves_the_field_out(rig, body):
    r, _ = rig.run(status_input())
    assert "Fable" not in r.stdout.decode()
    rig.fable.write_text(body)
    r, _ = rig.run(status_input())
    assert r.returncode == 0 and "Fable" not in r.stdout.decode() and "Week: 85%" in r.stdout.decode()


@pytest.mark.parametrize("age_s,shown", [(30, "<1m ago"), (59 * 60, "59m ago"), (2 * 3600, "2h ago"),
                                         (47 * 3600, "47h ago"), (3 * 86400, "3d ago"), (-60, "<1m ago")])
def test_the_fable_age(mod, age_s, shown):
    assert mod.age_text(age_s * 1000) == shown


def test_the_display_prints_even_when_stdout_takes_ascii_only(rig):
    r, _ = rig.run(status_input(), env={"PYTHONIOENCODING": "ascii", "LANG": "C", "LC_ALL": "C"})
    assert r.returncode == 0 and r.stdout.decode().startswith("Opus 5.5 · Effort: xhigh")


# ── what a reading keeps ──


def test_a_run_appends_one_reading_with_the_allow_listed_fields_only(mod, rig):
    assert rig.call(mod, status_input())[0] == 0
    (rec,) = rig.spooled()
    assert {k: rec[k] for k in rec if k != "snapshot"} == {
        "kind": "reading", "source": "statusline", "meter": "all_models", "ts": "2026-12-03T14:23:05.123Z",
        "resolution_ms": 1, "pct": 85, "resets_at": 1796310000, "session_id": SID}
    assert rec["snapshot"] == {
        "rate_limits": {"seven_day": {"used_percentage": 85, "resets_at": 1796310000},
                        "spend_limit": {"used_percentage": 10, "resets_at": 1796310000}},
        "prompt_cache": {"warm": True, "caching_observed": True, "expires_at": 1796309000, "requests": 908,
                         "misses": 2, "expected_rebuilds": 1, "hit_ratio": 0.97, "cache_write_tokens": 1234,
                         "miss_recache_tokens": 56, "last_miss_at": None, "recache_tokens_if_cold": 7890},
        "cost": {"total_duration_ms": 5000, "total_api_duration_ms": 4000, "total_lines_added": 3,
                 "total_lines_removed": 1},
        "context_window": {"total_input_tokens": 100, "total_output_tokens": 50, "context_window_size": 1000000,
                           "current_usage": {"input_tokens": 1, "output_tokens": 2,
                                             "cache_creation_input_tokens": 3, "cache_read_input_tokens": 4},
                           "used_percentage": 34, "remaining_percentage": 66},
        "model": {"id": "claude-opus-5-5"}, "version": "2.1.335", "fast_mode": False, "effort": {"level": "xhigh"}}
    written = rig.everything_written()
    assert MARK not in written and "12.34" not in written and "usd" not in written
    assert "Opus 5.5" not in written  # the display name is shown, not kept


def test_a_value_of_the_wrong_type_is_dropped_not_written(rig):
    data = status_input()
    data["prompt_cache"]["requests"] = f"{MARK}REQ"
    data["model"]["id"] = f"{MARK} with spaces"
    data["version"] = {"nested": f"{MARK}VER"}
    data["rate_limits"]["seven_day"]["resets_at"] = f"{MARK}RESET"
    rig.run(data)
    (rec,) = rig.spooled()
    assert "requests" not in rec["snapshot"]["prompt_cache"] and "model" not in rec["snapshot"]
    assert "version" not in rec["snapshot"] and rec["resets_at"] is None
    assert MARK not in rig.everything_written()


def test_a_window_name_that_is_not_a_key_is_dropped(rig):
    data = status_input()
    data["rate_limits"][f"{MARK} window"] = {"used_percentage": 1, "resets_at": 2}
    rig.run(data)
    (rec,) = rig.spooled()
    assert set(rec["snapshot"]["rate_limits"]) == {"seven_day", "spend_limit"}


@pytest.mark.parametrize("rate_limits", [None, {}, {"seven_day": {}}, {"seven_day": {"used_percentage": None}},
                                         {"seven_day": {"used_percentage": True}},
                                         {"seven_day": {"used_percentage": "85"}}])
def test_no_weekly_figure_means_no_reading_and_the_display_still_prints(rig, rate_limits):
    data = status_input()
    if rate_limits is None:
        del data["rate_limits"]
    else:
        data["rate_limits"] = rate_limits
    r, _ = rig.run(data)
    assert r.returncode == 0 and r.stdout.decode().startswith("Opus 5.5 · ") and "Week" not in r.stdout.decode()
    assert rig.spooled() == [] and rig.files() == []


@pytest.mark.parametrize("pct", [-1, 100.5, 101])
def test_a_weekly_figure_outside_0_to_100_is_shown_but_not_logged(rig, pct):
    """A v1 reading's pct is 0 to 100; the display shows what Claude Code sent."""
    data = status_input()
    data["rate_limits"]["seven_day"]["used_percentage"] = pct
    r, _ = rig.run(data)
    assert ("Week: %.0f%%" % pct) in r.stdout.decode() and rig.spooled() == []


def test_a_session_id_that_is_not_an_id_is_left_null(rig):
    rig.run(status_input(session_id=f"{MARK} not an id"))
    assert rig.spooled()[0]["session_id"] is None


# ── it never breaks the status line ──


def test_an_unwritable_spool_still_prints_the_display(rig):
    rig.spool.parent.parent.mkdir(parents=True, exist_ok=True)
    rig.spool.parent.write_text("a file where the folder should be")
    r, _ = rig.run(status_input())
    assert r.returncode == 0 and r.stdout.decode().startswith("Opus 5.5 · Effort: xhigh")


def test_garbage_on_stdin_still_prints_a_display(rig):
    r, _ = rig.run(None, stdin_bytes=b"\xff\xfe not json")
    assert r.returncode == 0 and r.stdout.decode() == "-- · Effort: -- · Context: --"
    assert rig.spooled() == []


def test_a_closed_stdout_still_logs_the_reading_and_exits_0(rig):
    # review L6: Claude Code may close the pipe on a run it abandons
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        r = subprocess.run([sys.executable, "-I", str(SCRIPT), *rig.args()], input=json.dumps(status_input()).encode(),
                           stdout=write_end, stderr=subprocess.PIPE, env={"PATH": "/usr/bin:/bin"}, timeout=20,
                           check=False)
    finally:
        os.close(write_end)
    assert r.returncode == 0 and r.stderr == b""
    assert len(rig.spooled()) == 1


def test_missing_arguments_still_print_the_display(rig):
    r = subprocess.run([sys.executable, "-I", str(SCRIPT)], input=json.dumps(status_input()).encode(),
                       capture_output=True, timeout=20, check=False)
    assert r.returncode == 0 and r.stdout.decode().startswith("Opus 5.5 · Effort: xhigh")


def test_a_held_lock_skips_the_reading_and_the_display_comes_within_the_budget(rig):
    rig.spool.parent.mkdir(parents=True)
    with open(rig.spool, "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        r, took = rig.run(status_input())
    assert r.returncode == 0 and r.stdout.decode().startswith("Opus 5.5 · Effort: xhigh")
    assert took < 1.0  # the logger gives up on the lock after 50 ms; Python's start-up is the rest
    assert rig.spooled() == []


def test_the_display_is_flushed_before_any_logging(mod, rig, monkeypatch):
    # review L5: pins the docstring's "printed and flushed before any logging"
    class Out(io.BytesIO):
        flushed = b""

        def flush(self):
            self.flushed = self.getvalue()

    out, seen = Out(), {}
    monkeypatch.setattr(mod, "log_reading", lambda args, data, now: seen.setdefault("at_log", out.flushed))
    assert mod.main(rig.args(), stdin=json.dumps(status_input()).encode(), now_ms=lambda: NOW_MS, out=out) == 0
    assert seen["at_log"].startswith(b"Opus 5.5 \xc2\xb7 Effort: xhigh")


def test_a_held_lock_is_waited_on_for_50_ms_at_most(mod, rig):
    # review L5: pins the docstring's 50 ms, in-process so Python's start-up is not in the figure
    rig.spool.parent.mkdir(parents=True)
    args = mod.parse_args(rig.args())
    with open(rig.spool, "a") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        start = time.monotonic()
        mod.log_reading(args, status_input(), NOW_MS)
        took = time.monotonic() - start
    assert 0.04 <= took < 0.15 and rig.spooled() == []


def test_the_status_line_waits_50_ms_for_the_spools_lock(mod, rig, monkeypatch):
    # round-2 finding R2C9: the timed test above allows up to 150 ms; this pins the documented 50 ms
    waits = []
    monkeypatch.setattr(mod, "_lock", lambda fd, wait: waits.append(wait) or False)
    mod.log_reading(mod.parse_args(rig.args()), status_input(), NOW_MS)
    assert waits == [0.05]


def test_a_reading_that_fails_the_format_check_is_not_written(mod, rig, monkeypatch):
    monkeypatch.setattr(mod, "build_snapshot", lambda data: {"note": f"{MARK} sentence with spaces"})
    code, shown = rig.call(mod, status_input())
    assert code == 0 and shown.startswith("Opus 5.5 · ")
    assert rig.spooled() == [] and MARK not in rig.everything_written()


def test_log_only_prints_nothing_and_logs(rig):
    r, _ = rig.run(status_input(), "--log-only")
    assert r.returncode == 0 and r.stdout == b"" and len(rig.spooled()) == 1


# ── from the spool to transfer files ──


def test_concurrent_runs_each_append_one_whole_line(rig):
    procs = [subprocess.Popen([sys.executable, "-I", str(SCRIPT), *rig.args("--log-only")], stdin=subprocess.PIPE,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for _ in range(12)]
    for p in procs:
        p.communicate(json.dumps(status_input()).encode(), timeout=30)
    assert len(rig.spooled()) == 12  # every line parses: none torn or interleaved


def test_the_spool_rolls_into_one_transfer_file_once_its_oldest_reading_is_an_hour_old(mod, rig):
    for k in range(3):
        rig.call(mod, status_input(), now=NOW_MS + k * 1000)
    rig.call(mod, status_input(), now=NOW_MS + 3600 * 1000 - 1)
    assert rig.files() == [] and len(rig.spooled()) == 4
    rig.call(mod, status_input(), now=NOW_MS + 3600 * 1000)
    (f,) = rig.files()
    rows = [json.loads(x) for x in f.read_text().splitlines()]
    head, recs = rows[0], rows[1:]
    assert head["kind"] == "header" and head["producer"] == "statusline-logger" and head["records"] == 5
    assert head["machine"] == "test-machine" and head["format"] == 2 and (head["part"], head["parts"]) == (1, 1)
    assert [r["ts"] for r in recs][-1] == "2026-12-03T15:23:05.123Z"
    assert rig.spooled() == []
    assert f.name.endswith(".jsonl") and len(f.name.split("-")[-1]) == len("0123abcd.jsonl")  # 8 hex digits


def test_the_spool_rolls_at_the_record_limit(mod, rig):
    for k in range(2):
        rig.call(mod, status_input(), "--roll-records", "3", now=NOW_MS + k)
    assert rig.files() == []
    rig.call(mod, status_input(), "--roll-records", "3", now=NOW_MS + 2)
    assert len(rig.files()) == 1 and rig.spooled() == []


def test_flush_rolls_whatever_is_spooled_and_an_empty_spool_writes_nothing(rig):
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--flush", *rig.args()], capture_output=True, timeout=20,
                       check=False)
    assert r.returncode == 0 and rig.files() == []
    rig.run(status_input())
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--flush", *rig.args()], capture_output=True, timeout=20,
                       check=False)
    assert r.returncode == 0 and len(rig.files()) == 1 and rig.spooled() == []
    assert "readings=1 dropped=0 files_written=1" in r.stdout.decode()


def test_a_torn_or_foreign_line_in_the_spool_is_dropped_at_the_roll(mod, rig):
    rig.run(status_input())
    with open(rig.spool, "a") as fh:
        fh.write('{"kind": "message"}\n')
        fh.write('{"kind": "reading", "note": "x"}\n')
        fh.write('{"kind": "reading", "source": "statu')  # a write cut off (a full disk)
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--flush", *rig.args()], capture_output=True, timeout=20,
                       check=False)
    assert r.returncode == 0 and "dropped=3" in r.stdout.decode()
    (f,) = rig.files()
    assert json.loads(f.read_text().splitlines()[0])["records"] == 1


def test_a_last_line_with_no_newline_is_dropped_even_when_it_parses(mod, rig):
    """A short write can stop exactly before the newline; the line is still a torn write."""
    rig.run(status_input())
    whole = rig.spool.read_text()
    rig.spool.write_text(whole + whole.rstrip("\n"))
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--flush", *rig.args()], capture_output=True, timeout=20,
                       check=False)
    assert "readings=1 dropped=1" in r.stdout.decode()


def test_a_failed_roll_keeps_the_spool(rig):
    rig.run(status_input())
    rig.outbox.parent.mkdir(exist_ok=True)
    rig.outbox.write_text("a file where the outbox should be")
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--flush", *rig.args()], capture_output=True, timeout=20,
                       check=False)
    assert r.returncode == 3 and len(rig.spooled()) == 1


def test_a_full_spool_takes_no_more_readings_while_the_roll_keeps_failing(mod, rig, monkeypatch, capsys):
    # review L1: with the outbox unwritable, each run used to append a line and re-read the whole spool
    monkeypatch.setattr(mod, "MAX_SPOOL_BYTES", 4000)
    rig.outbox.parent.mkdir(exist_ok=True)
    rig.outbox.write_text("a file where the outbox should be")
    sizes = []
    for i in range(12):
        assert rig.call(mod, status_input(), "--roll-records", "1", now=NOW_MS + i)[0] == 0
        sizes.append(rig.spool.stat().st_size)
    assert max(sizes) <= 4000 and sizes[-1] == sizes[-2]
    assert "the spool is full" in capsys.readouterr().err


def test_a_full_spool_takes_the_reading_once_the_roll_succeeds(mod, rig, monkeypatch):
    monkeypatch.setattr(mod, "MAX_SPOOL_BYTES", 4000)
    rig.outbox.parent.mkdir(exist_ok=True)
    rig.outbox.write_text("a file where the outbox should be")
    for i in range(12):
        rig.call(mod, status_input(), "--roll-records", "1", now=NOW_MS + i)
    rig.outbox.unlink()
    assert rig.call(mod, status_input(), "--roll-records", "1", now=NOW_MS + 99)[0] == 0
    assert '"2026-12-03T14:23:05.222Z"' in rig.everything_written()  # this run's reading is kept
    assert rig.files()


def test_a_failed_roll_says_the_reading_was_spooled(mod, rig, capsys):
    rig.outbox.parent.mkdir(exist_ok=True)
    rig.outbox.write_text("a file where the outbox should be")
    assert rig.call(mod, status_input(), "--roll-records", "1")[0] == 0
    err = capsys.readouterr().err
    assert "spooled" in err and "not logged" not in err and len(rig.spooled()) == 1


def test_a_large_spool_is_split_into_parts_under_the_format_caps(mod, rig, monkeypatch):
    monkeypatch.setattr(mod.uc, "MAX_RECORDS", 2)
    for k in range(5):
        assert rig.call(mod, status_input(), "--log-only", now=NOW_MS + k) == (0, "")
    assert mod.main(["--flush", *rig.args()], now_ms=lambda: NOW_MS + 10, out=io.BytesIO()) == 0
    heads = [json.loads(p.read_text().splitlines()[0]) for p in rig.files()]
    assert sorted((h["part"], h["parts"], h["records"]) for h in heads) == [(1, 3, 2), (2, 3, 2), (3, 3, 1)]
    assert len({h["run_utc"] for h in heads}) == 1


def test_bad_arguments_to_flush_exit_2(rig):
    r = subprocess.run([sys.executable, "-I", str(SCRIPT), "--flush", "--machine", "bad name!"], capture_output=True,
                       timeout=20, check=False)
    assert r.returncode == 2


# ── it runs on the Mac's system Python 3.9 with no install (checked statically here) ──


def test_logger_is_python_39_syntax_and_standard_library_only():
    src = SCRIPT.read_text()
    ast.parse(src, feature_version=(3, 9))
    assert "from __future__ import annotations" in src
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or "").split(".")[0]]
        else:
            continue
        for n in names:
            assert n in sys.stdlib_module_names or n in ("__future__", "usage_counter"), n
    for bad in ("fromisoformat", "datetime.UTC", "strict=", "kw_only=", "slots=True", "match "):
        assert bad not in src, bad


def test_a_normal_run_is_quick(rig):
    rig.run(status_input())  # warm the bytecode cache
    took = sorted(rig.run(status_input())[1] for _ in range(5))[2]
    assert took < 0.5, took  # the median of five, kept loose for a busy machine
