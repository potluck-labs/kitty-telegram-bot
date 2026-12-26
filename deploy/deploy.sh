#!/usr/bin/env bash
# Deploys one version of the bot on the Kitty server (ADR 0006). The deploy workflow copies this
# directory into the deploy user's ~/kitty-telegram-bot, with the secrets in secrets/, and runs:
#
#   bash kitty-telegram-bot/deploy.sh VERSION
set -euo pipefail

[[ $# -eq 1 && $1 =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || {
  echo "usage: deploy.sh VERSION, such as 1.2.3" >&2
  exit 1
}

cd -- "$(dirname -- "$0")"

# Compose's settings for this run. They override .env, which still names the running version.
KITTY_BOT_VERSION=$1
KITTY_DEPLOY_UID=$(id -u)
KITTY_DEPLOY_GID=$(id -g)
export KITTY_BOT_VERSION KITTY_DEPLOY_UID KITTY_DEPLOY_GID

echo "==> Pulling the images"
docker compose pull --quiet

echo "==> Starting Redis, or leaving it running"
docker compose up --detach --wait --wait-timeout 60 redis

# Recreated even when only a secret changed, which Compose can't see.
echo "==> Starting the bot and waiting until Telegram answers its poll"
docker compose up --detach --wait --wait-timeout 120 --force-recreate bot

# Compose reads .env from this directory, so `docker compose ps` works here by hand. It is written
# last, so after a failed deploy it still names the last version that was healthy.
cat >.env <<END
KITTY_BOT_VERSION=$KITTY_BOT_VERSION
KITTY_DEPLOY_UID=$KITTY_DEPLOY_UID
KITTY_DEPLOY_GID=$KITTY_DEPLOY_GID
END

echo "Deployed $KITTY_BOT_VERSION."
