---
name: email-archive
description: Archive an email (requires approval)
allowed-tools: Bash
---

# Archive Email

Archive an email (remove from inbox). This is a **write operation** that modifies your inbox.

**This skill requires your approval before executing the curl command.**

## Prerequisites

Requires `EMAIL_AGENT_URL` environment variable to be set.

**Token.** When `EMAIL_AGENT_TOKEN` is set, every call to `$EMAIL_AGENT_URL` below except `/health` sends it as `Authorization: Bearer <token>`, which `curl` reads from standard input (`-H @-`), so the token is never on a command line. When it is unset or empty, no `Authorization` header is sent. Do not add `-v`, `--trace` or `set -x` to these calls: each one prints the header.

## Usage

When this skill is invoked with an email ID, run:

```bash
resp=$(printf '%s' "${EMAIL_AGENT_TOKEN:+Authorization: Bearer $EMAIL_AGENT_TOKEN}" | curl -H @- -sS --max-time 110 -X POST "$EMAIL_AGENT_URL/archive" -w '\n%{http_code}' \
    -H "Content-Type: application/json" \
    -d '{"email_id": "EMAIL_ID_HERE"}')
rc=$?
code="${resp##*$'\n'}"
body="${resp%$'\n'*}"
if [ "$rc" -ne 0 ]; then
    echo "ARCHIVE UNKNOWN (curl exit $rc, HTTP ${code:-none}) - no answer: the email may or may not have been archived; look at the message before repeating the call"
elif [ "$code" != "200" ] || [ "$(printf '%s' "$body" | jq -r '.success' 2>/dev/null)" != "true" ]; then
    echo "ARCHIVE FAILED (HTTP $code) - the email was not reported as archived; unless the status is 4xx, look at the message before repeating the call"
    printf '%s' "$body" | jq -r '.error // .detail // .message // .' 2>/dev/null || printf '%s\n' "$body" | head -c 500
else
    printf '%s' "$body" | jq .
fi
```

Replace `EMAIL_ID_HERE` with the actual email ID.

## Reading the answer

The command checks both the HTTP status and the body's `success`, and prints one of:

- **the JSON answer, with `success: true`**: done.
- **`FAILED`**: report the change as not done, and quote the error printed under it.
- **`UNKNOWN`**: no answer came back, and the change may have gone through. Say so. With the command as shown, curl
  exit 3, 6 or 7 (an empty address, a name that does not resolve, a refused connection) means the
  request was not sent, so nothing changed.
  An error that names a lost connection or a timeout (`ReadTimeout`, say) under a `FAILED` line
  means the same as `UNKNOWN`: the email agent itself got no answer from the Gmail proxy.

To look at the message, run the `/search` that finds it (see `email-ask`) without a `folder`,
and read its `labels`: an archived message has no `INBOX`.

## Example

`/email-archive 18d4a2b3c4e5f6g7`

## Security Notes

- Claude Code's approval prompt is the security gate
- The email is removed from inbox but not deleted
