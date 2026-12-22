"""Doc-parity tests for ``skills/donor-contact-manage/SKILL.md``.

Pins the skill to the contract of brianroberg/sr-assistant#46 (merged as ``b9d1f13``,
contact address/email/phone sub-resources) and to facts already true of the
deployed donor API: the address keys are ``street_address`` / ``postal_code``
(the live ``AddressCreate`` schema has no ``street`` / ``zip`` key, and does not
forbid unknown keys, so the old keys were dropped silently on create), the type
strings are a fixed list with no ``work``, and the contact update
takes no nested arrays at all. Also pins what a contact delete destroys, the group
body keys and the ``confidential_notes`` scope to sr-assistant ``b9d1f13``, and the
write/permission rule to the live test of 2026-09-24 (agent-skills PR #15).
These tests read the SKILL.md only; they make no network calls.
"""

import re

from tests.conftest import SKILLS_DIR
from tests.conftest import section as _section

SKILL = SKILLS_DIR / "donor-contact-manage" / "SKILL.md"

# From src/donor_management/schemas/contact_subresources.py at sr-assistant b9d1f13.
ADDRESS_TYPES = {"home", "business", "other", "spouse_business"}
PHONE_TYPES = {"home", "mobile", "business", "spouse_mobile"}
EMAIL_TYPES = {"personal", "business", "spouse"}

COLLECTIONS = {"addresses": "address_id", "emails": "email_id", "phones": "phone_id"}


def _text() -> str:
    return SKILL.read_text()



def _documented_values(text: str, field: str) -> set[str]:
    """The backticked values on the line that defines `field` as 'one of ...'."""
    m = re.search(rf"`{field}`[^\n]*?one of ([^\n]+)", text)
    assert m, f"no line defines `{field}` as 'one of ...'"
    return set(re.findall(r"`([a-z_]+)`", m.group(1)))


# ── 1. The three type vocabularies are exactly sr-assistant#46's ──


def test_address_type_vocabulary():
    assert _documented_values(_text(), "address_type") == ADDRESS_TYPES


def test_phone_type_vocabulary():
    assert _documented_values(_text(), "phone_type") == PHONE_TYPES


def test_email_type_vocabulary():
    assert _documented_values(_text(), "email_type") == EMAIL_TYPES


def test_no_undefined_type_value_is_offered():
    text = _text()
    assert not re.search(r"`work`", text), "documents a `work` type; the API defines none"
    vocab = {"address": ADDRESS_TYPES, "phone": PHONE_TYPES, "email": EMAIL_TYPES}
    for kind, value in re.findall(r'"(address|phone|email)_type":\s*"([^"]*)"', text):
        assert value in vocab[kind], f'an example uses "{kind}_type": "{value}", outside the API\'s list'


# ── 2. Address keys are the API's keys ──


def test_address_keys_are_the_api_keys():
    text = _text()
    assert "street_address" in text
    assert "postal_code" in text
    for wrong in ("street", "zip"):
        assert not re.search(rf'"{wrong}"\s*:', text), f'uses the key "{wrong}", which the live schema does not define'
        assert not re.search(rf"`{wrong}`", text), f"documents a `{wrong}` key, which the live schema does not define"


# ── 3. The #46 sub-resource routes are documented with #46's path parameters ──


def test_subresource_routes_documented():
    text = _text()
    for coll, row in COLLECTIONS.items():
        base = rf"/api/v1/contacts/\{{contact_id\}}/{coll}"
        for method, path in (
            ("GET", base),
            ("POST", base),
            ("PATCH", rf"{base}/\{{{row}\}}"),
            ("DELETE", rf"{base}/\{{{row}\}}"),
        ):
            # (?!\S) not \b: a path ending in "}" has no word boundary before a space.
            assert re.search(rf"\b{method}\s+{path}(?!\S)", text), f"missing route {method} {path}"


def test_primary_rule_and_both_409s_are_stated():
    text = _text()
    assert re.search(r"at most one primary", text, re.IGNORECASE), "the one-primary-per-collection rule is missing"
    assert re.search(r"409[^\n]*only", text), "the 409 on demoting the only row is missing"
    assert re.search(r"409[^\n]*(race|concurrent)", text), "the 409 on a lost concurrent promotion is missing"


def test_deploy_dependency_is_stated():
    text = _text()
    assert "sr-assistant#46" in text or "sr-assistant PR #46" in text, "does not name the PR the routes come from"
    assert re.search(r"openapi\.json", text), "gives the reader no way to confirm the routes against the live spec"


# ── 4. Contact PUT is partial and keeps its wrapper; other writes are plain requests ──


def test_put_is_not_described_as_full_replacement():
    text = _text()
    assert "replaced entirely" not in text, "claims PUT replaces nested arrays; ContactUpdate has no nested arrays"
    assert "donor-update-contact.sh" in text, "does not point at the sanctioned PUT wrapper"


def test_no_blanket_write_block_claim():
    """On 2026-09-24 the assistant sent contact POST and DELETE, address POST / PATCH /
    DELETE, group POST / PUT / DELETE and member add / remove as raw curl, each named by
    Brian, and none was refused or prompted. Only the contact PUT keeps its wrapper
    (backup, diff, and a recorded refusal); the skill now says "permission check" throughout.
    """
    text = _text()
    assert not re.search(r"(?i)classifier", text), "describes donor writes as classifier-blocked; the 2026-09-24 test sent them"
    assert not re.search(r"(?i)wrapper scripts?\s+(?:plus|and)\s+(?:an?\s+)?allow rules?", text), (
        "says sub-resource writes need wrapper scripts; the address writes went through as plain requests"
    )
    assert re.search(r"(?i)plain requests?", _section(text, "Addresses, emails and phones (sub-resource routes)")), (
        "the sub-resource section does not say its writes are plain requests"
    )


def test_write_rule_is_stated():
    section = " ".join(_section(_text(), "Writes and the permission check").split())
    assert "Send the write when Brian asked for that specific change" in section, "the write rule is missing"
    assert re.search(
        r"If the permission check refuses a write, do not retry it another way\**\s*\([^)]*\)\. "
        r"Write out the exact change\W+route, ids and body\W+and hand it to Brian",
        section,
    ), "does not say to write out a refused change and hand it to Brian, rather than work around it"


# ── 5. Contact delete, group bodies and confidential_notes match sr-assistant b9d1f13 ──

# GroupCreate / GroupUpdate in src/donor_management/schemas/group.py. They do not forbid
# extra keys, so an unknown key such as "description" is dropped with a 2xx, not a 422.
GROUP_KEYS = {"name", "parent_group_id", "contact_ids"}
GROUP_UPDATE_KEYS = {"name", "parent_group_id"}

# models/contact.py: cascade="all, delete-orphan" on each of these (external_donors is the DonorHub link).
DELETED_WITH_CONTACT = ("gifts", "pledges", "addresses", "emails", "phones", "DonorHub")


def test_contact_delete_names_what_it_destroys():
    section = _section(_text(), "Delete a Contact")
    for lost in DELETED_WITH_CONTACT:
        assert lost in section, f"does not say that deleting a contact deletes its {lost}"
    survives = re.compile(r"(?i)\b(?:kept|keeps|disassociat\w*|unlink\w*|not (?:delete|remove)\w*|lose their link)")
    for sentence in re.split(r"(?<=[.!?])\s+", " ".join(section.split())):
        if survives.search(sentence):
            for lost in DELETED_WITH_CONTACT:
                assert lost not in sentence, f"says a contact's {lost} survive a delete: {sentence!r}"


def test_contact_delete_is_human_only():
    """api/contacts.py delete_contact depends on require_human_write (sr-assistant#171): the
    agent key gets 403 "Human write access required", with or without ?force=true."""
    section = " ".join(_section(_text(), "Delete a Contact").split())
    assert "403" in section and "Human write access required" in section, "does not say the agent key gets a 403"
    assert re.search(r"(?i)do not retry it another way", section) and re.search(r"(?i)hand it to Brian", section)
    assert "Merge a Duplicate Contact" in section, "does not point at the merge for a duplicate"
    assert "human key only" in _section(_text(), "API Reference"), "the API Reference does not mark the delete human-only"


def test_merge_is_previewed_confirmed_and_described_as_final():
    """api/contacts.py merge_contact and services/contact_merge.py; sr-assistant#170 item 1:
    nothing checks that the two are duplicates, and no route moves a gift back."""
    section = " ".join(_section(_text(), "Merge a Duplicate Contact").split())
    preview = section.index("/api/v1/contacts/{id}/merge-preview?merge_id=")
    assert preview < section.index("POST https://donor-management.fly.dev/api/v1/contacts/{id}/merge"), (
        "the preview does not come before the merge"
    )
    assert re.search(r"(?i)cannot be undone", section), "does not say a merge cannot be undone"
    assert re.search(r"(?i)nothing checks that the two are the same person", section)
    assert re.search(r"(?i)named both contacts and which one to keep", section), "does not say who picks the kept contact"
    assert re.search(r"`gifts`, `pledges` or `donor_links`[^.]*yes", section), "no confirmation when giving would move"
    assert re.search(r"never_ask", section), "does not say the duplicate's own flags are lost"
    assert re.search(r"409[^.]*open-ended pledge", section), "does not name the two-open-pledges refusal"


def _merge_section() -> str:
    return " ".join(_section(_text(), "Merge a Duplicate Contact").split())


def test_merge_asks_about_both_the_fields_and_the_giving_before_any_write():
    """contact_merge.py: "the kept contact's own fields win", and the preview returns counts only,
    so a duplicate marked never_ask would lose the mark without a question."""
    section = _merge_section()
    save = section.index("local/donor-backups/")
    compare = section.index("Compare the two contacts' own fields")
    ask = section.index("Before any write, ask Brian")
    giving = section.index("get his yes")
    set_fields = section.index("Set the field values he chose on the kept contact")
    post = section.index("POST https://")
    assert save < compare < ask < giving < set_fields < post
    for flag in ("`never_ask`", "`deceased`", "`send_newsletter`"):
        assert flag in section[compare:ask], f"the comparison does not name {flag}"
    # A field write the wrapper, the API or the permission check refused must hold the merge.
    assert re.search(r"stop and tell Brian: do not send the merge until it is set", section[set_fields:post])
    # models/contact.py has the dates; no API schema does.
    assert re.search(r"birthday and anniversary", section[ask:set_fields])
    assert "active_only=false" in section[:save], "the pledges are not saved before the merge"


def test_merge_says_which_contact_goes_what_moves_and_what_is_lost():
    section = _merge_section()
    assert "`{id}` is the contact to keep; `merge_id` is the duplicate, which will be deleted" in section
    moves, lost = section.index("**What moves:**"), section.index("**What is lost:**")
    refusals = section.index("**Refusals**")
    assert moves < lost < refusals
    # contact_merge.py moves every gift, pledge and donor link; only links and contact details are compared.
    assert re.search(r"moved without a duplicate check", section[moves:lost])
    for flag in ("`never_ask`", "`deceased`"):
        assert flag in section[lost:refusals], f"{flag} is not under what is lost"


def test_group_bodies_use_only_group_schema_keys():
    text = _text()
    keys = set(re.findall(r'"(\w+)"\s*:', _section(text, "Group Operations")))
    assert keys <= GROUP_KEYS, f"group bodies use keys the group schemas do not define: {sorted(keys - GROUP_KEYS)}"
    update_keys = set(re.findall(r'"(\w+)"\s*:', _section(text, "Update a Group")))
    assert update_keys <= GROUP_UPDATE_KEYS, f"the group PUT body uses keys GroupUpdate drops: {sorted(update_keys - GROUP_UPDATE_KEYS)}"


def test_confidential_notes_is_scoped_to_history_and_tasks():
    """Only models/history.py and models/task.py define confidential_notes; contacts have none."""
    text = _text()
    assert not re.search(r"confidential_notes`?\s+on\s+contacts", text), "puts confidential_notes on contacts"
    bullets = [
        " ".join(item.split())
        for item in re.split(r"\n(?=- )", _section(text, "Important Notes"))
        if "confidential_notes" in item
    ]
    assert len(bullets) == 1, "Important Notes should have exactly one confidential_notes bullet"
    assert re.search(r"(?i)\bhistory", bullets[0]) and re.search(r"(?i)\btasks?\b", bullets[0]), (
        "does not say confidential_notes is on history entries and tasks"
    )
    rest = re.sub(r"(?i)\(?contacts have (?:none|no such field)\)?|not (?:on|a field of) (?:a )?contacts?", "", bullets[0])
    assert not re.search(r"(?i)\bcontact", rest), "puts confidential_notes on contacts, which have no such field"


def test_patch_not_delete_rationale_covers_both_cases():
    """contact_subresources.py: deleting the primary promotes a successor and a re-POST is not primary;
    deleting the only row leaves no primary, which the address sync fills from DonorHub."""
    section = " ".join(_section(_text(), "Addresses, emails and phones (sub-resource routes)").split())
    assert "promotes another" in section and "only address" in section, (
        "the PATCH-not-DELETE rationale does not cover both the several-address and the only-address case"
    )
