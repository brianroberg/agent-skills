"""Tests for ``skills/usage-counter/scripts/usage_counter.py`` and its ``FORMAT.md``.

Every transcript here is synthetic: built from the field shapes Claude Code writes (surveyed
2026-12-03 on the assistant's container, field names and types only), never copied from a
real transcript. Content fields carry ``SYNTH-CONTENT`` markers so the tests can show that no
content leaves the counter.
"""

import ast
import datetime as dt
import importlib.util
import json
import os
import re
import sys
from pathlib import Path

import pytest

from tests.conftest import SKILLS_DIR

SKILL_DIR = SKILLS_DIR / "usage-counter"
SCRIPT = SKILL_DIR / "scripts" / "usage_counter.py"
FORMAT = SKILL_DIR / "FORMAT.md"


@pytest.fixture(scope="module")
def mod():
    spec = importlib.util.spec_from_file_location("usage_counter", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    sys.modules["usage_counter"] = m
    spec.loader.exec_module(m)
    return m


# ── synthetic transcript builders ──

T0 = dt.datetime(2026, 11, 1, 12, 0, 0, tzinfo=dt.timezone.utc)
NOW = T0 + dt.timedelta(days=2)  # every line built at T0 + minutes is long settled by age
SID = "00000000-0000-4000-8000-000000000001"
SID2 = "00000000-0000-4000-8000-000000000002"
PROJECT = "-synthetic-project"
MARK = "SYNTH-CONTENT"


def ts(minutes: float) -> str:
    t = T0 + dt.timedelta(minutes=minutes)
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def ms(t: dt.datetime) -> int:
    return int(t.timestamp() * 1000)


def it(kind="message", inp=10, out=20, cr=1000, c5=0, c1=100, model=None):
    d = {"cache_creation": {"ephemeral_1h_input_tokens": c1, "ephemeral_5m_input_tokens": c5},
         "cache_creation_input_tokens": c5 + c1, "cache_read_input_tokens": cr,
         "input_tokens": inp, "output_tokens": out, "type": kind}
    if model:
        d["model"] = model
    return d


def usage(inp=10, out=20, cr=1000, c5=0, c1=100, iterations="one"):
    u = {"cache_creation": {"ephemeral_1h_input_tokens": c1, "ephemeral_5m_input_tokens": c5},
         "cache_creation_input_tokens": c5 + c1, "cache_read_input_tokens": cr,
         "fallback_credit": None, "inference_geo": "global", "input_tokens": inp,
         "output_tokens": out, "output_tokens_details": {"thinking_tokens": 0},
         "server_tool_use": {"web_fetch_requests": 0, "web_search_requests": 0},
         "service_tier": "standard", "speed": "standard"}
    if iterations == "one":
        u["iterations"] = [it(inp=inp, out=out, cr=cr, c5=c5, c1=c1)]
    elif iterations != "absent":
        u["iterations"] = iterations
    return u


def api_request(rid, minutes, sid=SID, qs="repl_main_thread", model="claude-opus-5-5", agent=None):
    d = {"type": "api-request", "id": rid, "timestamp": ts(minutes), "sessionId": sid,
         "querySource": qs, "version": "2.1.334", "base": "b", "cacheControl": [], "keep": 1,
         "requestDigest": "d", "shapeHash": "h", "tail": [{"text": f"{MARK}-request-tail"}],
         "params": {"model": model, "max_tokens": 64000, "betas": [], "thinking": {},
                    "context_management": {}, "output_config": {}}}
    if agent:
        d["agentId"] = agent
    return d


def assistant(mid, minutes, rref, u=None, sid=SID, agent=None, model="claude-opus-5-5",
              stop="tool_use", n=0, **extra):
    d = {"type": "assistant", "uuid": f"00000000-0000-4000-9000-{n:012d}", "parentUuid": None,
         "timestamp": ts(minutes), "sessionId": sid, "requestId": f"req_{mid[4:]}",
         "requestRef": rref, "entrypoint": "cli", "version": "2.1.334",
         "isSidechain": agent is not None, "effort": "xhigh", "perTurnEffort": "xhigh",
         "requestedModel": model, "advisorModel": "claude-fable-5-2",
         "promptCacheRequested": "1h", "userType": "external", "cwd": f"/{MARK}/cwd",
         "gitBranch": f"{MARK}-branch", "slug": f"{MARK}-slug",
         "message": {"id": mid, "type": "message", "role": "assistant", "model": model,
                     "content": [{"type": "text", "text": f"{MARK} assistant text {n}"}],
                     "stop_reason": stop, "stop_sequence": None, "container": None,
                     "context_management": None, "stop_details": None, "input_transformations": [],
                     "usage": u if u is not None else usage()}}
    if agent:
        d["agentId"] = agent
    d.update(extra)
    return d


def user(minutes, sid=SID):
    return {"type": "user", "timestamp": ts(minutes), "sessionId": sid, "uuid": "u",
            "message": {"role": "user", "content": [{"type": "tool_result", "content": f"{MARK} tool"}]},
            "toolUseResult": {"stdout": f"{MARK} stdout"}}


def write(path: Path, lines, trailing_newline=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(json.dumps(x) if not isinstance(x, str) else x for x in lines)
    path.write_text(body + ("\n" if trailing_newline else ""), encoding="utf-8")


class Env:
    """A projects tree, an outbox and a state file in tmp_path, and a runner for main()."""

    def __init__(self, mod, tmp_path, monkeypatch, capsys):
        self.mod, self.capsys = mod, capsys
        self.projects = tmp_path / "projects"
        self.outbox = tmp_path / "outbox"
        self.state = tmp_path / "state" / "s.json"
        self.projects.mkdir()
        self.now = NOW
        monkeypatch.setattr(mod, "now_ms", lambda: ms(self.now))

    def transcript(self, name=SID, project=PROJECT):
        return self.projects / project / f"{name}.jsonl"

    def run(self, *extra, machine="test-machine"):
        argv = ["--projects", str(self.projects), "--outbox", str(self.outbox), "--state",
                str(self.state), "--machine", machine, *extra]
        code = self.mod.main(argv)
        out = self.capsys.readouterr()
        return code, out.out, out.err

    def files(self):
        return sorted(p for p in self.outbox.iterdir()) if self.outbox.exists() else []

    def records(self):
        """All lines of every outbox file, headers included, in file-name order."""
        rows = []
        for p in self.files():
            rows += [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]
        return rows

    def kind(self, k):
        return [r for r in self.records() if r["kind"] == k]

    @property
    def set_aside(self):
        return self.state.parent / "s.set-aside.jsonl"

    def set_aside_lines(self):
        return [json.loads(x) for x in self.set_aside.read_text().splitlines()] if self.set_aside.exists() else []


@pytest.fixture
def env(mod, tmp_path, monkeypatch, capsys):
    return Env(mod, tmp_path, monkeypatch, capsys)


def assert_no_content(env, *texts):
    """No content marker in the outbox, the state file or what the run printed."""
    blobs = list(texts) + [p.read_text(encoding="utf-8") for p in env.files()]
    for local in (env.state, env.set_aside):
        if local.exists():
            blobs.append(local.read_text(encoding="utf-8"))
    for b in blobs:
        assert MARK not in b


# ── the contract: FORMAT.md and the allow-list name the same fields ──


def format_tables():
    """{kind: [field, ...]} from the '### <kind>' sections of FORMAT.md."""
    text = FORMAT.read_text()
    out = {}
    for m in re.finditer(r"^### (\w+).*?\n(.*?)(?=^#{2,3} |\Z)", text, re.S | re.M):
        rows = re.findall(r"^\| (\w+) \|", m.group(2), re.M)
        out[m.group(1)] = [r for r in rows if r != "field"]
    return out


def format_columns():
    """{kind: {field: (type, nullable)}} from the same tables, type written as the code names it."""
    text = FORMAT.read_text()
    out = {}
    for m in re.finditer(r"^### (\w+).*?\n(.*?)(?=^#{2,3} |\Z)", text, re.S | re.M):
        rows = re.findall(r"^\| (\w+) \| ([a-z ]+?) \| (yes|no) \|", m.group(2), re.M)
        out[m.group(1)] = {f: (t.replace(" ", "_"), null == "yes") for f, t, null in rows}
    return out


def test_format_md_and_the_allow_list_name_the_same_fields(mod):
    tables = format_tables()
    assert set(tables) == {"header", "message", "unanswered_request", "counter_run", "reading"}
    for kind, fields in tables.items():
        assert list(mod.ALLOWED[kind]) == fields, kind


def test_format_md_and_the_allow_list_give_each_field_the_same_type_and_null_rule(mod):
    # review C5: FORMAT.md says the two "cannot drift apart silently"; names alone did not show it
    columns = format_columns()
    for kind, spec in mod.ALLOWED.items():
        assert columns[kind] == spec, kind


# ── it runs on the Mac's system Python 3.9 with no install (checked statically here) ──


def test_script_is_python_39_syntax_and_standard_library_only():
    src = SCRIPT.read_text()
    ast.parse(src, feature_version=(3, 9))
    assert "from __future__ import annotations" in src
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [(node.module or "").split(".")[0]]
        else:
            continue
        for n in names:
            assert n == "__future__" or n in sys.stdlib_module_names, n


def test_script_avoids_apis_newer_than_python_39():
    src = SCRIPT.read_text()
    # fromisoformat takes 'Z' only from 3.11; datetime.UTC is 3.11; zip(strict=) and
    # dataclass(kw_only=/slots=) are 3.10.
    for bad in ("fromisoformat", "datetime.UTC", "strict=", "kw_only=", "slots=True"):
        assert bad not in src, bad


# ── one message, end to end ──


def test_a_settled_message_becomes_one_record_between_a_header_and_a_counter_run(env):
    write(env.transcript(), [
        api_request("r-0001", 0),
        assistant("msg_0001", 0.5, "r-0001", n=1),
        user(0.6),
    ])
    code, out, err = env.run()
    assert code == 0, err
    files = env.files()
    assert len(files) == 1
    rows = env.records()
    assert [r["kind"] for r in rows] == ["header", "message", "counter_run"]
    header, msg, run = rows
    assert header["format"] == 2 and header["producer"] == "usage-counter"
    assert header["machine"] == "test-machine" and header["records"] == 2
    assert header["part"] == 1 and header["parts"] == 1
    assert msg["message_id"] == "msg_0001"
    assert msg["request_id"] == "req_0001" and msg["request_ref"] == "r-0001"
    assert msg["session_id"] == SID and msg["agent_id"] is None
    assert msg["first_ts"] == ts(0.5) and msg["last_ts"] == ts(0.5)
    assert msg["request_sent_ts"] == ts(0) and msg["query_source"] == "repl_main_thread"
    assert msg["model"] == "claude-opus-5-5" and msg["stop_reason"] == "tool_use"
    assert msg["entrypoint"] == "cli" and msg["cc_version"] == "2.1.334"
    assert msg["is_sidechain"] is False and msg["project"] == PROJECT
    assert msg["usage_raw"] == usage()
    assert msg["counter_version"] == run["counter_version"] == env.mod.COUNTER_VERSION
    assert run["machine"] == "test-machine" and run["files_scanned"] == 1
    assert run["messages_emitted"] == 1 and run["unanswered_emitted"] == 0
    assert run["messages_pending"] == 0 and run["auth_mode"] is None and run["messages_set_aside"] == 0
    assert run["newest_transcript_ts"] == ts(0.6)
    assert_no_content(env, out, err)


# ── message shapes ──


def test_a_message_over_several_lines_is_one_record_with_first_and_last_times(env):
    # the lines differ, so each field's source line is pinned (review C3): usage and stop_reason
    # from the last line, the rest (model here) from the first
    write(env.transcript(), [
        api_request("r-1", 0),
        assistant("msg_multi", 1, "r-1", usage(out=1), n=1, model="claude-opus-5-5"),
        user(1.5),  # a tool result between the message's own content blocks
        assistant("msg_multi", 2, "r-1", usage(out=321), n=2, stop="end_turn", model="claude-later-line"),
        api_request("r-2", 3),
    ])
    assert env.run()[0] == 0
    (msg,) = env.kind("message")
    assert msg["first_ts"] == ts(1) and msg["last_ts"] == ts(2)
    assert msg["stop_reason"] == "end_turn"
    assert msg["usage_raw"]["output_tokens"] == 321
    assert msg["model"] == "claude-opus-5-5"


def test_advisor_iterations_and_their_cache_splits_are_kept_whole(env):
    iters = [it("message", inp=5, out=50, cr=900, c5=40, c1=0),
             it("advisor_message", inp=7000, out=300, cr=0, c5=0, c1=0, model="claude-fable-5-2"),
             it("message", inp=3, out=80, cr=950, c5=0, c1=60)]
    u = usage(inp=8, out=130, cr=1850, c5=0, c1=100, iterations=iters)  # top-level split is wrong here
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_adv", 1, "r-1", u)])
    assert env.run()[0] == 0
    (msg,) = env.kind("message")
    assert msg["usage_raw"] == u
    assert [i["type"] for i in msg["usage_raw"]["iterations"]] == ["message", "advisor_message", "message"]
    assert msg["usage_raw"]["iterations"][0]["cache_creation"]["ephemeral_5m_input_tokens"] == 40
    assert msg["usage_raw"]["iterations"][2]["cache_creation"]["ephemeral_1h_input_tokens"] == 60


@pytest.mark.parametrize("iterations", ["absent", None, []], ids=["absent", "null", "empty"])
def test_absent_null_and_empty_iterations_still_make_a_record(env, iterations):
    u = usage(iterations=iterations)
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_it", 1, "r-1", u)])
    assert env.run()[0] == 0
    (msg,) = env.kind("message")
    assert msg["usage_raw"] == u
    assert ("iterations" in msg["usage_raw"]) == (iterations != "absent")


def test_a_request_ref_with_no_api_request_line_leaves_send_time_and_source_null(env):
    write(env.transcript(), [api_request("r-other", 0), assistant("msg_dangling", 1, "r-missing")])
    assert env.run()[0] == 0
    (msg,) = env.kind("message")
    assert msg["request_ref"] == "r-missing"
    assert msg["request_sent_ts"] is None and msg["query_source"] is None


def test_a_subagent_transcript_gives_agent_id_sidechain_and_the_parent_session(env):
    sub = env.projects / PROJECT / SID / "subagents" / "agent-a0000000000000001.jsonl"
    write(sub, [
        api_request("r-sub", 0, qs="agent:builtin:general-purpose", agent="a0000000000000001"),
        assistant("msg_sub", 1, "r-sub", agent="a0000000000000001"),
    ])
    assert env.run()[0] == 0
    (msg,) = env.kind("message")
    assert msg["agent_id"] == "a0000000000000001" and msg["is_sidechain"] is True
    assert msg["session_id"] == SID and msg["project"] == PROJECT
    assert msg["query_source"] == "agent:builtin:general-purpose"


def test_alt_session_id_comes_from_the_snake_case_field(env):
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_alt", 1, "r-1", session_id=SID2)])
    assert env.run()[0] == 0
    assert env.kind("message")[0]["alt_session_id"] == SID2


def test_a_project_folder_name_is_cut_to_64_safe_characters_keeping_the_end(env):
    long = "-Users-someone-" + "x" * 80 + "-proj ect"
    write(env.transcript(project=long), [api_request("r-1", 0), assistant("msg_p", 1, "r-1")])
    assert env.run()[0] == 0
    proj = env.kind("message")[0]["project"]
    assert len(proj) == 64 and proj.endswith("-proj-ect")


def test_a_line_holding_a_raw_unicode_line_separator_is_read_whole(env):
    line = assistant("msg_sep", 1, "r-1")
    line["message"]["content"][0]["text"] = MARK + " a b c\x85d"
    raw = json.dumps(line, ensure_ascii=False)
    assert " " in raw
    write(env.transcript(), [api_request("r-1", 0), raw])
    code, out, err = env.run()
    assert code == 0
    assert [m["message_id"] for m in env.kind("message")] == ["msg_sep"]
    assert env.kind("counter_run")[0]["lines_unparseable"] == 0


def test_a_final_line_being_written_is_skipped_without_counting_it_unparseable(env):
    cut = json.dumps(assistant("msg_cut", 2, "r-2"))[:-40]
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_whole", 1, "r-1"), cut],
          trailing_newline=False)
    assert env.run()[0] == 0
    assert [m["message_id"] for m in env.kind("message")] == ["msg_whole"]
    assert env.kind("counter_run")[0]["lines_unparseable"] == 0


def test_a_complete_final_line_without_a_newline_is_used(env):
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_last", 1, "r-1")],
          trailing_newline=False)
    assert env.run()[0] == 0
    assert [m["message_id"] for m in env.kind("message")] == ["msg_last"]


def test_a_broken_line_with_a_newline_is_counted_unparseable_and_the_rest_still_read(env):
    write(env.transcript(), [api_request("r-1", 0), "{not json " + MARK, "[1, 2]",
                             assistant("msg_ok", 1, "r-1")])
    code, out, err = env.run()
    assert code == 0
    assert env.kind("counter_run")[0]["lines_unparseable"] == 2
    assert [m["message_id"] for m in env.kind("message")] == ["msg_ok"]
    assert_no_content(env, out, err)


# ── settling: nothing half-written is frozen ──


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
def test_a_transcript_that_cannot_be_read_is_skipped_and_the_rest_counted(env):
    # review C8: an unreadable transcript (or one Claude Code deletes mid-run) crashed the run
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_ok", 1, "r-1")])
    hidden = env.transcript(name=SID2)
    write(hidden, [api_request("r-2", 0), assistant("msg_hidden", 1, "r-2", sid=SID2)])
    hidden.chmod(0)
    try:
        code, out, err = env.run()
    finally:
        hidden.chmod(0o600)
    assert code == 0, err
    assert [m["message_id"] for m in env.kind("message")] == ["msg_ok"]
    assert "could not be read" in err and env.kind("counter_run")[0]["files_scanned"] == 1


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
def test_a_run_that_skipped_a_transcript_writes_no_unanswered_requests(env):
    # round-2 finding R2C3 (a regression from C8): the response may be in the skipped file, and an
    # unanswered request, once written, is never taken back
    env.now = T0 + dt.timedelta(minutes=100)
    write(env.transcript(), [api_request("r-1", 0)])
    answer = env.transcript(name=SID2)
    write(answer, [assistant("msg_1", 1, "r-1", sid=SID2)])
    answer.chmod(0)
    try:
        code, out, err = env.run()
    finally:
        answer.chmod(0o600)
    assert code == 0 and env.kind("unanswered_request") == [] and "could not be read" in err
    env.now += dt.timedelta(minutes=1)
    assert env.run()[0] == 0
    assert env.kind("unanswered_request") == [] and [m["message_id"] for m in env.kind("message")] == ["msg_1"]


def test_a_line_nested_too_deep_to_parse_counts_as_unparseable(env):
    # review C8: json raises RecursionError, not ValueError (at about 1,000 levels on Python 3.9)
    deep = '{"a":' * 100000 + "1" + "}" * 100000
    write(env.transcript(), [api_request("r-1", 0), deep, assistant("msg_ok", 1, "r-1")])
    code, out, err = env.run()
    assert code == 0, err
    assert env.kind("counter_run")[0]["lines_unparseable"] == 1 and len(env.kind("message")) == 1


def test_a_recent_last_message_waits_and_is_written_once_a_later_request_appears(env):
    env.now = T0 + dt.timedelta(minutes=5)
    path = env.transcript()
    write(path, [api_request("r-1", 0), assistant("msg_old", 1, "r-1"), api_request("r-2", 2),
                 assistant("msg_new", 4, "r-2")])
    assert env.run()[0] == 0
    assert [m["message_id"] for m in env.kind("message")] == ["msg_old"]
    assert env.kind("counter_run")[0]["messages_pending"] == 1
    write(path, [api_request("r-1", 0), assistant("msg_old", 1, "r-1"), api_request("r-2", 2),
                 assistant("msg_new", 4, "r-2"), user(4.5), api_request("r-3", 4.6)])
    assert env.run()[0] == 0
    assert sorted(m["message_id"] for m in env.kind("message")) == ["msg_new", "msg_old"]


def test_a_later_line_of_another_kind_does_not_settle_a_message(env):
    env.now = T0 + dt.timedelta(minutes=5)
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_a", 1, "r-1"), user(1.2)])
    assert env.run()[0] == 0
    assert env.kind("message") == []
    assert env.kind("counter_run")[0]["messages_pending"] == 1


def test_a_message_settles_by_age_alone(env):
    env.now = T0 + dt.timedelta(minutes=1, seconds=env.mod.SETTLE_SECONDS)
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_aged", 1, "r-1")])
    assert env.run()[0] == 0
    assert [m["message_id"] for m in env.kind("message")] == ["msg_aged"]


def test_an_old_request_with_no_response_is_an_unanswered_request(env):
    env.now = T0 + dt.timedelta(minutes=100)
    write(env.transcript(), [
        api_request("r-lost", 0, model="claude-fable-5-2"),
        api_request("r-ok", 1), assistant("msg_ok", 2, "r-ok"),
        api_request("r-young", 90),
    ])
    assert env.run()[0] == 0
    (u,) = env.kind("unanswered_request")
    assert u["request_id"] == "r-lost" and u["sent_ts"] == ts(0)
    assert u["model"] == "claude-fable-5-2" and u["query_source"] == "repl_main_thread"
    assert u["session_id"] == SID and u["agent_id"] is None and u["project"] == PROJECT
    assert u["counter_version"] == env.mod.COUNTER_VERSION
    assert env.kind("counter_run")[0]["unanswered_emitted"] == 1


def test_an_unanswered_request_copied_into_two_transcripts_is_written_once(env):
    # review C10: a resumed session copies the api-request line too
    write(env.transcript(), [api_request("r-lost", 0)])
    write(env.transcript(name=SID2), [api_request("r-lost", 0, sid=SID2)])
    assert env.run()[0] == 0
    assert [u["request_id"] for u in env.kind("unanswered_request")] == ["r-lost"]


def test_a_request_answered_in_another_transcript_is_not_unanswered(env):
    write(env.transcript(), [api_request("r-1", 0)])
    write(env.transcript(name=SID2), [assistant("msg_1", 1, "r-1", sid=SID2)])
    assert env.run()[0] == 0
    assert env.kind("unanswered_request") == []


# ── duplicates and re-runs ──


def test_a_resumed_session_copying_a_message_writes_it_once_from_the_original(env):
    original = [api_request("r-1", 0), assistant("msg_dup", 1, "r-1")]
    write(env.transcript(), original)
    write(env.transcript(name=SID2), [assistant("msg_dup", 1, "r-1", sid=SID2), api_request("r-9", 30),
                                      assistant("msg_9", 31, "r-9", sid=SID2)])
    assert env.run()[0] == 0
    msgs = {m["message_id"]: m for m in env.kind("message")}
    assert sorted(msgs) == ["msg_9", "msg_dup"]
    assert msgs["msg_dup"]["session_id"] == SID and msgs["msg_dup"]["request_sent_ts"] == ts(0)


def test_the_copy_whose_request_ref_resolves_in_its_own_file_wins_over_time_and_path(env):
    # review C4: the linked copy sorts after the other on both tie-breaks, so only the rule picks it
    write(env.transcript(), [assistant("msg_dup", 1, "r-1")])  # SID...1: earlier time, earlier path
    write(env.transcript(name=SID2), [api_request("r-1", 2), assistant("msg_dup", 3, "r-1", sid=SID2)])
    assert env.run()[0] == 0
    (msg,) = env.kind("message")
    assert msg["session_id"] == SID2 and msg["request_sent_ts"] == ts(2)


def test_a_copy_waits_while_the_original_is_not_settled(env):
    env.now = T0 + dt.timedelta(minutes=10)
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_dup", 1, "r-1")])
    write(env.transcript(name=SID2), [assistant("msg_dup", 1, "r-1", sid=SID2), api_request("r-9", 8)])
    assert env.run()[0] == 0
    assert env.kind("message") == []
    env.now = T0 + dt.timedelta(minutes=60)
    assert env.run()[0] == 0
    (msg,) = env.kind("message")
    assert msg["session_id"] == SID


def test_a_second_run_over_the_same_transcripts_writes_no_rows_again(env):
    env.now = T0 + dt.timedelta(minutes=100)
    write(env.transcript(), [api_request("r-lost", 0), api_request("r-1", 1), assistant("msg_1", 2, "r-1")])
    assert env.run()[0] == 0
    first = env.files()
    assert env.run()[0] == 0
    new = [p for p in env.files() if p not in first]
    assert len(new) == 1
    rows = [json.loads(x) for x in new[0].read_text().splitlines()]
    assert [r["kind"] for r in rows] == ["header", "counter_run"]
    assert rows[1]["messages_emitted"] == 0 and rows[1]["unanswered_emitted"] == 0
    assert len(env.kind("message")) == 1 and len(env.kind("unanswered_request")) == 1


def test_a_new_counter_version_writes_everything_again_under_its_own_version(env, monkeypatch):
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_1", 1, "r-1")])
    assert env.run()[0] == 0
    monkeypatch.setattr(env.mod, "COUNTER_VERSION", env.mod.COUNTER_VERSION + 1)
    assert env.run()[0] == 0
    versions = sorted(m["counter_version"] for m in env.kind("message"))
    assert versions == [env.mod.COUNTER_VERSION - 1, env.mod.COUNTER_VERSION]


def test_a_state_file_kept_for_another_machine_name_is_refused(env):
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_1", 1, "r-1")])
    assert env.run(machine="one")[0] == 0
    n = len(env.files())
    code, out, err = env.run(machine="two")
    assert code == 3 and "state" in err
    assert len(env.files()) == n


# ── the allow-list check: one violation and nothing is written ──

PLANTED = "PLANTED private words from a conversation"


def planted_cases():
    def usage_extra(**kw):
        u = usage()
        u.update(kw)
        return u
    return {
        "a usage key": lambda: assistant("msg_x", 1, "r-1", usage_extra(**{PLANTED: 1})),
        "a copied line field": lambda: assistant("msg_x", 1, "r-1", entrypoint=PLANTED),
        "a message id": lambda: assistant(PLANTED, 1, "r-1"),
        "a timestamp": lambda: assistant("msg_x", 1, "r-1", timestamp=PLANTED),
    }


def usage_string_cases():
    def with_(**kw):
        u = usage()
        u.update(kw)
        return u, list(kw)

    def nested():
        u = usage()
        u["iterations"][0]["note"] = PLANTED
        return u, ["iterations.0.note"]

    def in_array():
        u = usage()
        u["iterations"].append(PLANTED)
        return u, ["iterations.1"]

    return {
        "an unknown usage key": lambda: with_(note=PLANTED),
        "a known usage key": lambda: with_(service_tier=PLANTED),
        "a long token": lambda: with_(speed="PLANTED-" + "x" * 70),
        "inside an iteration": nested,
        "an array item": in_array,
    }


@pytest.mark.parametrize("case", list(usage_string_cases()))
def test_a_usage_string_that_is_not_a_token_drops_its_key_not_the_message(env, case):
    # review C1, as answered for the ingester's owner on 2026-12-04: unknown keys are kept, and a
    # string value that is not a token drops its key (or array item); it does not refuse the message
    u, dropped = usage_string_cases()[case]()
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_x", 1, "r-1", u), api_request("r-2", 2)])
    code, out, err = env.run()
    assert code == 0, err
    (msg,) = env.kind("message")
    raw = msg["usage_raw"]
    assert raw["input_tokens"] == 10 and raw["iterations"][0]["output_tokens"] == 20
    for path in dropped:
        head, _, rest = path.partition(".")
        if not rest:
            assert head not in raw
        elif rest == "0.note":
            assert "note" not in raw[head][0]
        else:
            assert len(raw[head]) == 1
    assert "PLANTED" not in out + err
    assert all("PLANTED" not in p.read_text() for p in env.files())


@pytest.mark.parametrize("case", list(planted_cases()))
def test_text_planted_where_it_does_not_belong_sets_that_message_aside(env, case):
    # review C2, as answered for the ingester's owner on 2026-12-04: a message that fails the check
    # is set aside (its id, reason and time in a local file, never a value) and the run completes
    write(env.transcript(), [api_request("r-0", 0), assistant("msg_good", 0.5, "r-0"),
                             api_request("r-1", 0.8), planted_cases()[case](), api_request("r-2", 2)])
    code, out, err = env.run()
    assert code == 0, err
    assert [m["message_id"] for m in env.kind("message")] == ["msg_good"]
    assert env.kind("counter_run")[0]["messages_set_aside"] == 1
    (aside,) = env.set_aside_lines()
    assert aside["message_id"] == "msg_x" or (aside["message_id"] is None and len(aside["message_id_sha256"]) == 64)
    assert aside["reason"] and aside["ts"]
    assert "message" in err and "PLANTED" not in out + err  # the record kind is named, the value is not
    assert_no_content(env, out, err)
    assert all("PLANTED" not in b for b in [env.set_aside.read_text(), env.state.read_text()]
               + [p.read_text() for p in env.files()])


@pytest.mark.parametrize("depth", [8, 5000])
def test_an_array_nested_past_the_depth_limit_sets_the_message_aside_and_never_crashes(env, depth):
    # round-2 finding R2C1: arrays did not count toward the object type's 6 levels, so an 8-deep
    # array was written, and on Python 3.12+ a 1,000-deep one crashed every run (RecursionError)
    nested = "[" * depth + "1" + "]" * depth
    line = json.dumps(assistant("msg_deep", 1, "r-1")).replace('"input_tokens": 10', '"input_tokens": 10, "x": ' + nested, 1)
    write(env.transcript(), [api_request("r-1", 0), line, api_request("r-2", 2), assistant("msg_ok", 3, "r-2")])
    code, out, err = env.run()
    assert code == 0, err
    assert [m["message_id"] for m in env.kind("message")] == ["msg_ok"]
    run = env.kind("counter_run")[0]
    assert run["messages_set_aside"] + run["lines_unparseable"] == 1  # Python 3.9's json gives up at ~1,000


def test_a_message_set_aside_under_its_ids_digest_is_not_tried_again(env):
    # round-2 finding R2C4: an id that fails the id type is kept as sha256:<hex>; the next run
    # must match it by that key, or the message is set aside and counted again every run
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_" + "x" * 130, 1, "r-1")])
    assert env.run()[0] == 0 and env.set_aside_lines()[0]["message_id"] is None
    env.now += dt.timedelta(minutes=1)
    assert env.run()[0] == 0 and env.kind("counter_run")[-1]["messages_set_aside"] == 0
    assert len(env.set_aside_lines()) == 1


def test_a_message_set_aside_is_not_tried_again(env):
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_x", 1, "r-1", entrypoint=PLANTED)])
    assert env.run()[0] == 0
    env.now += dt.timedelta(minutes=1)  # file names carry the clock, so the second run's file sorts last
    code, out, err = env.run()
    assert code == 0 and env.kind("counter_run")[-1]["messages_set_aside"] == 0
    assert len(env.set_aside_lines()) == 1


@pytest.mark.parametrize("bad", ["model", "request id"])
def test_an_unanswered_request_that_fails_the_check_is_set_aside_not_the_run(env, bad):
    # round-2 finding R2C2, answered for the format's owner on 2026-12-04: set aside like a message,
    # counted in counter_run.unanswered_set_aside; a failing value is never written as null
    lost = api_request("PLANTED-" + "x" * 130 if bad == "request id" else "r-lost", 0,
                       model="PLANTED-" + "m" * 70 if bad == "model" else "claude-opus-5-5")
    write(env.transcript(), [lost, api_request("r-1", 1), assistant("msg_ok", 2, "r-1")])
    code, out, err = env.run()
    assert code == 0, err
    assert [m["message_id"] for m in env.kind("message")] == ["msg_ok"] and env.kind("unanswered_request") == []
    run = env.kind("counter_run")[0]
    assert run["unanswered_set_aside"] == 1 and run["messages_set_aside"] == 0
    (aside,) = env.set_aside_lines()
    if bad == "model":
        assert aside["request_id"] == "r-lost"
    else:
        assert aside["request_id"] is None and len(aside["request_id_sha256"]) == 64
    assert "unanswered_request" in err and "PLANTED" not in out + err
    assert_no_content(env, out, err)
    assert all("PLANTED" not in b for b in [env.set_aside.read_text(), env.state.read_text()])
    env.now += dt.timedelta(minutes=1)
    assert env.run()[0] == 0 and env.kind("counter_run")[-1]["unanswered_set_aside"] == 0
    assert len(env.set_aside_lines()) == 1


def test_a_non_finite_number_in_usage_sets_the_message_aside(env):
    line = json.dumps(assistant("msg_nan", 1, "r-1")).replace('"input_tokens": 10', '"input_tokens": NaN', 1)
    write(env.transcript(), [api_request("r-1", 0), line])
    code, out, err = env.run()
    assert code == 0 and env.kind("message") == []
    assert "usage_raw.input_tokens" in err and env.set_aside_lines()[0]["message_id"] == "msg_nan"


def test_the_dry_run_runs_the_full_check_and_writes_nothing(env):
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_x", 1, "r-1", entrypoint=PLANTED)])
    code, out, err = env.run("--dry-run")
    assert code == 0 and env.files() == [] and not env.state.exists() and not env.set_aside.exists()
    assert "messages_set_aside=1" in out and "PLANTED" not in out + err
    assert "would be set aside" in err and "are set aside" not in err  # round-2 finding R2C7


def test_a_clean_dry_run_prints_counts_only_and_writes_nothing(env):
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_x", 1, "r-1")])
    code, out, err = env.run("--dry-run")
    assert code == 0 and env.files() == [] and not env.state.exists()
    assert "messages_new=1" in out and "msg_x" not in out
    assert_no_content(env, out, err)


def test_the_odd_shapes_seen_in_real_transcripts_pass_the_check(env):
    """Shapes the 2026-12-03 survey found: an API-error message with a 36-character id, the
    model '<synthetic>', no requestRef, null stop_reason, null iterations and null usage leaves."""
    u = usage(iterations=None)
    u.update(service_tier=None, speed=None, inference_geo=None, output_tokens_details=None)
    err_line = assistant("00000000-0000-4000-a000-000000000001", 1, None, u, model="<synthetic>",
                         stop=None, isApiErrorMessage=True)
    del err_line["advisorModel"], err_line["effort"], err_line["promptCacheRequested"]
    write(env.transcript(), [api_request("r-0", 0), err_line])
    code, out, err = env.run()
    assert code == 0, err
    (msg,) = env.kind("message")
    assert msg["model"] == "<synthetic>" and msg["request_ref"] is None and msg["stop_reason"] is None
    assert msg["is_api_error_message"] is True and msg["effort"] is None


def _good_unanswered(mod):
    return {"kind": "unanswered_request", "counter_version": 1, "request_id": "r-1",
            "sent_ts": ts(0), "query_source": None, "model": None, "session_id": None,
            "agent_id": None, "cc_version": None, "project": None}


def test_check_record_names_extra_missing_and_null_fields_by_path(mod):
    assert mod.check_record(_good_unanswered(mod)) == []
    extra = dict(_good_unanswered(mod), note="x")
    assert [p for p, _ in mod.check_record(extra)] == ["note"]
    missing = _good_unanswered(mod)
    del missing["model"]
    assert [p for p, _ in mod.check_record(missing)] == ["model"]
    null = dict(_good_unanswered(mod), sent_ts=None)
    assert [p for p, _ in mod.check_record(null)] == ["sent_ts"]
    assert mod.check_record({"kind": "nonsense"}) == [("kind", "not a record kind")]


def test_check_record_refuses_a_boolean_as_an_integer_and_a_negative_count(mod):
    assert mod.check_record(dict(_good_unanswered(mod), counter_version=True))
    assert mod.check_record(dict(_good_unanswered(mod), counter_version=-1))


def test_the_object_type_bounds_depth_width_and_size(mod):
    deep = {"a": {"b": {"c": {"d": {"e": {"f": 1}}}}}}
    assert mod.type_problem("object", deep) is None  # six levels
    assert mod.type_problem("object", {"z": deep}) is not None
    assert mod.type_problem("object", {"k%d" % i: 1 for i in range(65)}) is not None
    assert mod.type_problem("object", {"l": list(range(65))}) is not None
    assert mod.type_problem("object", {"k%d" % i: "t" * 64 for i in range(64)}) is None
    big = {"k%d" % i: ["t" * 64] * 4 for i in range(64)}
    assert "bytes" in mod.type_problem("object", big)


# ── the files ──

NAME_RE = re.compile(r"^\d{8}T\d{6}\.\d{3}Z-[0-9a-f]{8,32}\.jsonl$")


def _many(env, n):
    lines = []
    for i in range(n):
        lines += [api_request("r-%d" % i, i), assistant("msg_%04d" % i, i + 0.5, "r-%d" % i)]
    write(env.transcript(), lines)


def test_a_large_run_is_split_into_parts_with_the_counter_run_last(env, monkeypatch):
    monkeypatch.setattr(env.mod, "MAX_RECORDS", 3)
    _many(env, 7)
    assert env.run()[0] == 0
    files = env.files()
    assert len(files) == 3
    parts = [[json.loads(x) for x in p.read_text().splitlines()] for p in files]
    parts.sort(key=lambda rows: rows[0]["part"])
    assert [rows[0]["part"] for rows in parts] == [1, 2, 3]
    assert {rows[0]["parts"] for rows in parts} == {3}
    assert len({rows[0]["run_utc"] for rows in parts}) == 1
    assert [rows[0]["records"] for rows in parts] == [len(rows) - 1 for rows in parts] == [3, 3, 2]
    kinds = [r["kind"] for rows in parts for r in rows[1:]]
    assert kinds == ["message"] * 7 + ["counter_run"]


def test_parts_also_split_by_size(env, monkeypatch):
    monkeypatch.setattr(env.mod, "MAX_BYTES", env.mod.HEADER_ROOM + 3000)
    _many(env, 6)
    assert env.run()[0] == 0
    files = env.files()
    assert len(files) > 1
    for p in files:
        assert p.stat().st_size <= env.mod.HEADER_ROOM + 3000


def test_file_names_follow_the_format_and_no_temporary_file_is_left(env):
    _many(env, 2)
    assert env.run()[0] == 0
    names = [p.name for p in env.outbox.iterdir()]
    assert names and all(NAME_RE.match(n) for n in names)


def test_the_files_are_ascii_only(env):
    write(env.transcript(), [api_request("r-1", 0), assistant("msg_1", 1, "r-1", model="claude-été")])
    assert env.run()[0] == 0
    raw = env.files()[0].read_bytes()
    assert all(b < 128 for b in raw)
    assert env.kind("message")[0]["model"] == "claude-été"


def test_a_failed_write_leaves_the_state_unchanged(env, monkeypatch):
    monkeypatch.setattr(env.mod, "MAX_RECORDS", 1)
    _many(env, 3)
    real, calls = env.mod.write_file, []

    def flaky(outbox, body):
        calls.append(1)
        if len(calls) == 2:
            raise OSError("disk full")
        return real(outbox, body)

    monkeypatch.setattr(env.mod, "write_file", flaky)
    code, out, err = env.run()
    assert code == 3 and not env.state.exists()
    (part1,) = env.files()  # review C6: the part written before the failure stays, and is sent
    assert json.loads(part1.read_text().splitlines()[0])["part"] == 1


def test_a_bad_machine_name_is_refused_before_anything_is_read(env):
    _many(env, 1)
    code, out, err = env.run(machine="../escape")
    assert code == 2 and env.files() == []


def test_auth_mode_is_recorded_only_when_the_caller_states_it(env):
    _many(env, 1)
    assert env.run("--auth-mode", "subscription")[0] == 0
    assert env.kind("counter_run")[0]["auth_mode"] == "subscription"


def test_a_machine_with_no_transcripts_still_reports_its_run(env):
    env.projects.rmdir()
    assert env.run()[0] == 0
    (run,) = env.kind("counter_run")
    assert run["files_scanned"] == 0 and run["newest_transcript_ts"] is None
