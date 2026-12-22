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


def test_personal_contact_filter_is_not_offered_as_last_called():
    """contact_summaries.py reads last_personal_contact_date: call, letter or visit types."""
    section = _doc("donor-gifts", "Many Contacts at Once")
    assert "haven't I called" not in section
    assert re.search(r"`last_contact_before` reads `last_personal_contact_date`", section)
    assert re.search(r"for calls, read `activity\.last_call_date`", section)
    assert re.search(r"request of its own with `never_given=true`", section), "the two filters together match nothing"


def test_gift_list_says_it_is_a_page():
    """api/gifts.py: limit defaults to 100, at most 500."""
    section = _doc("donor-gifts", "List Gifts")
    assert "Returns all gifts" not in section and re.search(r"newest 100", section)


def test_pledge_totals_as_of_is_not_a_past_days_support():
    """api/pledges.py filters today's rows on end_date only; pledge_reports.py sums every row that
    is not completed, so pending and outstanding pledges are in the total."""
    section = _doc("donor-sync", "Pledge Totals")
    assert "gives the figures for another day" not in section
    assert re.search(r"for a past day `active_monthly_equivalent` is not the support that was in force then", section)
    assert re.search(r"amount, frequency and `awaiting_first_gift_since` as they are now", section)
    assert re.search(r"includes pledges not yet started \(`pending`\) and pledges with no gift yet \(`outstanding`\)", section)
    report = _doc("donor-sync", "Fulfillment Report")
    assert re.search(r"`as_of` too, with the limits given under \*Pledge Totals\*", report)


def test_fulfillment_names_the_group_keys():
    """pledge_reports.py, schemas/pledge_reports.py: groups is a list, each entry with a key."""
    section = _doc("donor-sync", "Fulfillment Report")
    for key in ("61+", "31-60", "1-30", "no_gifts", "not_yet_due", "pending"):
        assert f"`{key}`" in section, f"does not name the {key} group"
    assert re.search(r"`groups` list", section)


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
