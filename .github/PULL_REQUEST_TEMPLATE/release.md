<!--
The release PR, from develop into main. Merging it releases the bot, and deploys it once the
repository variable KITTY_DEPLOY_ENABLED is true (docs/deploy.md).
Open it with: https://github.com/potluck-labs/kitty-telegram-bot/compare/main...develop?template=release.md&expand=1
-->

## Release vX.Y.Z

<!-- What changes for Users. -->

## Images

- Backend: `ghcr.io/potluck-labs/kitty-backend:<develop commit SHA>`
- Bot: `ghcr.io/potluck-labs/kitty-telegram-bot:<develop commit SHA>`

## Checklist

- [ ] `develop` has the new version, set with `uv version X.Y.Z`. The tag `vX.Y.Z` must not exist yet.
- [ ] Smoke checklist run with the test bot against these two images
      ([kitty-ops `docs/smoke-checklist.md`](https://github.com/potluck-labs/kitty-ops/blob/main/docs/smoke-checklist.md)).
- [ ] The backend in production has the contract version this bot needs, or a newer one (ADR 0005).
