# AI Customer Support Agent

An AI agent that watches a Gmail inbox, classifies each incoming email, and either answers it from a knowledge base or escalates it to a human.

> **Status: early work in progress.** Gmail access and the polling loop work. The classifier, the reply agent, the knowledge base and storage are not built yet. See [Status](#status).

## How it works

Target design:

```
Gmail inbox ──► poller ──► pipeline ──► classifier (section + action)
                                           │
                              ┌────────────┴────────────┐
                           reply                     escalate
                              │                         │
                  answer from the KB         label "needs-human"
```

1. **Poller** checks Gmail every `POLL_INTERVAL_SECONDS` for inbox messages without the `ai-processed` label.
2. **Classifier** (Pydantic AI + Claude, structured output) decides which knowledge-base section the email belongs to and whether to `reply` or `escalate`.
3. **Agent** writes a reply using the relevant knowledge-base content.
4. Every handled message gets the `ai-processed` label so it is not picked up again.

## Status

| Part | State |
|---|---|
| Gmail client (`app/gmail.py`): read messages and threads, labels, send replies | Done |
| Poller (`app/poller.py`) | Done |
| Pipeline (`app/pipeline.py`) | Logs sender and subject, then labels the message `ai-processed`. No AI yet. |
| Classifier and reply agent | Not started |
| Knowledge base | Not started |
| PostgreSQL storage | Not started (`DATABASE_URL` is read but unused) |
| Dashboard | Not started (`DASHBOARD_*` variables are reserved for it) |
| API (`app/main.py`) | Only a `/health` endpoint |

> **Replies are sent, not drafted.** `Gmail.send_reply` sends the email immediately. There is no draft mode yet, so test with an inbox that has no real customers in it.

## Gmail labels

The app creates two labels in the Gmail account on first run:

- `ai-processed`: the message has been handled. The poller skips messages with this label.
- `needs-human`: the thread is escalated. Once any message in a thread has this label, the AI should not reply in that thread again. You can add it by hand in Gmail to take over a conversation.

## Tech stack

- **Python 3.13** with [uv](https://docs.astral.sh/uv/) for dependencies
- **FastAPI**: backend API
- **Pydantic AI + Anthropic Claude**: classification and replies (planned)
- **Gmail API** (OAuth 2.0): reading, labelling and sending emails
- **PostgreSQL** (psycopg): storage (planned)
- **pydantic-settings**: configuration from environment variables

## Project structure

```
app/
  config.py      # settings loaded from .env
  gmail.py       # Gmail API client and email-parsing helpers
  poller.py      # polls the inbox for new emails
  pipeline.py    # what happens to each new email
  main.py        # FastAPI app
scripts/
  get_refresh_token.py  # one-time OAuth flow to get a Gmail refresh token
  gmail_check.py        # checks Gmail access (sends a real reply, see below)
```

## Getting started

### Prerequisites

- A Google Cloud project with the **Gmail API** enabled and an **OAuth client ID** of type *Desktop app*. Download its JSON file and save it as `credentials.json` in the project root. The file is already listed in `.gitignore`.
- An Anthropic API key (not used by the code yet).

### Setup

Run every command from the project root.

```bash
# 1. Install dependencies
uv sync

# 2. Create your .env
cp .env.example .env

# 3. Authorize Gmail (one time). Opens a browser to sign in, then prints
#    GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and GOOGLE_REFRESH_TOKEN.
#    Copy those three lines into .env.
uv run python scripts/get_refresh_token.py

# 4. Check Gmail access
uv run python -m scripts.gmail_check
```

Step 4 prints the account address and the first unprocessed inbox email, then **sends a real reply** ("Thanks, we received your email.") to that email. It fails if the inbox has no unprocessed messages. Run it against a test inbox.

### Running

The poller and the API are separate processes:

```bash
# Process new emails (runs until you stop it)
uv run python -m app.poller

# API, in another terminal
uv run fastapi dev app/main.py
```

## Configuration

All settings come from `.env` (see `.env.example`):

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `GOOGLE_CLIENT_ID` | yes | | OAuth client, from step 3 |
| `GOOGLE_CLIENT_SECRET` | yes | | OAuth client, from step 3 |
| `GOOGLE_REFRESH_TOKEN` | yes | | Gmail access, from step 3 |
| `ANTHROPIC_API_KEY` | later | | Claude API key |
| `CLASSIFIER_MODEL` | no | `anthropic:claude-haiku-5-5` | Model for classification |
| `AGENT_MODEL` | no | `anthropic:claude-sonnet-5-5` | Model for replies |
| `POLL_INTERVAL_SECONDS` | no | `30` | Seconds between inbox checks |
| `DATABASE_URL` | later | | PostgreSQL connection string |
| `DASHBOARD_USERNAME` / `DASHBOARD_PASSWORD` | later | `admin` / empty | Dashboard login |
