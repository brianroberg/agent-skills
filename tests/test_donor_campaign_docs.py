"""Doc-parity pins for campaign attribution, targets and goals in ``donor-gifts`` (agent-skills#45, #52).

services/gift_campaign_link.py, api/campaigns.py and schemas/campaign.py at sr-assistant
ca0b7c1. These tests read the SKILL.md only; they make no network calls.
"""

import json
import re

from tests.conftest import SKILLS_DIR
from tests.conftest import section as _section


def _campaigns() -> str:
    return " ".join(_section((SKILLS_DIR / "donor-gifts" / "SKILL.md").read_text(), "Campaigns").split())


def test_no_claim_that_a_gift_cannot_be_attributed_after_it_is_recorded():
    section = _campaigns()
    for stale in ("stays unattributed short of", "cannot be re-pointed through the API"):
        assert stale not in section, f"still says '{stale}'; PATCH /gifts/{{id}}/campaign does it"


def test_gift_link_names_both_409s():
    section = _campaigns()
    assert re.search(r"409[^.]*two or more splits", section), "does not name the two-splits refusal"
    assert re.search(r"409[^.]*pays a pledge", section), "does not name the pledge refusal"


def test_targets_body_and_limits():
    section = _campaigns()
    assert '"contact_ids"' in section and re.search(r"1 to 500", section)
    assert re.search(r"400[^.]*nothing is added", section), "does not say an unknown contact adds nothing"


def test_campaign_delete_names_every_referrer():
    """_REFERRER_HINTS: history, promises, tasks, pledge_history, gift_splits."""
    found = re.search(r"While a [^.]*refuses with 409", _campaigns())
    assert found, "no sentence saying what blocks a campaign delete"
    for referrer in ("gift split", "pledge", "pledge period", "history entry", "task"):
        assert re.search(rf"\b{referrer}(?:,| or| still)", found[0]), f"does not name {referrer} as blocking a campaign delete"


def test_a_split_carries_a_campaign_or_a_pledge_not_both():
    """gift_campaign_link.py: "A pledge's gifts are not linked to a campaign; the pledge is"."""
    section = _campaigns()
    assert "go together on one split" not in section
    assert re.search(r"do not send both", section)
    assert re.search(r"409 when linking a gift whose one split pays a pledge", section)
    assert re.search(r"`null` still unlinks", section)


# CampaignCreate at ca0b7c1 and in the live openapi.json on 2026-12-23, less `goal`, which is the
# deprecated name of monthly_goal ("kept for one release").
CAMPAIGN_KEYS = {"name", "description", "is_active", "begin_date", "end_date", "monthly_goal",
                 "special_gift_goal", "is_umbrella"}


def _campaign_bodies() -> list[dict]:
    text = _section((SKILLS_DIR / "donor-gifts" / "SKILL.md").read_text(), "Campaigns")
    found = re.findall(r"/api/v1/campaigns(?:/\{id\})?\nHeader:[^\n]*\nBody: (\{.*?\n?\})\n```", text, re.DOTALL)
    return [json.loads(body) for body in found]


def test_campaign_bodies_use_the_current_keys():
    create, update = _campaign_bodies()
    assert set(create) <= CAMPAIGN_KEYS, f"keys the create route does not take: {set(create) - CAMPAIGN_KEYS}"
    assert {"monthly_goal", "special_gift_goal", "is_umbrella"} <= set(create)
    assert set(update) <= CAMPAIGN_KEYS


def test_goal_is_described_as_the_old_name_of_monthly_goal():
    section = _campaigns()
    assert re.search(r"`goal` is the deprecated name of `monthly_goal`", section)
    assert re.search(r"do not send it", section), "does not say to stop sending goal"
    assert re.search(r"both[^.]*422 unless they agree", section)


def test_the_two_goals_are_told_apart():
    section = _campaigns()
    assert re.search(r"`monthly_goal` is new monthly support, as a monthly equivalent", section)
    assert re.search(r"`special_gift_goal` is special gifts, as a total", section)
    assert "If Brian gives one figure and it is not clear which he means, ask." in section


def test_umbrella_rule_names_the_409_and_what_overlaps():
    section = _campaigns()
    assert re.search(r"409[^.]*two umbrella campaigns would share a day", section)
    assert re.search(r"inactive one counts", section), "does not say an inactive umbrella still holds its dates"
    assert re.search(r"missing date is open on that side", section)


def test_umbrella_summary_is_not_its_page_total():
    """services/campaign_board.py counts every new pledge in the dates; campaign_summary.py, tagged rows only."""
    assert re.search(r"`/summary` counts only rows that carry the campaign, an umbrella included", _campaigns())


def test_umbrella_page_counts_only_the_special_gifts_tagged_to_it():
    """services/campaign_board.py _load_special_gifts: splits with this campaign_id, umbrella or not."""
    assert re.search(r"campaign page[^.]*whichever campaign carries them or none, but only the special gifts tagged to it",
                     _campaigns())


def test_campaign_update_names_the_keys_null_clears_and_the_ones_that_refuse_it():
    section = _campaigns()
    cleared = re.search(r"explicit null for ([^.]*) clears it", section)
    assert cleared and set(re.findall(r"`(\w+)`", cleared[1])) == {
        "description", "begin_date", "end_date", "monthly_goal", "special_gift_goal"}
    refused = re.search(r"A null ([^.]*) is a 422", section)
    assert refused and set(re.findall(r"`(\w+)`", refused[1])) == {"name", "is_active", "is_umbrella"}


def test_campaign_writes_say_an_unknown_key_is_dropped():
    """No extra="forbid" on CampaignCreate or CampaignUpdate, so a typo is a 200 that changed nothing."""
    assert re.search(r"unknown key is dropped without an error[^.]*read the campaign back", _campaigns())
