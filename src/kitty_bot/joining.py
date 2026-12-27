"""Joining a Group with an Invite code, which a Join link sends as `/start <code>`.

The code lets people into the Group, so it is a secret. It goes to the backend, and into the data of
the button that signs a new person up (see sign_up.py). No log line, exception, or text of a reply
holds it.
"""

import logging
from typing import ClassVar

from aiogram.types import Message, User
from pydantic import SecretStr, ValidationError

from kitty_bot.actors import actor_of
from kitty_bot.backend import (
    Actor,
    ActorNotRegistered,
    BackendClient,
    BackendError,
    NoticeNotAccepted,
)
from kitty_bot.channel_api.models import Code, LimitName, Membership
from kitty_bot.commands import text_after_command
from kitty_bot.match_key import as_one_word
from kitty_bot.privacy_notice import AgreeToNewNotice

logger = logging.getLogger(__name__)

JOIN_FAILED = "Something went wrong on our side. Please tap the link again shortly."
NOTICE_ACCEPTED = "Thanks! Please tap the link again."
# The refusal doesn't say which Group it is, so the reply doesn't either.
ALREADY_MEMBER = "You are already in this Group."
LINK_UNKNOWN = "This link doesn't work. Ask a Member of the Group for a new one."
_REPLIES_BY_CODE = {"already_member": ALREADY_MEMBER, "invite_code_unknown": LINK_UNKNOWN}
_REPLIES_BY_LIMIT = {
    LimitName.group_members: "This Group is full. A Group can have at most 50 Members.",
    LimitName.user_groups: "You can be in at most 50 Groups, so you didn't join this one.",
}


class AgreeToNewNoticeForLink(AgreeToNewNotice, prefix="accept_notice_link"):
    """The data of the "I agree" button when a Join link, and not a command, showed the notice."""

    on_success: ClassVar[str] = NOTICE_ACCEPTED
    on_failure: ClassVar[str] = JOIN_FAILED


def read_invite_code(message: Message) -> dict[str, SecretStr]:
    """Read the text after a command such as `/start` into the argument `invite_code`.

    No text there gives an empty dict, which aiogram takes as "not for this handler".
    """
    invite_code = text_after_command(message).strip()
    return {"invite_code": SecretStr(invite_code)} if invite_code else {}


async def join_group(
    backend: BackendClient, sender: User, invite_code: SecretStr, *, idempotency_key: str
) -> str:
    """Make the sender a Member of the Group, and say what came of it.

    It raises ActorNotRegistered and NoticeNotAccepted, and answers every other refusal.
    Both also mean that the text is a well-formed code, so it fits in the data of a button.
    """
    if not _is_well_formed(invite_code):
        return LINK_UNKNOWN
    actor = actor_of(sender)
    try:
        membership = await backend.join_group(
            actor,
            invite_code=invite_code,
            first_name=sender.first_name,
            last_initial=_last_initial(sender),
            idempotency_key=idempotency_key,
        )
    except BackendError as error:
        reply = error.pick_reply(_REPLIES_BY_CODE)
        if reply is None and error.limit is not None:
            reply = _REPLIES_BY_LIMIT.get(error.limit)
        if reply is None:
            logger.warning("A join failed", exc_info=True, extra={"backend_code": error.code})
            reply = JOIN_FAILED
        return reply
    return _welcome(membership, names_group=await _may_have_several_groups(backend, actor))


def _is_well_formed(invite_code: SecretStr) -> bool:
    """Say if Kitty could have issued this code. People can type any text after `/start`."""
    try:
        Code(invite_code.get_secret_value())
    except ValidationError:
        return False
    return True


def _last_initial(sender: User) -> str | None:
    """Give the first character of the last name, if it is a letter."""
    first = (sender.last_name or "")[:1]
    return first if first.isalpha() else None


async def _may_have_several_groups(backend: BackendClient, actor: Actor) -> bool:
    """Say if a command in the private chat has to name the Group with `in:`."""
    try:
        directory = await backend.get_directory(actor)
    except BackendError, ActorNotRegistered, NoticeNotAccepted:
        # The sender is in the Group by now, so the reply must say so. `in:` is never wrong.
        logger.warning("The bot couldn't count the Groups after a join", exc_info=True)
        return True
    return sum(not group.is_personal for group in directory.groups) > 1


def _welcome(membership: Membership, *, names_group: bool) -> str:
    group = membership.group.name
    in_group = f"in:{as_one_word(group)}"
    rename = "/member rename me <name>" + (f" {in_group}" if names_group else "")
    # A name such as "Ben N." already ends the sentence.
    name = membership.member.name.removesuffix(".")
    reply = f"You joined {group} as {name}. Change your name there with {rename}."
    if "same_group_name" in membership.warnings:
        reply += (
            f" You now have two Groups named {group}, so {in_group} matches both."
            " Rename one with /group rename."
        )
    return reply
