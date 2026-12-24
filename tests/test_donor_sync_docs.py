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

import json
import re

import pytest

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


# sr-assistant at ca0b7c1 (agent-skills#52): the item types services/donorhub/sync.py writes, each with
# the actions services/sync_review.py offers it (ACTIONS_BY_TYPE; a type not listed there offers only
# "acknowledge") and the ``data`` keys a person needs to choose between them (get_pending_items).
PENDING_ACTIONS = {
    "sync_created_contact": ["new_supporter", "merge_into", "acknowledge"],
    "suspected_duplicate_gift": ["same_gift", "separate_gift"],
    "address_conflict": ["keep_local", "acknowledge"],
    "error_skipped_donation": ["acknowledge"],
    "unmatched_donor": ["acknowledge"],
}
PENDING_DATA_KEYS = {
    "sync_created_contact": ("contact_id", "acct_name", "people_id", "suggested_matches"),
    "suspected_duplicate_gift": ("donation_id", "donation_date", "amount", "gift_id", "gift_date", "contact_id"),
    "address_conflict": ("contact_id", "field_name", "local_value", "remote_value"),
    "error_skipped_donation": ("row", "reason"),
    "unmatched_donor": ("people_id", "row", "reason"),
}
# schemas/sync.py ResolveRequest, and the same three keys in the live openapi.json on 2026-12-23.
RESOLVE_KEYS = {"action", "notes", "merge_into"}
MERGE_HEADING = "Merge a contact the sync created (`merge_into`)"


def test_pending_item_types_are_the_ones_the_sync_writes():
    section = _norm(_section(_text(), "Pending Sync Items"))
    assert "The sync writes five types" in section
    for kind in PENDING_ACTIONS:
        assert f"`{kind}`" in section, f"does not name the {kind} item type"
    for invented in ("duplicate contacts", "unmatched gifts"):
        assert invented not in section, f"lists '{invented}', a type the sync never writes"


@pytest.mark.parametrize("kind", PENDING_DATA_KEYS)
def test_each_pending_type_names_the_data_it_carries(kind):
    section = _section(_text(), "Pending Sync Items")
    bullet = re.search(rf"^- `{kind}`.*?(?=^- |^\n|\Z)", section, re.MULTILINE | re.DOTALL)
    assert bullet, f"no bullet headed by {kind}"
    for key in PENDING_DATA_KEYS[kind]:
        assert f"`{key}`" in bullet[0], f"{kind}: does not name data key {key}"


def test_a_held_donation_is_described_as_not_imported():
    section = _norm(_section(_text(), "Pending Sync Items"))
    assert re.search(r"`suspected_duplicate_gift`: a donation the sync held back, \*\*not imported\*\*", section)
    assert "`held_for_review`" in _section(_text(), "Trigger a Sync"), "the sync's count of held donations is not named"


def test_a_held_donations_fields_are_not_swapped_with_the_gifts():
    section = _norm(_section(_text(), "Pending Sync Items"))
    assert ("`donation_id` and `donation_date` are the donation's; "
            "`gift_id` and `gift_date` are the hand-entered gift's;") in section


def test_resolve_actions_by_type_are_the_ones_the_api_offers():
    rows = re.findall(r"^\| `(\w+)` \| (.+?) \|$", _section(_text(), "Resolve Pending Item"), re.MULTILINE)
    assert {kind: re.findall(r"`(\w+)`", actions) for kind, actions in rows} == PENDING_ACTIONS


def test_resolve_bodies_use_only_the_keys_and_actions_the_route_takes():
    section = _section(_text(), "Resolve Pending Item")
    bodies = [json.loads(b) for b in re.findall(r"^ *Body: (\{.*\})$", section, re.MULTILINE)]
    assert len(bodies) == 2, "expected one general body and one merge_into body"
    offered = {action for actions in PENDING_ACTIONS.values() for action in actions}
    for body in bodies:
        assert set(body) <= RESOLVE_KEYS and body["action"] in offered, f"not a body the route takes: {body}"
        assert (body["action"] == "merge_into") == ("merge_into" in body), f"merge_into needs its target: {body}"
    assert isinstance(bodies[1]["merge_into"], int) and bodies[1]["action"] == "merge_into"


def test_new_supporter_and_acknowledge_are_not_swapped():
    section = _norm(_section(_text(), "Resolve Pending Item"))
    assert ("`new_supporter` records that the contact is a new person; "
            "`acknowledge` clears the item without saying so.") in section


def test_the_resolve_action_is_brians_choice():
    section = _norm(_section(_text(), "Resolve Pending Item"))
    assert "**Which action to send is Brian's decision, not yours.**" in section
    assert re.search(r"no route that puts a resolved item back", section), "does not say a resolve has no undo"


def test_resolve_says_what_a_missing_action_does():
    """No body is "acknowledge"; ResolveRequest ignores unknown keys, so a typo is one too."""
    section = _norm(_section(_text(), "Resolve Pending Item"))
    assert re.search(r"no body, or none of its keys is `action`[^.]*acknowledges", section)
    assert re.search(r"misspelt `action`[^.]*acknowledges", section)
    assert re.search(r"`suspected_duplicate_gift` cannot be acknowledged[^.]*422", section)


def test_resolve_says_what_each_wrong_gift_answer_costs():
    section = _norm(_section(_text(), "Resolve Pending Item"))
    assert re.search(r"`same_gift`[^.]*writes the donation's id on the hand-entered gift", section)
    assert re.search(r"`separate_gift`[^.]*imports the donation as a second gift", section)
    assert re.search(r"same_gift` sent for two real gifts loses one", section)
    assert re.search(r"separate_gift` sent for one gift counts it twice", section)


def test_keep_local_says_what_comes_back_and_what_does_not():
    """services/donorhub/sync.py: a declined value is keyed on the contact, the field and the value (#44)."""
    section = _norm(_section(_text(), "Resolve Pending Item"))
    assert re.search(r"`keep_local` keeps our value, and that same DonorHub value is not queued again for that field; "
                     r"a different one is", section)
    assert re.search(r"`acknowledge` only records that someone has looked: a difference still live[^.]*queued again", section)


def test_merge_into_gets_the_care_of_the_merge_section():
    section = _norm(_section(_text(), MERGE_HEADING))
    assert re.search(r"cannot be undone, and nothing checks that the two are the same person", section)
    assert re.search(r"Brian has confirmed the exact pair", section), "Brian does not confirm the pair first"
    assert re.search(r"deletes the contact the sync created", section), "does not say which contact goes"
    assert re.search(r"compares names only", section), "a suggested match reads as proof"
    assert re.search(r"`donor_code`[^.]*`people_id`", section), "does not check the id still names that contact"
    assert re.search(r"409[^.]*do not send the plain merge route instead", section)


def test_merge_into_says_which_contact_survives_and_who_decides():
    section = _norm(_section(_text(), MERGE_HEADING))
    assert "`merge_into` is the contact to keep:" in section, "does not say merge_into names the survivor"
    assert "The sync's contact is the duplicate." in section, "does not say which contact is deleted"
    assert "Send it only when Brian has confirmed the exact pair" in section, "the merge does not wait for Brian"
    assert re.search(r"tell him that the merge cannot be undone", section), "Brian confirms without hearing it is final"
    assert re.search(r"`donor_code` is the item's `people_id`\. If not, stop and tell Brian", section), (
        "does not stop when the id names another contact"
    )


def _merge_steps() -> dict[str, str]:
    text = _section(_text(), MERGE_HEADING) + "\n\n"
    return {n: _norm(body) for n, body in re.findall(r"^(\d)\. (.*?)(?=^\d\. |^\n)", text, re.MULTILINE | re.DOTALL)}


def test_the_hand_entered_gift_is_deleted_only_after_the_merge():
    steps = _merge_steps()
    look, send = (next(n for n, body in steps.items() if words in body)
                  for words in ("gifts?contact_id=", '"action": "merge_into"'))
    after = next(n for n, body in steps.items() if "Then do what he agreed to in step 3." in body)
    assert look == "3" and look < send < after, "the step 3 agreement is not carried out after the merge"
    assert "*Deleting Gifts* in `donor-gifts`" in steps[look], "does not point at the rules for a gift delete"
    assert not re.search(r"(?i)\bdelete (it|the|that)\b", steps[look]), "step 3 deletes a gift before the merge"
    # GET /gifts returns 100 rows unless told otherwise, 500 at most.
    assert "gifts?contact_id={id}&limit=500" in steps[look]


def test_a_gift_deleted_after_the_merge_is_saved_first_and_checked():
    steps = _merge_steps()
    assert re.search(r"save the hand-entered gift's GET under `local/donor-backups/`", steps["3"])
    assert re.search(r"campaign split, ask him whether to carry the campaign to the synced gift", steps["3"])
    # GiftResponse carries contact_id; PATCH /gifts/{id}/campaign takes campaign_id (live openapi.json, 2026-12-23).
    order = ["synced gift's GET shows the kept contact's `contact_id`", "stop and tell Brian",
             "`PATCH /api/v1/gifts/{id}/campaign`", "delete the hand-entered gift", "answers 404", "one lower"]
    places = [steps["6"].find(words) for words in order]
    assert -1 not in places and places == sorted(places), dict(zip(order, places))


def test_merge_into_looks_for_one_gift_on_both_contacts_first():
    """_find_hand_entered_twin looks only at the donation's own contact, so a check entered by hand on
    the existing contact and the same donation on the sync's contact both arrive, uncounted by step 7."""
    steps = _merge_steps()
    look = next((n for n, body in steps.items() if "gifts?contact_id=" in body), None)
    send = next(n for n, body in steps.items() if '"action": "merge_into"' in body)
    assert look and look < send, "no step before the merge compares the two contacts' gifts"
    assert re.search(r"same amount dated within 14 days", steps[look]), "does not say which gifts make a pair"
    assert re.search(r"show Brian each pair where at least one has a null `external_gift_code`", steps[look])
    assert re.search(r"two codes are two separate donations", steps[look]) and re.search(r"agree[^.]*hand-entered", steps[look])
    assert re.search(r"total[^.]*would not show it", steps[look]), "does not say the merge's own check misses it"
    # GiftListResponse has no external_gift_code; GiftResponse does (live openapi.json, 2026-12-23).
    assert steps[look].index("`GET /api/v1/gifts/{id}`") < steps[look].index("show Brian")


def test_a_409_goes_to_brian_not_to_another_action():
    section = _norm(_section(_text(), "Resolve Pending Item"))
    assert "Tell Brian about a 409 rather than trying another action." in section


def test_merge_into_points_at_steps_the_merge_section_has():
    section = _norm(_section(_text(), MERGE_HEADING))
    assert "steps 2 to 5" in section and "in place of its step 6" in section and "its step 7" in section
    assert "*Merge a Duplicate Contact*" in section and "`donor-contact-manage`" in section
    merge = _section((SKILLS_DIR / "donor-contact-manage" / "SKILL.md").read_text(), "Merge a Duplicate Contact")
    steps = dict(re.findall(r"^(\d)\. (.*)$", merge, re.MULTILINE))
    for number, start in {"2": "Read both contacts", "3": "Compare the two", "4": "Before any write, ask Brian",
                          "5": "Set the field values he chose", "6": "Send the merge", "7": "Check the result"}.items():
        assert steps[number].startswith(start), f"step {number} of the merge section is now: {steps[number]}"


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
