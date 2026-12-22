"""Doc-parity pins for campaign attribution and targets in ``donor-gifts`` (agent-skills#45).

services/gift_campaign_link.py, api/campaigns.py and schemas/campaign.py at sr-assistant
ca0b7c1. These tests read the SKILL.md only; they make no network calls.
"""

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
