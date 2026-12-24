"""Doc-parity tests for the ``email-*`` skills (agent-skills #11).

The email agent's ``MessageSummary`` carries the sender as ``from_addr`` and
``from_name``; there is no ``from`` field (live ``/openapi.json``, 2026-09-09).
Its read routes (``/search``, ``/summarize``, ``/ask-about``,
``/batch-summarize``) signal failure two ways -- a non-200 status from FastAPI
(405, 422) or an HTTP 200 whose body has ``"success": false`` -- and both look
like "nothing found" to a reader that pipes ``curl`` straight into ``jq``.
These tests pin the skill text to those facts, and run each documented read
against a local stub (section 4). They make no calls beyond 127.0.0.1.

The write and draft calls are held to the same gate (agent-skills #55, section 6),
with one more outcome: a write that got no answer may have gone through. Response
shapes: ``email_server.py`` on email-agent ``main``, 2026-12-23.

``briefing-morning`` reads the same routes, so it is held to the same gate
(agent-skills #16).
"""

import json
import os
import re
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from tests.conftest import SKILLS_DIR
from tests.conftest import section as _section

EMAIL_SKILLS = sorted(SKILLS_DIR.glob("email-*/SKILL.md"))
BRIEFING = SKILLS_DIR / "briefing-morning" / "SKILL.md"
READ_SKILLS = [SKILLS_DIR / "email-ask" / "SKILL.md", SKILLS_DIR / "email-triage" / "SKILL.md", BRIEFING]
READ_ENDPOINTS = ("search", "summarize", "ask-about", "batch-summarize")

_ids = lambda p: p.parent.name


def _bash_blocks(text: str) -> list[str]:
    return re.findall(r"```bash\n(.*?)```", text, re.DOTALL)


def _read_curl_blocks(text: str) -> list[str]:
    pattern = r"\$EMAIL_AGENT_URL/(" + "|".join(re.escape(e) for e in READ_ENDPOINTS) + r')"'
    return [b for b in _bash_blocks(text) if "curl" in b and re.search(pattern, b)]


def _curl_invocation(block: str) -> str:
    """The ``curl`` line plus its backslash-continued lines, and nothing after."""
    lines = block.splitlines()
    start = next(i for i, line in enumerate(lines) if "curl" in line)
    span = []
    for line in lines[start:]:
        span.append(line)
        if not line.rstrip().endswith("\\"):
            break
    return "\n".join(span)


# ── 1. No email skill documents a bare `from` field ──


@pytest.mark.parametrize("skill_path", EMAIL_SKILLS, ids=_ids)
def test_no_email_skill_documents_a_bare_from_field(skill_path: Path):
    text = skill_path.read_text()
    backticked = re.findall(r"`from`", text)
    assert not backticked, f"{skill_path.parent.name}: documents a `from` field; the schema has from_addr/from_name"
    in_field_list = re.findall(r"[(,]\s*from\s*[,)]", text)
    assert not in_field_list, (
        f"{skill_path.parent.name}: lists 'from' in a field list ({in_field_list[0]!r}); "
        "the schema has from_addr/from_name"
    )


def test_email_ask_names_the_real_sender_fields():
    text = (SKILLS_DIR / "email-ask" / "SKILL.md").read_text()
    for field in ("from_addr", "from_name", "rfc822_message_id", "thread_id"):
        assert field in text, f"email-ask does not name the MessageSummary field {field!r}"


def test_email_draft_reply_flow_names_the_threading_fields():
    """A reply needs the RFC 2822 Message-ID (`rfc822_message_id`), not the Gmail `id`."""
    text = (SKILLS_DIR / "email-draft" / "SKILL.md").read_text()
    assert "rfc822_message_id" in text, "email-draft does not say which search field feeds in_reply_to"
    assert "from_addr" in text, "email-draft does not say which search field carries the sender to reply to"


# ── 2. The read skills gate every read on HTTP status AND the body's success flag ──


@pytest.mark.parametrize("skill_path", READ_SKILLS, ids=_ids)
def test_read_calls_are_gated_on_status_and_success(skill_path: Path):
    text = skill_path.read_text()
    blocks = _read_curl_blocks(text)
    assert blocks, f"{skill_path.parent.name}: no curl block targets a read endpoint"
    for block in blocks:
        invocation = _curl_invocation(block)
        assert "%{http_code}" in invocation, (
            f"{skill_path.parent.name}: read call discards the HTTP status:\n{invocation}"
        )
        assert not re.search(r"\|\s*jq", invocation), (
            f"{skill_path.parent.name}: read call pipes curl straight into jq "
            f"(the status line would be parsed as JSON):\n{invocation}"
        )
        assert ".success" in block, (
            f"{skill_path.parent.name}: read call never checks the body's success flag "
            f"(a 200 with success:false is a failure, not an empty result):\n{block}"
        )


@pytest.mark.parametrize("skill_path", READ_SKILLS, ids=_ids)
def test_read_skills_explain_the_200_success_false_case(skill_path: Path):
    text = skill_path.read_text()
    assert re.search(r'"success":\s*false|success:\s*false|`success` (is )?false', text), (
        f"{skill_path.parent.name}: does not tell the reader that a 200 can carry success:false"
    )


# ── 3. The email agent's LLM answer is top-level `.answer`, not the calendar agent's `.data.answer` ──


@pytest.mark.parametrize("skill_path", EMAIL_SKILLS, ids=_ids)
def test_no_email_skill_reads_a_nested_data_answer(skill_path: Path):
    text = skill_path.read_text()
    assert ".data.answer" not in text and ".data.summary" not in text, (
        f"{skill_path.parent.name}: reads a `.data.*` path; the email agent's LLMResponse is flat"
    )


@pytest.mark.parametrize("skill_path", READ_SKILLS, ids=_ids)
def test_read_skills_extract_top_level_answer(skill_path: Path):
    text = skill_path.read_text()
    assert re.search(r"jq -r '\.answer'", text), (
        f"{skill_path.parent.name}: no jq filter reads the top-level .answer of /summarize or /ask-about"
    )


# ── 4. Each documented read, run as written, says "FAILED" when the read failed ──


READ_BLOCKS = [
    pytest.param(block, id=f"{path.parent.name}-{re.search(r'_AGENT_URL/([a-z-]+)', block)[1]}")
    for path in READ_SKILLS
    for block in _read_curl_blocks(path.read_text())
]
ERROR = "Proxy error: synthetic"


class _EmailAgent:
    """A local stand-in for the email agent that gives every request one set answer.

    It refuses a body without the JSON content type, as the donor app does (FastAPI's strict check).
    """

    def __init__(self):
        self.status, self.body, self.keys = 200, {}, []
        self.requests, self.drops_the_answer = [], False
        agent = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                sent = self.rfile.read(int(self.headers.get("Content-Length") or 0))
                agent.keys.append(self.headers.get_all("X-API-Key"))
                if sent and self.headers.get("Content-Type") != "application/json":
                    self._answer(422, b'{"detail": "the body is not JSON by its content type"}')
                    return
                agent.requests.append((self.command, self.path, json.loads(sent) if sent else None))
                if agent.drops_the_answer:
                    self.close_connection = True
                    return
                body = agent.body if isinstance(agent.body, bytes) else json.dumps(agent.body).encode()
                self._answer(agent.status, body)

            def _answer(self, status, body):
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_DELETE = do_POST

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def email_agent():
    agent = _EmailAgent()
    yield agent
    agent.close()


def _complete(block: str, url: str, **env: str) -> subprocess.CompletedProcess:
    # The environment is built from scratch, so no real token can reach the stub.
    return subprocess.run(["bash", "-c", block], env={"PATH": os.environ["PATH"], "EMAIL_AGENT_URL": url, **env},
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)


def _run(block: str, url: str, **env: str) -> str:
    return _complete(block, url, **env).stdout


@pytest.mark.parametrize("block", READ_BLOCKS)
def test_a_200_with_success_false_is_reported_as_a_failure(email_agent, block):
    email_agent.body = {"success": False, "messages": [], "results": [], "answer": "", "error": ERROR}
    out = _run(block, email_agent.url)
    assert "FAILED" in out and ERROR in out, f"a failed read printed only {out!r}"


@pytest.mark.parametrize("block", READ_BLOCKS)
def test_a_non_200_is_reported_with_its_status_and_detail(email_agent, block):
    email_agent.status, email_agent.body = 405, {"detail": "Method Not Allowed"}
    out = _run(block, email_agent.url)
    assert "FAILED" in out and "HTTP 405" in out and "Method Not Allowed" in out, f"a 405 printed only {out!r}"


@pytest.mark.parametrize("block", READ_BLOCKS)
def test_an_agent_that_cannot_be_reached_is_reported_as_a_failure(email_agent, block):
    email_agent.close()
    out = _run(block, email_agent.url)
    assert "FAILED" in out and "curl exit 7" in out, f"a refused connection printed only {out!r}"


@pytest.mark.parametrize("block", READ_BLOCKS)
def test_a_successful_read_prints_the_payload(email_agent, block):
    payload = "synthetic payload"
    email_agent.body = {"success": True, "messages": [{"subject": payload}], "results": [{"summary": payload}],
                        "answer": payload, "error": None}
    out = _run(block, email_agent.url)
    assert payload in out and "FAILED" not in out


# ── 5. The morning briefing says email could not be read, not that there is none (#16) ──


def _briefing_section(heading: str) -> str:
    return " ".join(_section(BRIEFING.read_text(), heading).split())


def test_briefing_treats_only_a_successful_empty_read_as_no_unread_mail():
    step = _briefing_section("Step 2: Get Unread Emails")
    assert re.search(r"Only `success: true` with an empty list means there is no unread mail", step), (
        "Step 2 does not say when an empty list means no unread mail"
    )
    assert ".data." not in step, "Step 2 reads a `.data.*` path; the email agent's responses are flat"


def test_briefing_says_plainly_that_email_could_not_be_read():
    step = _briefing_section("Step 5: Synthesize")
    assert re.search(r"`EMAIL READ FAILED`[^.]*say[^.]*email could not be read[^.]*error", step), (
        "Step 5 does not say to report a failed email read, with its error"
    )
    assert re.search(r"(?i)do not say or imply that there is no mail", step), (
        "Step 5 does not rule out reading a failed email read as an empty inbox"
    )


def test_briefing_says_when_a_summary_is_degraded(email_agent):
    """email_server.py returns success with degraded true for text cut off or salvaged from the reasoning."""
    step = _section(BRIEFING.read_text(), "Step 2: Get Unread Emails")
    summarize = next(b for b in _bash_blocks(step) if "$EMAIL_AGENT_URL/summarize" in b)
    outputs = {}
    for degraded in (True, False):
        email_agent.body = {"success": True, "answer": "synthetic payload", "degraded": degraded, "error": None}
        outputs[degraded] = _run(summarize, email_agent.url)
        assert "synthetic payload" in outputs[degraded]
    assert "DEGRADED SUMMARY" in outputs[True] and "DEGRADED" not in outputs[False]
    assert re.search(r"`DEGRADED SUMMARY`[^.]*say so", _briefing_section("Step 2: Get Unread Emails"))


def _marker_step_5_reports(step: int) -> str:
    """The words Step 5 tells the reader to look for in that step's output."""
    marker = re.search(rf"Step {step} printed `([^`]+)`", _briefing_section("Step 5: Synthesize"))
    assert marker, f"Step 5 does not quote what Step {step} prints when its read fails"
    return marker[1]


def test_briefing_search_prints_the_marker_step_5_looks_for(email_agent):
    step = _section(BRIEFING.read_text(), "Step 2: Get Unread Emails")
    search = next(b for b in _bash_blocks(step) if "$EMAIL_AGENT_URL/search" in b)
    email_agent.body = {"success": False, "messages": [], "error": ERROR}
    out = _run(search, email_agent.url)
    assert _marker_step_5_reports(2) in out, f"Step 5 looks for words a failed search does not print: {out!r}"
    assert "the inbox is unknown, not empty" in out, f"a failed search reads as an answer: {out!r}"


DONOR_APP = "https://donor-management.fly.dev"


def _run_donor_read(url: str, **env: str) -> str:
    """Step 4's block with the donor app's address swapped for the stub's; no real key is in _run's environment."""
    [block] = [b for b in _bash_blocks(BRIEFING.read_text()) if DONOR_APP in b]
    assert block.count("://") == block.count(DONOR_APP), "the block names an address other than the donor app's"
    return _run(block.replace(DONOR_APP, url), url, **env)


@pytest.mark.parametrize("status, body, shown", [
    (500, {"detail": "synthetic fault"}, ("HTTP 500", "synthetic fault")),
    (403, {"detail": "Invalid API key"}, ("HTTP 403", "Invalid API key")),
    (200, b"<html>synthetic page</html>", ("HTTP 200",)),
    (200, b"", ("HTTP 200",)),
    (200, {"detail": "synthetic object"}, ("HTTP 200", "synthetic object")),
    (None, None, ("curl exit 7",)),
], ids=["fault", "bad-key", "html", "empty-body", "not-a-list", "unreachable"])
def test_briefing_reports_a_failed_donor_task_read(email_agent, status, body, shown):
    if status is None:
        email_agent.close()
    else:
        email_agent.status, email_agent.body = status, body
    out = _run_donor_read(email_agent.url)
    assert _marker_step_5_reports(4) in out, f"a failed donor read printed only {out!r}"
    assert "the donor tasks are unknown, not none" in out and all(text in out for text in shown)


@pytest.mark.parametrize("tasks", [[{"id": 1, "description": "synthetic task"}], []], ids=["one", "none"])
def test_briefing_prints_the_donor_tasks_it_reads(email_agent, tasks):
    email_agent.body = tasks
    out = _run_donor_read(email_agent.url)
    assert json.loads(out) == email_agent.body


@pytest.mark.parametrize("env, sent", [({"DONOR_API_KEY": "synthetic-key"}, ["synthetic-key"]), ({"DONOR_API_KEY": ""}, None),
                                       ({}, None)], ids=["set", "empty", "absent"])
def test_briefing_sends_the_donor_key_only_when_there_is_one(email_agent, env, sent):
    email_agent.body = []
    _run_donor_read(email_agent.url, **env)
    assert email_agent.keys == [sent]


def test_briefing_has_no_unchecked_read_and_calls_none_an_illustration():
    text = BRIEFING.read_text()
    for block in _bash_blocks(text):
        if "curl" in block:
            assert not re.search(r"\|\s*jq", _curl_invocation(block)) and "%{http_code}" in block, block
    assert "request shape only" not in text, "calls a command that is the real read an illustration"


def test_briefing_names_the_200_success_false_case_beside_the_calendar_statuses():
    text = _briefing_section("Non-200 responses")
    assert re.search(r"email agent[^.]*\*\*HTTP 200 with `\"success\": false`\*\*", text), (
        "the status section covers the calendar agent only"
    )


# ── 6. Each documented write, run as written, says when it failed and when nobody knows (#55) ──


WRITE_SKILLS = [SKILLS_DIR / name / "SKILL.md" for name in ("email-archive", "email-draft", "email-label", "email-mark-read",
                                                           "email-triage")]


def _method(block: str) -> str:
    m = re.search(r"-X ([A-Z]+)", _curl_invocation(block))
    return m[1] if m else "GET"


def _route(block: str) -> str:
    return re.search(r'\$EMAIL_AGENT_URL(/[^"]*)"', block)[1]


def _other_curl_blocks(text: str) -> list[str]:
    """Every block that calls the email agent and is not one of the reads of section 2."""
    reads = _read_curl_blocks(text)
    return [b for b in _bash_blocks(text) if "$EMAIL_AGENT_URL/" in b and b not in reads]


def _block_params(blocks) -> list:
    return [pytest.param(b, id=f"{name}-{_method(b)}-{_route(b)}") for name, b in blocks]


_OTHER_BLOCKS = [(p.parent.name, b) for p in WRITE_SKILLS for b in _other_curl_blocks(p.read_text())]
WRITE_BLOCKS = _block_params((name, b) for name, b in _OTHER_BLOCKS if _method(b) != "GET")

DRAFT_READ_BLOCKS = _block_params((name, b) for name, b in _OTHER_BLOCKS if _method(b) == "GET")

WRITE_CALLS = {
    ("email-archive", "POST", "/archive"),
    ("email-draft", "POST", "/drafts/create"),
    ("email-draft", "GET", "/drafts"),
    ("email-draft", "GET", "/drafts/DRAFT_ID_HERE"),
    ("email-draft", "POST", "/drafts/DRAFT_ID_HERE/update"),
    ("email-draft", "DELETE", "/drafts/DRAFT_ID_HERE"),
    ("email-label", "POST", "/apply-label"),
    ("email-mark-read", "POST", "/mark-read"),
    ("email-triage", "POST", "/bulk-actions"),
    ("email-triage", "POST", "/mark-read"),
    ("email-triage", "POST", "/archive"),
    ("email-triage", "POST", "/apply-label"),
}
# One body for every route: `message` is the single writes' field, the counts and results are /bulk-actions'.
DONE = {"success": True, "message": "synthetic payload", "error": None, "success_count": 1, "error_count": 0,
        "results": [{"email_id": "synthetic payload", "success": True, "error": None}]}


def test_every_known_write_and_draft_call_is_found():
    assert {(name, _method(b), _route(b)) for name, b in _OTHER_BLOCKS} == WRITE_CALLS


@pytest.mark.parametrize("skill_path", [p for p in EMAIL_SKILLS if p.parent.name != "email-read-thread"], ids=_ids)
def test_a_skill_with_an_email_write_is_in_the_write_list(skill_path):
    """A new write skill joins these tests. (email-read-thread's one route has its own test file.)"""
    if skill_path not in WRITE_SKILLS:
        assert not _other_curl_blocks(skill_path.read_text())


@pytest.mark.parametrize("block", WRITE_BLOCKS)
def test_a_write_sends_one_request_as_documented(email_agent, block):
    email_agent.body = DONE
    _run(block, email_agent.url)
    [(method, path, sent)] = email_agent.requests
    assert (method, path) == (_method(block), _route(block))
    assert (sent is None) == ("-d '" not in block)


@pytest.mark.parametrize("block", WRITE_BLOCKS)
def test_a_successful_write_prints_the_answer(email_agent, block):
    email_agent.body = DONE
    out = _run(block, email_agent.url)
    assert "synthetic payload" in out
    assert not re.search("FAILED|UNKNOWN|WARNING", out), out


@pytest.mark.parametrize("body", [{"success": False, "message": "", "error": ERROR},
                                  {"success": False, "message": ERROR, "error": None}], ids=["error", "message"])
@pytest.mark.parametrize("block", WRITE_BLOCKS)
def test_a_write_answered_200_with_success_false_is_a_failure(email_agent, block, body):
    """A failed draft delete puts its reason in `message`; the other routes use `error`."""
    email_agent.body = body
    out = _run(block, email_agent.url)
    assert "FAILED (HTTP 200)" in out and ERROR in out, f"a failed write printed only {out!r}"


@pytest.mark.parametrize("status, body, shown", [(500, {"detail": ERROR}, ERROR), (400, {"detail": ERROR}, ERROR),
                                                 (200, b"<html>synthetic page</html>", "synthetic page"),
                                                 (502, b"<html>synthetic page</html>", "synthetic page"), (500, b"", "")],
                         ids=["500", "400", "html", "502-html", "empty-body"])
@pytest.mark.parametrize("block", WRITE_BLOCKS)
def test_a_write_without_a_usable_answer_is_a_failure(email_agent, block, status, body, shown):
    email_agent.status, email_agent.body = status, body
    out = _run(block, email_agent.url)
    assert f"FAILED (HTTP {status})" in out and shown in out, f"a failed write printed only {out!r}"
    assert re.search(r"unless the status is 4xx, \w[^\n]* before repeating the call", out), (
        f"does not say to look before repeating the call: {out!r}"
    )


@pytest.mark.parametrize("block", WRITE_BLOCKS + DRAFT_READ_BLOCKS)
def test_the_reason_is_printed_once_and_a_long_page_is_cut(email_agent, block):
    email_agent.status, email_agent.body = 502, {"detail": ERROR}
    assert _run(block, email_agent.url).splitlines()[1:] == [ERROR]
    email_agent.body = b"<" + b"x" * 5000
    assert _run(block, email_agent.url).partition("\n")[2] == "<" + "x" * 499


@pytest.mark.parametrize("cause, curl_exit", [("dropped", 52), ("unreachable", 7)])
@pytest.mark.parametrize("block", WRITE_BLOCKS)
def test_a_write_that_got_no_answer_is_unknown(email_agent, block, cause, curl_exit):
    """The stand-in receives the "dropped" request and never answers: the write may have gone through."""
    if cause == "dropped":
        email_agent.drops_the_answer = True
    else:
        email_agent.close()
    out = _run(block, email_agent.url)
    assert f"UNKNOWN (curl exit {curl_exit}" in out and "FAILED" not in out, f"no answer printed only {out!r}"
    assert re.search(r"may or may not have [^\n]*; \w[^\n]* before repeating the call", out), (
        f"does not say to look before repeating the call: {out!r}"
    )


@pytest.mark.parametrize("skill_path", WRITE_SKILLS, ids=_ids)
def test_a_hung_write_gives_up_before_the_shell_tool_does(skill_path):
    """Claude Code's Bash tool stops a command after 120 s, and a stopped command prints no UNKNOWN line."""
    text = skill_path.read_text()
    for block in _other_curl_blocks(text):
        limit = re.search(r"--max-time (\d+)", _curl_invocation(block))
        assert limit, f"{_route(block)} has no --max-time"
        assert int(limit[1]) < 120 or f"`timeout: {int(limit[1]) + 30}000`" in text, (
            f"{_route(block)} may run {limit[1]} s and the skill does not say to raise the Bash timeout"
        )


@pytest.mark.parametrize("cause, curl_exit", [("empty address", 3), ("unknown name", 6), ("refused", 7)])
@pytest.mark.parametrize("block", WRITE_BLOCKS)
def test_curl_exits_3_6_and_7_mean_nothing_was_sent(email_agent, block, cause, curl_exit):
    """curl refuses to look up a .onion name, so this asks no name server."""
    email_agent.close()
    url = {"empty address": "", "unknown name": "http://synthetic.onion", "refused": email_agent.url}[cause]
    assert f"UNKNOWN (curl exit {curl_exit}," in _run(block, url)
    assert email_agent.requests == []


@pytest.mark.parametrize("skill_path", WRITE_SKILLS, ids=_ids)
def test_write_skills_say_which_unknown_was_not_sent(skill_path):
    text = " ".join(skill_path.read_text().split())
    assert ("With the command as shown, curl exit 3, 6 or 7 (an empty address, a name that does not resolve, a refused "
            "connection) means the request was not sent, so nothing changed.") in text


# What a look at the draft or message shows when the change landed. A wrong word here has a finished change repeated.
OUTCOME_PHRASES = {
    "email-draft": (
        "So does `no draft id` in the error of a create.",
        "If that read fails because Gmail has no such draft, a delete went through; after an update, list the drafts, "
        "since the draft may have a new id.",
    ),
    "email-triage": ("names an email and the operations that failed on it, and an operation of that email not named "
                     "there went through.",),
}
LABEL_PHRASES = {
    "email-archive": ("an archived message has no `INBOX`.",),
    "email-label": ("a system label such as `STARRED` shows by name.",
                    "so put `label:LABEL_NAME_HERE` in the search's `query` instead."),
    "email-mark-read": ("a message marked read has no `UNREAD`.",),
    "email-triage": ("an archived message has no `INBOX`, one marked read has no `UNREAD`, and `IMPORTANT` shows by "
                     "name.", "so search with `label:NAME` in the `query` instead."),
}


@pytest.mark.parametrize("skill_path", WRITE_SKILLS, ids=_ids)
def test_write_skills_say_what_each_outcome_means(skill_path):
    text = " ".join(skill_path.read_text().split())
    assert re.search(r"`FAILED`[^.]*not done[^.]*error", text), "does not say to report a failure with its error"
    assert re.search(r"`UNKNOWN`[^.]*may have gone through", text), "does not say what an unanswered write means"
    assert re.search(r"`ReadTimeout`[^.]*means the same as `UNKNOWN`", text), "does not say that the agent can lose the answer too"
    for phrase in OUTCOME_PHRASES.get(skill_path.parent.name, ()):
        assert phrase in text, f"no longer says: {phrase}"


@pytest.mark.parametrize("skill_path", [p for p in WRITE_SKILLS if p.parent.name != "email-draft"], ids=_ids)
def test_message_writes_say_how_to_look_at_the_message(skill_path):
    text = " ".join(skill_path.read_text().split())
    assert re.search(r"`/search`[^.]*without a `folder`[^.]*`labels`", text), (
        "does not say how to see whether the change reached the message"
    )
    for phrase in LABEL_PHRASES[skill_path.parent.name]:
        assert phrase in text, f"no longer says: {phrase}"


@pytest.mark.parametrize("block", [p for p in WRITE_BLOCKS if re.search("create|update", p.id)])
def test_a_draft_saved_with_warnings_prints_each_one(email_agent, block):
    email_agent.body = {**DONE, "draft_id": "synthetic-id", "warnings": ["synthetic one", "synthetic two"]}
    out = _run(block, email_agent.url)
    assert "WARNING: synthetic one\nWARNING: synthetic two\n" in out and "synthetic-id" in out
    assert "FAILED" not in out


@pytest.mark.parametrize("status, body, shown", [
    (200, {"success": False, "drafts": [], "error": ERROR}, ("HTTP 200", ERROR)),
    (500, {"detail": ERROR}, ("HTTP 500", ERROR)),
    (200, b"<html>synthetic page</html>", ("HTTP 200", "synthetic page")),
    (None, None, ("curl exit 7",)),
], ids=["success-false", "500", "html", "unreachable"])
@pytest.mark.parametrize("block", DRAFT_READ_BLOCKS)
def test_a_failed_draft_read_is_not_an_empty_answer(email_agent, block, status, body, shown):
    if status is None:
        email_agent.close()
    else:
        email_agent.status, email_agent.body = status, body
    out = _run(block, email_agent.url)
    assert "FAILED" in out and all(text in out for text in shown), f"a failed read printed only {out!r}"
    assert re.search(r"unknown, not (none|empty)", out), f"a failed read reads as an answer: {out!r}"


@pytest.mark.parametrize("block", DRAFT_READ_BLOCKS)
def test_a_successful_draft_read_prints_the_payload(email_agent, block):
    email_agent.body = {"success": True, "drafts": [{"subject": "synthetic payload"}], "body": "synthetic payload"}
    out = _run(block, email_agent.url)
    assert "synthetic payload" in out and "FAILED" not in out
    assert [r[:2] for r in email_agent.requests] == [("GET", _route(block))]


def test_email_draft_says_how_to_look_at_a_draft_and_that_the_list_is_short():
    """GET /drafts asks Gmail for 10 drafts (proxy_client.py list_drafts), so a new one can be missing from it."""
    text = " ".join((SKILLS_DIR / "email-draft" / "SKILL.md").read_text().split())
    assert "List all drafts" not in text
    assert re.search(r"at most 10 drafts[^.]*not proof", text), "does not say that the list can leave a draft out"
    assert re.search(r"`WARNING`[^.]*tell the user", text), "does not say to relay a warning"
    assert re.search(r"`draft_id`[^.]*from the answer", text), "does not say an update can change the draft's id"


BULK = {"success": True, "success_count": 1, "error_count": 1, "error": None, "results": [
    {"email_id": "id-done", "success": True, "error": None},
    {"email_id": "id-refused", "success": False, "error": "archive: " + ERROR},
]}


@pytest.mark.parametrize("body", [
    BULK,
    {**BULK, "error_count": 0},
    {**BULK, "results": [{"email_id": "id-refused", "success": False, "error": "archive: " + ERROR}]},
], ids=["one-of-two", "miscounted", "all"])
def test_bulk_actions_names_each_email_that_failed(email_agent, body):
    """email_server.py bulk_actions answers 200 with a top-level success true even when every email failed."""
    [block] = [p.values[0] for p in WRITE_BLOCKS if "/bulk-actions" in p.id]
    email_agent.body = body
    out = _run(block, email_agent.url)
    assert "BULK-ACTIONS INCOMPLETE (HTTP 200)" in out, f"a partly failed batch printed only {out!r}"
    assert f"FAILED id-refused: archive: {ERROR}" in out and "FAILED id-done" not in out
    assert ("done id-done" in out) == (len(body["results"]) == 2)


def test_triage_reports_only_what_the_commands_confirmed():
    text = (SKILLS_DIR / "email-triage" / "SKILL.md").read_text()
    step = " ".join(_section(text, "Step 7: Report Results").split())
    assert re.search(r"Count an email as done only when[^.]*printed", step), "Step 7 may count a write that failed"
    for marker in ("`FAILED`", "`INCOMPLETE`", "`UNKNOWN`"):
        assert marker in step, f"Step 7 does not say what to do with {marker}"
    assert "unchanged here" not in text, "still says the write commands are unchecked"


# /batch-summarize prints each result whole, `degraded` included.
DEGRADABLE_BLOCKS = [p for p in READ_BLOCKS if re.search("-(summarize|ask-about)$", p.id) and "batch" not in p.id]


@pytest.mark.parametrize("block", DEGRADABLE_BLOCKS)
def test_a_degraded_answer_is_marked(email_agent, block):
    """`degraded` is true for an answer cut off or salvaged from the model's reasoning trace."""
    outputs = {}
    for degraded in (True, False):
        email_agent.body = {"success": True, "answer": "synthetic payload", "degraded": degraded, "error": None}
        outputs[degraded] = _run(block, email_agent.url)
        assert "synthetic payload" in outputs[degraded]
    assert re.match("DEGRADED (SUMMARY|ANSWER)\n", outputs[True]) and "DEGRADED" not in outputs[False]


@pytest.mark.parametrize("skill", ["email-ask", "email-triage"])
def test_read_skills_say_to_relay_the_degraded_mark(skill):
    text = " ".join((SKILLS_DIR / skill / "SKILL.md").read_text().split())
    assert re.search(r"`DEGRADED (SUMMARY|ANSWER)`[^.]*say so", text), "does not say what the DEGRADED line means"


# ── 7. An apostrophe in a value does not end the command's quote (#57 finding 3) ──


APOSTROPHE = ("The body is between single quotes, so write an apostrophe in any value as `\\u0027`: a plain one "
              "ends the quote, and the rest of the text becomes shell words.")
# Values the agent gives out itself. Any other key can hold ordinary text.
ID_KEYS = {"email_id", "message_id", "message_ids"}
FREE_TEXT = {
    "email-ask": "keyword",
    "email-draft": "Email body here",
    "email-label": "LABEL_NAME_HERE",
    "email-triage": "Is there a specific action requested or deadline mentioned?",
}


def _blocks_with_free_text(text: str) -> list[str]:
    bodies = [(b, re.search(r"-d '([^']*)'", b)) for b in _bash_blocks(text) if "curl" in b]
    return [b for b, m in bodies if m and set(json.loads(m[1])) - ID_KEYS]


@pytest.mark.parametrize("skill_path", EMAIL_SKILLS, ids=_ids)
def test_a_skill_that_quotes_free_text_says_how_to_write_an_apostrophe(skill_path):
    text = skill_path.read_text()
    blocks = _blocks_with_free_text(text)
    assert bool(blocks) == (skill_path.parent.name in FREE_TEXT)
    if blocks:
        after_the_first = text[text.index(blocks[0]) + len(blocks[0]):].split("```bash")[0]
        assert APOSTROPHE in " ".join(after_the_first.split()), "the rule is not beside the first such command"


@pytest.mark.parametrize("skill", FREE_TEXT)
def test_the_escaped_apostrophe_arrives_and_a_plain_one_does_not(email_agent, skill):
    block = next(b for b in _bash_blocks((SKILLS_DIR / skill / "SKILL.md").read_text()) if FREE_TEXT[skill] in b)
    for written, arrives in (("Rock\\u0027n\\u0027roll", "Rock'n'roll"), ("Rock'n'roll", "Rocknroll")):
        _run(block.replace(FREE_TEXT[skill], written), email_agent.url)
        assert arrives in email_agent.requests.pop()[2].values()
