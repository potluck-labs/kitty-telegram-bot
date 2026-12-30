"""An in-memory backend client. Its canned answers are checked against the YAML."""

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime
from typing import NamedTuple
from uuid import NAMESPACE_OID, UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

import httpx
from pydantic import SecretStr, TypeAdapter

from kitty_bot.backend import (
    Actor,
    ActorNotRegistered,
    ApiVersion,
    BackendError,
    Health,
    LeasedNotification,
    NoticeNotAccepted,
    failure,
    read_notifications,
)
from kitty_bot.channel_api.models import (
    Account,
    Ack,
    BalanceLine,
    ChatLink,
    CreatedGroup,
    CreateGroupRequest,
    Directory,
    ExpiringCode,
    Group,
    GroupBalances,
    GroupMember,
    Id,
    InviteCode,
    LeaseRenewal,
    Membership,
    MyBalanceLine,
    MyBalances,
    PrivacyNotice,
    Transaction,
    TransactionRequest,
)
from tests.harness.contract import check_response, document

BACKEND_URL = "http://backend:3000"

# When `message()` was sent. It is 17:00 on 24 Nov 2025 in the time zone of `DIRECTORY`.
SENT_AT = "2025-11-24T16:00:00Z"
TIME_ZONE = "Europe/Berlin"

# From the contract. A Notification that isn't acked by then is handed out again.
LEASE_SECONDS = 300


def answer(status: int, body: object = None) -> httpx.Response:
    """Build an answer of a backend with the contract version of this repo's copy."""
    version = document()["info"]["version"]
    return httpx.Response(status, headers={"Kitty-API-Version": version}, json=body)


CREATED_USER = httpx.Response(
    201,
    headers={"Kitty-API-Version": "1.3.0"},
    json={
        "user_id": "01890a5d-ac96-774b-bcce-b302099a8057",
        "personal_group": {"id": "01890a5d-ac96-774b-bcce-b302099a8058", "name": "Ana"},
    },
)

PERSONAL_GROUP_ID = "01890a5d-ac96-774b-bcce-b302099a8058"
ANAS_MEMBER_ID = "01890a5d-ac96-774b-bcce-b302099a8059"


FLAT_GROUP_ID = "01890a5d-ac96-774b-bcce-b302099a8060"
# The Telegram chat of the Group, as the backend knows it.
CHAT_ID = "-1001234567890"
ANAS_FLAT_MEMBER_ID = "01890a5d-ac96-774b-bcce-b302099a8061"
BENS_FLAT_MEMBER_ID = "01890a5d-ac96-774b-bcce-b302099a8062"
CARAS_FLAT_MEMBER_ID = "01890a5d-ac96-774b-bcce-b302099a8063"


def category(name: str) -> dict[str, object]:
    return {"id": str(uuid5(NAMESPACE_OID, name)), "name": name}


FLAT_GROUP_MEMBERS: list[dict[str, object]] = [
    {
        "id": ANAS_FLAT_MEMBER_ID,
        "name": "Ana",
        "username": "ana_berlin",
        "is_me": True,
        "is_placeholder": False,
    },
    {
        "id": BENS_FLAT_MEMBER_ID,
        "name": "Ben",
        "username": "ben_lisbon",
        "is_me": False,
        "is_placeholder": False,
    },
]

# A Group of Ana and Ben. `DIRECTORY` has only the Personal Group.
FLAT_GROUP: dict[str, object] = {
    "id": FLAT_GROUP_ID,
    "name": "Flat 3B",
    "is_personal": False,
    "has_chat": False,
    "members": FLAT_GROUP_MEMBERS,
    "categories": [category("Rent"), category("Groceries")],
}
# Another Group of the same two.
LISBON_GROUP = FLAT_GROUP | {"id": "01890a5d-ac96-774b-bcce-b302099a8070", "name": "Lisbon trip"}


def placeholder_id(name: str) -> str:
    """Give the id that the canned answers have for a Placeholder Member with this name."""
    return str(uuid5(NAMESPACE_OID, name))


def flat_group(*, me: str = "Ana", placeholders: Sequence[str] = ()) -> dict[str, object]:
    """Build Flat 3B with Ana, Ben, and Cara, as `getDirectory` answers it to one of the three."""
    cara = {
        "id": CARAS_FLAT_MEMBER_ID,
        "name": "Cara",
        "username": "cara_porto",
        "is_placeholder": False,
    }
    users = [member | {"is_me": member["name"] == me} for member in (*FLAT_GROUP_MEMBERS, cara)]
    placeholder_members = [
        {
            "id": placeholder_id(name),
            "name": name,
            "username": None,
            "is_me": False,
            "is_placeholder": True,
        }
        for name in placeholders
    ]
    return FLAT_GROUP | {"members": [*users, *placeholder_members]}


DIRECTORY = httpx.Response(
    200,
    headers={"Kitty-API-Version": "1.3.0"},
    json={
        "user_id": "01890a5d-ac96-774b-bcce-b302099a8057",
        "time_zone": TIME_ZONE,
        "groups": [
            {
                "id": PERSONAL_GROUP_ID,
                "name": "Personal",
                "is_personal": True,
                "has_chat": False,
                "members": [
                    {
                        "id": ANAS_MEMBER_ID,
                        "name": "Ana",
                        "username": "ana_berlin",
                        "is_me": True,
                        "is_placeholder": False,
                    }
                ],
                "categories": [
                    category("Groceries"),
                    category("Eating out"),
                    category("Household"),
                ],
            }
        ],
        "accounts": [
            {
                "id": "01890a5d-ac96-774b-bcce-b302099a805b",
                "name": "Bank",
                "is_default": True,
                "is_untracked": False,
                "is_closed": False,
            }
        ],
    },
)

ACCEPTED_NOTICE = httpx.Response(204, headers={"Kitty-API-Version": "1.3.0"})
CHANGED_TIME_ZONE = answer(204)
DELETED_ACCOUNT = answer(204)
UNLINKED_CHAT = answer(204)
DELETED_TRANSACTION = answer(204)
ACKED = answer(204)


def directory(
    *listed: dict[str, object], more_groups: Sequence[dict[str, object]] = ()
) -> httpx.Response:
    """Build the answer to `getDirectory` with these Accounts. `account()` makes the items.

    `more_groups` has the Groups besides the Personal Group, such as `FLAT_GROUP`.
    """
    items = [
        {name: item[name] for name in ("id", "name", "is_default", "is_untracked")}
        | {"is_closed": item["closed_at"] is not None}
        for item in listed
    ]
    personal = DIRECTORY.json()
    body = personal | {"accounts": items, "groups": [*personal["groups"], *more_groups]}
    return httpx.Response(200, headers=DIRECTORY.headers, json=body)


def accounts(*listed: dict[str, object]) -> httpx.Response:
    """Build the answer to `listAccounts`. `account()` makes the items."""
    return answer(200, listed)


def created_account(item: dict[str, object]) -> httpx.Response:
    """Build the answer to `createAccount`. `account()` makes the item."""
    # A new Account holds only its opening balance.
    return answer(201, item | {"opening_balance": item["balance"]})


def updated_account(item: dict[str, object]) -> httpx.Response:
    """Build the answer to a call that changes an Account. `account()` makes the item."""
    return answer(200, item)


def account(
    name: str, balance: int, *, is_default: bool = False, is_closed: bool = False
) -> dict[str, object]:
    return {
        "id": str(uuid5(NAMESPACE_OID, name)),
        "name": name,
        "balance": balance,
        "opening_balance": 0,
        "is_default": is_default,
        "is_untracked": False,
        "closed_at": "2026-11-20T17:30:00Z" if is_closed else None,
    }


def untracked_money(balance: int) -> dict[str, object]:
    """Every User has this one, so it is in every answer."""
    return account("Untracked money", balance) | {"opening_balance": None, "is_untracked": True}


# Three Accounts of Ana. Her Default Account is Cash.
CASH = account("Cash", 0, is_default=True)
BANK = account("Bank", 15000)
REVOLUT = account("Revolut", 0, is_closed=True)


def income(
    into: dict[str, object],
    *,
    amount: int = 5000,
    happened_at: str = SENT_AT,
    note: str | None = None,
) -> dict[str, object]:
    """Build an Income at revision 1. `account()` makes the Account that it goes into."""
    side = _side(into)
    return _first_revision(amount, happened_at, note) | {
        "kind": "income",
        "recorded_by": None,
        "my_account": side,
        "account": side,
    }


def expense(
    category_name: str,
    paid_from: dict[str, object] | None,
    *,
    amount: int = 5000,
    merchant: str | None = None,
    happened_at: str = SENT_AT,
    note: str | None = None,
) -> dict[str, object]:
    """Build an Expense of Ana alone at revision 1. `account()` makes the Account that paid."""
    ana = {"id": ANAS_MEMBER_ID, "name": "Ana"}
    return _first_revision(amount, happened_at, note) | {
        "kind": "expense",
        "group": {"id": PERSONAL_GROUP_ID, "name": "Personal"},
        "recorded_by": ana,
        "my_account": _side(paid_from) if paid_from else None,
        "category": category(category_name),
        "payer": ana,
        "merchant": merchant,
        "split": {"kind": "equal", "member_ids": [ANAS_MEMBER_ID]},
        "shares": [{"member": ana, "amount": amount}],
    }


def shared_expense(
    category_name: str,
    shares: dict[str, int],
    *,
    payer: str = "Ana",
    paid_from: dict[str, object] | None = None,
    group_name: str = "Flat 3B",
    merchant: str | None = None,
    note: str | None = None,
) -> dict[str, object]:
    """Build an Expense that Ana recorded in a Group, as she sees it. Its amount is the sum.

    `shares` has the cents of each Member by name. `account()` makes the Account that Ana paid
    from, and there is none if another Member paid. Different Shares give an exact Split, also
    for a command with percentages.
    """
    members = {name: {"id": flat_member_id(name), "name": name} for name in (*shares, payer)}
    ids = [members[name]["id"] for name in shares]
    amounts = [*shares.values()]
    is_equal = max(amounts) - min(amounts) <= 1
    split: dict[str, object] = (
        {"kind": "equal", "member_ids": ids}
        if is_equal
        else {
            "kind": "exact",
            "shares": [
                {"member_id": id_, "amount": amount}
                for id_, amount in zip(ids, amounts, strict=True)
            ],
        }
    )
    alone = expense(category_name, paid_from, amount=sum(amounts), merchant=merchant, note=note)
    return alone | {
        "group": {"id": FLAT_GROUP_ID, "name": group_name},
        "recorded_by": {"id": ANAS_FLAT_MEMBER_ID, "name": "Ana"},
        "payer": members[payer],
        "split": split,
        "shares": [{"member": members[name], "amount": cents} for name, cents in shares.items()],
    }


def loan(
    lender: str,
    borrower: str,
    *,
    amount: int = 5000,
    recorded_by: str | None = None,
    own_account: dict[str, object] | None = None,
    group_name: str = "Flat 3B",
    note: str | None = None,
) -> dict[str, object]:
    """Build a Loan in a Group, as one of its two Members sees it.

    The lender recorded it, unless `recorded_by` names another Member. `account()` makes the
    Account of the one who sees it, which is Untracked money without one.
    """
    fields = _between(lender, borrower, amount, recorded_by, own_account, group_name, note)
    return fields | {
        "kind": "loan",
        "lender": _flat_member(lender),
        "borrower": _flat_member(borrower),
    }


def settlement(
    payer: str,
    payee: str,
    *,
    amount: int = 5000,
    balance: str = "shared",
    recorded_by: str | None = None,
    own_account: dict[str, object] | None = None,
    group_name: str = "Flat 3B",
    note: str | None = None,
) -> dict[str, object]:
    """Build a Settlement in a Group, as one of its two Members sees it.

    The payer recorded it, unless `recorded_by` names another Member. `own_account` works as in
    `loan()`.
    """
    fields = _between(payer, payee, amount, recorded_by, own_account, group_name, note)
    return fields | {
        "kind": "settlement",
        "payer": _flat_member(payer),
        "payee": _flat_member(payee),
        "balance": balance,
    }


def _between(
    giver: str,
    receiver: str,
    amount: int,
    recorded_by: str | None,
    own_account: dict[str, object] | None,
    group_name: str,
    note: str | None,
) -> dict[str, object]:
    """Build the fields that a Loan and a Settlement share."""
    return _first_revision(amount, SENT_AT, note) | {
        "group": {"id": FLAT_GROUP_ID, "name": group_name},
        "recorded_by": _flat_member(recorded_by or giver),
        "my_account": _side(own_account or untracked_money(0)),
    }


def _flat_member(name: str) -> dict[str, object]:
    return {"id": flat_member_id(name), "name": name}


def flat_member_id(name: str) -> str:
    """Give the id of a Member of `flat_group()`. Anyone but the three Users is a placeholder."""
    users = {
        "Ana": ANAS_FLAT_MEMBER_ID,
        "Ben": BENS_FLAT_MEMBER_ID,
        "Cara": CARAS_FLAT_MEMBER_ID,
    }
    return users.get(name) or placeholder_id(name)


def _first_revision(amount: int, happened_at: str, note: str | None) -> dict[str, object]:
    """Build the fields that a Transaction of every kind has.

    The backend gives it the date that `happened_at` has in the time zone of the sender.
    """
    moment = datetime.fromisoformat(happened_at)
    return {
        "id": "01890a5d-ac96-774b-bcce-b302099a805d",
        "revision": 1,
        "recorded_at": happened_at,
        "happened_at": happened_at,
        "happened_on": moment.astimezone(ZoneInfo(TIME_ZONE)).date().isoformat(),
        "amount": amount,
        "note": note,
        "can_change": True,
        "deleted_at": None,
    }


def transfer(
    giver: dict[str, object],
    receiver: dict[str, object],
    *,
    amount: int = 5000,
    happened_at: str = SENT_AT,
    note: str | None = None,
) -> dict[str, object]:
    """Build a Transfer at revision 1. `account()` makes the two Accounts."""
    side = _side(giver)
    return _first_revision(amount, happened_at, note) | {
        "kind": "transfer",
        "recorded_by": None,
        "my_account": side,
        "from_account": side,
        "to_account": _side(receiver),
    }


def _side(item: dict[str, object]) -> dict[str, object]:
    """Show an Account the way a Transaction does. `account()` makes the item."""
    return {
        "id": item["id"],
        "name": item["name"],
        "is_untracked": item["is_untracked"],
        "is_closed": item["closed_at"] is not None,
    }


def created_transaction(item: dict[str, object]) -> httpx.Response:
    """Build the answer to `createTransaction`. A builder such as `income()` makes the item."""
    response = answer(201, item)
    response.headers["ETag"] = '"1"'
    return response


def read_transaction(item: dict[str, object]) -> httpx.Response:
    """Build the answer to `getTransaction`. A builder such as `income()` makes the item."""
    response = answer(200, item)
    response.headers["ETag"] = f'"{item["revision"]}"'
    return response


def group(
    name: str,
    *,
    placeholders: Sequence[str] = (),
    chat_title: str | None = None,
    chat_id: str = CHAT_ID,
    group_id: str = FLAT_GROUP_ID,
) -> dict[str, object]:
    """Build a Group of Ben, who is its Group owner, and Ana, as `getGroup` answers it."""
    return {
        "id": group_id,
        "name": name,
        "is_personal": False,
        "owner_member_id": BENS_FLAT_MEMBER_ID,
        "members": [
            {"id": ANAS_FLAT_MEMBER_ID, "name": "Ana", "is_placeholder": False},
            {"id": BENS_FLAT_MEMBER_ID, "name": "Ben", "is_placeholder": False},
            *(
                {"id": placeholder_id(member), "name": member, "is_placeholder": True}
                for member in placeholders
            ),
        ],
        "chat": {"chat_id": chat_id, "title": chat_title} if chat_title else None,
    }


def group_member(member_id: str, name: str, *, is_placeholder: bool = False) -> dict[str, object]:
    """Build a Member as `addPlaceholderMember` and `renameMember` answer it."""
    return {"id": member_id, "name": name, "is_placeholder": is_placeholder}


def balance_line(
    debtor: str,
    creditor: str,
    amount: int,
    *,
    kind: str = "shared",
    in_group: dict[str, object] | None = None,
) -> dict[str, object]:
    """Build a line of what one Member of Flat 3B owes another, by their names.

    Only a line of `getMyBalances` has a Group. `FLAT_GROUP` is one.
    """
    owed_by, owed_to = ({"id": flat_member_id(name), "name": name} for name in (debtor, creditor))
    line = {"kind": kind, "debtor": owed_by, "creditor": owed_to, "amount": amount}
    if in_group is None:
        return line
    return line | {"group": {"id": in_group["id"], "name": in_group["name"]}}


def balances(*lines: dict[str, object]) -> httpx.Response:
    """Build the answer to `getGroupBalances` or `getMyBalances`. `balance_line()` makes a line."""
    return answer(200, {"lines": lines})


def new_group(name: str) -> dict[str, object]:
    """Build a Group that Ana just made. She is its Group owner and its only Member."""
    ana = {"id": ANAS_FLAT_MEMBER_ID, "name": "Ana", "is_placeholder": False}
    return group(name) | {"owner_member_id": ANAS_FLAT_MEMBER_ID, "members": [ana]}


def created_group(item: dict[str, object], *, name_from_fallback: bool = False) -> httpx.Response:
    """Build the answer to `createGroup`. `new_group()` makes the item."""
    return answer(201, item | {"name_from_fallback": name_from_fallback})


def chat_link(
    group_name: str, group_id: str = FLAT_GROUP_ID, *, chat_id: str = CHAT_ID
) -> httpx.Response:
    """Build the answer to `getChat` for a chat that is linked to this Group."""
    return answer(200, {"chat_id": chat_id, "group": {"id": group_id, "name": group_name}})


def invite_code(code: str) -> httpx.Response:
    """Build the answer to `getInviteCode`."""
    return answer(200, {"code": code})


def link_code(code: str) -> httpx.Response:
    """Build the answer to `createChatLinkCode`."""
    return answer(201, {"code": code, "expires_at": "2025-11-24T17:00:00Z"})


def linked_chat(group_name: str) -> httpx.Response:
    """Build the answer to `linkChat` for a chat that now records for this Group."""
    return answer(201, chat_link(group_name).json())


def member_joined(
    member_name: str = "Ben",
    group_name: str = "Flat 3B",
    *,
    user: str | None = None,
    chat: str | None = None,
) -> dict[str, object]:
    """Build a `member_joined` Notification. It goes to a User or to a chat, by its Telegram id."""
    return notification(
        "member_joined",
        {
            "group": {"id": FLAT_GROUP_ID, "name": group_name},
            "member": {"id": BENS_FLAT_MEMBER_ID, "name": member_name},
        },
        user=user,
        chat=chat,
    )


def group_renamed(
    old_name: str, new_name: str, *, user: str | None = None, chat: str | None = None
) -> dict[str, object]:
    """Build a `group_renamed` Notification of a rename by Ana, as `member_joined()` does."""
    return notification(
        "group_renamed",
        {
            "group": {"id": FLAT_GROUP_ID, "name": new_name},
            "old_name": old_name,
            "new_name": new_name,
            "renamed_by": {"id": ANAS_FLAT_MEMBER_ID, "name": "Ana"},
        },
        user=user,
        chat=chat,
    )


def chat_linked(
    member_name: str, group_name: str, *, chat_title: str = "Flat 3B", chat: str
) -> dict[str, object]:
    """Build a `chat_linked` Notification, which goes to the chat that was linked."""
    return notification(
        "chat_linked",
        {
            "group": {"id": FLAT_GROUP_ID, "name": group_name},
            "chat_title": chat_title,
            "linked_by": {"id": ANAS_FLAT_MEMBER_ID, "name": member_name},
        },
        chat=chat,
    )


def chat_unlinked(
    group_name: str,
    *,
    chat_title: str = "Flat 3B",
    unlinked_by: str | None,
    reason: str | None = None,
    user: str | None = None,
    chat: str | None = None,
) -> dict[str, object]:
    """Build a `chat_unlinked` Notification. `unlinked_by` is the name of a Member."""
    member = {"id": ANAS_FLAT_MEMBER_ID, "name": unlinked_by}
    return notification(
        "chat_unlinked",
        {
            "group": {"id": FLAT_GROUP_ID, "name": group_name},
            "chat_title": chat_title,
            "unlinked_by": member if unlinked_by is not None else None,
            "reason": reason,
        },
        user=user,
        chat=chat,
    )


def transaction_recorded(
    item: dict[str, object], *, my_share: int | None, user: str
) -> dict[str, object]:
    """Build a `transaction_recorded` Notification. `shared_expense()` makes the Transaction."""
    return notification(
        "transaction_recorded", {"transaction": item, "my_share": my_share}, user=user
    )


def untracked_money_added(
    item: dict[str, object], *, direction: str = "paid", my_share: int | None, user: str
) -> dict[str, object]:
    """Build an `untracked_money_added` Notification about all the money of a Transaction."""
    return notification(
        "untracked_money_added",
        {
            "transaction": item,
            "amount": item["amount"],
            "direction": direction,
            "my_share": my_share,
        },
        user=user,
    )


def transaction_edited(
    previous: dict[str, object], current: dict[str, object], *, edited_by: str, user: str
) -> dict[str, object]:
    """Build a `transaction_edited` Notification. `current` becomes revision 2."""
    return notification(
        "transaction_edited",
        {
            "previous": previous,
            "current": current | {"revision": 2},
            "edited_by": _flat_member(edited_by),
        },
        user=user,
    )


def transaction_deleted(
    item: dict[str, object], *, deleted_by: str, user: str
) -> dict[str, object]:
    """Build a `transaction_deleted` Notification about a Transaction that isn't deleted yet."""
    return notification(
        "transaction_deleted",
        {
            "transaction": item | {"deleted_at": SENT_AT},
            "deleted_by": _flat_member(deleted_by),
        },
        user=user,
    )


def notification(
    type_name: str, data: dict[str, object], *, user: str | None = None, chat: str | None = None
) -> dict[str, object]:
    """Build a Notification of any type, also one that the contract doesn't have."""
    assert (user is None) != (chat is None)
    recipient = (
        {"kind": "user", "user_id": str(uuid5(NAMESPACE_OID, user)), "external_id": user}
        if user is not None
        else {"kind": "group", "group_id": FLAT_GROUP_ID, "external_chat_id": chat}
    )
    return {
        "id": str(uuid4()),
        "type": type_name,
        "recipient": recipient,
        "created_at": SENT_AT,
        "data": data,
    }


def leased(*items: dict[str, object]) -> httpx.Response:
    """Build the answer to `leaseNotifications`. `member_joined()` makes an item."""
    return answer(200, items)


def lease_renewal(*, renewed: Sequence[str], lost: Sequence[str]) -> httpx.Response:
    """Build the answer to `renewNotificationLeases`, with the ids of the Notifications."""
    return answer(200, {"renewed": renewed, "lost": lost})


def problem(
    status: int,
    code: str,
    field_codes: dict[str, str] | None = None,
    *,
    current_version: int | None = None,
    current_revision: int | None = None,
    limit: str | None = None,
    detail: str | None = None,
) -> httpx.Response:
    """Build a Problem Details response. `field_codes` has the code of each field that failed."""
    body: dict[str, object] = {"status": status, "code": code}
    if detail is not None:
        body["detail"] = detail
    if current_version is not None:
        body["current_version"] = current_version
    if current_revision is not None:
        body["current_revision"] = current_revision
    if limit is not None:
        body["limit"] = limit
    if field_codes:
        body["errors"] = [{"field": name, "code": why} for name, why in field_codes.items()]
    return httpx.Response(
        status,
        headers={"Kitty-API-Version": "1.3.0", "Content-Type": "application/problem+json"},
        json=body,
    )


def joined(group_name: str, member_name: str, *, warnings: Sequence[str] = ()) -> httpx.Response:
    """Build the answer to `joinGroup`, for a sender who gets this name in this Group."""
    return answer(
        201,
        {
            "group": {"id": FLAT_GROUP_ID, "name": group_name},
            "member": {"id": BENS_FLAT_MEMBER_ID, "name": member_name},
            "claimed": False,
            "warnings": list(warnings),
        },
    )


type Refusal = BackendError | NoticeNotAccepted | ActorNotRegistered


class Write(NamedTuple):
    """A request that changes something, as a handler asked for it."""

    # `None` if the operation has no body.
    body: dict[str, object] | None
    idempotency_key: str
    # The id in the path, if the request names an Account there.
    account_id: str | None = None
    # The same for a Group.
    group_id: str | None = None
    # The same for a Member.
    member_id: str | None = None
    # The same for a chat.
    chat_id: str | None = None
    # For a Transaction in the path: its id, the revision of `If-Match`, and the User who asked.
    transaction_id: str | None = None
    revision: int | None = None
    actor_id: str | None = None
    # A Channel call names no actor.
    is_channel_call: bool = False


class FakeBackend:
    """A backend where the sender is a User, until the test says otherwise."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.writes: list[Write] = []
        # The id and the result of each ack, in the order they came.
        self.acks: list[tuple[str, str]] = []
        # The clock of the leases. Without a test that moves one, no lease runs out.
        self.clock: Callable[[], float] = lambda: 0.0
        # What isn't acked, the oldest first, and when each lease ends.
        self._outbox: list[LeasedNotification] = []
        self._lease_ends: dict[UUID, float] = {}
        # Whose lease another process has. A pull that hands one out takes it from here.
        self._taken: set[UUID] = set()
        self._pull_errors: list[Exception] = []
        self._renewal_errors: list[Exception] = []
        self._drops_next_renewal_answer = False
        self._holds_next_renewal = False
        self._delays_next_renewal = False
        self._answers_held_renewal = asyncio.Event()
        # The body and the answer for each `Idempotency-Key` of a renewal.
        self._renewals: dict[str, tuple[dict[str, object], LeaseRenewal]] = {}
        self._ack_errors: list[Exception] = []
        self._refused_ack: object = None
        self._holds_next_ack = False
        self._answers_pulls = asyncio.Event()
        self._answers_pulls.set()
        self._sign_up_error: Refusal | None = None
        self._acceptance_error: Refusal | None = None
        self._time_zone_error: Refusal | None = None
        self._deletion_error: Refusal | None = None
        self._directory: Directory | Refusal = Directory.model_validate_json(DIRECTORY.content)
        self.answer_accounts(account("Bank", 15000, is_default=True), untracked_money(0))
        self.answer_new_account(account("Cash", 0))
        self.answer_account_update(account("Bank", 15000, is_default=True))
        self.answer_account_close(account("Bank", 0, is_closed=True))
        self.answer_account_reopen(account("Bank", 0))
        self.answer_default_account(account("Bank", 15000, is_default=True))
        self.answer_transaction(income(account("Bank", 0)))
        self._reads: dict[str | None, list[Transaction | Refusal]] = {}
        self._transaction_deletion_error: Refusal | None = None
        self._edited: Transaction | Refusal | None = None
        self._groups: dict[str, Group] = {}
        self._group_error: Refusal | None = None
        self.answer_group_balances()
        self.answer_my_balances()
        self.answer_group_rename(group("Flat 3C"))
        self.answer_new_placeholder("Dad")
        self.answer_member_rename(group_member(ANAS_FLAT_MEMBER_ID, "Ana"))
        self.answer_chat(problem(404, "chat_not_linked"))
        self.answer_new_group(new_group("Flat 3B"))
        self.answer_invite_code("x7Kq_2-mPz")
        self.answer_link_code("Lk7_t-9Zp")
        self._link_error: Refusal | None = None
        self._unlink_error: Refusal | None = None
        self._migration_errors: list[Refusal] = []
        self._answers_migrations = asyncio.Event()
        self._answers_migrations.set()
        self.answer_join("Flat 3B", "Ana")
        self.answer_health(document()["info"]["version"])
        self.answer_privacy_notice(1, "# Privacy")

    def answer_health(self, api_version: str, *, ok: bool = True) -> None:
        check_response(
            "getHealth",
            httpx.Response(200 if ok else 503, headers={"Kitty-API-Version": api_version}),
        )
        self._health: Health | BackendError = Health(ok, ApiVersion.parse(api_version))

    def answer_privacy_notice(self, version: int, markdown: str) -> None:
        response = answer(200, {"version": version, "markdown": markdown})
        check_response("getPrivacyNotice", response)
        self._privacy_notice: PrivacyNotice | BackendError = PrivacyNotice.model_validate_json(
            response.content
        )

    def answer_accounts(self, *listed: dict[str, object]) -> None:
        response = accounts(*listed)
        check_response("listAccounts", response)
        self._accounts: list[Account] | Refusal = TypeAdapter(list[Account]).validate_json(
            response.content
        )

    def refuse_accounts(self, response: httpx.Response) -> None:
        check_response("listAccounts", response)
        self._accounts = failure(response)

    def answer_new_account(self, item: dict[str, object]) -> None:
        response = created_account(item)
        check_response("createAccount", response)
        self._new_account: Account | Refusal = Account.model_validate_json(response.content)

    def refuse_new_account(self, response: httpx.Response) -> None:
        check_response("createAccount", response)
        self._new_account = failure(response)

    def answer_account_update(self, item: dict[str, object]) -> None:
        response = updated_account(item)
        check_response("updateAccount", response)
        self._updated_account: Account | Refusal = Account.model_validate_json(response.content)

    def refuse_account_update(self, response: httpx.Response) -> None:
        check_response("updateAccount", response)
        self._updated_account = failure(response)

    def answer_account_close(self, item: dict[str, object]) -> None:
        response = updated_account(item)
        check_response("closeAccount", response)
        self._closed_account: Account | Refusal = Account.model_validate_json(response.content)

    def refuse_account_close(self, response: httpx.Response) -> None:
        check_response("closeAccount", response)
        self._closed_account = failure(response)

    def answer_account_reopen(self, item: dict[str, object]) -> None:
        response = updated_account(item)
        check_response("reopenAccount", response)
        self._reopened_account: Account | Refusal = Account.model_validate_json(response.content)

    def refuse_account_reopen(self, response: httpx.Response) -> None:
        check_response("reopenAccount", response)
        self._reopened_account = failure(response)

    def refuse_account_deletion(self, response: httpx.Response) -> None:
        check_response("deleteAccount", response)
        self._deletion_error = failure(response)

    def answer_default_account(self, item: dict[str, object]) -> None:
        response = updated_account(item)
        check_response("setDefaultAccount", response)
        self._default_account: Account | Refusal = Account.model_validate_json(response.content)

    def refuse_default_account(self, response: httpx.Response) -> None:
        check_response("setDefaultAccount", response)
        self._default_account = failure(response)

    def answer_transaction(self, item: dict[str, object]) -> None:
        response = created_transaction(item)
        check_response("createTransaction", response)
        self._transaction: Transaction | Refusal = Transaction.model_validate_json(response.content)

    def refuse_transaction(self, response: httpx.Response) -> None:
        check_response("createTransaction", response)
        self._transaction = failure(response)

    def break_transaction(self, response: httpx.Response) -> None:
        """Answer `createTransaction` with a server error. The contract declares none for it."""
        assert response.status_code >= 500
        self._transaction = failure(response)

    def answer_read(self, *responses: httpx.Response, user: str | None = None) -> None:
        """Answer `getTransaction` with each of these in turn, and with the last one from then on.

        `read_transaction()` makes one. With `user`, a Telegram id, they are for that User alone.
        """
        for response in responses:
            check_response("getTransaction", response)
        self._reads[user] = [
            Transaction.model_validate_json(response.content)
            if response.is_success
            else failure(response)
            for response in responses
        ]

    def answer_edit(self, item: dict[str, object]) -> None:
        """Answer `replaceTransaction` with this new revision."""
        response = read_transaction(item)
        check_response("replaceTransaction", response)
        self._edited = Transaction.model_validate_json(response.content)

    def refuse_edit(self, response: httpx.Response) -> None:
        check_response("replaceTransaction", response)
        self._edited = failure(response)

    def lose_edit_answer(self) -> None:
        """Let the answer to `replaceTransaction` never arrive."""
        self._edited = BackendError("the backend didn't answer")

    def refuse_transaction_deletion(self, response: httpx.Response) -> None:
        check_response("deleteTransaction", response)
        self._transaction_deletion_error = failure(response)

    def answer_directory(
        self, *listed: dict[str, object], more_groups: Sequence[dict[str, object]] = ()
    ) -> None:
        """Answer `getDirectory`. `directory()` explains the arguments."""
        response = directory(*listed, more_groups=more_groups)
        check_response("getDirectory", response)
        self._directory = Directory.model_validate_json(response.content)

    def answer_group(self, item: dict[str, object]) -> None:
        """Answer `getGroup` for the id of this Group. `group()` makes the item."""
        response = answer(200, item)
        check_response("getGroup", response)
        self._groups[str(item["id"])] = Group.model_validate_json(response.content)

    def refuse_group(self, response: httpx.Response) -> None:
        check_response("getGroup", response)
        self._group_error = failure(response)

    def answer_group_balances(
        self, *lines: dict[str, object], group_id: str = FLAT_GROUP_ID
    ) -> None:
        """Answer `getGroupBalances` for the id of this Group alone.

        `balance_line()` makes a line. Without one, everyone is settled.
        """
        response = balances(*lines)
        check_response("getGroupBalances", response)
        parsed = GroupBalances.model_validate_json(response.content)
        self._group_balances: dict[str, list[BalanceLine]] | Refusal = {group_id: parsed.lines}

    def refuse_group_balances(self, response: httpx.Response) -> None:
        check_response("getGroupBalances", response)
        self._group_balances = failure(response)

    def answer_my_balances(self, *lines: dict[str, object]) -> None:
        """Answer `getMyBalances`. `balance_line()` makes a line, which needs its Group."""
        response = balances(*lines)
        check_response("getMyBalances", response)
        self._my_balances: list[MyBalanceLine] | Refusal = MyBalances.model_validate_json(
            response.content
        ).lines

    def answer_group_rename(self, item: dict[str, object]) -> None:
        """Answer `renameGroup`. `group()` makes the item, with the new name."""
        response = answer(200, item)
        check_response("renameGroup", response)
        self._renamed_group: Group | Refusal = Group.model_validate_json(response.content)

    def refuse_group_rename(self, response: httpx.Response) -> None:
        check_response("renameGroup", response)
        self._renamed_group = failure(response)

    def answer_new_placeholder(self, name: str) -> None:
        """Answer `addPlaceholderMember` with a Placeholder Member of this name."""
        response = answer(201, group_member(placeholder_id(name), name, is_placeholder=True))
        check_response("addPlaceholderMember", response)
        self._new_placeholder: GroupMember | Refusal = GroupMember.model_validate_json(
            response.content
        )

    def refuse_new_placeholder(self, response: httpx.Response) -> None:
        check_response("addPlaceholderMember", response)
        self._new_placeholder = failure(response)

    def answer_member_rename(self, item: dict[str, object]) -> None:
        """Answer `renameMember`. `group_member()` makes the item, with the new name."""
        response = answer(200, item)
        check_response("renameMember", response)
        self._renamed_member: GroupMember | Refusal = GroupMember.model_validate_json(
            response.content
        )

    def refuse_member_rename(self, response: httpx.Response) -> None:
        check_response("renameMember", response)
        self._renamed_member = failure(response)

    def answer_chat(self, *responses: httpx.Response) -> None:
        """Answer `getChat` for the chat `CHAT_ID` with each of these in turn.

        The last one is also the answer to every later call. `chat_link()` makes one.
        """
        for response in responses:
            check_response("getChat", response)
        self._chat_links: list[ChatLink | Refusal] = [
            ChatLink.model_validate_json(response.content)
            if response.is_success
            else failure(response)
            for response in responses
        ]

    def answer_new_group(
        self, item: dict[str, object], *, name_from_fallback: bool = False
    ) -> None:
        response = created_group(item, name_from_fallback=name_from_fallback)
        check_response("createGroup", response)
        self._new_group: CreatedGroup | Refusal = CreatedGroup.model_validate_json(response.content)

    def refuse_new_group(self, response: httpx.Response) -> None:
        check_response("createGroup", response)
        self._new_group = failure(response)

    def answer_invite_code(self, code: str, group_id: str = FLAT_GROUP_ID) -> None:
        """Answer `getInviteCode` for the id of this Group alone."""
        response = invite_code(code)
        check_response("getInviteCode", response)
        parsed = InviteCode.model_validate_json(response.content)
        self._invite_codes: dict[str, SecretStr] | Refusal = {group_id: SecretStr(parsed.code.root)}

    def refuse_invite_code(self, response: httpx.Response) -> None:
        check_response("getInviteCode", response)
        self._invite_codes = failure(response)

    def answer_link_code(self, code: str, group_id: str = FLAT_GROUP_ID) -> None:
        """Answer `createChatLinkCode` for the id of this Group alone."""
        response = link_code(code)
        check_response("createChatLinkCode", response)
        parsed = ExpiringCode.model_validate_json(response.content)
        self._link_codes: dict[str, SecretStr] | Refusal = {group_id: SecretStr(parsed.code.root)}

    def refuse_link_code(self, response: httpx.Response) -> None:
        check_response("createChatLinkCode", response)
        self._link_codes = failure(response)

    def refuse_link(self, response: httpx.Response) -> None:
        check_response("linkChat", response)
        self._link_error = failure(response)

    def refuse_unlink(self, response: httpx.Response) -> None:
        check_response("unlinkChat", response)
        self._unlink_error = failure(response)

    def refuse_migration(self, response: httpx.Response) -> None:
        """Refuse one `migrateChat` with this, and then answer again."""
        check_response("migrateChat", response)
        self.fail_migrations(failure(response))

    def fail_migrations(self, *errors: Refusal) -> None:
        """Fail one `migrateChat` with each of these, and then answer again."""
        self._migration_errors += errors

    def hold_migrations(self) -> None:
        """Leave each `migrateChat` without an answer until `answer_migrations`."""
        self._answers_migrations.clear()

    def answer_migrations(self) -> None:
        self._answers_migrations.set()

    def answer_join(
        self, group_name: str, member_name: str, *, warnings: Sequence[str] = ()
    ) -> None:
        response = joined(group_name, member_name, warnings=warnings)
        check_response("joinGroup", response)
        self._membership: Membership | Refusal = Membership.model_validate_json(response.content)

    def refuse_join(self, response: httpx.Response) -> None:
        check_response("joinGroup", response)
        self._membership = failure(response)

    def queue_notifications(self, *items: dict[str, object], is_in_contract: bool = True) -> None:
        """Put Notifications in the outbox. `member_joined()` makes one.

        One of a type that only a newer backend knows isn't in the contract.
        """
        response = leased(*items)
        if is_in_contract:
            check_response("leaseNotifications", response)
        self._outbox += read_notifications(response)

    def forget_notification(self, item: dict[str, object]) -> None:
        """Take a Notification out of the outbox, as when its User is erased."""
        self._outbox = [waiting for waiting in self._outbox if str(waiting.id.root) != item["id"]]
        self._lease_ends.pop(UUID(str(item["id"])), None)

    @property
    def leased(self) -> int:
        """How many Notifications are under a lease now."""
        return sum(end > self.clock() for end in self._lease_ends.values())

    def fail_pulls(self, *errors: Exception) -> None:
        """Fail one pull with each of these, and then answer again."""
        self._pull_errors += errors

    def take_lease(self, item: dict[str, object]) -> None:
        """Lease a Notification to another process, so the bot has lost it."""
        id_ = UUID(str(item["id"]))
        self._taken.add(id_)
        self._lease_ends[id_] = self.clock() + LEASE_SECONDS

    def lease_to_second_puller(self, item: dict[str, object]) -> None:
        """Lease a Notification to another process that pulls, after the lease of the bot ran out.

        The backend doesn't know who has a lease, so a renewal from the bot renews this one too.
        """
        id_ = UUID(str(item["id"]))
        assert self._lease_ends[id_] <= self.clock()
        self._lease_ends[id_] = self.clock() + LEASE_SECONDS

    def fail_renewals(self, *errors: Exception) -> None:
        """Fail one renewal with each of these, and then answer again."""
        self._renewal_errors += errors

    def drop_next_renewal_answer(self) -> None:
        """Renew the leases of the next renewal, but lose the answer on its way."""
        self._drops_next_renewal_answer = True

    def hold_next_renewal(self) -> None:
        """Renew the leases of the next renewal, but don't answer it until `answer_held_renewal`."""
        self._holds_next_renewal = True

    def delay_next_renewal(self) -> None:
        """Keep the next renewal on its way to the backend until `answer_held_renewal`."""
        self._delays_next_renewal = True

    def answer_held_renewal(self) -> None:
        self._answers_held_renewal.set()

    def fail_acks(self, *errors: Exception) -> None:
        """Fail one ack call with each of these, and then answer again."""
        self._ack_errors += errors

    def refuse_acks_of(self, item: dict[str, object]) -> None:
        """Refuse every ack call that has the ack of this Notification."""
        self._refused_ack = item["id"]

    def answer_acks(self) -> None:
        """Take the acks again after `fail_acks`."""
        self._ack_errors.clear()

    def hold_next_ack(self) -> None:
        """Leave the next ack call without an answer, and then answer again."""
        self._holds_next_ack = True

    def hold_pulls(self) -> None:
        """Leave every pull from now on without an answer."""
        self._answers_pulls.clear()

    def refuse_sign_up(self, response: httpx.Response) -> None:
        check_response("createUser", response)
        self._sign_up_error = failure(response)

    def refuse_notice_acceptance(self, response: httpx.Response) -> None:
        check_response("acceptNotice", response)
        self._acceptance_error = failure(response)

    def refuse_directory(self, response: httpx.Response) -> None:
        check_response("getDirectory", response)
        self._directory = failure(response)

    def break_directory(self) -> None:
        """Let the answer to `getDirectory` never arrive."""
        self._directory = BackendError("the backend didn't answer")

    def refuse_time_zone(self, response: httpx.Response) -> None:
        check_response("setTimeZone", response)
        self._time_zone_error = failure(response)

    def stop_answering(self) -> None:
        no_answer = BackendError("the backend didn't answer")
        self._health = self._privacy_notice = self._directory = self._accounts = no_answer
        self._new_account = self._updated_account = no_answer
        self._closed_account = self._reopened_account = no_answer
        self._default_account = self._transaction = no_answer
        self._reads = {None: [no_answer]}
        self._transaction_deletion_error = self._edited = no_answer
        self._sign_up_error = self._acceptance_error = self._time_zone_error = no_answer
        self._deletion_error = self._membership = no_answer
        self._new_group = self._group_error = self._invite_codes = no_answer
        self._renamed_group = no_answer
        self._group_balances = self._my_balances = no_answer
        self._new_placeholder = self._renamed_member = no_answer
        self._link_codes = self._link_error = self._unlink_error = no_answer
        self._migration_errors = [no_answer] * 1000
        self._chat_links = [no_answer]
        self._pull_errors = [no_answer] * 1000
        self._renewal_errors = [no_answer] * 1000
        self._ack_errors = [no_answer] * 1000

    async def get_health(self) -> Health:
        self.calls.append("getHealth")
        if isinstance(self._health, BackendError):
            raise self._health
        return self._health

    async def get_privacy_notice(self) -> PrivacyNotice:
        self.calls.append("getPrivacyNotice")
        if isinstance(self._privacy_notice, BackendError):
            raise self._privacy_notice
        return self._privacy_notice

    async def create_user(
        self, actor: Actor, *, notice_version: int, first_name: str, idempotency_key: str
    ) -> None:
        self.calls.append("createUser")
        body: dict[str, object] = {"notice_version": notice_version, "first_name": first_name}
        self.writes.append(Write(body, idempotency_key))
        if self._sign_up_error is not None:
            raise self._sign_up_error

    async def accept_notice(
        self, actor: Actor, *, notice_version: int, idempotency_key: str
    ) -> None:
        self.calls.append("acceptNotice")
        self.writes.append(Write({"version": notice_version}, idempotency_key))
        if self._acceptance_error is not None:
            raise self._acceptance_error

    async def get_directory(self, actor: Actor) -> Directory:
        self.calls.append("getDirectory")
        if isinstance(self._directory, Exception):
            raise self._directory
        return self._directory

    async def set_time_zone(self, actor: Actor, *, time_zone: str, idempotency_key: str) -> None:
        self.calls.append("setTimeZone")
        self.writes.append(Write({"time_zone": time_zone}, idempotency_key))
        if self._time_zone_error is not None:
            raise self._time_zone_error

    async def list_accounts(self, actor: Actor) -> list[Account]:
        self.calls.append("listAccounts")
        if isinstance(self._accounts, Exception):
            raise self._accounts
        return self._accounts

    async def create_account(
        self, actor: Actor, *, name: str, opening_balance: int, idempotency_key: str
    ) -> Account:
        self.calls.append("createAccount")
        self.writes.append(
            Write({"name": name, "opening_balance": opening_balance}, idempotency_key)
        )
        if isinstance(self._new_account, Exception):
            raise self._new_account
        return self._new_account

    async def update_account(
        self,
        actor: Actor,
        account_id: Id,
        *,
        name: str | None = None,
        opening_balance: int | None = None,
        idempotency_key: str,
    ) -> Account:
        self.calls.append("updateAccount")
        changes = {"name": name, "opening_balance": opening_balance}
        body: dict[str, object] = {
            field: value for field, value in changes.items() if value is not None
        }
        self.writes.append(Write(body, idempotency_key, str(account_id.root)))
        if isinstance(self._updated_account, Exception):
            raise self._updated_account
        return self._updated_account

    async def close_account(self, actor: Actor, account_id: Id, *, idempotency_key: str) -> Account:
        self.calls.append("closeAccount")
        self.writes.append(Write(None, idempotency_key, str(account_id.root)))
        if isinstance(self._closed_account, Exception):
            raise self._closed_account
        return self._closed_account

    async def reopen_account(
        self, actor: Actor, account_id: Id, *, idempotency_key: str
    ) -> Account:
        self.calls.append("reopenAccount")
        self.writes.append(Write(None, idempotency_key, str(account_id.root)))
        if isinstance(self._reopened_account, Exception):
            raise self._reopened_account
        return self._reopened_account

    async def delete_account(self, actor: Actor, account_id: Id, *, idempotency_key: str) -> None:
        self.calls.append("deleteAccount")
        self.writes.append(Write(None, idempotency_key, str(account_id.root)))
        if self._deletion_error is not None:
            raise self._deletion_error

    async def set_default_account(
        self, actor: Actor, account_id: Id, *, idempotency_key: str
    ) -> Account:
        self.calls.append("setDefaultAccount")
        self.writes.append(Write({"account_id": str(account_id.root)}, idempotency_key))
        if isinstance(self._default_account, Exception):
            raise self._default_account
        return self._default_account

    async def create_transaction(
        self, actor: Actor, request: TransactionRequest, *, idempotency_key: str
    ) -> Transaction:
        self.calls.append("createTransaction")
        body = request.model_dump(mode="json", exclude_none=True)
        self.writes.append(Write(body, idempotency_key))
        if isinstance(self._transaction, Exception):
            raise self._transaction
        return self._transaction

    async def get_transaction(self, actor: Actor, transaction_id: Id) -> Transaction:
        self.calls.append("getTransaction")
        reads = self._reads.get(actor.channel_user_id) or self._reads[None]
        read = reads[0] if len(reads) == 1 else reads.pop(0)
        if isinstance(read, Exception):
            raise read
        assert read.root.id == transaction_id
        return read

    async def replace_transaction(
        self,
        actor: Actor,
        transaction_id: Id,
        request: TransactionRequest,
        *,
        revision: int,
        idempotency_key: str,
    ) -> Transaction:
        self.calls.append("replaceTransaction")
        self.writes.append(
            Write(
                request.model_dump(mode="json", exclude_none=True),
                idempotency_key,
                transaction_id=str(transaction_id.root),
                revision=revision,
                actor_id=actor.channel_user_id,
            )
        )
        if self._edited is None:
            raise AssertionError("The test sets no answer for replaceTransaction")
        if isinstance(self._edited, Exception):
            raise self._edited
        return self._edited

    async def delete_transaction(
        self, actor: Actor, transaction_id: Id, *, revision: int, idempotency_key: str
    ) -> None:
        self.calls.append("deleteTransaction")
        self.writes.append(
            Write(
                None,
                idempotency_key,
                transaction_id=str(transaction_id.root),
                revision=revision,
                actor_id=actor.channel_user_id,
            )
        )
        if self._transaction_deletion_error is not None:
            raise self._transaction_deletion_error

    async def get_chat(self, actor: Actor, chat_id: str) -> ChatLink:
        self.calls.append("getChat")
        assert chat_id == CHAT_ID
        link = self._chat_links[0] if len(self._chat_links) == 1 else self._chat_links.pop(0)
        if isinstance(link, Exception):
            raise link
        return link

    async def link_chat(
        self,
        actor: Actor,
        *,
        link_code: SecretStr,
        chat_id: str,
        title: str,
        idempotency_key: str,
    ) -> None:
        self.calls.append("linkChat")
        body: dict[str, object] = {
            "link_code": link_code.get_secret_value(),
            "chat_id": chat_id,
            "title": title,
        }
        self.writes.append(Write(body, idempotency_key))
        if self._link_error is not None:
            raise self._link_error

    async def unlink_chat(self, actor: Actor | None, chat_id: str, *, idempotency_key: str) -> None:
        self.calls.append("unlinkChat")
        self.writes.append(
            Write(None, idempotency_key, chat_id=chat_id, is_channel_call=actor is None)
        )
        if self._unlink_error is not None:
            raise self._unlink_error

    async def migrate_chat(self, chat_id: str, *, new_chat_id: str, idempotency_key: str) -> None:
        self.calls.append("migrateChat")
        body: dict[str, object] = {"new_chat_id": new_chat_id}
        self.writes.append(Write(body, idempotency_key, chat_id=chat_id, is_channel_call=True))
        if self._migration_errors:
            raise self._migration_errors.pop(0)
        # The backend moves each Notification that isn't acked too, leased or not.
        self._outbox = [
            replace(item, chat_id=new_chat_id) if item.chat_id == chat_id else item
            for item in self._outbox
        ]
        await self._answers_migrations.wait()

    async def create_group(
        self, actor: Actor, request: CreateGroupRequest, *, idempotency_key: str
    ) -> CreatedGroup:
        self.calls.append("createGroup")
        self.writes.append(Write(request.model_dump(mode="json"), idempotency_key))
        if isinstance(self._new_group, Exception):
            raise self._new_group
        return self._new_group

    async def get_group(self, actor: Actor, group_id: Id) -> Group:
        self.calls.append("getGroup")
        if self._group_error is not None:
            raise self._group_error
        if str(group_id.root) not in self._groups:
            raise failure(problem(404, "not_found"))
        return self._groups[str(group_id.root)]

    async def get_group_balances(self, actor: Actor, group_id: Id) -> list[BalanceLine]:
        self.calls.append("getGroupBalances")
        if isinstance(self._group_balances, Exception):
            raise self._group_balances
        if str(group_id.root) not in self._group_balances:
            raise failure(problem(404, "not_found"))
        return self._group_balances[str(group_id.root)]

    async def get_my_balances(self, actor: Actor) -> list[MyBalanceLine]:
        self.calls.append("getMyBalances")
        if isinstance(self._my_balances, Exception):
            raise self._my_balances
        return self._my_balances

    async def rename_group(
        self, actor: Actor, group_id: Id, *, name: str, idempotency_key: str
    ) -> Group:
        self.calls.append("renameGroup")
        self.writes.append(Write({"name": name}, idempotency_key, group_id=str(group_id.root)))
        if isinstance(self._renamed_group, Exception):
            raise self._renamed_group
        return self._renamed_group

    async def add_placeholder_member(
        self, actor: Actor, group_id: Id, *, name: str, idempotency_key: str
    ) -> GroupMember:
        self.calls.append("addPlaceholderMember")
        self.writes.append(Write({"name": name}, idempotency_key, group_id=str(group_id.root)))
        if isinstance(self._new_placeholder, Exception):
            raise self._new_placeholder
        return self._new_placeholder

    async def rename_member(
        self, actor: Actor, group_id: Id, member_id: Id, *, name: str, idempotency_key: str
    ) -> GroupMember:
        self.calls.append("renameMember")
        self.writes.append(
            Write(
                {"name": name},
                idempotency_key,
                group_id=str(group_id.root),
                member_id=str(member_id.root),
            )
        )
        if isinstance(self._renamed_member, Exception):
            raise self._renamed_member
        return self._renamed_member

    async def get_invite_code(self, actor: Actor, group_id: Id) -> SecretStr:
        self.calls.append("getInviteCode")
        if isinstance(self._invite_codes, Exception):
            raise self._invite_codes
        if str(group_id.root) not in self._invite_codes:
            raise failure(problem(404, "not_found"))
        return self._invite_codes[str(group_id.root)]

    async def create_chat_link_code(
        self, actor: Actor, group_id: Id, *, idempotency_key: str
    ) -> SecretStr:
        self.calls.append("createChatLinkCode")
        self.writes.append(Write(None, idempotency_key, group_id=str(group_id.root)))
        if isinstance(self._link_codes, Exception):
            raise self._link_codes
        if str(group_id.root) not in self._link_codes:
            raise failure(problem(404, "not_found"))
        return self._link_codes[str(group_id.root)]

    async def join_group(
        self,
        actor: Actor,
        *,
        invite_code: SecretStr,
        first_name: str,
        last_initial: str | None,
        idempotency_key: str,
    ) -> Membership:
        self.calls.append("joinGroup")
        body: dict[str, object] = {
            "invite_code": invite_code.get_secret_value(),
            "first_name": first_name,
            "last_initial": last_initial,
        }
        self.writes.append(Write(body, idempotency_key))
        if isinstance(self._membership, Exception):
            raise self._membership
        return self._membership

    async def lease_notifications(self, *, limit: int) -> list[LeasedNotification]:
        self.calls.append("leaseNotifications")
        await self._answers_pulls.wait()
        if self._pull_errors:
            raise self._pull_errors.pop(0)
        now = self.clock()
        due = [item for item in self._outbox if self._lease_ends.get(item.id.root, now) <= now]
        self._lease_ends |= {item.id.root: now + LEASE_SECONDS for item in due[:limit]}
        self._taken -= {item.id.root for item in due[:limit]}
        return due[:limit]

    async def renew_leases(self, ids: Sequence[Id], *, idempotency_key: str) -> LeaseRenewal:
        self.calls.append("renewNotificationLeases")
        body: dict[str, object] = {"ids": [str(id_.root) for id_ in ids]}
        self.writes.append(Write(body, idempotency_key))
        if self._renewal_errors:
            raise self._renewal_errors.pop(0)
        if self._delays_next_renewal:
            self._delays_next_renewal = False
            await self._answers_held_renewal.wait()
        if idempotency_key not in self._renewals:
            self._renewals[idempotency_key] = (body, self._renew([id_.root for id_ in ids]))
        first_body, renewal = self._renewals[idempotency_key]
        if body != first_body:
            raise failure(problem(422, "idempotency_key_reused"))
        if self._holds_next_renewal:
            self._holds_next_renewal = False
            await self._answers_held_renewal.wait()
        if self._drops_next_renewal_answer:
            self._drops_next_renewal_answer = False
            raise BackendError("the backend gave no readable answer")
        return renewal

    def _renew(self, ids: Sequence[UUID]) -> LeaseRenewal:
        now = self.clock()
        waiting = {item.id.root for item in self._outbox} - self._taken
        renewed = [id_ for id_ in ids if id_ in waiting and self._lease_ends.get(id_, now) > now]
        self._lease_ends |= dict.fromkeys(renewed, now + LEASE_SECONDS)
        response = lease_renewal(
            renewed=[str(id_) for id_ in renewed],
            lost=[str(id_) for id_ in ids if id_ not in renewed],
        )
        check_response("renewNotificationLeases", response)
        return LeaseRenewal.model_validate_json(response.content)

    async def ack_notifications(self, acks: Sequence[Ack]) -> None:
        self.calls.append("ackNotifications")
        if self._holds_next_ack:
            self._holds_next_ack = False
            await asyncio.Event().wait()
        if self._ack_errors:
            raise self._ack_errors.pop(0)
        if self._refused_ack in {str(ack.id.root) for ack in acks}:
            raise BackendError("the backend answered 400")
        self.acks += [(str(ack.id.root), ack.result.value) for ack in acks]
        acked = {ack.id.root for ack in acks}
        self._outbox = [item for item in self._outbox if item.id.root not in acked]
        for done in acked:
            self._lease_ends.pop(done, None)
