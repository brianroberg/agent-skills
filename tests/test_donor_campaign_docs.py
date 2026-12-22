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
    section = _campaigns()
    for referrer in ("history entry", "pledge period", "task", "gift split"):
        assert referrer in section, f"does not name {referrer} as blocking a campaign delete"
