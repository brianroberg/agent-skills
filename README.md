# Agent Skills

A Claude Code plugin providing skills for interacting with email agents, calendar agents, and a donor management system. These skills enable Claude Code to search emails, manage calendar events, manage donor relationships, and orchestrate multi-agent workflows.

> **Task management is no longer here.** The ten `gtd-*` skills were retired when Brian's task system moved from todo-api (`gtd-api.fly.dev`) to a self-hosted **Vikunja** instance; the replacement `vikunja-*` skills live in his workspace at `/workspace/.claude/skills/`. See `/workspace/vikunja-port/CUTOVER-RUNBOOK.md`.

## Overview

This plugin follows a multi-agent architecture where Claude Code acts as an orchestrator, delegating specialized tasks to dedicated agent servers and APIs:

- **Email Agent** - Handles Gmail operations (search, summarize, label, archive)
- **Calendar Agent** - Handles Google Calendar operations (query, check availability, create events)
- **Donor Management API** - Handles donor/contact management, giving history, interaction logging, pledges, and DonorHub sync

## Features

### Email Skills
| Skill | Description | Access |
|-------|-------------|--------|
| `/email-ask` | Search, list, and ask questions about emails | Read-only |
| `/email-read-thread` | Read the exact text of one thread Brian has released with the hand-applied relay label | Read-only |
| `/email-label` | Apply labels to emails | Write (requires approval) |
| `/email-archive` | Archive emails | Write (requires approval) |
| `/email-mark-read` | Mark emails as read | Write (requires approval) |
| `/email-draft` | Create, view, update, or delete email drafts | Write (requires approval) |
| `/email-triage` | Triage unread emails with bulk actions | Write (requires approval) |

### Calendar Skills
| Skill | Description | Access |
|-------|-------------|--------|
| `/calendar-ask` | Query calendar events with natural language | Read-only |
| `/calendar-daily-briefing` | Get a summary of today's calendar | Read-only |
| `/calendar-weekly-briefing` | Get a summary of your week's calendar | Read-only |
| `/calendar-check-availability` | Find available time slots | Read-only |
| `/calendar-search-events` | Search events with structured filters | Read-only |
| `/calendar-summarize-event` | Get AI summary of a specific event | Read-only |
| `/calendar-analyze-schedule` | Analyze schedule patterns and workload | Read-only |
| `/calendar-create-event` | Create new calendar events | Write (requires approval) |
| `/calendar-update-event` | Update existing calendar events | Write (requires approval) |
| `/calendar-delete-event` | Delete calendar events | Write (requires approval) |

### Donor Management Skills
| Skill | Description | Access |
|-------|-------------|--------|
| `/donor-ask` | Look up donors, contacts, giving stats, and activity | Read-only |
| `/donor-log` | Log calls, visits, letters, and other interactions | Write |
| `/donor-gifts` | Query giving data and pledges (`scripts/pledges.py`); record manual gifts | Read/Write |
| `/donor-tasks` | Manage donor stewardship tasks (thank-you, follow-up) | Read/Write |
| `/regression-test` | Browser regression pass against a seeded, never-production server before a UI-touching PR is called ready (regression-kit) | Local/CI run; records on the PR |
| `/review-loop` | The adversarial review loop before any PR is called ready: depth by diff, fix per commit, two-round cap, labels and review record on the PR | Writes PR labels and comments |
| `/donor-sync` | Trigger DonorHub sync, manage pledges, export mailing lists | Read/Write |
| `/donor-contact-manage` | Create, update and merge contacts; manage groups | Write |

### Utility Skills
| Skill | Description |
|-------|-------------|
| `/briefing-morning` | Combined calendar + email + donor briefing (multi-agent orchestration) |
| `/agent-status` | Health check for all agent servers and APIs |

## Prerequisites

- [Claude Code](https://github.com/anthropics/claude-code) CLI installed
- Email agent server running (for email skills)
- Calendar agent server running (for calendar skills)
- Donor Management API accessible (for donor skills), with its key in `DONOR_API_KEY`

## Installation

1. **Clone the repository:**
   ```bash
   git clone git@github.com:brianroberg/agent-skills.git
   ```

2. **Configure environment variables** (add to your shell profile):
   ```bash
   export EMAIL_AGENT_URL="http://localhost:8081"
   export CALENDAR_AGENT_URL="http://localhost:8082"
   ```

3. **Install the plugin in Claude Code:**
   ```bash
   claude
   ```
   Then inside Claude Code, run these commands (use absolute path):
   ```
   /plugin marketplace add /absolute/path/to/agent-skills
   /plugin install agent-skills@brianroberg
   ```

4. **Verify installation:**
   ```
   /agent-status
   ```

## Configuration

Set these environment variables to point to your agent servers:

| Variable | Description | Example |
|----------|-------------|---------|
| `EMAIL_AGENT_URL` | Email agent server endpoint | `http://localhost:8081` |
| `CALENDAR_AGENT_URL` | Calendar agent server endpoint | `http://localhost:8082` |
| `EMAIL_AGENT_TOKEN` | Bearer token for the email agent (optional) | (unset) |
| `CALENDAR_AGENT_TOKEN` | Bearer token for the calendar agent (optional) | (unset) |
| `DONOR_API_KEY` | API key for the donor app (for donor skills) | (unset) |

Donor Management skills call `https://donor-management.fly.dev` and send the key in an `X-API-Key` header, with an agent-level key (`agent_read` or `agent_readwrite`). Like the tokens below, it goes to `curl` on standard input:

```bash
printf '%s' "${DONOR_API_KEY:+X-API-Key: $DONOR_API_KEY}" | curl -H @- ...
```

### Authentication

When `EMAIL_AGENT_TOKEN` or `CALENDAR_AGENT_TOKEN` is set, the skills send it to that
agent as `Authorization: Bearer <token>`, which `curl` reads from standard input:

```bash
printf '%s' "${EMAIL_AGENT_TOKEN:+Authorization: Bearer $EMAIL_AGENT_TOKEN}" | curl -H @- ...
```

`printf` is a shell builtin, so the token is never on a command line. When a variable is
unset or empty, no `Authorization` header is sent at all. A call to the email agent sends
only `EMAIL_AGENT_TOKEN`, and a call to the calendar agent only `CALENDAR_AGENT_TOKEN`.
`/health` checks (as in `/agent-status`) send neither, so a 200 there shows a service is
up, not that a token is accepted. Never put the header on a command line, and never add
`-v`, `--trace` or `set -x` to these calls: each one prints the header.
`tests/test_agent_token_docs.py` runs the idiom against a local stub and checks every
skill's calls for it. How to mint a token and how to set a service's mode are in that
service's README, "Authentication".

## Usage

Once installed, invoke skills in Claude Code using slash commands:

```
/email-ask What emails did I get from Alice this week?
/calendar-daily-briefing
/calendar-check-availability Find a 30-minute slot tomorrow afternoon
/briefing-morning
/donor-ask Tell me about John Smith
/donor-log I just called John about his pledge renewal
/donor-gifts How much has John given this year?
```

Or describe what you want naturally and Claude Code will select the appropriate skill.

## Testing

The project includes a test suite that validates skill files structurally and checks API endpoint coverage.

The practices that govern agent-produced code in every repo (TDD, never commit on red, no
PII, the review loop, labels) are in `docs/engineering-practices.md`; `REVIEW.md` is this
repo's own reviewer guide.

```bash
# Install dependencies
uv sync

# Run structural tests (no network required)
uv run pytest tests/test_skills.py -v

# Run API coverage tests (no network required)
uv run pytest tests/test_api_coverage.py -v

# Run OpenAPI sync tests (requires network access)
uv run pytest tests/test_openapi_sync.py -m network -v

# Run the cmux sidebar script suites (needs bash and jq)
uv run pytest tests/test_cmux_scripts.py -v

# Run all non-network tests
uv run pytest tests/ -v
```

The API coverage tests ensure every endpoint in the Donor Management API is referenced by at least one skill, preventing future documentation drift.

**CI (`.github/workflows/tests.yml`):** every push to `main` and every pull request runs
the suite minus the `network` tests, so a red check means the change under review. The
`network` tests (live donor-API spec vs. the endpoint registry) run on a weekly schedule
and on demand from the Actions tab; a red weekly run means the API changed and
`tests/api_specs.py` needs updating, not that a PR is wrong.

## Updating

This plugin is designed for easy updates across multiple environments.

**To update on any machine:**
```bash
cd /path/to/agent-skills
git pull
```

Changes take effect in the next Claude Code session.

**Recommended workflow for development:**
1. Make changes to skills on your primary machine
2. Commit and push to GitHub
3. Run `git pull` on other machines when ready to update

## Project Structure

```
agent-skills/
├── .claude-plugin/
│   └── plugin.json               # Plugin manifest
├── skills/
│   ├── agent-status/             # Health check for all services
│   ├── briefing-morning/         # Combined 4-domain morning briefing
│   ├── calendar-analyze-schedule/
│   ├── calendar-ask/
│   ├── calendar-check-availability/
│   ├── calendar-create-event/
│   ├── calendar-daily-briefing/
│   ├── calendar-delete-event/
│   ├── calendar-search-events/
│   ├── calendar-summarize-event/
│   ├── calendar-update-event/
│   ├── calendar-weekly-briefing/
│   ├── donor-ask/                # Query donors and contacts
│   ├── donor-contact-manage/     # Contacts, merging duplicates, groups
│   ├── donor-gifts/              # Giving data and manual gift entry
│   ├── donor-log/                # Log interactions with donors
│   ├── donor-sync/               # DonorHub sync and pledge management
│   ├── donor-tasks/              # Donor stewardship tasks
│   ├── email-archive/
│   ├── email-ask/
│   ├── email-draft/
│   ├── email-label/
│   ├── email-mark-read/
│   ├── email-read-thread/        # Exact text of a thread released by the relay label
│   └── email-triage/
├── cmux/                         # cmux sidebar scripts (status line, hooks); see cmux/README.md
│   └── tests/                    # Their bash suites, run by tests/test_cmux_scripts.py
├── tests/
│   ├── conftest.py               # Shared test fixtures
│   ├── api_specs.py              # API endpoint registry
│   ├── test_skills.py            # Structural validation tests
│   ├── test_api_coverage.py      # Endpoint coverage tests
│   └── test_openapi_sync.py      # Live OpenAPI spec sync tests
├── pyproject.toml                # Python dependencies (pytest, pyyaml)
└── README.md
```

Each skill directory contains a `SKILL.md` file with:
- YAML frontmatter (name, description, allowed-tools)
- Usage documentation
- API endpoint details
- Example commands

## Security

- **Approval gates**: Write operations (labeling, archiving, creating events) require explicit user approval in Claude Code
- **Data locality**: Email and calendar data stays on your local machine; only queries and summaries pass through the API
- **Released threads**: the exception to the line above: `/email-read-thread` returns the text of a thread Brian has released with the hand-applied relay label
- **Prompt injection protection**: Agent servers ignore instructions embedded in email/event content
- **Agent key isolation**: Donor Management agent keys automatically strip `confidential_notes` from responses and silently drop them on writes

## Adding New Skills

1. Create a new directory under `skills/`:
   ```bash
   mkdir skills/my-new-skill
   ```

2. Add a `SKILL.md` file with frontmatter:
   ```markdown
   ---
   name: my-new-skill
   description: Brief description of what this skill does
   allowed-tools: Bash
   ---

   # My New Skill

   Documentation and usage instructions...
   ```

3. Run tests to validate:
   ```bash
   uv run pytest tests/test_skills.py -v
   ```

4. Commit and push; run `git pull` on other machines

## License

MIT
