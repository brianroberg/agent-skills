"""Doc-parity pins for the test-then-commit rule (docs/engineering-practices.md, section 3).

On Brian's MacBook a PreToolUse hook on Bash refuses a command in which a git commit
follows pytest and anything but ``&&`` joins the two. An agent that only knows "run the
suite before every commit" writes a form the hook refuses and learns the rule from the
refusal. These tests keep the rule's exact shape in the text every session loads, so
the first attempt is the accepted one.

One table of example commands is used twice: each documented example must appear in the
practices file verbatim, and, where the hook is installed, the hook itself must give
the verdict the table records. The second check cannot run in CI (the hook is a file in
Brian's home directory, not in this repo); it is skipped where the hook is absent.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.conftest import REPO_ROOT, SKILLS_DIR

PRACTICES = REPO_ROOT / "docs" / "engineering-practices.md"
REVIEW_LOOP = SKILLS_DIR / "review-loop" / "SKILL.md"
HOOK = Path.home() / ".claude" / "hooks" / "deny-pytest-and-commit.sh"
HOOK_PATH_AS_DOCUMENTED = "~/.claude/hooks/deny-pytest-and-commit.sh"

ACCEPTED, REFUSED = "accepted", "refused"

# (command, the hook's verdict, whether the practices file shows this command verbatim)
CASES = [
    # The accepted forms.
    ('uv run pytest -q && git commit …', ACCEPTED, True),
    ('uv run pytest -q > out.txt 2>&1 && git commit -m "…"', ACCEPTED, True),
    ('uv run pytest -q && uv run ruff check . && git commit -m "…"', ACCEPTED, True),
    ('git add -A && uv run pytest -q -m "not network" && git commit -m "…"', ACCEPTED, False),
    ('uv run ruff check . && uv run pytest -q && git commit -m "…"', ACCEPTED, False),
    # Refused: something other than && between pytest and the commit.
    ('uv run pytest -q | tail -1 && git commit -m "…"', REFUSED, True),
    ('uv run pytest -q; git commit -m "…"', REFUSED, True),
    ('uv run pytest -q > out.txt 2>&1; tail -1 out.txt && git commit -m "…"', REFUSED, True),
    ('uv run pytest -q || true && git commit -m "…"', REFUSED, False),
    ('uv run pytest -q & git commit -m "…"', REFUSED, False),
    ('uv run pytest -q\ngit commit -m "…"', REFUSED, False),
    ('uv run pytest -q && \\\n  git commit -m "…"', REFUSED, False),
    ('uv run pytest -q && uv run ruff check . | tail -3 && git commit -m "…"', REFUSED, True),
    # Refused although nothing is wrong: the hook reads the text, not the shell grammar.
    ("uv run pytest -q -k 'a|b' && git commit -m \"…\"", REFUSED, True),
    ("grep -n 'pytest|git commit' docs/engineering-practices.md", REFUSED, False),
    ("cat > notes.md <<'EOF'\nuv run pytest -q\ngit commit -m \"…\"\nEOF", REFUSED, False),
    ("echo 'run pytest, then git commit' > notes.md", ACCEPTED, False),
    # Not this hook's business: it looks only at a commit that follows pytest.
    ('git commit -m "…" && uv run pytest -q', ACCEPTED, False),
    ("uv run pytest -q | tail -1", ACCEPTED, False),
]


def _section_3() -> str:
    text = PRACTICES.read_text()
    m = re.search(r"^## 3\. .*?(?=^## 4\. )", text, re.S | re.M)
    assert m, "section 3 of the practices file was not found"
    return m.group(0)


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


@pytest.mark.parametrize("command", [c for c, _, shown in CASES if shown])
def test_section_3_shows_the_example_verbatim(command):
    assert f"`{command}`" in _section_3()


def test_section_3_names_the_hook_and_where_it_runs():
    s = _flat(_section_3())
    assert HOOK_PATH_AS_DOCUMENTED in s
    assert "Brian's MacBook" in s
    assert "PreToolUse" in s


def test_section_3_states_the_one_allowed_joiner_and_what_is_refused():
    s = _flat(_section_3())
    assert "from the first `pytest` in the command to the first `git … commit` after it" in s
    assert "`&&`" in s
    for refused in ("a pipe", "`;`", "`||`", "a lone `&`", "a line break"):
        assert refused in s, refused
    assert "redirection" in s


def test_section_3_says_the_hook_reads_text_not_shell_grammar():
    s = _flat(_section_3())
    assert "reads the command as text" in s
    assert "inside quotes" in s
    assert "heredoc" in s


def test_section_3_gives_the_two_ways_out():
    s = _flat(_section_3())
    assert "read `out.txt`" in s
    assert "in a separate call" in s


def test_section_3_says_the_rule_holds_where_the_hook_is_absent():
    s = _flat(_section_3())
    assert "The rule holds on every machine; the hook is on that one." in s


def test_review_loop_points_at_the_exact_form():
    s = _flat(REVIEW_LOOP.read_text())
    assert '`uv run pytest -q > out.txt 2>&1 && git commit -m "…"`' in s
    assert "a line break" in s
    assert "`docs/engineering-practices.md` §3" in s


def _hook_verdict(command: str) -> str:
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}})
    proc = subprocess.run(["/bin/bash", str(HOOK)], input=payload, capture_output=True,
                          text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    if not proc.stdout.strip():
        return ACCEPTED
    decision = json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecision"]
    return REFUSED if decision == "deny" else ACCEPTED


@pytest.mark.skipif(not HOOK.exists(), reason="the commit-gate hook is not installed on this machine")
@pytest.mark.parametrize("command,verdict", [(c, v) for c, v, _ in CASES])
def test_the_installed_hook_gives_the_documented_verdict(command, verdict):
    assert _hook_verdict(command) == verdict
