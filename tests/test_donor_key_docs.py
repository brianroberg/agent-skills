"""The donor skills say how to send the API key without putting it on a command line (#56).

The donor app takes its key in an ``X-API-Key`` header. Most donor requests are written as a
route, so the assistant composes the ``curl`` command itself and only the text can tell it
how. Each ``donor-*`` skill carries the same note, pinned here, and its command is run
against a local stand-in with a made-up key. No call leaves 127.0.0.1.
``tests/test_agent_token_docs.py`` refuses ``-H "X-API-Key...`` in every skill.
"""

import re

import pytest

from tests.conftest import SKILLS_DIR
from tests.conftest import section as _section
from tests.test_email_skill_docs import DONOR_APP, _bash_blocks, _EmailAgent, _run

DONOR_SKILLS = sorted(SKILLS_DIR.glob("donor-*/SKILL.md"))
IDIOM = """printf '%s' "${DONOR_API_KEY:+X-API-Key: $DONOR_API_KEY}" | curl -H @- """
POINTER = "Header: X-API-Key, on standard input (see *Sending the key*)"

NOTE = f"""
The donor app's key is in the environment variable `DONOR_API_KEY`. Hand it to `curl` on
standard input (`-H @-`), so that it is not on a command line, where a process list shows it:

```bash
{IDIOM}-sS "{DONOR_APP}/api/v1/contacts?search=NAME_HERE"
```

Start each request below that you send with `curl` this way, and change the rest. When the
variable is unset or empty, no key is sent and the app refuses the call. Standard input
carries the header, so give a JSON body as `-H 'Content-Type: application/json' -d '...'` (or
`-d @FILE`, not `-d @-`); the app refuses a body without that content type. Do not add `-v`,
`--trace` or `set -x`: each one prints the key.
"""

_ids = lambda p: p.parent.name


@pytest.fixture
def donor_app():
    app = _EmailAgent()
    app.body = []
    yield app
    app.close()


def test_the_six_donor_skills_are_covered():
    assert [p.parent.name for p in DONOR_SKILLS] == [
        "donor-ask", "donor-contact-manage", "donor-gifts", "donor-log", "donor-sync", "donor-tasks"]


@pytest.mark.parametrize("skill_path", DONOR_SKILLS, ids=_ids)
def test_skill_says_how_to_send_the_key(skill_path):
    text = skill_path.read_text()
    assert _section(text, "Sending the key").strip() == NOTE.strip()
    assert text.index("## Sending the key") < text.index(POINTER), "the note comes after the first request"


@pytest.mark.parametrize("skill_path", DONOR_SKILLS, ids=_ids)
def test_every_documented_request_points_at_the_note(skill_path):
    """A line that writes the header out as `X-API-Key: <value>` is the form that ends up in `-H "..."`."""
    text = skill_path.read_text()
    headers = [line.strip() for line in text.splitlines() if re.match(r"\s*Header:", line)]
    assert headers and set(headers) == {POINTER}
    assert re.findall(r"X-API-Key:.*", text) == re.findall(r"X-API-Key: \$DONOR_API_KEY\}.*", text)
    assert "credentials in `/workspace/TOOLS.md`" not in text, "sends the reader to TOOLS.md for the key"


@pytest.mark.parametrize("skill_path", DONOR_SKILLS, ids=_ids)
def test_every_donor_curl_that_needs_a_key_uses_the_idiom(skill_path):
    """/openapi.json is public: donor-contact-manage reads it without a key."""
    calls = [line for b in _bash_blocks(skill_path.read_text()) for line in b.splitlines()
             if re.search(r"\bcurl\b", line) and "/openapi.json" not in line]
    assert calls and all(line.startswith(IDIOM) for line in calls), calls


def _the_command() -> str:
    """The note's command; each skill's copy is held equal to it above."""
    [block] = _bash_blocks(NOTE)
    return block.strip()


@pytest.mark.parametrize("env, sent", [({"DONOR_API_KEY": "synthetic-key"}, ["synthetic-key"]),
                                       ({"DONOR_API_KEY": ""}, None), ({}, None)], ids=["set", "empty", "absent"])
def test_the_command_sends_the_key_only_when_there_is_one(donor_app, env, sent):
    _run(_the_command().replace(DONOR_APP, donor_app.url), donor_app.url, **env)
    assert donor_app.keys == [sent]


def test_the_command_takes_a_json_body_beside_the_key(donor_app):
    """The body goes the way the note writes it: `...-d '...'`, with the note's own options before it."""
    options = re.search(r"JSON body as\s+`([^`]*-d) '\.\.\.'`", NOTE)[1]
    command = _the_command().replace(DONOR_APP, donor_app.url) + f""" -X POST {options} '{{"note": "synthetic"}}'"""
    _run(command, donor_app.url, DONOR_API_KEY="synthetic-key")
    assert donor_app.keys == [["synthetic-key"]]
    assert [sent for _, _, sent in donor_app.requests] == [{"note": "synthetic"}]


def test_readme_names_the_key_variable_and_the_idiom(readme_content):
    assert "| `DONOR_API_KEY` |" in readme_content
    assert IDIOM in readme_content
    assert "key from `/workspace/TOOLS.md`" not in readme_content
