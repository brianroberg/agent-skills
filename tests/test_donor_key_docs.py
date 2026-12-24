"""The donor skills say how to send the API key without putting it on a command line (#56).

The donor app takes its key in an ``X-API-Key`` header. Most donor requests are written as a
route, so the assistant composes the ``curl`` command itself and only the text can tell it
how. Each ``donor-*`` skill carries the same note, pinned here, and its command is run
against a local stand-in with a made-up key. No call leaves 127.0.0.1.
``tests/test_agent_token_docs.py`` refuses ``-H "X-API-Key...`` in every skill.
"""

import json
import re

import pytest

from tests.conftest import SKILLS_DIR
from tests.conftest import section as _section
from tests.test_email_skill_docs import APOSTROPHE, BRIEFING, DONOR_APP, _bash_blocks, _complete, _EmailAgent, _run

DONOR_SKILLS = sorted(SKILLS_DIR.glob("donor-*/SKILL.md"))
IDIOM = """printf '%s' "${DONOR_API_KEY:+X-API-Key: $DONOR_API_KEY}" | curl -H @- """
STATUS = r"--max-time 60 -w '%{stderr}HTTP %{http_code}\n'"
POINTER = "Header: X-API-Key, on standard input (see *Sending the key*)"

NOTE = f"""
The donor app's key is in the environment variable `DONOR_API_KEY`. Hand it to `curl` on
standard input (`-H @-`), so that it is not on a command line, where a process list shows it:

```bash
{IDIOM}-sS {STATUS} "{DONOR_APP}/api/v1/contacts?search=NAME_HERE"
```

Start each request below that you send with `curl` this way, and change the rest. When the
variable is unset or empty, no key is sent and the app refuses the call. Standard input
carries the header, so give a JSON body as `-H 'Content-Type: application/json' -d '...'` (or
`-d @FILE`, not `-d @-`); the app refuses a body without that content type. The body is
between single quotes, so write an apostrophe in any value of the body as `\\u0027`: a
plain one ends the quote, and the rest of the text becomes shell words. Do not add `-v`,
`--trace` or `set -x`:
each one prints the key.

The JSON answer is on standard output and the status, `HTTP <code>`, on standard error. Only
a 2xx is done. After a 5xx or no answer (`HTTP 000`) a change may have gone through, so
read the record back before sending anything again.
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


@pytest.mark.parametrize("skill_path", DONOR_SKILLS, ids=_ids)
def test_every_donor_curl_that_needs_a_key_uses_the_idiom(skill_path):
    """/openapi.json is public: donor-contact-manage reads it without a key."""
    calls = [line for b in _bash_blocks(skill_path.read_text()) for line in b.splitlines()
             if re.search(r"\bcurl\b", line) and "/openapi.json" not in line]
    assert calls and all(line.startswith(IDIOM) for line in calls), calls


@pytest.mark.parametrize("skill_path", [*DONOR_SKILLS, BRIEFING], ids=_ids)
def test_no_skill_sends_the_reader_to_tools_md_for_the_key(skill_path):
    assert not re.search(r"(?i)credentials (are )?in `/workspace/TOOLS.md`", skill_path.read_text())


def test_the_briefing_lists_the_key_among_its_variables():
    assert "\n- `DONOR_API_KEY` - " in _section(BRIEFING.read_text(), "Prerequisites")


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


def _send(donor_app, options: str = ""):
    return _complete(f"{_the_command()} {options}".replace(DONOR_APP, donor_app.url), donor_app.url)


def test_the_note_says_how_to_write_an_apostrophe_and_it_arrives(donor_app):
    assert APOSTROPHE.replace("in any value as", "in any value of the body as") in " ".join(NOTE.split())
    _send(donor_app, """-H 'Content-Type: application/json' -d '{"last_name": "O\\u0027Example"}'""")
    assert [sent for _, _, sent in donor_app.requests] == [{"last_name": "O'Example"}]


def test_a_plain_apostrophe_works_in_the_web_address(donor_app):
    """The address is between double quotes, so the note's rule is for the body alone."""
    command = _the_command().replace(DONOR_APP, donor_app.url).replace("NAME_HERE", "O'Example")
    _run(command, donor_app.url)
    assert [path for _, path, _ in donor_app.requests] == ["/api/v1/contacts?search=O'Example"]


def test_the_status_is_on_stderr_and_the_json_stays_clean(donor_app):
    donor_app.body = [{"id": 1}]
    done = _send(donor_app)
    assert json.loads(done.stdout) == [{"id": 1}]
    assert done.stderr == "HTTP 200\n"


def test_a_delete_that_worked_and_one_that_failed_look_different(donor_app):
    donor_app.body = b""
    shown = {}
    for status in (204, 502):
        donor_app.status = status
        shown[status] = _send(donor_app, "-X DELETE").stderr
    assert shown == {204: "HTTP 204\n", 502: "HTTP 502\n"}


def test_a_request_without_an_answer_shows_http_000(donor_app):
    donor_app.drops_the_answer = True
    done = _send(donor_app, "-X DELETE")
    assert "HTTP 000\n" in done.stderr and len(donor_app.requests) == 1


def test_the_note_says_what_the_status_means_and_to_read_back():
    text = " ".join(NOTE.split())
    assert "Only a 2xx is done." in text
    assert re.search(r"After a 5xx or no answer \(`HTTP 000`\)[^.]*may have gone through[^.]*"
                     r"read the record back before sending anything again", text)


@pytest.mark.parametrize("heading", ["Trigger a Sync", "Pull Addresses from DonorHub"])
def test_a_donorhub_import_gets_more_time_than_the_note_gives(heading):
    """Both imports run inside the request, so the note's limit would cut a long one off."""
    text = " ".join(_section((SKILLS_DIR / "donor-sync" / "SKILL.md").read_text(), heading).split())
    assert re.search(r"--max-time (\d+)", _the_command())[1] == "60"
    assert re.search(r"raise the 60 s `--max-time` of \*Sending the key\* to 570[^.]*`timeout: 600000`", text)


def test_readme_names_the_key_variable_and_the_idiom(readme_content):
    assert "| `DONOR_API_KEY` |" in readme_content
    assert IDIOM in readme_content
    assert "key from `/workspace/TOOLS.md`" not in readme_content
