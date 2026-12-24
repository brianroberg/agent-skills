---
name: donor-sync
description: "Use when the user asks about syncing donations, DonorHub sync, sync status, pending sync items, pledges, monthly support totals, mailing lists, or export: 'sync donations', 'run sync', 'sync status', 'any pending sync items?', 'show pledges', 'who is behind on their pledge?', 'pledge history', 'monthly support total', 'export mailing list'."
---

# Donor Sync — DonorHub Sync & Pledge Management

Trigger and monitor DonorHub sync operations, manage pledges, and export mailing lists.

## Invocation Triggers

**Sync:** "sync donations," "run sync," "sync status," "any pending sync items?," "resolve sync conflicts."

**Pledges:** "show pledges," "[name]'s pledge," "create a pledge," "pledge frequencies," "who is behind on their pledge," "pledge history," "monthly support total."

**Export:** "export mailing list," "newsletter recipients."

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

## Writes and the permission check

**Send the write when Brian asked for that specific change.** The writes in this skill are
triggering a sync or an address pull, resolving a pending item, creating, updating,
deactivating or deleting a pledge, and correcting a pledge period.

**If the permission check refuses a write, do not retry it another way** (another tool, a
script, a reworded command). Write out the exact request — route, ids and body — and hand
it to Brian.

## DonorHub Sync

The donor management system syncs gifts and contact data from DonorHub (an external donation processing platform). Sync can be triggered manually and produces a log of what was imported.

### Trigger a Sync

```
POST https://donor-management.fly.dev/api/v1/sync/trigger
Header: X-API-Key, on standard input (see *Sending the key*)
```

Runs the donation import from DonorHub inside the request and returns when it finishes —
there is no background job, so raise the 60 s `--max-time` of *Sending the key* to 570 and
give the Bash call `timeout: 600000`. A success returns
`"status": "success"` with the run's counts: `imported`, `created` (new contacts),
`skipped_duplicates`, `skipped_errors`, `skipped_resolved`, `skipped_malformed` and
`held_for_review` (donations not imported because each looks like a gift entered by hand; see
*Pending Sync Items*). A 400 means DonorHub is not connected or no profile code is configured. A 500
(`sync failed; see server log`) means the run failed: *Check Sync Status* shows it as
`failed`, but the reason is only in the server log.

On 2026-09-22 this call was refused by the assistant's own permission rules, not by the API
(sr-assistant#67, which does not say how it was requested). If it is refused, follow
*Writes and the permission check*: ask Brian to run the sync himself — the web sync page
has a **Sync Now** button.

### Pull Addresses from DonorHub

```
POST https://donor-management.fly.dev/api/v1/sync/trigger-addresses
Header: X-API-Key, on standard input (see *Sending the key*)
```

Pulls contact addresses **from** DonorHub (the upstream donation-processing system, which
Brian does not control) into the donor management system. Like the donation sync, it runs
inside the request, so raise the 60 s `--max-time` of *Sending the key* to 570 and give the
Bash call `timeout: 600000`. It only *creates* an address for a contact with no primary address.
Where there is one, each non-blank DonorHub field that differs from it becomes an
`address_conflict` pending item for manual review rather than an overwrite. A DonorHub row
whose donor has no local DonorHub donor link (for the configured organization code) becomes
an `unmatched_donor` item. The person may already exist as a contact, so don't create a
contact to "match" it: that makes a duplicate and still adds no link.

To correct a contact's address, use the `donor-contact-manage` skill's address routes
(*Addresses, emails and phones (sub-resource routes)*, from sr-assistant#46), and PATCH the
address rather than deleting and re-adding it. Deleting a contact's primary address
promotes another of its addresses, and a re-added one is not primary unless sent
`is_primary: true`. Deleting its only address leaves it with none, and the next address
pull that returns that donor's DonorHub row creates a primary from DonorHub's (possibly
stale) record.

### Check Sync Status

```
GET https://donor-management.fly.dev/api/v1/sync/status
Header: X-API-Key, on standard input (see *Sending the key*)
```

Returns:
- `connected`: true or false (whether a DonorHub access token is stored).
- `last_sync`: the donation watermark, a date (`YYYY-MM-DD`), not the time of the last run.
  A donation run moves it to the current date only if no row was error-skipped.
- `recent_syncs`: the last 10 runs of either kind, each with `type` (`donations` or
  `addresses`), `started_at`, `status` (`running`, `success` or `failed`) and
  `items_imported`. A failed run's reason is only in the server log.

### Pending Sync Items

```
GET https://donor-management.fly.dev/api/v1/sync/pending
Header: X-API-Key, on standard input (see *Sending the key*)
```

Items that need manual review, in an `items` list; each has `id`, `type`, `data` and
`created_at`. The sync writes five types, and `data` is shaped by the type:

- `error_skipped_donation`: a donation row that failed to import. `reason` says why; `row` is
  the row as DonorHub sent it.
- `unmatched_donor`: an address row whose donor has no local DonorHub donor link. It carries
  `people_id` (DonorHub's id for the donor), `reason` and `row`.
- `address_conflict`: one differing address field. It carries `contact_id`, `field_name`,
  `local_value` and `remote_value` (DonorHub's).
- `sync_created_contact`: a contact the sync created because a donation came from a donor with no
  local link. `contact_id` is the new contact, which holds the donation; `acct_name` and
  `people_id` are DonorHub's name and id for the donor. `suggested_matches` lists up to five
  other contacts with the same name (`contact_id`, `file_as`, `reason`). An empty list means no
  identical name, not that the person is new.
- `suspected_duplicate_gift`: a donation the sync held back, **not imported**, because the same
  contact has one hand-entered gift of the same amount dated within 14 days of it. `donation_id`
  and `donation_date` are the donation's; `gift_id` and `gift_date` are the hand-entered gift's;
  `amount` and `contact_id` are common to both.

An item whose stored data cannot be read has `data: null`, the reason in `data_error` and the
stored text in `data_raw`.

### Resolve Pending Item

```
POST https://donor-management.fly.dev/api/v1/sync/pending/{id}/resolve
Header: X-API-Key, on standard input (see *Sending the key*)
Body: { "action": "same_gift", "notes": "Same check, entered by hand first" }
```

Resolves the item by one of the actions its type offers; `notes` is optional. **Which action to
send is Brian's decision, not yours.** Show him the item and what each action would do, and send
the one he picks for that item. The API has no route that puts a resolved item back in the queue.

| Type | Actions |
|---|---|
| `sync_created_contact` | `new_supporter`, `merge_into`, `acknowledge` |
| `suspected_duplicate_gift` | `same_gift`, `separate_gift` |
| `address_conflict` | `keep_local`, `acknowledge` |
| `error_skipped_donation` | `acknowledge` |
| `unmatched_donor` | `acknowledge` |

**Contact the sync created.** `new_supporter` records that the contact is a new person;
`acknowledge` clears the item without saying so. Neither changes the contact. `merge_into` is for
a person who was already a contact: see *Merge a contact the sync created* below before sending it.

**Suspected duplicate gift.** `same_gift` writes the donation's id on the hand-entered gift, which
keeps its date and amount and counts as a synced gift from then on. `separate_gift` imports the
donation as a second gift and opens any thank-you task a new gift would. A wrong answer changes the
donor's giving: `same_gift` sent for two real gifts loses one, and `separate_gift` sent for one gift
counts it twice.

**Address conflict.** `keep_local` keeps our value, and that same DonorHub value is not queued again
for that field; a different one is. `acknowledge` only records that someone has looked: a difference
still live when DonorHub next sends the row is queued again. If Brian wants DonorHub's value,
correct the address first (`donor-contact-manage`), then send `acknowledge`.

**Failed donation.** For an `error_skipped_donation`, `acknowledge` is not just
bookkeeping: the donation sync stops treating that row as an error, which releases the
donation watermark, and the row still won't import. Resolve one only once the donation is
accounted for (fixed in DonorHub and re-synced, entered by hand, or confirmed not to
exist); resolving it just to clear the queue silently accepts a missing gift.

**Unmatched donor.** `acknowledge` only records that someone has looked; if DonorHub sends the row
again and the donor still has no link, it is queued again.

**Name the action each time.** A call with no body, or none of its keys is `action`, acknowledges
the item. Unknown keys are ignored, so a misspelt `action` key acknowledges it too. A
`suspected_duplicate_gift` cannot be acknowledged, so either call is a 422 there. Check that the
response's `resolution` is the action you sent (`acknowledged` for `acknowledge`).

**Refusals**, each changing nothing and saying why: 422 when the type does not offer the action or
the item's data cannot be used, 404 when there is no such item, and 409 when it is already resolved,
the donation is already recorded, or the gift or contact it names is gone or has changed since it
was queued. Tell Brian about a 409 rather than trying another action. If the answer never arrived,
read the pending list before sending again: a resolved item is no longer in it.

#### Merge a contact the sync created (`merge_into`)

This deletes the contact the sync created (`contact_id` in the item's `data`) and moves what it holds
to the contact you name. **It cannot be undone, and nothing checks that the two are the same
person.** So:

1. Send it only when Brian has confirmed the exact pair: show him both names and ids and which one
   goes, and tell him that the merge cannot be undone. `suggested_matches` compares names only, so a
   match there is a question for him, not an answer.
2. Check that the id still names the contact the sync created: its GET should show an
   `external_donors` row whose `donor_code` is the item's `people_id`. If not, stop and tell Brian,
   because a deleted contact's id can be given to a new one.
3. Look for one gift recorded on both contacts, because the merge would count it twice. The sync
   compares a donation only with gifts on its own contact, so it does not hold one that Brian entered
   by hand on the other, and the total checked in step 6 would not show it. Read
   `GET /api/v1/gifts?contact_id={id}&limit=500` for each contact and pair the gifts of the
   same amount dated within 14 days of each other. Then read both gifts of a pair
   (`GET /api/v1/gifts/{id}`) and show Brian each pair where at least one has a null
   `external_gift_code`; two codes are two separate donations. If he says a pair is one gift, agree
   with him what happens to the hand-entered one, the one with no code. *Deleting Gifts* in
   `donor-gifts` covers a delete, which takes its campaign or pledge split too. If he wants a delete,
   save the hand-entered gift's GET under `local/donor-backups/`. If it has a campaign split, ask him
   whether to carry the campaign to the synced gift. The delete itself waits for step 6.
4. Follow steps 2 to 5 of *Merge a Duplicate Contact* in `donor-contact-manage` (save the records,
   read the preview, compare the fields, ask Brian, set the values he chose). The sync's contact is
   the duplicate.
5. Send this in place of its step 6. `merge_into` is the contact to keep:
   ```
   POST https://donor-management.fly.dev/api/v1/sync/pending/{id}/resolve
   Header: X-API-Key, on standard input (see *Sending the key*)
   Body: { "action": "merge_into", "merge_into": 42 }
   ```
6. Check the result as its step 7 says. The response carries `merged_into`, `deleted_id` and the
   preview's counts, and the item is resolved in the same step. Then do what he agreed to in step 3.
   Before a delete, check that the synced gift's GET shows the kept contact's `contact_id`; if it does
   not, stop and tell Brian. Carry the campaign over if he said so
   (`PATCH /api/v1/gifts/{id}/campaign` on the synced gift), then delete the hand-entered gift. Check that
   its GET now answers 404 and that the lifetime gift count is one lower than the total just checked, for
   each gift deleted.

It is a 422 without `merge_into` or when that is the sync's own contact, a 404 when the contact to keep does
not exist, and a 409 when both hold an open-ended pledge or the sync's contact is gone or has changed.
After a 409, do not send the plain merge route instead: tell Brian. If he wants to keep the sync's contact and
delete the other, this is the wrong action, because it keeps the one you name: use the plain merge,
then resolve this item with the action he picks.

## Pledge Management

Pledges represent ongoing giving commitments from donors (monthly, quarterly, annual, etc.).

### List Pledges

```
GET https://donor-management.fly.dev/api/v1/pledges
Header: X-API-Key, on standard input (see *Sending the key*)
```

Filter by contact:
```
GET https://donor-management.fly.dev/api/v1/pledges?contact_id={id}
Header: X-API-Key, on standard input (see *Sending the key*)
```

Defaults to active pledges only; add `&active_only=false` to include ended ones. For a one-command read of a contact's pledges use `donor-gifts` (`scripts/pledges.py`).

### Pledge Detail

```
GET https://donor-management.fly.dev/api/v1/pledges/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
```

Returns pledge with frequency info, start date, total pledged, total received.

### Pledge Frequencies

```
GET https://donor-management.fly.dev/api/v1/pledges/frequencies
Header: X-API-Key, on standard input (see *Sending the key*)
```

Returns the nine frequencies (`{id, name, months}`); the table is inlined in `donor-gifts` under Pledges.

### Create a Pledge

```
POST https://donor-management.fly.dev/api/v1/pledges
Header: X-API-Key, on standard input (see *Sending the key*)
Body: {
  "contact_id": 42,
  "amount": 200.00,
  "frequency_id": 1,
  "start_date": "2026-03-01",
  "notes": "Committed during spring campaign"
}
```

### Update a Pledge

```
PATCH https://donor-management.fly.dev/api/v1/pledges/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
Body: { "amount": 250.00, "notes": "Increased from $200" }
```

**Send only the keys you change.** You change nothing you leave out, though a raise can still set
`awaiting_first_gift_since` (below). Since sr-assistant#163
(merged 2026-12-01), any other key is a 422 that names it, and nothing is saved. Before #163 an
unknown key was dropped with a 200, which read as saved (sr-assistant#160). The keys an update takes:

- `amount`, `frequency_id`, `start_date`, `end_date`, `notes`: the pledge's own terms. An explicit
  `end_date: null` reopens a closed pledge.
- `effective_date`: the day a change of `amount` or `frequency_id` took effect, for the pledge
  history (default today; never later than today; only with one of those two, and not with
  `correction`).
- `correction`: `true` when the new terms fix a mistake rather than record a change. The current
  period is edited in place, and a correction does not reopen "No Gifts Recorded".
- `awaiting_first_gift_since`: a change that raises the monthly equivalent (a higher amount or a
  more frequent schedule) sets it to the change's effective date: `effective_date`, or today. A
  `correction` never sets it. Send `null` with a raise the donor has already been giving at.
- `campaign_id`: the campaign the pledge counts toward; `null` clears it.

Other refusals, each saving nothing and saying why: a 409 when `end_date: null` would give the
contact a second open-ended pledge, a 409 when `effective_date` is before the current terms began,
and a 400 for an unknown `frequency_id` or `campaign_id`.

Never send back a pledge you read with `GET`. Its read-only keys (`id`, `contact_id`, `is_active`,
`status`, `frequency`, `created_at`, `updated_at`) are refused. To end a pledge, use
`/deactivate` below rather than `is_active: false`. `PUT` on the same path still works as a
deprecated alias of `PATCH`.

### Deactivate a Pledge

```
POST https://donor-management.fly.dev/api/v1/pledges/{id}/deactivate
Header: X-API-Key, on standard input (see *Sending the key*)
```

Marks the pledge as inactive. Use when a donor stops their recurring giving. Does not delete — preserves the history.

### Delete a Pledge

```
DELETE https://donor-management.fly.dev/api/v1/pledges/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
```

Only for pledges created in error. Prefer deactivating for pledges that have ended naturally.

Deleting a pledge also deletes the periods of its history that this app recorded (TntConnect's
imported periods stay, tied to no pledge), and the API has no route that adds a period directly
(creating or changing a pledge records its own). So do not delete and re-create a pledge to fix
its terms: use *Update a Pledge* with `correction: true`. The API refuses the delete with a 409
only while a gift split carries the pledge's `promise_id`. At sr-assistant `ca0b7c1` the sync
writes no splits, so the pledge of a donor whose gifts all came from the sync is deleted without
a refusal: check that it is the one Brian means first.

### Pledge Totals

```
GET https://donor-management.fly.dev/api/v1/pledges/summary?since=2026-07-01
Header: X-API-Key, on standard input (see *Sending the key*)
```

Monthly support in force: `count`, `active_monthly_equivalent`, `by_frequency` and
`count_by_state`. The optional `since` adds `new_count_since` and `new_monthly_since`, the
pledges whose `start_date` is on or after that day. A raise to an existing pledge is not
counted there. "In force" means not ended: the total includes pledges not yet started (`pending`)
and pledges with no gift yet (`outstanding`); `count_by_state` gives the counts.

The optional `as_of` grades today's pledge rows as of another day; it is not a record of that
day. It leaves out pledges whose `end_date` is before that day and counts only gifts dated on or
before it. It uses each pledge's amount, frequency and `awaiting_first_gift_since` as they are
now, and a pledge that started after that day is still counted, as `pending`. So for a past day
`active_monthly_equivalent` is not the support that was in force then. For what one contact's
pledge was on a past day, read *Pledge History*.

### Fulfillment Report

```
GET https://donor-management.fly.dev/api/v1/pledges/fulfillment
Header: X-API-Key, on standard input (see *Sending the key*)
```

"Whose pledge is behind?" in one read: every pledge in force, in a `groups` list. Each entry has
`key`, `label`, `count`, `monthly_equivalent` and `rows`; the keys are `61+`, `31-60`, `1-30` (days
late), `no_gifts`, `not_yet_due` and `pending`. The `1-30` group is inside the 30-day grace, so
those pledges read `current` elsewhere. Check `gifts_synced_at` before calling anyone late: a
donor can look late only because gifts have not been synced since. Takes `as_of` too, with the
limits given under *Pledge Totals*: a pledge raised since that day can read `no_gifts` there.

### Pledge History

The periods a contact's pledges have run through: each amount and frequency, and when it held.

```
GET https://donor-management.fly.dev/api/v1/pledge-history?contact_id={id}
Header: X-API-Key, on standard input (see *Sending the key*)
```

`contact_id` is required. Rows come newest first; `recorded_to: null` means the period runs on,
and `promise_id` is the pledge it belongs to (null for a TntConnect period that no pledge holds).

**A donor changed their giving?** Use *Update a Pledge*, which records the new period itself.
Edit a period only when the history is wrong:

```
PATCH https://donor-management.fly.dev/api/v1/pledge-history/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
Body: { "recorded_from": "2026-03-01" }
```

The `{id}` is the period's, not the pledge's. The keys it takes are `amount`, `frequency_id`,
`recorded_from`, `recorded_to` (dates; `recorded_to: null` deletes the end) and `campaign_id`;
any other key is a 422. A period edit can change the pledge row. Editing the period that holds a
pledge's current terms corrects the pledge too: `amount` or `frequency_id` changes the pledge's,
and `recorded_to` sets its `end_date` (a date ends the pledge, `null` reopens it). Moving
`recorded_from` on a pledge's first period can move the pledge's `start_date`, and moving the day
of a raise can move `awaiting_first_gift_since`. `campaign_id` changes the period only. Moving a
start or end also moves the neighbouring period's date with it. So read the contact's history
and pledges back afterwards. A 409 means the change would make the
history contradict itself, or leave the contact with two open-ended pledges; its `detail`
says which, and nothing is saved.

**Do not delete a period.** The API has no route that adds one directly, so a deleted period could
not be put back (sr-assistant#170). Write out which period and why, and hand it to Brian.

## Export

### Mailing List

```
POST https://donor-management.fly.dev/api/v1/export/mailing-list
Header: X-API-Key, on standard input (see *Sending the key*)
```

Streams a CSV of newsletter recipients with mailing addresses. Useful for generating physical mailing labels.

**Human keys only.** It returns 403 `Human access required` to the agent key (sr-assistant
`api/export.py` uses `require_human_read`; sr-assistant#51 records the 403 against the
assistant's key). Do not retry it another way; ask Brian to run the export.

## API Reference

Notes on the endpoint are in `/workspace/TOOLS.md`; for the key, see *Sending the key* above.
Auth: `X-API-Key` header (agent_readwrite key required for sync trigger and writes).
Base URL: `https://donor-management.fly.dev`

**Sync:**
```
POST /api/v1/sync/trigger              — trigger DonorHub sync
POST /api/v1/sync/trigger-addresses    — pull contact addresses from DonorHub
GET  /api/v1/sync/status               — connection state + sync log
GET  /api/v1/sync/pending              — items needing manual review
POST /api/v1/sync/pending/{id}/resolve — resolve a pending item (body: action, notes, merge_into)
```

**Pledges:**
```
GET    /api/v1/pledges                 — list pledges (?contact_id=, ?active_only=)
GET    /api/v1/pledges/{id}            — pledge detail
POST   /api/v1/pledges                 — create pledge
PATCH  /api/v1/pledges/{id}            — update pledge (send only the keys you change)
DELETE /api/v1/pledges/{id}            — delete pledge
GET    /api/v1/pledges/frequencies     — list pledge frequencies
POST   /api/v1/pledges/{id}/deactivate — mark pledge inactive
GET    /api/v1/pledges/summary         — monthly support in force (?since=, ?as_of=)
GET    /api/v1/pledges/fulfillment     — pledges in force by lateness (?as_of=)
GET    /api/v1/pledge-history          — a contact's pledge periods (?contact_id= required)
PATCH  /api/v1/pledge-history/{id}     — correct a period ({id} is the period's)
```

**Export:**
```
POST /api/v1/export/mailing-list       — export newsletter mailing list CSV (human key only)
```
