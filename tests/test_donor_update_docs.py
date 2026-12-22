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


def _skill(name: str) -> str:
    return (SKILLS_DIR / name / "SKILL.md").read_text()


def _norm(text: str) -> str:
    return " ".join(text.split())


@pytest.mark.parametrize("endpoint", DEPRECATED)
def test_no_skill_writes_out_a_deprecated_route(endpoint, all_skill_paths):
    users = [p.parent.name for p in all_skill_paths if _endpoint_referenced(endpoint, p.read_text())]
    assert not users, f"{users} document {endpoint}: {EXCLUDED_ENDPOINTS[endpoint]}"


@pytest.mark.parametrize("skill, heading", [("donor-log", "Correcting an Entry"), ("donor-tasks", "Updating Tasks")])
def test_history_and_task_updates_say_contact_ids_replaces_the_list(skill, heading):
    """update_history and update_task delete every contact link before adding the ones sent."""
    section = _norm(_section(_skill(skill), heading))
    assert re.search(r"`contact_ids`[^.]*\breplaces\b", section), "does not say contact_ids replaces the whole list"
    assert re.search(r"(?i)unknown key[^.]*200", section), "does not say an unknown key is dropped with a 200"


def test_contact_update_says_what_the_wrapper_sends():
    section = _norm(_section(_skill("donor-contact-manage"), "Update a Contact's own fields"))
    assert "donor-update-contact.sh" in section
    assert re.search(r"wrapper still sends `PUT`[^.]*deprecated alias", section), (
        "says PATCH without saying the wrapper sends the deprecated PUT alias"
    )


def test_gift_update_names_its_keys_and_guards_synced_gifts():
    """GiftUpdate takes gift_date, amount, memo and payment_method. sr-assistant#170: an edited
    synced gift is skipped by the next sync as already imported, so the real values stay lost."""
    section = _norm(_section(_skill("donor-gifts"), "Updating Gifts"))
    for key in ("gift_date", "amount", "memo", "payment_method"):
        assert f"`{key}`" in section or f'"{key}"' in section, f"does not name {key}"
    assert re.search(r"(?i)do not change (?:either|those two) on a synced gift", section) and "`external_gift_code`" in section
    assert "sr-assistant#170" in section
