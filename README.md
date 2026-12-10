# Mail Digest

**Your inbox, summarized.**

Mail Digest helps you stay on top of email without living in your inbox. It fetches Gmail on a schedule, saves messages locally, classifies them into newsletters, community mail, and everything else, and writes clear AI-powered daily, weekly, and monthly reports—with a short summary posted to Slack.

## Features

- **Rolling 24-hour window**: at 6:00 p.m. local time, fetches inbox mail from 6:00 p.m. yesterday → 6:00 p.m. today
- **Local archive**: `emails/YYYY/YYYY-MM/YYYY-MM-DD/` (`.eml` + `.meta.json`); after save, Gmail messages are marked read; inbox mail older than 7 days is moved to Trash
- **Rule-based classification**: YAML sender rules first (AlphaSignal, TLDR, Boost lists), then mailing-list headers / Gmail forum labels; unmatched mail is Other. Add personal senders in `config/sender_rules.local.yaml`.
- **AI reports**: one summary per class (newsletter, community, other), then Python combines them into the daily Markdown file
- **Slack**: structured Block Kit summary via webhook
- **Aggregates**: weekly report on Sundays, monthly report on the last day of each month

## Requirements

- Python 3.11+
- [Gmail API](https://developers.google.com/gmail/api) OAuth credentials
- [Claude Code CLI](https://code.claude.com/docs/en/cli-usage) and/or [Cursor CLI](https://cursor.com/docs/cli/overview)
- Slack incoming webhook URL

## Setup

### 1. Clone and install

```bash
cd mail-digest
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS/Linux
source .venv/bin/activate

pip install -r requirements.lock
pip install -e . --no-deps
```

### 2. Google Cloud / Gmail OAuth

1. Create a project in [Google Cloud Console](https://console.cloud.google.com/)
2. Enable **Gmail API**
3. Configure **OAuth consent screen**:
   - User type: **External** (personal Gmail) or **Internal** (Google Workspace only)
   - App name: any name (e.g. Mail Digest)
   - Add your email under **Test users** (required while app is in **Testing**)
4. Create **OAuth 2.0 Client ID** (Desktop app)
5. Download JSON and save as `credentials.json` in the project root

### 3. Environment

```bash
cp .env.example .env
```

Edit `.env`:

```
SLACK_WEBHOOK_URL=https://hooks.slack.com/services/XXX/YYY/ZZZ
```

### 4. Configure sender rules and settings

**Personal overrides (recommended)** — keep repo defaults in git, put your own settings in local files:

```bash
cp config/config.local.yaml.example config/config.local.yaml
cp config/sender_rules.local.yaml.example config/sender_rules.local.yaml
```

Edit `config/config.local.yaml` and `config/sender_rules.local.yaml`. Only include keys you want to change; they are **merged on top of** the base YAML files and are gitignored.

Example `config/config.local.yaml`:

```yaml
ai:
  provider: cursor

gmail:
  trash_older_than_days: 14
```

Alternatively, point to a config file anywhere on disk:

```bash
# .env or shell
MAIL_DIGEST_CONFIG=D:\path\to\my-config.yaml
MAIL_DIGEST_SENDER_RULES=D:\path\to\my-sender-rules.yaml
```

You can also edit [`config/config.yaml`](config/config.yaml) and [`config/sender_rules.yaml`](config/sender_rules.yaml) directly if you do not need a separate personal file.

### 5. Authenticate Gmail

```bash
python -m email_analyzer auth
```

Opens Chrome for Google sign-in and saves `token.json`. If the token is missing or invalid during a normal run, the app prompts you to press any key, then opens Chrome automatically. The app uses the `gmail.modify` scope (read inbox, mark read, move to Trash). If you previously authenticated with read-only access, delete `token.json` and run `auth` again.

Gmail handling (toggle in `config/config.yaml`):

```yaml
gmail:
  mark_read_after_save: true       # mark read after a successful local save
  trash_older_than_days: 7         # move inbox mail older than N days to Trash
  inbox_cleanup_enabled: true

paths:
  email_retention_days: 0  # delete local archives older than N days; 0 = keep forever
```

The daily report fetches mail in the last 24-hour window. Already-read messages with a local archive skip the Gmail full fetch and load from disk. Inbox cleanup runs afterward and trashes mail older than `trash_older_than_days`.

### 6. Run manually

Trigger the full pipeline now (fetch → classify → report → Slack):

```bash
python -m email_analyzer trigger
```

Same as `run` — useful for scheduled jobs and scripts:

```bash
python -m email_analyzer run
```

Or via the installed console script:

```bash
mail-digest trigger
```

Backfill a specific report date (window ends 6 p.m. that day):

```bash
python -m email_analyzer trigger --date 2026-06-11
```

Preview the Slack summary for a saved daily report, and optionally post it again:

```bash
python -m email_analyzer slack-preview --date 2026-06-11          # print only
python -m email_analyzer slack-preview --date 2026-06-11 --send   # also post to Slack
```

### 7. Windows Task Scheduler (6:00 p.m. daily)

```powershell
.\scripts\register_task.ps1
```

Test the scheduled script:

```powershell
powershell -File .\scripts\run_daily.ps1
```

## Output layout

| Artifact | Path |
|----------|------|
| Emails | `emails/YYYY/YYYY-MM/YYYY-MM-DD/{message_id}.eml` |
| Daily report | `daily_reports/YYYY/YYYY-MM/YYYY-MM-DD.md` |
| Weekly report | `weekly_reports/YYYY/YYYY-Www.md` |
| Monthly report | `monthly_report/YYYY/YYYY-MM.md` |
| Logs | `logs/YYYY-MM-DD.log` |

## Report format

Daily reports are built in three steps:

1. **Python classify** each email (`newsletter` / `community` / `other`) using sender rules, then mailing-list headers (`List-Id`, `List-Unsubscribe`, `Precedence: list`) and Gmail `CATEGORY_FORUMS`. Gmail Promotions is not auto-mapped.
2. **AI summarize** each non-empty class in isolation (empty classes get a stub, no AI call).
3. **Python combine** the three sections into one Markdown file. The model does not reclassify or rewrite the full document.

Daily reports use three sections:

- **Newsletter** — new tools and improvements/trends
- **Community** — highlights and announcements
- **Other** — summary and action items

Slack receives a block summary per section; the full Markdown report stays on disk. Each Slack bullet is one report item (a `####` block), never one of its nested fields, so every line reads on its own:

- **Newsletter** — up to `slack.max_bullets_per_section` tools as `Tool (Source): takeaway`, sponsored items last; trends fill any remaining slots.
- **Community** — one bullet per thread as `Topic (Sender): outcome`.
- **Other** — one bullet per notable email (with `Action: …` when needed), or the action items when there are no notable emails.

The takeaway comes from each item's `**Highlight**` line, which the section prompts ask the model to write. Older reports without it fall back to the first sentence of *What it is* / *Context* / *Topic*.

To treat more senders as newsletters or community mail, add them to `config/sender_rules.local.yaml` and run `python -m email_analyzer reclassify --all` (then `regenerate --date` for reports).

## AI providers

| Provider | Config value | Binary |
|----------|--------------|--------|
| Claude Code | `claude` | `claude` |
| Cursor | `cursor` | `agent` |

Claude runs headless (`claude -p --tools ""`) so report text goes to stdout.

### Claude Code with your `claude` login (default)

Log in once with `claude` (claude.ai subscription or Console account), then in [`config/config.yaml`](config/config.yaml):

```yaml
ai:
  provider: claude
  claude_model: claude-sonnet-5-5   # or claude-opus-5-5, claude-haiku-5-5, sonnet, opus
  openrouter:
    enabled: false
```

With no `ANTHROPIC_API_KEY` in the environment the app runs `claude` with `--safe-mode`, which skips CLAUDE.md, hooks, plugins and MCP servers but keeps your login. (`--bare` would ignore the login, so it is used only when `ANTHROPIC_API_KEY` or OpenRouter supplies the credentials.)

Cursor runs with `agent -p --mode ask`.

### Claude Code via OpenRouter

Set your OpenRouter key in `.env`:

```
OPENROUTER_API_KEY=sk-or-v1-...
```

In [`config/config.yaml`](config/config.yaml):

```yaml
ai:
  provider: claude
  openrouter:
    enabled: true
    base_url: https://openrouter.ai/api
```

The app passes these env vars to the `claude` subprocess automatically:

- `ANTHROPIC_BASE_URL=https://openrouter.ai/api`
- `ANTHROPIC_AUTH_TOKEN=<your OpenRouter key>`
- `ANTHROPIC_API_KEY=` (empty — required to avoid Anthropic auth conflicts)

Optional: pick models on OpenRouter (`claude_model` is ignored while OpenRouter is on):

```yaml
openrouter:
  model: anthropic/claude-sonnet-5.5
```

This sets Sonnet, Opus, and Haiku tiers to the same model (used by Claude Code for report generation). OpenRouter slugs use dots (`anthropic/claude-opus-5.5`); non-Claude models such as `openai/gpt-4o-mini` also work.

`enabled: false` turns OpenRouter off even when `OPENROUTER_API_KEY` is set; if `enabled` is omitted, the key alone turns it on.

Get a key at [openrouter.ai/keys](https://openrouter.ai/keys).

If you previously logged into Claude Code with Anthropic directly, run `claude`, then `/logout`, before using OpenRouter.

## Future: Slack bot

The `ReportNotifier` protocol in `src/email_analyzer/slack/base.py` allows swapping the webhook notifier for a Slack Bolt bot without changing job logic.

## Development

```bash
pytest
ruff check src tests
```

Runtime and dev packages are pinned in `pyproject.toml`. The full tree (including transitives) is locked in `requirements.lock`. After changing a dependency version, reinstall and rewrite the lock:

```bash
pip install -e ".[dev]"
pip freeze | grep -vE '^(mail-digest==|-e )' > requirements.lock
```

## Troubleshooting

### Error 403: access_denied — app has not completed Google verification

Your OAuth app is in **Testing** mode. Only **Test users** listed in Google Cloud Console can sign in.

Fix:

1. Open [Google Cloud Console](https://console.cloud.google.com/) → **APIs & Services** → **OAuth consent screen**
2. Under **Test users**, click **Add users**
3. Add the **exact Gmail address** you use to sign in (e.g. `you@gmail.com`)
4. Save, wait ~1 minute, then run again:

```bash
python -m email_analyzer auth
```

5. On the Google sign-in page, if you see “Google hasn’t verified this app”, click **Advanced** → **Go to … (unsafe)** — that is normal for a personal test app.

You do **not** need to publish the app or complete Google verification for personal use. Testing + your account as a test user is enough.

- **Token expired**: run `python -m email_analyzer auth` again
- **No Slack message**: check `SLACK_WEBHOOK_URL` in `.env`
- **AI CLI not found**: install Claude Code or Cursor CLI and verify `claude` / `agent` is on PATH
- **Task Scheduler OAuth**: ensure first auth was done in the same user context as the scheduled task
