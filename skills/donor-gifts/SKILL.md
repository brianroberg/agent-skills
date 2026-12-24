---
name: donor-gifts
description: "Use when the user asks about giving data: 'who gave recently?', 'giving report', 'how much has [name] given?', 'record a gift', 'gift history', 'donations this year', 'how is the [appeal] campaign doing?', or wants to query or record gifts in the donor management system."
---

# Donor Gifts — Giving Data & Manual Entry

Query giving history and record manual gifts (e.g., IRA distributions, stock transfers) that don't come through the automated DonorHub sync.

## Invocation Triggers

**Queries:** "who gave recently?," "giving report," "how much has [name] given?," "gift history," "donations this year."

**Recording:** "record a gift," "log a donation," "enter an IRA distribution," "[name] gave $500."

**Campaigns:** "how is the [appeal] campaign doing?," "set up a campaign for the spring appeal," "which gifts came in under [campaign]?"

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

## Querying Gifts

### List Gifts

```
GET https://donor-management.fly.dev/api/v1/gifts
Header: X-API-Key, on standard input (see *Sending the key*)
```

Returns the newest 100 by default. Page with `skip` and `limit` (at most 500), one request at a
time; for a total, use *Giving Totals*. Filter by contact:

```
GET https://donor-management.fly.dev/api/v1/gifts?contact_id={id}
Header: X-API-Key, on standard input (see *Sending the key*)
```

### Gift Detail

```
GET https://donor-management.fly.dev/api/v1/gifts/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
```

Returns full gift record including splits (campaign/promise allocation).

### Contact Giving Summary

The most efficient way to get giving stats — computed server-side:

```
GET https://donor-management.fly.dev/api/v1/contacts/{id}/summary
Header: X-API-Key, on standard input (see *Sending the key*)
```

Returns:
- Lifetime giving total
- Year-to-date giving
- Last 12-month giving
- Last gift date and amount
- Active pledge totals

### Giving Totals

Totals by period, or by donor, without adding up gifts by hand:

```
GET https://donor-management.fly.dev/api/v1/giving/totals?group_by=month&from_date=2026-01-01&to_date=2026-12-31
Header: X-API-Key, on standard input (see *Sending the key*)
```

`group_by` is required: `month`, `year` or `contact`. Both dates are inclusive and optional.
With both, a month or year table has a row for every period, zeros included; with one missing
it lists only periods with gifts. `exclude_deceased=true` and `exclude_never_ask=true` leave
those contacts' gifts out, and `contact_id` (repeatable) keeps only the contacts named.

The response's `rows` list has one row per period or contact. Each carries `period` (or `contact_id` and `file_as`), `total` (a string), `gift_count` and
`donor_count`. A reversal is a negative gift and nets against the one it reverses.

`compare=previous_year` needs both dates and adds `prior_total`, `prior_gift_count` and
`prior_donor_count` for the same window a year earlier. With `group_by=contact` it also lists
donors who gave then and not now, with `total` zero: that is the lapsed-donor list.

### Many Contacts at Once

One row per contact with the `giving` and `activity` figures of the summary above (pledges are
not included). Use it for "who hasn't given since …" or "who have I had no personal contact with
this year" instead of reading contacts one by one:

```
GET https://donor-management.fly.dev/api/v1/contacts/summaries?last_gift_before=2025-12-31&exclude_deceased=true&sort=lifetime_total&order=desc&limit=500
Header: X-API-Key, on standard input (see *Sending the key*)
```

Filters combine with AND, and each date includes the day named:
- **Giving:** `last_gift_after`, `last_gift_before`, `never_given`, `min_twelve_month_total`,
  `monthly_streak_since` (a date), `yearly_streak_since` (a year). `last_gift_before` leaves out
  contacts who have never given; ask for those in a request of its own with `never_given=true`,
  without `last_gift_before`.
- **Activity:** `last_ask_before`, `last_contact_before`. `last_ask_before` includes contacts
  never asked; an ask counts only if its history entry was flagged `is_challenge`.
  `last_contact_before` reads `last_personal_contact_date`: the newest history entry whose type
  counts as a call, letter or visit (newsletter mailings are left out, and as seeded the Email,
  Text and Note types do not count). It includes contacts with no such entry. It is not "last
  called": for calls, read `activity.last_call_date` on each row.
- **Who:** `contact_id` (repeatable), `exclude_deceased`, `exclude_never_ask`.

`sort` takes `file_as` or a figure's name. Page with `skip` and `limit` (default 100, at most 500),
one request at a time: every page recomputes the whole table. `include=totals_by_year` adds
each contact's giving by calendar year.

## Pledges

A pledge is what a donor has said they will give, on a schedule; gifts are what arrived.
For "what pledge is recorded for [name]?" run the script, which does the search, the
pledge read and the frequency lookup in one go and prints one line per pledge:

```
python3 /home/claude/.claude/skills/agent-skills/skills/donor-gifts/scripts/pledges.py "Pat Example"
python3 /home/claude/.claude/skills/agent-skills/skills/donor-gifts/scripts/pledges.py --contact-id 900001
```

(The absolute path is the deployed checkout; sessions run from `/workspace`, so a
repo-relative path would not resolve. `900001` is a placeholder, not a real contact.)

```
Example, Pat (contact 900001) — 1 pledge
  #501  $1,200.00 Annual since 2024-02-01 — current, good until 2026-12-31; last gift $1,250.00 on 2025-12-15
```

Read-only; `DONOR_API_KEY` from the environment, sent only over https and never on a
redirect; two requests, one at a time (a third, the frequency table, only for a
`frequency_id` outside the table below). Several name matches are listed with their ids
and the script exits 2 — rerun with `--contact-id`; an unknown `--contact-id` is also
exit 2 (`no contact N`), and 3 means the API failed. Ended pledges print `ended <date>`;
a fixed-term pledge still running prints its status and `through <date>`; a raised or
new pledge with no gift yet prints `awaiting first gift since <date>` — a raise sets that
field by TntConnect's Pledge Received rule; the retroactive-raise correction is in the
workspace `TOOLS.md`, SR Assistant section. `--json` prints the raw rows.

The raw reads, if you need a field the report leaves out:

```
GET /api/v1/pledges?contact_id={id}&active_only=false
GET /api/v1/pledges/frequencies
Header: X-API-Key, on standard input (see *Sending the key*)
```

`GET /api/v1/pledges` defaults to `active_only=true`. Each row carries `amount` (a string),
`frequency_id`, `start_date`, `end_date`, `is_active`, `awaiting_first_gift_since`,
`campaign_id`, and a `status` object (`state` such as `current` or `outstanding`,
`good_until`, `last_gift_date`, `last_gift_amount`, `behind_periods`), computed by TntConnect's
Good Until rule. `frequency_id` maps through the frequency table, stable since the
February 2026 migration (the script reads the live table and falls back to this one):

| id | name | months |
|---|---|---|
| 1 | Monthly | 1 |
| 2 | Quarterly | 3 |
| 3 | Semi-Annual | 6 |
| 4 | Annual | 12 |
| 5 | Bi-Monthly | 2 |
| 6 | Quad-Monthly | 4 |
| 7 | Biennial | 24 |
| 8 | Weekly | 0.23 |
| 9 | Fortnightly | 0.46 |

Pledge writes (create, raise, end), pledge totals, the fulfillment report and the pledge history
are in `donor-sync`.

## Campaigns

A campaign is TntConnect's appeal idea: a label that gifts (through their splits), pledges,
history entries and tasks can carry, so one appeal's asks, commitments and giving can be
read together. The routes are live (brianroberg/sr-assistant#42, merged 2026-09-17), but
**as of 2026-10-19 no campaigns exist in production** (`GET /api/v1/campaigns` returned `[]`
that day). That is a snapshot, not a rule: call the list rather than assume, and treat an
empty result as expected rather than an error until Brian has created one.

Reads:

```
GET https://donor-management.fly.dev/api/v1/campaigns?is_active=true
GET https://donor-management.fly.dev/api/v1/campaigns/{id}
GET https://donor-management.fly.dev/api/v1/campaigns/{id}/summary
Header: X-API-Key, on standard input (see *Sending the key*)
```

The list comes newest first; `is_active` is optional, and `skip`/`limit` page it (default
100, max 500). A list row carries `id`, `name`, `is_active`, `begin_date`, `end_date`,
`monthly_goal`, `special_gift_goal` and `is_umbrella`; the detail adds `description`,
`created_at` and `updated_at`. The goals and the summary's amounts are strings, as pledge
amounts are. List and detail also carry `goal`, which repeats `monthly_goal` (see *Writes* below).

The summary is computed server-side, like the contact summary above. It returns
`campaign_id`, `as_of` (today's date in Eastern time when it answered; the summary takes
no date parameter, so a figure as of a past date is not available from it) and three objects:
- `asks` — history entries carrying the campaign: `total`, `challenge`, `non_challenge`,
  `by_result` (rows of `{history_result_id, count}`, the null result last),
  `distinct_contacts_asked` (people on `is_challenge` entries, each once) and
  `distinct_contacts_all`.
- `commitments` — pledges carrying it: `count`, `active_count`, `monthly_equivalent`,
  `active_monthly_equivalent` (amount ÷ frequency months, rounded to the cent per pledge,
  then summed; the active pair counts pledges still in force on `as_of`).
- `gifts` — gift splits carrying it: `split_count`, `total`.

A gift gets its label when it is created: `POST /api/v1/gifts` (under *Recording Manual
Gifts*) takes a `splits` array, each entry `{"campaign_id": 900010, "amount": 500.00}`
(a split may instead carry `promise_id`, applying it to a pledge). The create route accepts both
keys on one split, but do not send both: the app's rule is that a pledge's gifts are not linked
to a campaign, the pledge is, and the link route below refuses that combination. Put the
campaign on the pledge. When Brian asks for a gift "under" an appeal, send the split in the
POST. A gift already recorded, synced ones included, is linked with its own route:

```
PATCH https://donor-management.fly.dev/api/v1/gifts/{id}/campaign
Header: X-API-Key, on standard input (see *Sending the key*)
Body: { "campaign_id": 900010 }
```

`campaign_id` is required; `null` unlinks. A gift with no split gets one for its full amount;
a gift with one split has that split's campaign set, replacing any it had. It is a 409 when
the gift has two or more splits, and a 409 when linking a gift whose one split pays a pledge (put
the campaign on the pledge instead); `null` still unlinks such a split. An unknown campaign is a
400. A refusal changes nothing.

Attribution changes how the pledge standing reads the gift (TntConnect's rule, in the
API's commitment-status service): a campaign-linked gift counts toward a pledge whose
period is six months or longer (semi-annual, annual, biennial) and is left out of the
standing of a shorter one (weekly through quad-monthly). A monthly donor's regular gift
recorded under an appeal therefore reads as a missed period. Attribute a gift when Brian
means it as an appeal gift, and say so when the donor has a short-period pledge.

Each list endpoint that carries the label filters by it (`900010` is a placeholder, not a
real campaign). The history, task and pledge reads and writes themselves are documented
in `donor-log`, `donor-tasks` and `donor-sync` without the campaign label; the label is
this section's. `campaign_id` is an optional key on the POST and PATCH bodies for history
entries (`donor-log`), tasks (`donor-tasks`) and pledges (`donor-sync`): add it to that
skill's body to log an ask, task or commitment under an appeal, send `"campaign_id": null`
on PATCH to detach one, and expect a 400 for an id that does not exist
(`Invalid campaign_id` on history entries and tasks, `Campaign 900010 not found` on pledges):

```
GET /api/v1/gifts?campaign_id=900010
GET /api/v1/pledges?campaign_id=900010
GET /api/v1/history?campaign_id=900010
GET /api/v1/tasks?campaign_id=900010
Header: X-API-Key, on standard input (see *Sending the key*)
```

A campaign can also hold **targets**, the contacts it means to ask:

```
GET    https://donor-management.fly.dev/api/v1/campaigns/{id}/targets
POST   https://donor-management.fly.dev/api/v1/campaigns/{id}/targets
DELETE https://donor-management.fly.dev/api/v1/campaigns/{id}/targets/{contact_id}
Header: X-API-Key, on standard input (see *Sending the key*)
Body (POST): { "contact_ids": [42, 43] }
```

The POST takes 1 to 500 ids and answers with the campaign's whole target list; a contact
already on it stays as it was. An unknown contact is a 400 that names it, and nothing is added.
The DELETE takes one contact off (204; 404 if it was not a target). Whatever that contact's
gifts and history entries already carry stays attributed.

An ask counts in the summary's `challenge` and `distinct_contacts_asked` when the history
entry carries `is_challenge: true` as well as `campaign_id`; with `campaign_id` alone it
counts in `total` and `distinct_contacts_all`. Set `is_challenge` when logging an ask under
an appeal (`donor-log`'s example body leaves it false).

The gifts filter lists whole gifts that have at least one split under the campaign (each
once), with the gift's full `amount`; the summary's `gifts.total` sums the attributed split
amounts. The two differ when a gift is split across campaigns, so report the summary
figure as the campaign's giving and the list as the gifts behind it.

**Writes** (agent_readwrite key). Send one when Brian asked for that specific change; if
the permission check refuses it, write out the exact request — route, id and body — and
hand it to him rather than retrying another way.

```
POST https://donor-management.fly.dev/api/v1/campaigns
Header: X-API-Key, on standard input (see *Sending the key*)
Body: {
  "name": "Spring Appeal (example)",
  "description": "Placeholder campaign for the skill text",
  "begin_date": "2026-03-01",
  "end_date": "2026-05-31",
  "monthly_goal": 600.00,
  "special_gift_goal": 5000.00,
  "is_umbrella": false
}
```

`name` is required (1–100 characters); the other keys are optional, `is_active` defaults to true
and `is_umbrella` to false. Returns 201 with the full campaign. Both writes run the begin/end
ordering check and answer 422 when it fails. An unknown key is dropped without an error, so
read the campaign back and compare.

**Goals.** `monthly_goal` is new monthly support, as a monthly equivalent; `special_gift_goal` is
special gifts, as a total. If Brian gives one figure and it is not clear which he means, ask. Each
is a positive amount (`0` is a 422) with at most two decimal places; to remove one on PATCH send
`null`, not `0`. `goal` is the deprecated name of `monthly_goal`: it still works for now, so a total
sent as `goal` is saved as a monthly figure. The API keeps it for one release, so do not send it. A
body with both is a 422 unless they agree.

**Umbrella.** `is_umbrella: true` marks a campaign that covers a year of new support. On the web
campaign page its totals take in the new pledges and raises that began in its dates, whichever
campaign carries them or none, but only the special gifts tagged to it; `/summary` counts only rows that carry the campaign, an umbrella included, so
do not report an umbrella's summary as the year's total. Either write is a 409 when two umbrella
campaigns would share a day; it names the other one and saves nothing. An inactive one counts, and a
missing date is open on that side, so an umbrella with no dates overlaps every other.

```
PATCH https://donor-management.fly.dev/api/v1/campaigns/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
Body: { "is_active": false }
```

PATCH is the update verb (sr-assistant#19). `PUT` is a deprecated alias of the same handler for a
contact, gift, history entry, task, group, pledge or campaign. An omitted key is untouched, and an explicit null for `description`, `begin_date`,
`end_date`, `monthly_goal` or `special_gift_goal` clears it. A null `name`, `is_active` or
`is_umbrella` is a 422.

```
DELETE https://donor-management.fly.dev/api/v1/campaigns/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
```

Deletes the campaign and its target list (204). While a gift split, pledge, pledge period,
history entry or task still references it the API refuses with 409; its `detail` names each
kind of referrer with the route that moves it, and the attributions are not nulled. A second 409, "still referenced by rows written after the
reference check", means a reference landed mid-delete: retry once those rows are
reassigned. Pledges, history entries, tasks and pledge periods are moved off it with their own
PATCH (`campaign_id`), and a gift with `PATCH /api/v1/gifts/{id}/campaign`. A gift with two or
more splits cannot be changed through the API, short of deleting and re-creating it, which
*Deleting Gifts* rules out for a synced one. To retire an appeal that has activity under it,
set `is_active: false` instead.

## Recording Manual Gifts

For gifts that don't come through DonorHub sync (IRA distributions, stock transfers, in-kind gifts, checks received directly):

### Step 1: Find the Contact

```
GET https://donor-management.fly.dev/api/v1/contacts?search=<name>
Header: X-API-Key, on standard input (see *Sending the key*)
```

### Step 2: Create the Gift

```
POST https://donor-management.fly.dev/api/v1/gifts
Header: X-API-Key, on standard input (see *Sending the key*)
Body: {
  "contact_id": 42,
  "gift_date": "2026-03-01",
  "amount": 500.00,
  "memo": "IRA distribution",
  "payment_method": "check"
}
```

**Fields:**
- `contact_id` (required) — donor's contact ID
- `gift_date` (required) — date the gift was received (ISO date)
- `amount` (required) — gift amount as a decimal
- `memo` — description/purpose of the gift
- `payment_method` — how the gift was made (check, cash, stock, wire, etc.)
- `splits` — optional list of `{campaign_id, promise_id, amount}` allocations (see
  *Campaigns*); split amounts may sum to less than `amount` but not more (422), and a
  `campaign_id` or `promise_id` that does not exist is a 400

**Important:** Do NOT set `external_gift_code` for manual gifts — leave it null. This field is used by the DonorHub sync to track imported gifts. Setting it on a manual gift could cause sync conflicts.

### Step 3: Confirm

> Recorded: $500.00 gift from John Smith on Mar 1 (IRA distribution)

## Updating Gifts

```
PATCH https://donor-management.fly.dev/api/v1/gifts/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
Body: { "memo": "...", "payment_method": "..." }
```

Send only the keys you change; an omitted key is untouched. The route also takes `gift_date` and
`amount`, for a mistake in a gift entered by hand; an `amount` below the sum of the gift's
splits is a 422. **Do not change either on a synced gift** (one with `external_gift_code` set):
the next DonorHub sync sees the gift as already imported and does not put the real values back
(sr-assistant#170). Tell Brian what looks wrong instead. An unknown key, `splits` included, is
dropped with a 200, so read the gift back and compare.

## Deleting Gifts

```
DELETE https://donor-management.fly.dev/api/v1/gifts/{id}
Header: X-API-Key, on standard input (see *Sending the key*)
```

Only for manual gifts entered in error. Never delete synced gifts (those with `external_gift_code` set): the API refuses with a 409, its `?force=true` override is for human keys, and the sync brings a deleted gift back only if it is dated within about its last 30 days.

## Presentation

Format currency amounts consistently:
- `$1,250.00` (always two decimal places)
- Use comma separators for thousands

When showing giving history, format as a table:

```
Giving History — John Smith
─────────────────────────────────
Date        Amount      Memo
Mar 1       $500.00     IRA distribution
Jan 15      $200.00     Monthly pledge
Dec 20      $1,000.00   Year-end gift
─────────────────────────────────
YTD: $700.00 · Lifetime: $12,500.00
```

## API Reference

Notes on the endpoint are in `/workspace/TOOLS.md`; for the key, see *Sending the key* above.
Auth: `X-API-Key` header (agent_readwrite key required for writes).
Base URL: `https://donor-management.fly.dev`

**Query:**
```
GET /api/v1/gifts                   — list gifts (?contact_id=N)
GET /api/v1/gifts/{id}              — gift detail (with splits)
GET /api/v1/contacts/{id}/summary   — computed giving stats
GET /api/v1/contacts/summaries      — the same figures, one row per contact, filtered
GET /api/v1/giving/totals           — totals by month, year or contact (?group_by=)
GET /api/v1/pledges                 — list pledges (?contact_id=N&active_only=false)
GET /api/v1/pledges/frequencies     — frequency ids → names (table above)
GET /api/v1/campaigns               — list campaigns (?is_active=true|false)
GET /api/v1/campaigns/{id}          — campaign detail
GET /api/v1/campaigns/{id}/summary  — asks, commitments and gifts attributed to a campaign
GET /api/v1/campaigns/{id}/targets  — contacts the campaign means to ask
```

`?campaign_id=N` also filters `GET /api/v1/gifts`, `/pledges`, `/history` and `/tasks`.

**Write:**
```
POST   /api/v1/gifts                — create manual gift
PATCH  /api/v1/gifts/{id}           — update gift (send only the keys you change)
PATCH  /api/v1/gifts/{id}/campaign  — link a gift to a campaign (null unlinks)
DELETE /api/v1/gifts/{id}           — delete gift
POST   /api/v1/campaigns            — create campaign (201)
PATCH  /api/v1/campaigns/{id}       — update campaign (omitted keys untouched)
DELETE /api/v1/campaigns/{id}       — delete campaign (204; 409 while anything references it)
POST   /api/v1/campaigns/{id}/targets — add target contacts
DELETE /api/v1/campaigns/{id}/targets/{contact_id} — take one off
```
