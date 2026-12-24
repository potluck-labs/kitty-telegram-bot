# Deploying the bot

Every merge to `main` releases and deploys the bot with no manual step (ADR 0006). Until production day, it releases without deploying. See [Before production day](#before-production-day).

The steps are:

1. `release.yaml` reads the version from `pyproject.toml`, pushes the image to GHCR as `ghcr.io/potluck-labs/kitty-telegram-bot:X.Y.Z` and `:<commit SHA>`, and tags the commit `vX.Y.Z`. It stops if another commit already has that tag.
2. It calls `deploy.yaml`, "Deploy version", which logs in to the server over SSH as `deploy`, with the server's host key pinned. It copies `deploy/compose.yaml`, `deploy/deploy.sh`, and the secrets into `~/kitty-telegram-bot`, then runs `deploy.sh`. The script pulls the images, starts Redis if it isn't running, recreates the bot, and waits until the bot is healthy.

The bot is down for a few seconds. Telegram keeps its updates for 24 hours, so it loses none. If the new version doesn't turn healthy, the workflow fails and the new version stays in place. Roll back within a day.

To release, run `uv version X.Y.Z` on a branch, merge it into `develop`, then open a release PR with the release template: `https://github.com/potluck-labs/kitty-telegram-bot/compare/main...develop?template=release.md&expand=1`.

## Before production day

No server exists until production day (kitty-ops#9), so for now a merge to `main` departs from ADR 0006 and deploys nothing. Step 2 runs only when the repository variable `KITTY_DEPLOY_ENABLED` is `true`. While it is unset, a merge to `main` still pushes the image and the tag. The workflow passes, and its run summary says that nothing was deployed.

On production day, once the `production` environment has every secret below and the backend runs:

1. Set `KITTY_DEPLOY_ENABLED` to `true` in the repo's settings, under **Secrets and variables**, **Actions**, **Variables**. Set it for the repository, not for the `production` environment. The release workflow reads it before any job enters that environment.
2. Run **Deploy version** with the latest released version for the first deploy.

## Roll back

In the repo's Actions tab, open **Deploy version** and run it on `main` with the version to go back to, such as `1.3.0`. It deploys that tag the same way, with that tag's `deploy/` files.

## Health check

The bot is healthy while Telegram answers its polls. Docker runs `kitty-bot-healthy` in the container, which fails when the last answer is more than 90 seconds old. The container then turns unhealthy within 30 seconds. This happens when the polling loop stops, and also when Telegram is down or no longer accepts the bot token. Docker doesn't restart an unhealthy container. The "Kitty alive" check of `kitty-ops` sends the alert.

## Secrets

All live in the repo's `production` GitHub environment. None has a value in the repo. Let only `main` deploy to that environment, or a workflow on any branch can read them.

The deploy writes the last four into `~/kitty-telegram-bot/secrets/` on the server, in files that only `deploy` can read, and Compose mounts them into the bot's container. To rotate one of those, set the new value and run **Deploy version** with the running version.

| Name | Use | Rotate |
|---|---|---|
| `DEPLOY_HOST` | The server's address, for SSH. | Change it when the server moves, together with `DEPLOY_HOST_KEY`. |
| `DEPLOY_HOST_KEY` | The server's SSH host key, the only one the deploy accepts. It is the type and key from `/etc/ssh/ssh_host_ed25519_key.pub`, such as `ssh-ed25519 AAAA…`. Read it on the server's console, not with `ssh-keyscan`. | After the server's host key changes, read the new one on the console and set it here. |
| `DEPLOY_SSH_KEY` | The private key that the deploy logs in with as `deploy`. It is an ed25519 key with no passphrase. `kitty-backend` deploys with the same key, unless `setup.conf` in `kitty-ops` has a `deploy` line for each repo. | Make a new key pair. Add the public key to a `deploy` line of `setup.conf` in `kitty-ops` and run `setup.sh`. Set the private key here and in `kitty-backend`, and run **Deploy version** in both with the running version. Then remove the old public key. |
| `TELEGRAM_BOT_TOKEN` | The bot logs in to Telegram with it. | Revoke it in BotFather, which gives a new one. The old one stops at once, so the bot is down until the deploy ends. |
| `CHANNEL_API_KEY` | The bot sends it to the backend. The backend's `production` environment has the same value as `TELEGRAM_CHANNEL_API_KEY`. | Set the new key here and in `kitty-backend`. Deploy the backend, then the bot. The bot's requests fail in between. |
| `ALLOWED_USERS` | The Telegram user ids the bot answers, separated by commas. They are personal data. | Set the new list. |
| `SENTRY_DSN` | Where the bot reports crashes. It must be in Sentry's EU data region. It is optional. Without it, the bot reports none. | Make a new client key in Sentry, set it here, and deploy. Then revoke the old key. |

## On the server

```text
~deploy/kitty-telegram-bot/   # only deploy can read it
├── compose.yaml              # Compose project kitty-telegram-bot, services bot and redis
├── deploy.sh
├── .env                      # the running version, written after a deploy succeeds
└── secrets/                  # one file per secret
```

`sudo docker compose -p kitty-telegram-bot ps` shows the stack. The jobs of `kitty-ops` need `KITTY_BOT_PROJECT=kitty-telegram-bot` in their `kitty-jobs.env`.

The GHCR package `ghcr.io/potluck-labs/kitty-telegram-bot` must be public, so the server pulls it with no login. Set it once in the package's settings, before the first deploy.

## Check the pipeline on the server

Do this once the server and the secrets exist (kitty-ops#9), and again before Launch (kitty-ops#15):

- A merge to `main` pushes both image tags, creates the git tag, and starts a healthy bot. Its log has no warning about the backend.
- **Deploy version** deploys an older tag.
- A wrong `DEPLOY_HOST_KEY` stops the deploy.
- `sudo ls -l ~deploy/kitty-telegram-bot/secrets` shows every file as `-rw------- deploy`.
- After `sudo docker network disconnect kitty kitty-telegram-bot-bot-1`, the bot can't reach Telegram and turns unhealthy after about two minutes. **Deploy version** with the running version brings it back.
