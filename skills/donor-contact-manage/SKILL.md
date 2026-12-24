---
name: donor-contact-manage
description: "Use when the user wants to create, update, or delete a contact in the donor system, merge duplicates, or manage groups: 'add a new contact', 'update [name]'s address', 'merge these duplicate contacts', 'create a group', 'add [name] to the [group] group', 'remove contact', 'manage groups'."
---

# Donor Contact Manage — Contact CRUD & Groups

Create, update and merge contacts in the donor management system, correct their
addresses / emails / phones, and manage contact groups. Deleting a contact is Brian's.

## Invocation Triggers

**Contacts:** "add a new contact," "create a contact for [name]," "update [name]'s address," "change [name]'s phone number," "merge [name]'s two records," "delete [name]'s record."

**Groups:** "create a group," "show groups," "add [name] to [group]," "remove [name] from [group]."

## Sending the key

The donor app's key is in the environment variable `DONOR_API_KEY`. Hand it to `curl` on
standard input (`-H @-`), so that it is not on a command line, where a process list shows it:

```bash
printf '%s' "${DONOR_API_KEY:+X-API-Key: $DONOR_API_KEY}" | curl -H @- -sS --max-time 60 -w '%{stderr}HTTP %{http_code}\n' "https://donor-management.fly.dev/api/v1/contacts?search=NAME_HERE"
```

Start each request below that you send with `curl` this way, and change the rest. When the
variable is unset or empty, no key is sent and the app refuses the call. Standard input
carries the header, so give a JSON body as `-H 'Content-Type: application/json' -d '...'` (or
`-d @FILE`, not `-d @-`); the app refuses a body without that content type. The body is
between single quotes, so write an apostrophe in any value of the body as `\u0027`: a
plain one ends the quote, and the rest of the text becomes shell words. Do not add `-v`,
`--trace` or `set -x`:
each one prints the key.

The JSON answer is on standard output and the status, `HTTP <code>`, on standard error. Only
a 2xx is done. After a 5xx or no answer (`HTTP 000`) a change may have gone through, so
read the record back before sending anything again.

## Vocabulary the API actually accepts

These are the values and keys the API defines (`schemas/contact_subresources.py` at
brianroberg/sr-assistant#46, merged as `b9d1f13`; the address keys match the live
`AddressCreate` schema, which has no street or zip key):

- `address_type` — one of `home`, `business`, `other`, `spouse_business`
- `phone_type` — one of `home`, `mobile`, `business`, `spouse_mobile`
- `email_type` — one of `personal`, `business`, `spouse`
- Address keys: `address_type`, `street_address`, `city`, `state`, `postal_code`, `country`,
  `is_primary`, `is_deliverable`
- Phone keys: `phone_type`, `number`, `is_primary`, `is_valid`
- Email keys: `email_type`, `address`, `is_primary`, `is_valid`

A value outside these lists — notably *work*, which an earlier version of this skill
documented for all three, and *other* for phones and emails — is rejected with a **422** by
the sub-resource routes below. `POST /api/v1/contacts` is looser in two ways, and both
failures are **silent**: its nested lists accept any type string (deliberately left alone
by #46; tightening is sr-assistant #19), and its nested schemas do not forbid unknown keys
(no `additionalProperties: false` in the live `openapi.json`), so the old street / zip keys
produced a 201 and an address with no street or postal code rather than an error. A row
stored with an undocumented type cannot have that type echoed back through PATCH either.
Send only the listed keys and values on create as well.

A row read back from GET is **not** a valid write body: it also carries `id` and
`contact_id`, which the sub-resource routes reject with a 422. Send only the keys you are
changing. (Address rows carried an always-null `address_block` until sr-assistant PR #112,
merged 2026-10-23, dropped the column; a client that still sends it gets the same 422.)

## Writes and the permission check

**Send the write when Brian asked for that specific change.** The writes in this skill are
plain requests with the agent key, with two exceptions: `PATCH /api/v1/contacts/{id}` goes through
its wrapper (see *Update a Contact's own fields*), and a contact delete is for human keys (see
*Delete a Contact*).

**If the permission check refuses a write, do not retry it another way** (another tool, a
script, a reworded command). Write out the exact change — route, ids and body — and hand
it to Brian.

What that rests on: on 2026-09-24 the assistant sent these as raw `curl` from its main
session, each named by Brian, and none was refused or needed approval — contact create and
delete, address POST / PATCH / DELETE, group create / rename / delete, and adding and
removing group members (the request log is in the commit that added this section). The donor
app has since closed the contact delete to the agent key (*Delete a Contact*). The
email and phone routes were not tried. The permission check's rules are not known, so other
sessions, subagents, untried routes and writes Brian did not name may be treated
differently: a `POST /api/v1/sync/trigger` was refused on 2026-09-22 (sr-assistant#67,
which does not say how it was requested).

No wrapper means no automatic diff: GET the record before and after a write and compare.

## Contact Operations

### Create a Contact

```
POST https://donor-management.fly.dev/api/v1/contacts
Header: X-API-Key, on standard input (see *Sending the key*)
Body: {
  "first_name": "John",
  "last_name": "Smith",
  "org_name": "",
  "file_as": "Smith, John",
  "addresses": [
    {
      "address_type": "home",
      "street_address": "123 Main St",
      "city": "Portland",
      "state": "OR",
      "postal_code": "97201",
      "country": "USA",
      "is_primary": true,
      "is_deliverable": true
    }
  ],
  "phones": [
    {
      "phone_type": "mobile",
      "number": "503-555-1234",
      "is_primary": true,
      "is_valid": true
    }
  ],
  "emails": [
    {
      "email_type": "personal",
      "address": "john@example.com",
      "is_primary": true,
      "is_valid": true
    }
  ]
}
```

**Fields:**
- `first_name`, `last_name` — at least one is required
- `org_name` — organization name (for org contacts, can be used instead of first/last)
- `file_as` — how the contact is sorted/displayed (auto-generated if omitted)
- `addresses`, `phones`, `emails` — optional arrays using the keys and type values listed
  under *Vocabulary* above. After sr-assistant#46: two `is_primary: true` rows in one list
  are a 422 (nothing written), and a non-empty list with no primary gets its first row
  promoted.

Addresses, phones, and emails are optional — a contact can be created with just a name.

### Update a Contact's own fields

`PATCH /api/v1/contacts/{id}` is partial: omitted fields are left alone
(`exclude_unset` semantics, sr-assistant #19), an explicit JSON `null` clears a nullable
field (`file_as: null` instead regenerates the label from the name fields, and `null` on
a boolean such as `deceased` or `file_as_custom` is a 422). It
takes the contact's own fields only — `ContactUpdate` has no `addresses`, `phones` or
`emails` keys, so a nested list in the body does not update those rows. Address, email
and phone corrections go through the sub-resource routes in the next section.

Send it through the sanctioned wrapper, not raw `curl`: a raw contact update has been refused
by the permission check before (recorded in `/workspace/TOOLS.md`), and the wrapper backs the
record up first. The wrapper still sends `PUT`, the deprecated alias of the same handler
(sr-assistant `api/contacts.py`), so the update it makes is the one described here:

```
/workspace/scripts/donor-update-contact.sh <contact_id> '<json_object>'
```

It refuses a non-numeric id or a non-object body, saves the record to
`local/donor-backups/`, sends the update, then prints a field-level diff of what changed. **Read the
diff, not the status code** — the diff is what proves the write did only what was asked.
Invoke it as a standalone Bash command, so the permission check sees only this script.
The body is single-quoted, so an apostrophe in a value (O'Brien) would end the quote:
write it as the JSON escape `\u0027` instead — `'{"last_name": "O\u0027Brien"}'` —
which keeps the call a single standalone command.

To find the contact ID first:
```
GET https://donor-management.fly.dev/api/v1/contacts?search=<name>
Header: X-API-Key, on standard input (see *Sending the key*)
```

### Addresses, emails and phones (sub-resource routes)

**Availability:** these routes come from brianroberg/sr-assistant#46, merged and live since
2026-09-24 (sr-assistant deploys to Fly on every push to `main`). If one of them
unexpectedly 404s, check the live spec:

```bash
curl -fsS --max-time 20 https://donor-management.fly.dev/openapi.json \
    | jq -r '[.paths | keys[] | select(test("/contacts/\\{contact_id\\}/(addresses|emails|phones)"))] | length'
```

`6` means the routes are live. `0` means they are gone from the live spec: a contact's
addresses, emails and phones can then only be set at creation and cannot be corrected
through the API at all (sr-assistant #21) — say so rather than improvising a PUT. **No
number at all** (an error on stderr instead) means the check itself failed — report that;
it says nothing about whether the routes exist.

One set of routes per collection, nested under the contact:

```
GET    /api/v1/contacts/{contact_id}/addresses               — list the contact's addresses
POST   /api/v1/contacts/{contact_id}/addresses               — add an address (201)
PATCH  /api/v1/contacts/{contact_id}/addresses/{address_id}  — partial update
DELETE /api/v1/contacts/{contact_id}/addresses/{address_id}  — delete (204)

GET    /api/v1/contacts/{contact_id}/emails                  — list the contact's emails
POST   /api/v1/contacts/{contact_id}/emails                  — add an email (201)
PATCH  /api/v1/contacts/{contact_id}/emails/{email_id}       — partial update
DELETE /api/v1/contacts/{contact_id}/emails/{email_id}       — delete (204)

GET    /api/v1/contacts/{contact_id}/phones                  — list the contact's phones
POST   /api/v1/contacts/{contact_id}/phones                  — add a phone (201)
PATCH  /api/v1/contacts/{contact_id}/phones/{phone_id}       — partial update
DELETE /api/v1/contacts/{contact_id}/phones/{phone_id}       — delete (204)
```

Bodies use the keys under *Vocabulary*. PATCH is partial: an omitted key keeps its stored
value; an explicit `null` clears one of the nullable address fields (`street_address`,
`city`, `state`, `postal_code`, `country`); `address_type` / `phone_type` / `email_type` /
`is_primary` and the flags reject `null`; `number` and `address` reject `""`. An unknown
key is a 422 (`extra="forbid"`), so a typo writes nothing.

**Rules the API enforces (from #46):**

- **At most one primary per collection per contact**, enforced by a database index.
  Sending `is_primary: true` on POST or PATCH demotes the previous primary in the same
  transaction.
- **A collection written through these routes has exactly one primary whenever it has
  rows.** The first row added is primary whatever `is_primary` it was sent with. Deleting
  the primary, or PATCHing it to `is_primary: false`, promotes the successor: the oldest
  row flagged usable (`is_deliverable: true` for addresses, `is_valid: true` for
  emails/phones); a row flagged unusable is promoted only when no usable row remains. A
  collection that already had rows but no primary (importer output) is repaired by the
  first write through these routes.
- **409** on PATCHing the *only* row to `is_primary: false`, whether or not it is currently
  primary — "cannot store is_primary:false on the only address: the only row of a
  collection is its primary; omit the key, send true, add another row, or delete this
  one". Omit `is_primary`, add a row, or delete instead.
- **409** on a write that loses a race against a concurrent promotion — re-read the
  collection and retry.
- **404** for a row reached through the wrong contact's URL; #46's tests pin that a PATCH
  or DELETE through the wrong contact cannot reach another contact's row.
- **422** for a type value outside the lists above or an unknown key.
- The contact row itself (`file_as`, names, `updated_at`) is untouched by a sub-resource
  write.

**To correct an address, PATCH it — do not DELETE and re-POST.** A PATCH keeps the row, its
id and its primary flag in place, so a differing DonorHub value is only queued as an
`address_conflict` review item (sr-assistant #44 defines how that gets resolved). Deleting
the primary of a contact with several addresses promotes another of them, and the
re-POSTed row comes back non-primary unless sent `is_primary: true`, so the mailing export
and the address sync then use a different row. Deleting a contact's only address leaves it
with no primary, and the next DonorHub address sync that returns that donor's row creates
one from DonorHub's (possibly stale) record; a later re-POST then lands as a second,
non-primary row.

**How to call them from here:** as plain requests, like the rest of this skill (see
*Writes and the permission check*). The contact wrapper, `/workspace/scripts/donor-update-contact.sh`,
updates the contact's own fields only and cannot reach these routes, so diff by hand:
GET the collection before and after the write and compare the rows.

### Merge a Duplicate Contact

When one person has two contacts, merge the duplicate into the one to keep. **A merge cannot be
undone, and nothing checks that the two are the same person:** merging two different
supporters mixes their giving for good (sr-assistant#170). So:

1. Merge only when Brian has named both contacts and which one to keep. If he has not said which,
   show him both and ask.
2. Read both contacts, each one's `GET /api/v1/contacts/{id}/summary` and each one's
   `GET /api/v1/pledges?contact_id={id}&active_only=false`, and save the six reads under
   `local/donor-backups/`. Then read the preview, which changes nothing:
   ```
   GET https://donor-management.fly.dev/api/v1/contacts/{id}/merge-preview?merge_id=43
   Header: X-API-Key, on standard input (see *Sending the key*)
   ```
   `{id}` is the contact to keep; `merge_id` is the duplicate, which will be deleted.
3. Compare the two contacts' own fields; the preview does not show them. List each field where the
   duplicate has a value the kept contact lacks or contradicts, above all `never_ask`, `deceased`
   and `send_newsletter`. Leave `notes` off the list: the merge adds the duplicate's notes itself.
4. Before any write, ask Brian two things. Which value stands for each field on that list? And, if
   the preview's `gifts`, `pledges` or `donor_links` is not 0, show him the two names and those
   counts and get his yes to them. Tell him too that the duplicate's birthday and anniversary
   dates, if it has any, cannot be read or kept through the API and go with it.
5. Set the field values he chose on the kept contact with *Update a Contact's own fields*. The kept
   contact's values are the ones that remain after the merge. Read the wrapper's diff and check
   that each chosen value is now on the kept contact. If one is not (the wrapper, the API or the
   permission check refused it), stop and tell Brian: do not send the merge until it is set.
6. Send the merge:
   ```
   POST https://donor-management.fly.dev/api/v1/contacts/{id}/merge
   Header: X-API-Key, on standard input (see *Sending the key*)
   Body: { "merge_id": 43 }
   ```
7. Check the result. The response carries the preview's counts plus `deleted_id`; compare the two.
   A GET of the duplicate's id now answers 404. The kept contact's GET shows its addresses, emails,
   phones and `external_donors`, but no gifts or pledges: read those from its summary (the lifetime
   gift count should be the two earlier counts added together, reading a null as 0) and from
   `GET /api/v1/pledges?contact_id={id}&active_only=false`, which should list every pledge of the
   two earlier lists. If the POST's answer never arrived, GET the duplicate before sending again:
   a 404 means the merge went through.

**What moves:** the duplicate's gifts (with their splits), pledges and pledge history, and its
DonorHub link (so the donor's future gifts land on the kept contact). These are moved without a
duplicate check, so a donation recorded on both contacts is on the kept contact twice afterwards.
History entries, tasks, groups and campaign targets move unless the kept contact already has the
same link; addresses, emails and phones move unless the kept contact has an identical one. Where
the kept contact has a primary address, email or phone, it stays primary. The duplicate's notes
are added to the end of the kept contact's. Pending review items that name the duplicate are
resolved or re-pointed at the kept contact (`items_resolved`, `items_repointed`).

**What is lost:** the duplicate's own fields, such as names, spouse, church, dates and the
`never_ask` and `deceased` flags. The kept contact's values win, even where they are blank. If
the duplicate holds something worth keeping, steps 3 to 5 are where it is kept. The API does not
return a contact's birthday or anniversary, so those cannot be compared or carried over from here;
step 4 tells Brian.

**Refusals**, from the preview or the merge, each changing nothing: 404 when either contact does
not exist, 422 when the two ids are the same, and 409 when both hold an open-ended pledge (Brian
decides which one ends first) or a record changed while the merge ran.

### Delete a Contact

```
DELETE https://donor-management.fly.dev/api/v1/contacts/{id}
```

**Human keys only.** The agent key gets a 403 `Human write access required`, with or without
`?force=true` (sr-assistant `api/contacts.py`, `require_human_write`). Do not retry it another way,
such as deleting the contact's gifts or pledges first. For a duplicate, use *Merge a Duplicate
Contact*. For anything else, write out the contact and the reason and hand it to Brian.

Tell him what the delete would take. It permanently deletes the contact's gifts (with their
splits), pledges and pledge history, addresses, emails and phones, its DonorHub donor link and its
place on campaign target lists. Its history
entries, tasks and groups are kept; the contact is unlinked from each of them. A contact with
any gift, pledge or DonorHub link is refused with a 409 unless he adds `?force=true`. If it was
linked to DonorHub, the next gift the sync imports for that donor creates a new contact
holding only a name. `GET /api/v1/contacts/{id}/summary` shows the lifetime gift count and
total that would go.

## Group Operations

Groups are collections of contacts used for bulk operations (mailings, reports, etc.).

### List Groups

```
GET https://donor-management.fly.dev/api/v1/groups
Header: X-API-Key, on standard input (see *Sending the key*)
```

### Get Group with Members

```
GET https://donor-management.fly.dev/api/v1/groups/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
```

Returns the group and its member contacts.

### Create a Group

```
POST https://donor-management.fly.dev/api/v1/groups
Header: X-API-Key, on standard input (see *Sending the key*)
Body: {
  "name": "Board Members"
}
```

`name` is required. Optional: `parent_group_id` (nests it under another group; 400 if that
group does not exist) and `contact_ids` (initial members; 400 if any id does not exist).
Groups have no description field. The group schemas ignore keys they do not define, so a
`description`, or a misspelt optional key (`contact_idz` leaves the group with no
members), gets a 201 and is silently dropped (sr-assistant `schemas/group.py` at
`b9d1f13`). A missing or misspelt `name` is a 422.

### Update a Group

```
PATCH https://donor-management.fly.dev/api/v1/groups/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
Body: { "name": "..." }
```

Takes `name` and/or `parent_group_id`; omitted keys are left alone. `parent_group_id: null`
makes it a top-level group; a null `name` is a 422. A parent that does not exist, is the
group itself or would make a cycle is a 400. Unknown keys are dropped silently, as on create.

### Delete a Group

```
DELETE https://donor-management.fly.dev/api/v1/groups/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
```

Deleting a group does not delete its member contacts.

### Add Contacts to a Group

```
POST https://donor-management.fly.dev/api/v1/groups/{id}/contacts
Header: X-API-Key, on standard input (see *Sending the key*)
Body: {
  "contact_ids": [42, 43, 87]
}
```

### Remove Contacts from a Group

```
DELETE https://donor-management.fly.dev/api/v1/groups/{id}/contacts
Header: X-API-Key, on standard input (see *Sending the key*)
Body: {
  "contact_ids": [42]
}
```

## Important Notes

- Agent API keys cannot read or write `confidential_notes`, a field on history entries and
  tasks (contacts have none): it is left out of responses and silently dropped from writes.
  This is by design.
- Always diff a donor write; never trust the response status. The contact wrapper prints
  the diff for you; for every other write, GET the record before and after and compare.
- `PATCH /api/v1/contacts/{id}` updates the contact's own fields only and leaves omitted
  fields alone; it does not touch addresses, phones or emails (`ContactUpdate` has no such
  keys; #46's `test_update_contact_cannot_touch_nested_rows` pins it). Those are corrected one row
  at a time through the sub-resource routes above (sr-assistant#46).
- The `file_as` field controls sort order. Convention: "LastName, FirstName" for individuals, org name for organizations.

## API Reference

Notes on the endpoint are in `/workspace/TOOLS.md`; for the key, see *Sending the key* above.
Auth: `X-API-Key` header (agent_readwrite key required for writes).
Base URL: `https://donor-management.fly.dev`

**Contacts:**
```
GET    /api/v1/contacts              — search/list contacts (?search=query)
GET    /api/v1/contacts/{id}         — contact detail
POST   /api/v1/contacts              — create contact
PATCH  /api/v1/contacts/{id}         — update contact (own fields only; via the wrapper)
GET    /api/v1/contacts/{id}/merge-preview — what a merge would move (?merge_id=N)
POST   /api/v1/contacts/{id}/merge   — merge a duplicate into {id} and delete it
DELETE /api/v1/contacts/{id}         — delete contact (human key only)
```

**Contact addresses / emails / phones** (sr-assistant#46; see *Availability* above):
```
GET    /api/v1/contacts/{contact_id}/{addresses|emails|phones}
POST   /api/v1/contacts/{contact_id}/{addresses|emails|phones}
PATCH  /api/v1/contacts/{contact_id}/{addresses|emails|phones}/{row_id}
DELETE /api/v1/contacts/{contact_id}/{addresses|emails|phones}/{row_id}
```

**Groups:**
```
GET    /api/v1/groups                — list groups
GET    /api/v1/groups/{id}           — group with members
POST   /api/v1/groups                — create group
PATCH  /api/v1/groups/{id}           — update group
DELETE /api/v1/groups/{id}           — delete group
POST   /api/v1/groups/{id}/contacts  — add contacts to group
DELETE /api/v1/groups/{id}/contacts  — remove contacts from group
```
