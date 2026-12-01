"""Doc-parity pins for ``skills/donor-sync/SKILL.md``.

- The write rule proposed for ``donor-contact-manage`` in agent-skills PR #15: send a write
  when Brian asked for that specific change, and if the permission check refuses it, do
  not retry it another way. Write out the exact request and hand it to Brian. The sync
  trigger is the case on record: the assistant's ``POST /api/v1/sync/trigger`` was
  refused by its own permission rules on 2026-09-22 (sr-assistant#67).
- ``POST /api/v1/export/mailing-list`` is human-only: ``require_human_read`` in
  sr-assistant ``api/export.py`` returns 403 "Human access required" to agent keys, and
  sr-assistant#51 records the 403 against the assistant's key.

These tests read the SKILL.md only; they make no network calls.
"""

import re

from tests.conftest import SKILLS_DIR
from tests.conftest import section as _section

SKILL = SKILLS_DIR / "donor-sync" / "SKILL.md"


def _text() -> str:
    return SKILL.read_text()



def _norm(text: str) -> str:
    return " ".join(text.split())


def test_write_rule_is_stated():
    section = _norm(_section(_text(), "Writes and the permission check"))
    assert "Send the write when Brian asked for that specific change" in section, "the write rule is missing"
    assert re.search(
        r"If the permission check refuses a write, do not retry it another way\**\s*\([^)]*\)\. "
        r"Write out the exact request\W+route, ids and body\W+and hand it to Brian",
        section,
    ), "does not say to write out a refused request and hand it to Brian, rather than work around it"


def test_sync_trigger_carries_the_refusal_on_record():
    section = _norm(_section(_text(), "Trigger a Sync"))
    assert "sr-assistant#67" in section, "the sync trigger section does not cite the 2026-09-22 refusal"
    assert "not by the API" in section, "does not say the refusal came from the permission rules, not the API"
    assert "Writes and the permission check" in section, "does not point at the write rule"
    assert re.search(r"(?i)ask Brian to run the sync", section), "does not hand a refused trigger to Brian"
    assert re.search(r"(?i)Sync Now", section), "does not name the web page's Sync Now button"


def test_mailing_list_export_is_human_only():
    text = _text()
    section = _norm(_section(text, "Mailing List"))
    assert "403" in section and "Human access required" in section, (
        "does not say the export returns 403 'Human access required' to the agent key"
    )
    assert re.search(r"(?i)do not retry it another way", section) and re.search(r"(?i)ask Brian to run the export", section), (
        "does not say to hand the export to Brian rather than work around the 403"
    )
    assert "human key only" in _section(text, "API Reference"), "the API Reference does not mark the export human-only"


# sr-assistant api/sync.py at b9d1f13: trigger_sync and trigger_address_sync are plain `def`
# routes that run the import inside the request and return its counts -- no background task.
def test_sync_triggers_are_not_described_as_asynchronous():
    text = _norm(_text())
    assert "asynchronously" not in text and "job status" not in text, (
        "describes the sync trigger as returning a job status for an asynchronous import"
    )
    for heading in ("Trigger a Sync", "Pull Addresses from DonorHub"):
        assert "inside the request" in _norm(_section(_text(), heading)), f"'{heading}' does not say the import runs inside the request"


# sr-assistant#46 (live 2026-09-24) added the contact address routes that donor-contact-manage documents;
# services/donorhub/sync.py sync_addresses creates an address only when the contact has no primary one.
SUBRESOURCE_HEADING = "Addresses, emails and phones (sub-resource routes)"


def test_address_pull_points_at_the_subresource_routes():
    section = _norm(_section(_text(), "Pull Addresses from DonorHub"))
    for stale in ("only address-related route", "cannot be created or edited", "cannot be corrected from here"):
        assert stale not in section, f"still says '{stale}'; sr-assistant#46 added address write routes"
    assert "donor-contact-manage" in section and SUBRESOURCE_HEADING in section, (
        "does not point at donor-contact-manage's address routes for corrections"
    )
    assert f"### {SUBRESOURCE_HEADING}" in (SKILLS_DIR / "donor-contact-manage" / "SKILL.md").read_text(), (
        "points at a donor-contact-manage section that does not exist"
    )
    assert re.search(r"only \*?creates\*? an address for a contact with no primary address", section), (
        "does not say the pull creates an address only when the contact has no primary one"
    )


# sr-assistant api/sync.py at b9d1f13: get_pending_items names the only three item types src/ writes.
PENDING_TYPES = ("error_skipped_donation", "unmatched_donor", "address_conflict")


def test_pending_item_types_are_the_ones_the_sync_writes():
    section = _norm(_section(_text(), "Pending Sync Items"))
    for kind in PENDING_TYPES:
        assert f"`{kind}`" in section, f"does not name the {kind} item type"
    for invented in ("duplicate contacts", "unmatched gifts"):
        assert invented not in section, f"lists '{invented}', a type the sync never writes"


def test_unmatched_donor_is_not_a_missing_contact():
    """sync_addresses matches a DonorHub row to an ExternalDonor link, not to a contact."""
    section = _norm(_section(_text(), "Pull Addresses from DonorHub"))
    assert "no matching contact" not in section, "calls an unmatched donor a missing contact"
    assert re.search(r"(?i)don't create a contact", section), "does not warn against creating a contact to match it"


def test_resolving_a_skipped_donation_is_not_bookkeeping():
    """resolve_pending_item: resolving an error_skipped_donation releases the donation watermark."""
    section = _norm(_section(_text(), "Resolve Pending Item"))
    assert "watermark" in section and "missing gift" in section, (
        "does not say resolving an error_skipped_donation releases the watermark and can accept a missing gift"
    )


def test_sync_status_fields_are_the_api_fields():
    section = _norm(_section(_text(), "Check Sync Status"))
    for field in ("`connected`", "`last_sync`", "`recent_syncs`"):
        assert field in section, f"does not name the {field} field"
    assert "watermark" in section, "does not say last_sync is the donation watermark, not the last run time"
    assert "disconnected" not in section, "describes connected as a three-state value; it is a boolean"


# The keys a pledge update takes: sr-assistant's ``PledgeUpdate``, read from the live
# openapi.json on 2026-12-01 and at sr-assistant#163's head. Since #163 (merged 2026-12-01)
# any other key is a 422 and nothing is saved (sr-assistant#160): a key that used to be
# dropped with a 200 read as saved.
PLEDGE_UPDATE_KEYS = (
    "campaign_id",
    "amount",
    "frequency_id",
    "start_date",
    "end_date",
    "notes",
    "awaiting_first_gift_since",
    "effective_date",
    "correction",
)


def test_pledge_update_uses_patch_and_names_every_key_it_takes():
    section = _norm(_section(_text(), "Update a Pledge"))
    assert "PATCH https://donor-management.fly.dev/api/v1/pledges/{id}" in section, "the update is not documented as PATCH"
    missing = [k for k in PLEDGE_UPDATE_KEYS if f"`{k}`" not in section]
    assert not missing, f"the section does not name these accepted keys: {missing}"


def test_pledge_update_says_send_only_the_keys_that_change():
    section = _norm(_section(_text(), "Update a Pledge"))
    assert re.search(r"(?i)send only the keys you change", section), "does not say to send only the keys that change"
    assert re.search(r"(?i)any other key[^.]*422", section), "does not say any other key is a 422"
    assert re.search(r"(?i)nothing is saved", section), "does not say a refused update saves nothing"
    assert "sr-assistant#163" in section, "does not cite the change that made extra keys a 422"
    # PledgeResponse's fields minus PledgeUpdate's (sr-assistant schemas/pledge.py).
    for key in ("`id`", "`contact_id`", "`is_active`", "`status`", "`frequency`", "`created_at`", "`updated_at`"):
        assert key in section, f"does not warn that the read-back key {key} is refused"
    assert re.search(r"`PUT`[^.]*deprecated alias of `PATCH`", section), "does not say PUT is a deprecated alias"


def test_api_reference_lists_the_pledge_update_as_patch():
    reference = _section(_text(), "API Reference")
    assert re.search(r"PATCH\s+/api/v1/pledges/\{id\}", reference), "the API Reference does not list PATCH for the pledge update"
    assert not re.search(r"PUT\s+/api/v1/pledges/\{id\}", reference), "the API Reference still lists the deprecated PUT"


def _pledge_key_bullet(key: str) -> str:
    """The bullet of "Update a Pledge" that starts with this key, normalised."""
    section = _section(_text(), "Update a Pledge")
    m = re.search(rf"^- [^\n]*?`{key}`[^\n]*(?:\n  [^\n]*)*", section, re.MULTILINE)
    assert m, f"no bullet names `{key}`"
    return _norm(m.group(0))


def test_awaiting_first_gift_since_is_set_to_the_effective_date_and_never_by_a_correction():
    # sr-assistant api/pledges_api.py: effective = sent_date or today; a recorded rise in the
    # monthly equivalent sets awaiting_first_gift_since to it; a correction records no change.
    bullet = _pledge_key_bullet("awaiting_first_gift_since")
    assert re.search(r"(?i)effective date", bullet), "does not say a raise sets it to the effective date"
    assert re.search(r"(?i)correction[^.]*(never|not)", bullet), "does not say a correction leaves it alone"
    correction = _pledge_key_bullet("correction")
    assert re.search(r"(?i)does not re-?open .?No Gifts Recorded", correction), (
        "the correction bullet does not say a correction does not reopen No Gifts Recorded"
    )


def test_pledge_update_names_the_refusals_besides_the_422():
    # sr-assistant api/pledges_api.py: refuse_second_open_ended_pledge (409) on end_date: null;
    # pledge_periods.py PeriodConflict (409) for an effective_date before the current terms;
    # an unknown frequency_id or campaign_id is a 400. Each rolls back.
    section = _norm(_section(_text(), "Update a Pledge"))
    assert re.search(r"409[^.]*open-ended pledge", section), "does not name the 409 for a second open-ended pledge"
    assert re.search(r"409[^.]*before the current terms", section) or re.search(
        r"before the current terms[^.]*409", section
    ), "does not name the 409 for an effective_date before the current terms"
    assert re.search(r"400[^.]*unknown `frequency_id` or `campaign_id`", section), "does not name the 400 for an unknown id"


def test_every_accepted_key_heads_a_bullet_and_the_limits_are_stated():
    # A key named only inside another key's bullet does not count: each of the nine must be
    # on the first line of a bullet, so dropping a key's own bullet fails here.
    for key in PLEDGE_UPDATE_KEYS:
        _pledge_key_bullet(key)
    assert re.search(r"(?i)`end_date: null` reopens", _pledge_key_bullet("end_date")), "does not say end_date: null reopens"
    assert re.search(r"(?i)never later than today", _pledge_key_bullet("effective_date")), (
        "does not give effective_date's upper limit"
    )
