# Usage transfer format, version 2

The contract between the producers that read usage on a machine (the usage counter and the
status-line logger, here) and the ledger's ingester in the assistant workspace
(`scripts/usage-ledger/`). Design: `docs/superpowers/specs/2026-12-03-usage-calibration-design.md`
in the workspace. `tests/test_usage_counter.py` checks that the counter's allow-list
(`ALLOWED` in `scripts/usage_counter.py`) names exactly the fields in the tables below, in
order, with the same type and null rule, so those cannot drift apart silently. The bounds in
the notes column (`counter_version` 1 or more, `part` up to `parts`, and the like) are not
part of that check.

## The allow-list rule

A record carries exactly the fields listed for its kind, no more. A producer builds every
record of a run and checks every record against these tables before it writes anything.

- A `message` or `unanswered_request` record that fails is **set aside**: it is not written,
  the run goes on, and the counter notes its id (`message_id` or `request_id`, or the id's
  SHA-256 when the id itself fails), the field paths and reasons, and the time in a local
  set-aside file beside its state file, never a value. A failing value is not written as null
  instead. The counter counts it in `counter_run`'s `messages_set_aside` or
  `unanswered_set_aside` and does not try it again under the same `counter_version`.
- A `counter_run` record that fails refuses the run: nothing is written (no file, no state
  change) and the usage counter exits 3.

A violation is reported by record kind, field path, value type and length, without the value.
The check is the guard that keeps conversation text out of the files: a transcript is read
whole, but only these fields leave it.

`project` is the session's working directory as Claude Code names its folder under
`projects/` (separators turned into `-`, the last 64 characters kept). It is kept readable on
purpose: the ledger is the owner's own, and usage per project needs the name. The project
type's characters (letters, digits, `.`, `_`, `-`) keep free text out (decided 2026-12-04;
hashing it instead would be a one-line change).

## The file

- UTF-8, one JSON object per line, each line ending in `\n`. The counter writes ASCII only
  (`\u` escapes for anything else).
- Line 1 is the **header**. Then exactly `records` record lines.
- At most **2,000 records** and at most **2 MiB** (2,097,152 bytes, header included) per
  file. A run with more is split into parts; every part has its own header with the same
  `run_utc`.
- In the counter's files, the **`counter_run`** record is the last line of the last part
  (`part` = `parts`). The status-line logger's files hold `reading` records only.
- **Name:** `YYYYMMDDTHHMMSS.mmmZ-<random>.jsonl`, for example
  `20261203T150000.123Z-3f9a0c1d.jsonl`. The time is the writer's UTC clock when it creates
  the file; `<random>` is lowercase hex digits. A producer uses 8 to 31 (the counter and the
  status-line logger use 8). The receiver names the files it stores by the same rule with its
  own clock and exactly 32 digits, and that length is how the ingester tells a stored file,
  whose name carries the receiver's arrival time, from one written straight into an inbox folder
  (it takes its own read time for those).
- **Writing:** a file is written under a temporary name starting with a dot
  (`.<name>.tmp`), then renamed to its final name. Readers skip names that start with a
  dot, so a reader never sees a half-written file.
- A file is not changed after it gets its final name.
- **Each file stands alone.** The ingester takes one file at a time, checks only that `part` is
  at most `parts`, and stores message records by message id, so a repeat is a duplicate. A run
  that stops after writing some of its parts leaves those in the outbox, and they are sent; the
  next run writes its records again. A missing part or a missing `counter_run` is a diagnostic,
  never a reason to refuse a file.

## Receiver answers

A file posted to the receiver (`POST /v1/files`) gets one of these answers. The receiver
stores a file under its token's machine name; it does not read the header to choose one.
A machine that posts through the receiver needs a name of at most 31 characters, because the
name is the token's name; the counter and the ingester take 64, for files written straight
into the container.

| answer | the poster |
|---|---|
| 201, with the SHA-256 of the bytes sent | the file is stored: it moves to `posted/` |
| 201, with another SHA-256 | keeps the file and tries again next hour |
| 400 or 413 | the receiver will never take this file: it moves to `rejected/`, kept |
| 401 | the token is not known (removed or replaced): keeps the file, tries again next hour, and says so in one line each run |
| 429, 507, any 5xx, or no answer | keeps the file and tries again next hour |
| any other code | not one the receiver sends: keeps the file, tries again next hour, and names the code in its log |

No answer outside this table deletes or rejects a file.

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
| object | a JSON object whose keys are 1 to 64 characters of letters, digits, `_`, `.` or `-`, and whose values are null, boolean, number (finite, magnitude at most 10^15), token, or a nested object or array of the same; at most 6 levels deep, an array counting as a level as an object does (a message's `usage_raw` uses 4), 64 keys per object, 64 items per array, 16 KiB serialized |

Times are copied as the transcript wrote them; the ingester normalises them. Unknown model
names and unknown keys inside an **object** value pass: every release brings new ones. The
types bound shape and length, not vocabulary. In a message's `usage_raw`, a string value that
is not a token is dropped with its key (in an array, the item is dropped) before the check; it
does not fail the record. Strings that are tokens are kept: the advisor's share of a response
is told by `type` and `model` strings inside `usage.iterations`.

## Record kinds

### header

| field | type | null | notes |
|---|---|---|---|
| kind | token | no | `header` |
| format | integer | no | `2` (see Versions) |
| producer | token | no | `usage-counter`, `statusline-logger`, or `usage-mac-install` (the Mac installer's test file: a header and no records) |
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
| usage_raw | object | no | `message.usage`, whole, less any string value that is not a token (see Value types) |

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
| messages_set_aside | integer | no | messages that failed the check in this run and were set aside, not written (The allow-list rule); added in version 2, so a version 1 file has no such field |
| unanswered_set_aside | integer | no | unanswered requests that failed the check in this run and were set aside, not written; added in version 2, as above |
| unanswered_emitted | integer | no | `unanswered_request` records in this run |
| newest_transcript_ts | timestamp | yes | the newest `timestamp` on any line read |
| auth_mode | token | yes | `subscription` or `api_key` when the caller states it (`--auth-mode`); null otherwise |
| settle_seconds | integer | no | the age rule this run used |

### reading

One meter observation: the status line's weekly figure, or one bar of the usage reader.
The status-line logger (`scripts/statusline_logger.py`) writes the first kind; the usage
reader's readings are loaded by the ledger itself. A status-line reading is `source`
`statusline`, `meter` `all_models`, `pct` and `resets_at` from the input's
`rate_limits.seven_day`, and `ts` the logger's clock when the status line ran. An input with
no `seven_day` figure from 0 to 100 gives no reading. The machine is the inbox folder's, as for
every record.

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
| snapshot | object | yes | the paths of the status-line input listed under "The status-line snapshot" below, and no others |

## The status-line snapshot

A status-line reading's `snapshot` holds exactly these paths of Claude Code's status-line
input, each only when its value has the type given (another type, or a path not listed, is
dropped, never written). `<window>` is any `rate_limits` window whose name is an object key
(`five_hour`, `seven_day`, `spend_limit` on 2026-12-03), so a new meter is kept from the day
it appears. Left out by this list: every path, name and free-text field (`cwd`, `workspace`,
`transcript_path`, `scratchpad_dir`, `session_name`, `prompt_id`, `output_style`,
`model.display_name`, the prompt cache's `ttl`, `last_miss_cause` and `miss_causes`) and every
dollar figure (`cost.total_cost_usd`, the spend limit's `used_usd` and `limit_usd`).
`tests/test_statusline_logger.py` checks that the logger's `SNAPSHOT_FIELDS` names exactly
these rows, and that a value of another type, an unlisted path and the dropped fields above
are not written.

| path | type |
|---|---|
| `rate_limits.<window>.used_percentage` | number |
| `rate_limits.<window>.resets_at` | number |
| `prompt_cache.warm` | boolean |
| `prompt_cache.caching_observed` | boolean |
| `prompt_cache.expires_at` | number |
| `prompt_cache.requests` | number |
| `prompt_cache.misses` | number |
| `prompt_cache.expected_rebuilds` | number |
| `prompt_cache.hit_ratio` | number |
| `prompt_cache.cache_write_tokens` | number |
| `prompt_cache.miss_recache_tokens` | number |
| `prompt_cache.last_miss_at` | number |
| `prompt_cache.recache_tokens_if_cold` | number |
| `cost.total_duration_ms` | number |
| `cost.total_api_duration_ms` | number |
| `cost.total_lines_added` | number |
| `cost.total_lines_removed` | number |
| `context_window.total_input_tokens` | number |
| `context_window.total_output_tokens` | number |
| `context_window.context_window_size` | number |
| `context_window.current_usage.input_tokens` | number |
| `context_window.current_usage.output_tokens` | number |
| `context_window.current_usage.cache_creation_input_tokens` | number |
| `context_window.current_usage.cache_read_input_tokens` | number |
| `context_window.used_percentage` | number |
| `context_window.remaining_percentage` | number |
| `model.id` | token |
| `version` | token |
| `fast_mode` | boolean |
| `effort.level` | token |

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
- A `reading` has no id. The ingester keeps one row per (machine, `source`, `session_id`,
  `ts`, `meter`) and counts a repeat as a duplicate, so a reading sent twice (the status-line
  logger stopped between writing a part and emptying its spool) is stored once.

## Versions

The version is this file's title and every header's `format`. It goes up by one with each
change to what a producer may write; the ingester takes every version it knows.

- **2** (2026-12-04): `counter_run` gains `messages_set_aside` and `unanswered_set_aside`; a
  message or unanswered request that fails the check is set aside instead of refusing the run; in a message's `usage_raw`, a string value that is
  not a token is dropped with its key instead of failing the record.
- **1** (2026-12-03): the first version.
