"""Doc-parity pins for the donor report and pledge-history routes (agent-skills#45).

Read from sr-assistant ca0b7c1 and the live openapi.json on 2026-12-22. These tests read the
SKILL.md files only; they make no network calls.
"""

import re

from tests.conftest import SKILLS_DIR
from tests.conftest import section as _section

# schemas/pledge_history.py PledgePeriodUpdate (extra="forbid").
PERIOD_UPDATE_KEYS = ("amount", "frequency_id", "recorded_from", "recorded_to", "campaign_id")


def _doc(skill: str, heading: str) -> str:
    return " ".join(_section((SKILLS_DIR / skill / "SKILL.md").read_text(), heading).split())


def test_giving_totals_names_its_required_key_and_what_compare_needs():
    section = _doc("donor-gifts", "Giving Totals")
    assert re.search(r"`group_by` is required", section)
    for value in ("`month`", "`year`", "`contact`"):
        assert value in section
    assert re.search(r"`compare=previous_year`[^.]*both dates", section), "does not say compare needs both dates"


def test_summaries_say_which_filters_drop_and_which_keep_the_never_contacted():
    """last_gift_before drops contacts with no gifts; last_ask_before keeps the never-asked."""
    section = _doc("donor-gifts", "Many Contacts at Once")
    assert re.search(r"`last_gift_before`[^.]*leaves? out[^.]*never given", section)
    assert re.search(r"`last_ask_before`[^.]*includes?[^.]*never", section)
    assert re.search(r"one request at a time", section), "does not keep bulk reads single-stream"


def test_period_correction_names_exactly_the_keys_the_route_takes():
    section = _doc("donor-sync", "Pledge History")
    for key in PERIOD_UPDATE_KEYS:
        assert f"`{key}`" in section, f"does not name {key}"
    assert re.search(r"(?i)any other key[^.]*422", section)
    assert re.search(r"(?i)corrects the pledge too", section), "does not say the current period carries the pledge with it"


def test_deleting_a_pledge_period_is_left_to_brian():
    """No route creates a period (sr-assistant#170)."""
    section = _doc("donor-sync", "Pledge History")
    assert re.search(r"(?i)do not delete a period", section) and "sr-assistant#170" in section
    assert re.search(r"(?i)hand it to Brian", section)
