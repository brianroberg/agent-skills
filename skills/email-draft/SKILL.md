---
name: email-draft
description: Create, view, update, or delete email drafts (requires approval)
allowed-tools: Bash
---

# Email Drafts

Manage email drafts in Gmail. These are **write operations** that modify your drafts folder.

**This skill requires your approval before executing curl commands.**

## Prerequisites

Requires `EMAIL_AGENT_URL` environment variable to be set.

**Token.** When `EMAIL_AGENT_TOKEN` is set, every call to `$EMAIL_AGENT_URL` below except `/health` sends it as `Authorization: Bearer <token>`, which `curl` reads from standard input (`-H @-`), so the token is never on a command line. When it is unset or empty, no `Authorization` header is sent. Do not add `-v`, `--trace` or `set -x` to these calls: each one prints the header.

## Reading the answer: two checks, not one

The email agent catches errors inside these routes and answers **HTTP 200 with
`"success": false`**, so the status alone does not show a failed call. Each command below
checks the status and `success`, and prints one of:

- **the JSON answer**: the call worked. `WARNING` lines above it are problems the agent
  reported about a draft it did save (a reply outside its thread, say): tell the user.
- **`FAILED`**: report a create, update or delete as not done, and quote the error printed
  under it. After a failed list or read, say that the drafts could not be read, not that
  there are none.
- **`UNKNOWN`** (create, update, delete): no answer came back, and the change may have gone
  through. Say so, and look before repeating the call: repeating a create that did go through
  leaves two drafts. With the command as shown, curl
  exit 3, 6 or 7 (an empty address, a name that does not resolve, a refused connection) means the
  request was not sent, so nothing changed.
  An error that names a lost connection or a timeout (`ReadTimeout`, say) under a `FAILED` line
  means the same as `UNKNOWN`, because the email agent itself got no answer from the Gmail proxy. So does
  `no draft id` in the error of a create.

To look after a create, list the drafts and compare `to` and `subject`. The agent lists
at most 10 drafts, so a draft missing from a list of 10 is not proof that it was not saved: ask
the user to look in Gmail. After an update or a delete, read the draft by its id. If
that read fails because Gmail has no such draft, a delete went through; after an update, list
the drafts, since the draft may have a new id.

## Endpoints

### 1. Create a Draft

Create a new draft from structured fields.

```bash
resp=$(printf '%s' "${EMAIL_AGENT_TOKEN:+Authorization: Bearer $EMAIL_AGENT_TOKEN}" | curl -H @- -sS --max-time 110 -X POST "$EMAIL_AGENT_URL/drafts/create" -w '\n%{http_code}' \
    -H "Content-Type: application/json" \
    -d '{"to": ["recipient@example.com"], "subject": "Subject here", "body": "Email body here"}')
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ]; then
    echo "DRAFT CREATE UNKNOWN (curl exit $rc, HTTP ${code:-none}) - no answer: the draft may or may not have been saved; list the drafts before repeating the call"
elif [ "$code" != "200" ] || [ "$(printf '%s' "$body" | jq -r '.success' 2>/dev/null)" != "true" ]; then
    echo "DRAFT CREATE FAILED (HTTP $code) - the draft was not reported as saved; unless the status is 4xx, list the drafts before repeating the call"
    printf '%s' "$body" | jq -r '.error // .detail // .message // .' 2>/dev/null || printf '%s\n' "$body" | head -c 500
else
    printf '%s' "$body" | jq -r '.warnings[]? | "WARNING: " + .'
    printf '%s' "$body" | jq .
fi
```

The body is between single quotes, so write an apostrophe in any value as `\u0027`: a plain one
ends the quote, and the rest of the text becomes shell words.

Fields:
- `to` (required): List of recipient email addresses
- `subject` (required): Email subject line
- `body` (required): Plain text email body
- `cc`: List of CC recipients
- `bcc`: List of BCC recipients
- `in_reply_to`: Message-ID of the email being replied to (for threading)
- `references`: List of Message-IDs in the conversation thread (for threading)

### 2. List Drafts

List drafts with preview information, at most 10 of them.

```bash
resp=$(printf '%s' "${EMAIL_AGENT_TOKEN:+Authorization: Bearer $EMAIL_AGENT_TOKEN}" | curl -H @- -sS --max-time 60 "$EMAIL_AGENT_URL/drafts" -w '\n%{http_code}')
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ] || [ "$code" != "200" ] || [ "$(printf '%s' "$body" | jq -r '.success' 2>/dev/null)" != "true" ]; then
    echo "DRAFT LIST FAILED (curl exit $rc, HTTP ${code:-none}) - the drafts are unknown, not none"
    printf '%s' "$body" | jq -r '.error // .detail // .' 2>/dev/null || printf '%s\n' "$body" | head -c 500
else
    printf '%s' "$body" | jq '.drafts'
fi
```

### 3. Get Draft Details

Get the full content of a specific draft.

```bash
resp=$(printf '%s' "${EMAIL_AGENT_TOKEN:+Authorization: Bearer $EMAIL_AGENT_TOKEN}" | curl -H @- -sS --max-time 60 "$EMAIL_AGENT_URL/drafts/DRAFT_ID_HERE" -w '\n%{http_code}')
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ] || [ "$code" != "200" ] || [ "$(printf '%s' "$body" | jq -r '.success' 2>/dev/null)" != "true" ]; then
    echo "DRAFT READ FAILED (curl exit $rc, HTTP ${code:-none}) - the draft's content is unknown, not empty"
    printf '%s' "$body" | jq -r '.error // .detail // .' 2>/dev/null || printf '%s\n' "$body" | head -c 500
else
    printf '%s' "$body" | jq '.'
fi
```

### 4. Update a Draft

Replace the content of an existing draft. Take `draft_id` for the next call from the answer:
Gmail can give an updated draft a new id (`id_changed: true`, with a warning).

```bash
resp=$(printf '%s' "${EMAIL_AGENT_TOKEN:+Authorization: Bearer $EMAIL_AGENT_TOKEN}" | curl -H @- -sS --max-time 110 -X POST "$EMAIL_AGENT_URL/drafts/DRAFT_ID_HERE/update" -w '\n%{http_code}' \
    -H "Content-Type: application/json" \
    -d '{"to": ["recipient@example.com"], "subject": "Updated subject", "body": "Updated body"}')
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ]; then
    echo "DRAFT UPDATE UNKNOWN (curl exit $rc, HTTP ${code:-none}) - no answer: the draft may or may not have been changed; read the draft before repeating the call"
elif [ "$code" != "200" ] || [ "$(printf '%s' "$body" | jq -r '.success' 2>/dev/null)" != "true" ]; then
    echo "DRAFT UPDATE FAILED (HTTP $code) - the draft was not reported as changed; unless the status is 4xx, read the draft before repeating the call"
    printf '%s' "$body" | jq -r '.error // .detail // .message // .' 2>/dev/null || printf '%s\n' "$body" | head -c 500
else
    printf '%s' "$body" | jq -r '.warnings[]? | "WARNING: " + .'
    printf '%s' "$body" | jq .
fi
```

### 5. Delete a Draft

Permanently delete a draft.

```bash
resp=$(printf '%s' "${EMAIL_AGENT_TOKEN:+Authorization: Bearer $EMAIL_AGENT_TOKEN}" | curl -H @- -sS --max-time 110 -X DELETE "$EMAIL_AGENT_URL/drafts/DRAFT_ID_HERE" -w '\n%{http_code}')
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ]; then
    echo "DRAFT DELETE UNKNOWN (curl exit $rc, HTTP ${code:-none}) - no answer: the draft may or may not have been deleted; read the draft before repeating the call"
elif [ "$code" != "200" ] || [ "$(printf '%s' "$body" | jq -r '.success' 2>/dev/null)" != "true" ]; then
    echo "DRAFT DELETE FAILED (HTTP $code) - the draft was not reported as deleted; unless the status is 4xx, read the draft before repeating the call"
    printf '%s' "$body" | jq -r '.error // .detail // .message // .' 2>/dev/null || printf '%s\n' "$body" | head -c 500
else
    printf '%s' "$body" | jq .
fi
```

## Decision Guide

| User asks... | Use endpoint |
|---|---|
| "Draft an email to X about Y" | Create draft with `to`, `subject`, `body` |
| "Reply to that email" | Create draft with `in_reply_to` and `references` from the original message |
| "Show me my drafts" | List drafts |
| "What's in that draft?" | Get draft details |
| "Change the draft to say..." | Update draft |
| "Delete that draft" | Delete draft |

## Example Flows

### Simple draft
1. User: "Draft an email to alice@example.com about the project update"
2. Create: `{"to": ["alice@example.com"], "subject": "Project update", "body": "..."}`
3. Once the answer shows `success: true`, return the draft ID to the user

### Reply draft
1. User: "Reply to that email from Bob"
2. First, find the original message with `/search` (see the `email-ask` skill for the
   gated call). The fields you need from its `MessageSummary`:
   - `from_addr` — the raw `From:` header (`Name <addr>` form when a display name is
     present); the address to reply **to** comes from here. There is no field named from;
     `.from` is `null` on every message (observed 2026-08-14: a draft addressed to the
     wrong person)
   - `rfc822_message_id` — the angle-bracketed RFC 2822 Message-ID, which is what
     `in_reply_to` takes. **Not `id`**, which is the Gmail message id and will not thread
   - `thread_id` — optional; `in_reply_to` alone resolves the Gmail thread automatically
3. Create draft with `to` set to the sender's address from `from_addr`, `in_reply_to` set
   to `rfc822_message_id`, and (optionally) `references` for threading
4. The response's `thread_attached: true` and `thread_id` confirm the draft joined the
   conversation; Gmail will thread the reply correctly when sent

### Edit flow
1. User: "Draft an email to the team about Friday's meeting"
2. Create the draft → get `draft_id`
3. User: "Actually, change the subject to 'Meeting postponed'"
4. Update the draft with the new subject

## Security Notes

- Claude Code's approval prompt is the security gate
- The proxy blocks sending emails and sending drafts — only draft CRUD is allowed
- Drafts stay in Gmail's drafts folder; the user must manually send them
