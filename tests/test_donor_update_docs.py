"""Doc-parity pins for the donor update routes (agent-skills#45).

Every update verb is PATCH, with PUT a deprecated alias of the same handler (sr-assistant#19;
each ``@router.put(..., deprecated=True)`` sits on the PATCH function at sr-assistant ca0b7c1).
These tests read the SKILL.md files only; they make no network calls.
"""

import re

import pytest

from tests.api_specs import EXCLUDED_ENDPOINTS
from tests.conftest import SKILLS_DIR
from tests.conftest import section as _section
from tests.test_api_coverage import _endpoint_referenced

DEPRECATED = sorted(e for e, why in EXCLUDED_ENDPOINTS.items() if why.startswith("Deprecated alias"))
# Routes the agent key can call and no skill may write out: the reason is in EXCLUDED_ENDPOINTS.
LEFT_TO_BRIAN = ["DELETE /api/v1/pledge-history/{period_id}"]

# schemas/history.py HistoryUpdate and schemas/task.py TaskUpdate, less confidential_notes (stripped
# for agent keys); and the keys each refuses an explicit null for.
HISTORY_KEYS = {"history_date", "history_type_id", "history_result_id", "description", "notes", "is_thank",
                "is_challenge", "campaign_id", "contact_ids"}
HISTORY_NOT_NULL = {"history_date", "history_type_id", "is_thank", "is_challenge"}
TASK_KEYS = {"task_type_id", "description", "task_date", "task_time", "notes", "status", "is_thank",
             "campaign_id", "contact_ids"}
TASK_NOT_NULL = {"task_type_id", "description", "task_date", "status", "is_thank"}


def _skill(name: str) -> str:
    return (SKILLS_DIR / name / "SKILL.md").read_text()


def _norm(text: str) -> str:
    return " ".join(text.split())


def test_there_are_deprecated_routes_to_check():
    """An empty parametrize list is a skip, not a failure."""
    assert DEPRECATED
    assert set(LEFT_TO_BRIAN) <= set(EXCLUDED_ENDPOINTS)


@pytest.mark.parametrize("endpoint", DEPRECATED + LEFT_TO_BRIAN)
def test_no_skill_writes_out_a_route_it_must_not_use(endpoint, all_skill_paths):
    users = [p.parent.name for p in all_skill_paths if _endpoint_referenced(endpoint, p.read_text())]
    assert not users, f"{users} document {endpoint}: {EXCLUDED_ENDPOINTS[endpoint]}"


@pytest.mark.parametrize("skill, heading", [("donor-log", "Correcting an Entry"), ("donor-tasks", "Updating Tasks")])
def test_history_and_task_updates_say_contact_ids_replaces_the_list(skill, heading):
    """update_history and update_task delete every contact link before adding the ones sent."""
    section = _norm(_section(_skill(skill), heading))
    assert re.search(r"`contact_ids`[^.]*\breplaces\b", section), "does not say contact_ids replaces the whole list"
    assert re.search(r"(?i)unknown key[^.]*200", section), "does not say an unknown key is dropped with a 200"


@pytest.mark.parametrize(
    "skill, heading, keys, not_null",
    [("donor-log", "Correcting an Entry", HISTORY_KEYS, HISTORY_NOT_NULL),
     ("donor-tasks", "Updating Tasks", TASK_KEYS, TASK_NOT_NULL)],
)
def test_history_and_task_updates_list_their_keys_and_the_ones_that_refuse_null(skill, heading, keys, not_null):
    section = _norm(_section(_skill(skill), heading))
    listed = re.search(r"Send only the keys you change: ([^.]*)\.", section)
    assert listed and set(re.findall(r"`(\w+)`", listed[1])) == keys
    refused = re.search(r"A null ([^.]*) is a 422", section)
    assert refused and set(re.findall(r"`(\w+)`", refused[1])) == not_null


def test_contact_update_says_what_the_wrapper_sends():
    section = _norm(_section(_skill("donor-contact-manage"), "Update a Contact's own fields"))
    assert "donor-update-contact.sh" in section
    assert re.search(r"wrapper still sends `PUT`[^.]*deprecated alias", section), (
        "says PATCH without saying the wrapper sends the deprecated PUT alias"
    )


def test_gift_update_names_its_keys_and_guards_synced_gifts():
    """GiftUpdate takes gift_date, amount, memo and payment_method. sr-assistant#170
    (comment of 2026-12-03, item 3): an edited synced gift is skipped by the next sync as already imported, so the real values stay lost."""
    section = _norm(_section(_skill("donor-gifts"), "Updating Gifts"))
    for key in ("gift_date", "amount", "memo", "payment_method"):
        assert f"`{key}`" in section or f'"{key}"' in section, f"does not name {key}"
    assert re.search(r"(?i)do not change (?:either|those two) on a synced gift", section) and "`external_gift_code`" in section
    assert "sr-assistant#170" in section
