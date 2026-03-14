# NetSuite Requirement Gatekeeper (Slack Bot — Python)

A Slack bot that interviews users in plain business language to build sprint-ready Jira tickets that meet the Definition of Ready.

## Architecture

```
User ─→ /netsuite-new ─→ Slack Bot ─→ Claude API (interview) ─→ Jira API (create ticket)
                    │
                    └─→ SQLite DB (conversation state)
```

**Stack:** Python · Slack Bolt · Claude API (Anthropic) · Jira Cloud REST API · SQLite

## What It Does

The bot asks 6 plain-language questions and maps answers directly to 4 Jira fields:

| Bot Collects | → Jira Field |
|---|---|
| Who's affected + what's wrong + what should happen | **Description** |
| Business impact | **Value to the Business** |
| Given/When/Then test scenarios | **Acceptance Criteria** |
| Rollout needs (training, UAT, timing) | **Enablement Plan** |

## Project Structure

```
netsuite-bot/
├── app.py                 # Main entry point — Slack Bolt app
├── config.py              # System prompt, tool defs, constants
├── database.py            # SQLite database for conversation state
├── claude_client.py       # Claude API client with retry logic
├── identity.py            # Slack → Jira user identity resolver
├── jira_client.py         # Jira ticket creation with ADF formatting
├── requirements.txt       # Python dependencies
├── .env.example           # Environment variable reference
└── README.md
```

## Setup Guide

### Prerequisites

- Python 3.10+
- A Slack app with Socket Mode enabled (or HTTP endpoint)
- Anthropic API key
- Jira Cloud instance with API access

### Step 1: Install Dependencies

```bash
pip install -r requirements.txt
```

### Step 2: Configure Environment

```bash
cp .env.example .env
# Edit .env with your actual values
```

### Step 3: Create the Slack App

1. Go to https://api.slack.com/apps → Create New App
2. Enable **Socket Mode** (for local dev) or configure a **Request URL**
3. Add Bot Token Scopes: `chat:write`, `commands`, `channels:history`, `groups:history`, `im:history`, `users:read`, `users:read.email`
4. Add the slash command `/netsuite-new`
5. Subscribe to bot events: `message.channels`, `message.groups`
6. Install the app to your workspace

### Step 4: Run

```bash
python app.py
```

## Environment Variables

| Variable | Description |
|---|---|
| `SLACK_BOT_TOKEN` | Bot User OAuth Token (xoxb-...) |
| `SLACK_APP_TOKEN` | App-Level Token for Socket Mode (xapp-...) |
| `ANTHROPIC_API_KEY` | Your Anthropic API key for Claude |
| `JIRA_USER_EMAIL` | Email for Jira API authentication (service account) |
| `JIRA_API_TOKEN` | Jira API token for the service account |
| `TRIAGE_CHANNEL_ID` | Slack channel ID for escalations |

## Interview Flow

```
/netsuite-new
    │
    ├─ Pillar 1: Who's affected and when? ──────→ Description
    ├─ Pillar 2: What's wrong today? ───────────→ Description
    ├─ Pillar 3: What should happen instead? ───→ Description
    ├─ Pillar 4: Why does this matter? ─────────→ Value to the Business
    ├─ Pillar 5: How do we test it? ────────────→ Acceptance Criteria (G/W/T)
    ├─ Pillar 6: What's needed for rollout? ────→ Enablement Plan
    │
    ├─ Summary presented for review
    │   ├─ "Yes"  → Jira ticket created ✅
    │   └─ "Edit" → Loop back to fix
    │
    └─ Escalation (after 3 failed attempts) → Triage channel notified
```

## Estimated Cost

| Component | Cost |
|---|---|
| Slack App | Free (self-hosted) |
| SQLite | Free (local file) |
| Claude API | ~$0.01–0.03 per ticket |
| Jira Cloud | Included in existing plan |
