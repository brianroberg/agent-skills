---
name: usage-counter
description: Use when asked to count this machine's Claude Code usage, run the usage counter, save this machine's usage history before its transcripts expire, or see what the counter would write (dry run). Reads the transcripts under ~/.claude/projects and writes usage transfer files (FORMAT.md) to an outbox for the usage ledger; it copies numbers, ids, times and model names, never conversation text.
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
counts, and the project folder's name cut to 64 characters. Every record is checked against
that list before anything is written. If one record fails, the run writes no file, leaves the
state file as it was, and exits 3; the error names the record number, kind and field path, not
the value. `tests/test_usage_counter.py` plants text in usage fields, line fields, ids and
timestamps and checks that each one refuses the run and that the text appears in no output.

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
| `--machine NAME` | this machine's name in the ledger: 1 to 64 letters, digits, `_` or `-` (`docker3-assistant`, `brians-mbp`) |
| `--outbox DIR` | where the files go |
| `--state FILE` | what has been written already; default `~/.local/state/usage-counter/<machine>.json`. Keep it outside the outbox |
| `--projects DIR` | the transcripts; default `$CLAUDE_CONFIG_DIR/projects`, else `~/.claude/projects` |
| `--auth-mode subscription\|api_key` | how this machine's sessions are billed, when known; recorded on the run. A request billed to an API key never moves the plan's meters |
| `--settle-seconds N` | the age at which a message or an unanswered request counts as settled; default 1800 |

| exit | meaning |
|---|---|
| 0 | done, or the dry run printed its counts |
| 2 | bad arguments (a machine name outside the pattern, a missing option) |
| 3 | refused: a record broke `FORMAT.md`, the state file could not be read or belongs to another machine name, or a file could not be written. Nothing was written to the state file |

Where the outbox is:

- **The assistant's container:** `/workspace/local/usage-ledger/inbox/docker3-assistant/`,
  which is the ledger's inbox; the ingester picks the files up from there.
- **The Mac:** a local outbox. An hourly job (Build 2 of the design, not built yet) posts each
  new file to the usage receiver on docker-3 with `POST /v1/files`. Until then the files wait
  in the outbox, which is the point of running the counter early: transcripts older than
  `cleanupPeriodDays` (30 by default) are deleted by Claude Code a day at a time.

## What a run writes

- Each run writes at least one file, even when nothing is new, because its `counter_run`
  record is how the ledger tells "no use" from "not counted".
- A message is written once it is settled: a later `api-request` line exists in its
  transcript, or its last line is at least 30 minutes old. A half-written message waits for
  a later run and is counted in `messages_pending`.
- Re-running is safe. The state file lists what has been written, per counter version, and a
  resumed session's copies of earlier messages are written once. If the state file is lost,
  the next run writes everything again and the ingester sees the rows it already has.
