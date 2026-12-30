# Kitty Telegram bot

The Telegram Channel for Kitty. It polls Telegram and calls the Kitty backend.

## Run it

You need [uv](https://docs.astral.sh/uv/). It installs Python 3.15 and the dependencies.

```sh
cp .env.example .env   # then fill it in
uv run --env-file .env kitty-bot
```

| Setting | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | The bot token from BotFather. Privacy mode must be on, or the bot refuses to start (ADR 0008). |
| `CHANNEL_API_KEY` | The key that tells the backend which Channel calls. |
| `BACKEND_URL` | The backend with its port, such as `http://backend:<port>`. |
| `ALLOWED_USERS` | Comma-separated Telegram user ids. The bot ignores everyone else, except when they remove it from a group chat, or when Telegram reports that a group chat became a supergroup. Empty or missing allows no one. |
| `SENTRY_DSN` | Optional. The DSN of the bot's Sentry project, which must be in the EU data region (`.ingest.de.sentry.io`). Empty or missing reports no crashes. |

Each setting can also be a file in `/run/secrets`, named like `channel_api_key`. An environment variable wins over a file.

`ALLOWED_USERS` is personal data. Never commit it.

A crash report says the type of each exception and the files, functions, and lines it went through. It leaves out exception messages, local variables, and log text, because they can hold personal data. A failed poll sends no report, even if it never recovers, so look for `Failed to fetch updates` in the logs.

## Deploy it

A merge to `main` releases the bot, and deploys it once production day has set up the server. **Deploy version** rolls it back. See [docs/deploy.md](docs/deploy.md), which also lists the secrets.

## Work on it

```sh
uv run pre-commit install   # fast checks on each commit; CI is the gate
uv run pytest
uv run mypy
uv run ruff check && uv run ruff format
```

`src/kitty_bot/channel_api` is generated from `contracts/channel-api.yaml`. Don't edit it. After a new copy of the contract arrives, run `uv run scripts/generate_models.py` and commit the result. CI fails when the two differ.

Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/). To check a branch, run `npm ci`, then `scripts/lint_commits.sh develop HEAD`.

## Tests

Tests send real aiogram `Update` objects into the dispatcher. `tests/harness` has the fake Bot API session, the fake backend client, the fake Sentry transport, and the checks against the contract. `harness/tables.py` reads the tables in the contract as test cases. `harness/commands.py` has commands that exist only in the tests, for what the bot does with every command. It also reads the text of a real command through the bot's own command list, into its draft (`parse_command`) or the usage reply (`usage_reply`). No Telegram update starts the loop that delivers Notifications (`src/kitty_bot/notification_loop.py`), so a test runs it directly, with `running_loop` or `deliver_to_user` from `harness/running.py`. Such a test, as in `tests/test_notification_loop.py`, queues Notifications in the fake backend, moves the clock by hand with `TimeByHand` from `harness/time.py`, and checks the Bot API calls, the acks, and the lease renewals with their keys. No test sleeps. Each backend operation also has a `respx` test of the HTTP client in `tests/test_backend_client.py`. `tests/test_logs.py` has the Log rule: no log line or crash report may hold personal data, a code, a URL, or the body of a backend call. A new flow with such a value belongs there. `tests/test_deploy_files.py` checks the rules for the Compose stack on the server.
