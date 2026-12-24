---
name: briefing-morning
description: Get a comprehensive morning briefing combining calendar and email summaries
allowed-tools: Bash
---

# Morning Briefing

Get a comprehensive morning briefing combining calendar and email summaries.
This demonstrates multi-agent orchestration where Claude Code synthesizes
information from multiple specialist agents.

## Prerequisites

Requires environment variables:
- `EMAIL_AGENT_URL` - Email agent server
- `CALENDAR_AGENT_URL` - Calendar agent server
- `DONOR_API_KEY` - Donor app API key, for the donor task step

The task-status step does not run its own queries: it calls the `vikunja-*` skills in
Brian's workspace (`/workspace/.claude/skills/`), which carry their own configuration
(`$VIKUNJA_URL`, `$VIKUNJA_TOKEN`).

## Usage

When this skill is invoked, run both queries and present the combined results:

### Step 1: Get Calendar Briefing

**Token.** When `CALENDAR_AGENT_TOKEN` is set, every call to `$CALENDAR_AGENT_URL` below except `/health` sends it as `Authorization: Bearer <token>`, which `curl` reads from standard input (`-H @-`), so the token is never on a command line. When it is unset or empty, no `Authorization` header is sent. Do not add `-v`, `--trace` or `set -x` to these calls: each one prints the header.

The briefing text is at **`.data.briefing`**. `/prepare-briefing` returns an
`LLMResponse` — `{success, data, error}` — so a filter reading `.briefing` prints
literal `null` on a fully successful `200` and the briefing silently comes back
empty.

```bash
resp=$(printf '%s' "${CALENDAR_AGENT_TOKEN:+Authorization: Bearer $CALENDAR_AGENT_TOKEN}" | curl -H @- -sS --max-time 120 -X POST "$CALENDAR_AGENT_URL/prepare-briefing" -w '\n%{http_code}' \
    -H "Content-Type: application/json" \
    -d '{
        "briefing_type": "daily",
        "calendar_id": "robergb@dm.org"
    }')
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ] || [ "$code" != "200" ]; then
    echo "Calendar error: read failed (curl exit $rc, HTTP ${code:-none}) - not an empty calendar"
    printf '%s' "$body" | jq -r '.error // .' 2>/dev/null
else
    printf '%s' "$body" | jq -r '.data.briefing'
fi
```

`data` also carries `briefing_type`, `period` and `event_count`; when the calendar
is clear it is `{"briefing": "Your daily calendar is clear...", "highlights": [],
"preparation_notes": []}` instead. `.data.briefing` is present either way.

### Step 2: Get Unread Emails

**Token.** When `EMAIL_AGENT_TOKEN` is set, every call to `$EMAIL_AGENT_URL` below except `/health` sends it as `Authorization: Bearer <token>`, which `curl` reads from standard input (`-H @-`), so the token is never on a command line. When it is unset or empty, no `Authorization` header is sent. Do not add `-v`, `--trace` or `set -x` to these calls: each one prints the header.

Both reads check the HTTP status **and** the body's `success` flag: when Gmail cannot be
reached, the email agent answers `200` with `success: false` and an empty list.

```bash
resp=$(printf '%s' "${EMAIL_AGENT_TOKEN:+Authorization: Bearer $EMAIL_AGENT_TOKEN}" | curl -H @- -sS --max-time 60 -X POST "$EMAIL_AGENT_URL/search" -w '\n%{http_code}' \
    -H "Content-Type: application/json" \
    -d '{"query": "is:unread", "folder": "INBOX", "limit": 10}')
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ] || [ "$code" != "200" ] || [ "$(printf '%s' "$body" | jq -r '.success')" != "true" ]; then
    echo "EMAIL READ FAILED (curl exit $rc, HTTP ${code:-none}) - the inbox is unknown, not empty"
    printf '%s' "$body" | jq -r '.error // .detail // .' 2>/dev/null
else
    printf '%s' "$body" | jq '.messages'
fi
```

Only `success: true` with an empty list means there is no unread mail. If the read failed,
carry on with the other steps and report the failure as Step 5 says.

Review the returned message stubs (subject, sender, snippet). For any that look urgent or important, get a summary:

```bash
resp=$(printf '%s' "${EMAIL_AGENT_TOKEN:+Authorization: Bearer $EMAIL_AGENT_TOKEN}" | curl -H @- -sS --max-time 120 -X POST "$EMAIL_AGENT_URL/summarize" -w '\n%{http_code}' \
    -H "Content-Type: application/json" \
    -d '{"message_id": "MESSAGE_ID_HERE"}')
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ] || [ "$code" != "200" ] || [ "$(printf '%s' "$body" | jq -r '.success')" != "true" ]; then
    echo "SUMMARIZE FAILED (curl exit $rc, HTTP ${code:-none}) - the summary is missing"
    printf '%s' "$body" | jq -r '.error // .detail // .' 2>/dev/null
else
    if [ "$(printf '%s' "$body" | jq -r '.degraded')" = "true" ]; then echo "DEGRADED SUMMARY"; fi
    printf '%s' "$body" | jq -r '.answer'
fi
```

The summary is at top-level `.answer`; the calendar agent's `data` wrapper is not used here.
If one summary fails, list that message from its stub and say its summary is missing.
`DEGRADED SUMMARY` above a summary means it was cut off or salvaged from the model's reasoning
trace; say so when relaying it.

### Step 3: Task Status Check

Brian's task system is a self-hosted **Vikunja** instance; the retired todo-api
(`gtd-api.fly.dev`) is a read-only archive. **Do not query the task system with `curl`
from this skill.** The query logic lives in exactly one place — the `vikunja-*` skills in
Brian's workspace — and a second copy here is how the two drift apart. Read the relevant
skill's `SKILL.md` before parsing its output.

**Normally one call is enough.** `vikunja-weekly-review`'s data pack returns everything
this step reports, read-only, in a single call:

```bash
cd /workspace
python3 .claude/skills/vikunja-weekly-review/scripts/weekly_review.py --due-days 1 --json
```

From that pack: `inbox.count` (inbox count), `overdue` (overdue counts, hard vs soft),
`hard_due` (deadlines inside the `--due-days` window), `tickler.arrived` (tickler items
surfacing today or earlier). `waiting`, `projects.stalled` and `someday` are also in the
pack — they belong to the weekly review, not to a morning briefing; ignore them here.

Reach past the pack only when it does not carry what is needed:

| Briefing line | Skill | Command (from `/workspace`) |
|---|---|---|
| Which items are overdue or due today, ranked, with area | `vikunja-review-actions` | `python3 .claude/skills/vikunja-review-actions/scripts/review.py --due-within 0` |
| Tickler detail — what arrived, what arrives next | `vikunja-someday-tickler` | `python3 .claude/skills/vikunja-someday-tickler/scripts/someday_tickler.py tickler` |

All three are read-only. Any action arising from the briefing (capturing, completing,
deferring) goes through the matching `vikunja-*` skill, not through this one.

### Step 4: Donor Task Check

```bash
# Pending donor tasks, straight from the donor system
resp=$(printf '%s' "${DONOR_API_KEY:+X-API-Key: $DONOR_API_KEY}" | curl -H @- -sS --max-time 60 -w '\n%{http_code}' \
    "https://donor-management.fly.dev/api/v1/tasks?status=pending")
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ] || [ "$code" != "200" ] || [ "$(printf '%s' "$body" | jq -r 'type' 2>/dev/null)" != "array" ]; then
    echo "DONOR TASK READ FAILED (curl exit $rc, HTTP ${code:-none}) - the donor tasks are unknown, not none"
    printf '%s' "$body" | jq -r '.detail // .' 2>/dev/null
else
    printf '%s' "$body" | jq .
fi
```

The key reaches `curl` on standard input, as the agents' tokens do, so it is never on a command line.
Do not add `-v`, `--trace` or `set -x` here either.

The donor system is the source of truth for these. The old cross-system view
(`/donor-tasks` on the retired todo-api) is gone and has no Vikunja replacement yet —
see the `donor-tasks` skill and Phase C of `/workspace/vikunja-port/CUTOVER-RUNBOOK.md`.

### Step 5: Synthesize

After getting all responses, synthesize them into a coherent briefing that:
- Says so plainly if email was not read: when Step 2 printed `EMAIL READ FAILED`, say near the top that email could not be read, and quote the error it printed. Do not say or imply that there is no mail
- Says the same of donor tasks if Step 4 printed `DONOR TASK READ FAILED`: they could not be read, and the error it printed
- Highlights priorities for the day
- Notes any conflicts between meetings and email deadlines
- Suggests time blocks for email responses
- Reports the Vikunja inbox count and any overdue items
- Surfaces today's tickler items and deadlines
- Lists pending donor follow-ups (thank-you calls, etc.)
- Provides a priority ranking across all four domains (calendar, email, tasks, donor)

## Follow-up Suggestions

After presenting the briefing, the user might ask:
- "Based on that briefing, what should I prioritize today?"
- "Are there any conflicts between my meetings and email deadlines?"
- "Summarize my day in one paragraph"
- "Process my inbox" (→ use the `vikunja-process-inbox` skill)
- "Show me those donor tasks" (→ use the `donor-tasks` skill)
- "What's overdue?" (→ use the `vikunja-review-actions` skill)

## Non-200 responses

calendar-agent's HTTP status now agrees with the body instead of always being
`200`: `403` blocked by policy or rejected by the operator, `404` no such calendar
or event, `422` malformed request, `500` unexpected fault, `502` upstream proxy or
LLM failure, `504` no answer in time. For a read, a non-200 means *the answer is
missing*, not that the calendar is empty. Never present a failed read as "nothing
scheduled".

The email agent is different: a failed read can also come back as **HTTP 200 with
`"success": false`**, an empty `messages` or `answer`, and the reason in `error`. That is why
the Step 2 commands check `.success` as well as the status.

**Do not bolt `-w '\n%{http_code}'` onto a piped `curl ... | jq ...` command.** `jq`
then reads the trailing status line as a second JSON document and dies on it —
`jq: error (at <stdin>:1): Cannot index number with string "events"`, exit status 5,
with whatever it managed to print from the real body left tangled up with the error.
Verified live 2026-09-04 against the deployed agent. Capture the response into a
variable, split off the status, and pipe only the body to `jq`:

```bash
resp=$(curl -sS --max-time 35 -w '\n%{http_code}' "$CALENDAR_AGENT_URL/health")
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ] || [ "$code" != "200" ]; then
    echo "READ FAILED (curl exit $rc, HTTP ${code:-none}) - the answer is missing, not empty"
    printf '%s' "$body" | jq -r '.error // .' 2>/dev/null
else
    printf '%s' "$body" | jq .
fi
```

A real read of either agent starts with the token idiom, as the calendar and email commands above do;
`/health` is the one route that needs none.

The calendar, email and donor commands under *Usage* above are already in this form — copy one for
the same service and change the URL, the payload and the final `jq` filter. The donor command sends
its key the same way, in an `X-API-Key` header.
