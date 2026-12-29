# Kitty Telegram bot

Terms that matter only to the Telegram bot. `GLOSSARY.md` has the terms that every Kitty repo shares.

## Joining

**Join link**:
The Telegram link that carries an Invite code, `https://t.me/<bot>?start=<code>`. It opens the private chat with the bot, and a User who taps it there joins the Group. The Join button in a Telegram group chat opens the same link.
_Avoid_: Invite link, start link, deep link

## Commands

**Tap-to-mention**:
A name in a message that Telegram ties to a person, because someone picked that person from the list that opens after an `@`. A person without a username gets one, and its text is their Telegram name, such as "Ben Novak". A command reads it as one name and matches it by its text, as if it were typed. A typed `@username` is not a Tap-to-mention.
_Avoid_: Text mention
