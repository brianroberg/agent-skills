---
name: usage-counter
description: Use when asked to count this machine's Claude Code usage, run the usage counter, save this machine's usage history before its transcripts expire, see what the counter would write (dry run), set up or check the status-line logger, or install, check or remove the Mac's hourly usage poster. Reads the transcripts under ~/.claude/projects and writes usage transfer files (FORMAT.md) to an outbox for the usage ledger; it copies numbers, ids, times, model names and short token values, each checked by field name, type and length, and no message or tool text.
allowed-tools: Bash
---

# Usage counter

Reads every Claude Code transcript on this machine (subagent transcripts included) and
writes the usage of each settled message, each request that never got a response, and one
record of the run itself, as transfer files in an outbox. The ledger in the assistant
workspace (`scripts/usage-ledger/`) ingests them; that ledger is how token counts become
"% of the weekly meter" (design: `docs/superpowers/specs/2026-12-03-usage-calibration-design.md`
in the workspace).

The format is `FORMAT.md`, next to this file. The script is
`scripts/usage_counter.py`: standard library only, Python 3.9 or later, so the Mac's system
`python3` runs it with no install.

## What leaves a transcript

Only the fields `FORMAT.md` lists: times, ids, model names, short enum values and token
counts, and the project folder's name cut to 64 characters. Inside a message's usage object,
a string value that is not a token (it holds a space, or is over 64 characters) is dropped with
its key. Every record is checked against
that list before anything is written:

- A message or unanswered request that fails is **set aside**: it is not written and the run
  completes. Its id (or the id's SHA-256, when the id itself fails), the field path and reason,
  and the time go to a set-aside file beside the state file, named like it with `.json` replaced
  by `.set-aside.jsonl` (by default `~/.local/state/usage-counter/<machine>.set-aside.jsonl`);
  the run's `counter_run` counts it in `messages_set_aside` or `unanswered_set_aside`; this
  counter version does not try it again. stderr names the field path, not the value.
- A `counter_run` record that fails refuses the run: no file, the state file as it was, exit 3.

`tests/test_usage_counter.py` plants text in usage fields, line fields, ids and timestamps and
checks that each message is set aside or loses the field, and that the text appears in no
output, state or set-aside file.

To count set-aside messages after the counter is fixed: a corrected counter takes a new
`counter_version`, whose state starts empty, so it counts everything still on disk again,
the set-aside messages included. Claude Code deletes transcripts older than
`cleanupPeriodDays`, so do it within that time.

When reporting a run, report its counts line. There is no reason to open the outbox files.

## Running it

A dry run first, on any machine it has not run on before. It reads everything and runs the
full check, prints one line of counts, and writes nothing:

```bash
python3 <skill-dir>/scripts/usage_counter.py --machine <name> --outbox <dir> --dry-run
```

Then the run itself:

```bash
python3 <skill-dir>/scripts/usage_counter.py --machine <name> --outbox <dir>
```

| option | meaning |
|---|---|
| `--machine NAME` | this machine's name in the ledger: 1 to 64 letters, digits, `_` or `-` (`docker3-assistant`, `brians-mbp`); a machine whose hourly job posts through the receiver (the Mac) takes 1 to 31, the token's name |
| `--outbox DIR` | where the files go |
| `--state FILE` | what has been written already; default `~/.local/state/usage-counter/<machine>.json`. Keep it outside the outbox |
| `--projects DIR` | the transcripts; default `$CLAUDE_CONFIG_DIR/projects`, else `~/.claude/projects` |
| `--auth-mode subscription\|api_key` | how this machine's sessions are billed, when known; recorded on the run. A request billed to an API key never moves the plan's meters |
| `--settle-seconds N` | the age at which a message or an unanswered request counts as settled; default 1800 |

| exit | meaning |
|---|---|
| 0 | done, or the dry run printed its counts; records set aside are counted in `messages_set_aside=` and `unanswered_set_aside=` |
| 2 | bad arguments (a machine name outside the pattern, a missing option) |
| 3 | refused: the run's own `counter_run` record broke `FORMAT.md`, the state file could not be read or belongs to another machine name, or a file could not be written. Nothing was written to the state file; parts written before a failed write stay in the outbox and are sent, and the next run writes their records again (the ingester keeps one row per message) |

Where the outbox is:

- **The assistant's container:** `/workspace/local/usage-ledger/inbox/docker3-assistant/`,
  which is the ledger's inbox; the ingester picks the files up from there.
- **The Mac:** `~/.local/share/usage-ledger/outbox`. The hourly job (below) posts each new
  file to the usage ledger's receiver with `POST /v1/files`. Until it is installed the files
  wait in the outbox, which is the point of running the counter early: transcripts older than
  `cleanupPeriodDays` (30 by default) are deleted by Claude Code a day at a time. Use the same
  `--machine` name as the job will: the ledger refuses a file whose header names another
  machine than the token it arrived with.

## What a run writes

- Each run writes at least one file, even when nothing is new, because its `counter_run`
  record is how the ledger tells "no use" from "not counted".
- A message is written once it is settled: a later `api-request` line exists in its
  transcript, or its last line is at least 30 minutes old. A half-written message waits for
  a later run and is counted in `messages_pending`.
- A transcript that cannot be read (its permissions, or Claude Code deleting it mid-run) is
  skipped with one line on stderr and read on the next run; that run writes no unanswered
  requests, since the skipped file may hold their responses. A line nested too deep to parse
  counts in `lines_unparseable`, like any other line that is not a JSON object.
- Re-running is safe. The state file lists what has been written, per counter version, and a
  resumed session's copies of earlier messages are written once. If the state file is lost,
  the next run writes everything again and the ingester sees the rows it already has.

## The status-line logger

`scripts/statusline_logger.py` is a Claude Code status line that also logs the weekly meter.
Each run reads the status-line JSON on stdin, prints the display, then appends one `reading`
record (FORMAT.md) to a spool. The spool rolls into a transfer file in the outbox once its
oldest reading is an hour old or it holds 500 readings. While the outbox cannot be written, a
spool that reaches 1 MiB takes no more readings until a roll succeeds.

```bash
python3 -I <skill-dir>/scripts/statusline_logger.py --machine <name> --outbox <dir> \
    --spool <file> [--fable-file <file>] [--log-only]
python3 -I <skill-dir>/scripts/statusline_logger.py --flush --machine <name> --outbox <dir> --spool <file>
```

- **The display:** `<model> · Effort: <level> · Context: <n>%`, as the assistant's status line
  printed it before, then `· Week: <n>%` (the all-models weekly figure) and
  `· Fable: <n>% (<age> ago)` from `--fable-file`, a small JSON file holding the usage reader's
  `fable_pct` and `read_at`. Week and Fable are left out when absent; a missing model, Effort or
  Context shows `--`. The Context figure is the tokens in context (`current_usage`: input, cache
  creation and cache read) over `context_window_size`, the model's full window, with a half
  rounded up, as the cmux status line computes it. Claude Code's `used_percentage` is a share of
  the auto-compact window and is not shown. Context shows `--` when a count or the window size is
  missing, or when the figure rounds to 0 (all zeros after a compaction). `--log-only` prints
  nothing, for a machine whose status line is another script.
- **What a reading keeps:** the paths FORMAT.md lists under "The status-line snapshot", with the
  run's time and the session id. No path, name, free text or dollar figure. A run whose input has
  no weekly figure (before the session's first response) logs nothing.
- **It never breaks the status line:** the display is printed and flushed before any logging,
  a logging failure is swallowed (one line on stderr), the spool's lock is waited on for 50 ms
  at most, and the run exits 0 (`tests/test_statusline_logger.py`).
- **`--flush`** rolls whatever is spooled: exit 0 done, 2 bad arguments, 3 the files could not
  be written (the spool is kept).

## The Mac's hourly job

`scripts/usage_poster.py` is the job; `scripts/usage_mac_install.py` installs and removes it.
Each hourly run runs the counter (`--auth-mode subscription`) and the logger's `--flush`, then
posts each outbox file with curl:

- a 201 for the file's own SHA-256 moves it to `<data-dir>/posted/`, deleted 60 days later;
- a 400 or 413 (the receiver will never take it) moves it to `<data-dir>/rejected/`, kept;
- anything else (no answer, 401, 429, 507, 5xx, or a code the receiver does not send) leaves it
  in the outbox and stops the run; the next hour tries again. A 401 adds one line saying the
  receiver refused the token (it was removed or replaced there); a code outside the receiver's
  table (FORMAT.md, Receiver answers) adds one line naming it. A file not yet posted is never
  deleted (`tests/test_usage_poster.py`, the failure, rejection and pruning tests);
- every attempt is a line in `<data-dir>/sent-log.jsonl` (file, SHA-256, time, HTTP status,
  outcome, stored name). Output goes to `~/Library/Logs/usage-ledger/poster.log`.

The token is the one the receiver issued for this machine, kept as the keychain item service
`usage-receiver`, account `<machine>` (or in a 0600 file with `--token-file`). To add it, run
`security add-generic-password -U -s usage-receiver -a <machine> -w` with nothing after `-w`:
`security` then asks for the token, so it is on no command line. It reaches curl on stdin, never on a command line, and is never printed
(`test_the_token_goes_to_curl_on_stdin_never_on_its_command_line_or_in_any_output`).

The job runs the scripts in the **live clone**, `~/.local/share/agent-skills-live`: a clone of
this repo that stays on `main` and is not used for work, as for the cmux scripts
(`cmux/README.md`, Installing). The installer's `--scripts-dir` defaults to its
`skills/usage-counter/scripts`, and a folder that is not a clean checkout of `main` (another
branch, or a change to a tracked file) is refused with exit 2. To update the job, pull the live
clone; the next hourly run uses the new scripts.

The install is a dry run first; it prints the plist, the paths, the scripts' folder and its
head commit, the token's place, the curl shape and every command, then a plan digest, which a
pull of the live clone changes. The same command with
`--apply --expect <digest>` posts a test file, requires a 201 stored under this machine's name,
writes the plist and loads the job. `--uninstall` (it needs no other argument) removes the job
and keeps the outbox, the data folder, the log folder and the token, naming each as the job used
it. The receiver's URL is a parameter of both scripts. It must be `https://`, unless its host is
loopback, a tailnet name (`*.ts.net`) or a tailnet address (100.64.0.0/10), where plain
`http://` is taken because the host, or the tailnet while Tailscale is up, carries the token;
both scripts refuse anything else with exit 2. While Tailscale is down, 100.64.0.0/10 is
ordinary carrier-grade NAT space and a post there would travel in clear, so keep the receiver
on a `*.ts.net` name or check Tailscale is up before an install.

What only the Mac can test (the suite uses fakes for each): that `/usr/bin/python3` runs under
launchd; that `security find-generic-password -w` reads the item from a LaunchAgent without a
prompt; `launchctl bootstrap`, `print` and `bootout` themselves; the system curl's `-H @-`; and
that the Mac reaches the receiver over the tailnet.
