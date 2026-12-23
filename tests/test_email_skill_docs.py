"""Doc-parity tests for the ``email-*`` skills (agent-skills #11).

The email agent's ``MessageSummary`` carries the sender as ``from_addr`` and
``from_name``; there is no ``from`` field (live ``/openapi.json``, 2026-09-09).
Its read routes (``/search``, ``/summarize``, ``/ask-about``,
``/batch-summarize``) signal failure two ways -- a non-200 status from FastAPI
(405, 422) or an HTTP 200 whose body has ``"success": false`` -- and both look
like "nothing found" to a reader that pipes ``curl`` straight into ``jq``.
These tests pin the skill text to those facts, and run each documented read
against a local stub (section 4). They make no calls beyond 127.0.0.1.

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
    """A local stand-in for the email agent that gives every request one set answer."""

    def __init__(self):
        self.status, self.body, self.keys = 200, {}, []
        agent = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                agent.keys.append(self.headers.get_all("X-API-Key"))
                body = agent.body if isinstance(agent.body, bytes) else json.dumps(agent.body).encode()
                self.send_response(agent.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            do_GET = do_POST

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


def _run(block: str, url: str, **env: str) -> str:
    # The environment is built from scratch, so no real token can reach the stub.
    done = subprocess.run(["bash", "-c", block], env={"PATH": os.environ["PATH"], "EMAIL_AGENT_URL": url, **env},
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    return done.stdout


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
