# Usage transfer format, version 1

The contract between the producers that read usage on a machine (the usage counter, here;
the status-line logger, later) and the ledger's ingester in the assistant workspace
(`scripts/usage-ledger/`). Design: `docs/superpowers/specs/2026-12-03-usage-calibration-design.md`
in the workspace. `tests/test_usage_counter.py` checks that the counter's allow-list
(`ALLOWED` in `scripts/usage_counter.py`) names exactly the fields in the tables below, so
this file and the code cannot drift apart silently.

## The allow-list rule

A record carries exactly the fields listed for its kind, no more. A producer builds every
record of a run, checks every record against these tables, and writes nothing (no file, no
state change) when any record fails. The usage counter exits 3 in that case. A violation is
reported by record number, kind, field path, value type and length, without the value. The
check is the guard that keeps conversation text out of the files: a transcript is read whole,
but only these fields leave it.

## The file

- UTF-8, one JSON object per line, each line ending in `\n`. The counter writes ASCII only
  (`\u` escapes for anything else).
- Line 1 is the **header**. Then exactly `records` record lines.
- At most **2,000 records** and at most **2 MiB** (2,097,152 bytes, header included) per
  file. A run with more is split into parts; every part has its own header with the same
  `run_utc`.
- The **`counter_run`** record is the last line of the last part (`part` = `parts`).
- **Name:** `YYYYMMDDTHHMMSS.mmmZ-<random>.jsonl`, for example
  `20261203T150000.123Z-3f9a0c1d.jsonl`. The time is the writer's UTC clock when it creates
  the file; `<random>` is 8 to 32 lowercase hex digits. The receiver (Build 2) names the
  files it stores by the same rule with its own clock, which is how the ingester reads the
  arrival time from the name.
- **Writing:** a file is written under a temporary name starting with a dot
  (`.<name>.tmp`), then renamed to its final name. Readers skip names that start with a
  dot, so a reader never sees a half-written file.
- A file is not changed after it gets its final name.

## Value types

| type | rule |
|---|---|
| integer | a JSON integer (not `true`/`false`), within the bounds given |
| number | a JSON number (not `true`/`false`), finite, within the bounds given |
| boolean | `true` or `false` |
| token | a string of 1 to 64 characters, all printable, none of them whitespace |
| id | a string of 1 to 128 characters, all printable, none of them whitespace |
| timestamp | an ISO-8601 string: `YYYY-MM-DDTHH:MM:SS`, optional fraction of 1 to 9 digits, then `Z` or `±HH:MM`; at most 40 characters |
| machine | 1 to 64 characters: a letter or digit, then letters, digits, `_` or `-` |
| project | 1 to 64 characters of letters, digits, `.`, `_` or `-` |
| object | a JSON object whose keys are 1 to 64 characters of letters, digits, `_`, `.` or `-`, and whose values are null, boolean, number (finite, magnitude at most 10^15), token, or a nested object or array of the same; at most 6 levels deep (a message's `usage_raw` uses 4), 64 keys per object, 64 items per array, 16 KiB serialized |

Times are copied as the transcript wrote them; the ingester normalises them. Unknown model
names and unknown keys inside an **object** value pass: every release brings new ones. The
types bound shape and length, not vocabulary.

## Record kinds

### header

| field | type | null | notes |
|---|---|---|---|
| kind | token | no | `header` |
| format | integer | no | `1` |
| producer | token | no | `usage-counter`; `statusline-logger` is reserved for Build 2 |
| producer_version | integer | no | 1 or more |
| machine | machine | no | the sender's name for itself; the ingester refuses a file whose header names another machine than its inbox folder |
| sent_utc | timestamp | no | the sender's clock when the file was written |
| run_utc | timestamp | no | the run that produced the file, the same in every part |
| part | integer | no | 1 to `parts` |
| parts | integer | no | 1 or more |
| records | integer | no | the number of record lines after the header, 0 to 2,000 |

### message

One per message id (`message.id` on the transcript's `assistant` lines). A message is
written over several lines, one per content block; the fields come from its first line,
`usage_raw` and `stop_reason` from its last.

| field | type | null | notes |
|---|---|---|---|
| kind | token | no | `message` |
| counter_version | integer | no | 1 or more |
| message_id | id | no | `message.id` |
| request_id | id | yes | `requestId` |
| request_ref | id | yes | `requestRef`: the `id` of the `api-request` line the message answers |
| session_id | id | yes | `sessionId` (for a subagent, the parent session) |
| alt_session_id | id | yes | `session_id` (snake case) when present: seen on main-thread lines only, usually equal to `sessionId`; meaning unconfirmed |
| agent_id | id | yes | `agentId`, set on subagent lines |
| first_ts | timestamp | no | `timestamp` of the message's first line |
| last_ts | timestamp | no | `timestamp` of the message's last line |
| request_sent_ts | timestamp | yes | `timestamp` of the linked `api-request` line, null when none is found |
| query_source | token | yes | `querySource` of the linked `api-request` line |
| entrypoint | token | yes | `entrypoint` (`cli`, `sdk-cli`, …) |
| cc_version | token | yes | `version`: the Claude Code version |
| is_sidechain | boolean | yes | `isSidechain` |
| effort | token | yes | `effort` |
| per_turn_effort | token | yes | `perTurnEffort` |
| requested_model | token | yes | `requestedModel` |
| advisor_model | token | yes | `advisorModel` |
| prompt_cache_requested | token | yes | `promptCacheRequested` |
| stop_reason | token | yes | `message.stop_reason` |
| is_api_error_message | boolean | yes | `isApiErrorMessage` |
| user_type | token | yes | `userType` |
| model | token | yes | `message.model` |
| project | project | yes | the transcript's folder under `projects/`, characters outside the project type replaced by `-`, the last 64 kept |
| usage_raw | object | no | `message.usage`, whole |

### unanswered_request

An `api-request` line that no `assistant` line's `requestRef` points to, in any transcript
the run read.

| field | type | null | notes |
|---|---|---|---|
| kind | token | no | `unanswered_request` |
| counter_version | integer | no | 1 or more |
| request_id | id | no | the line's `id` |
| sent_ts | timestamp | no | the line's `timestamp` |
| query_source | token | yes | `querySource` |
| model | token | yes | `params.model` |
| session_id | id | yes | `sessionId` |
| agent_id | id | yes | `agentId` |
| cc_version | token | yes | `version` |
| project | project | yes | as for `message` |

### counter_run

| field | type | null | notes |
|---|---|---|---|
| kind | token | no | `counter_run` |
| counter_version | integer | no | 1 or more |
| machine | machine | no | as in the header |
| run_utc | timestamp | no | when the run started, on the sender's clock |
| files_scanned | integer | no | transcript files read |
| lines_unparseable | integer | no | complete lines that were not a JSON object |
| messages_emitted | integer | no | `message` records in this run, all parts |
| messages_pending | integer | no | messages seen but not yet settled, left for a later run |
| unanswered_emitted | integer | no | `unanswered_request` records in this run |
| newest_transcript_ts | timestamp | yes | the newest `timestamp` on any line read |
| auth_mode | token | yes | `subscription` or `api_key` when the caller states it (`--auth-mode`); null otherwise |
| settle_seconds | integer | no | the age rule this run used |

### reading (reserved for Build 2)

One meter observation: the status line's weekly figure, or one bar of the usage reader.
The ingester accepts it now; no producer writes it yet.

| field | type | null | notes |
|---|---|---|---|
| kind | token | no | `reading` |
| source | token | no | `statusline` or `usage_reader` |
| meter | token | no | `all_models` or `fable` |
| ts | timestamp | no | when the value was observed |
| resolution_ms | integer | no | 1 to 3,600,000: 1 for the status line, 60,000 for the usage reader |
| pct | number | no | 0 to 100 |
| resets_at | number or timestamp | yes | as received: epoch seconds from the status line, a timestamp from the usage reader |
| session_id | id | yes | the status line's `session_id` |
| snapshot | object | yes | the status-line input with `cwd`, `workspace`, `transcript_path` and `session_name` left out: `rate_limits`, `prompt_cache`, `cost`, `context_window`, `model.id`, `version`, `fast_mode`, `effort.level` |

## When a message is settled

A message is written once, when it is settled, so a half-written message is not frozen:

- a later `api-request` line exists in the same transcript (on 2026-12-03 no `api-request`
  line fell between the first and last line of any of 27,366 messages in the assistant's
  container), or
- its last line is at least `settle_seconds` old (default 1,800; the longest span seen from
  a message's first line to its last was 7 minutes).

A later line of any kind is not enough: 1,134 messages had a tool-result line between their
own content blocks.

An `api-request` line becomes an `unanswered_request` once it is at least `settle_seconds`
old and no response points to it (the longest wait seen from a request to its response's
last line was 8.5 minutes; 207 responses arrived after a later `api-request` line, so a
later request is not a signal here). A request answered after that would show as both an
`unanswered_request` and a `message` whose `request_ref` names it.

## Duplicates and re-runs

- A resumed session copies earlier lines into its own transcript, so one message id can
  appear in two files. The counter writes it once per counter version, from the copy whose
  `requestRef` resolves in its own file; then the earliest `first_ts`; then the path.
- The counter keeps a state file (`--state`, default
  `~/.local/state/usage-counter/<machine>.json`) listing the message and request ids it has
  written, per counter version, and does not write them again. The state file is updated
  only after every part of the run is written.
- A corrected counter takes a new `counter_version`; its state starts empty, so it writes
  everything still on disk again, and the ledger's views pick the highest version per
  message.
- A lost state file means the next run writes everything again; the ingester finds the
  rows already stored, compares them, and records any difference.
