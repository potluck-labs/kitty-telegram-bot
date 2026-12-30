"""What the buttons under a receipt hold, and how the bot reads it back."""

from uuid import UUID

import pytest

from kitty_bot.channel_api.models import Id
from kitty_bot.transaction_buttons import (
    AccountButton,
    ButtonAction,
    TransactionButton,
    read_short_id,
    write_short_id,
)

TRANSACTION_ID = Id(UUID("01890a5d-ac96-774b-bcce-b302099a805d"))
ACCOUNT_ID = Id(UUID("ffffffff-ffff-ffff-ffff-ffffffffffff"))
SHORT_ACCOUNT_ID = "_" * 21 + "w"
SHORT_ID = "AYkKXayWd0u8zrMCCZqAXQ"
# The largest number of a 64-bit column. The contract sets no limit.
LONGEST_REVISION = 9_223_372_036_854_775_807


@pytest.mark.parametrize(
    ("full", "short"),
    [
        pytest.param(str(TRANSACTION_ID.root), SHORT_ID, id="an id of the backend"),
        pytest.param("00000000-0000-0000-0000-000000000000", "A" * 22, id="only zeros"),
        # Base64 for URLs writes these bits as `_` and `-`, and not as `/` and `+`.
        pytest.param("ffffffff-ffff-ffff-ffff-ffffffffffff", "_" * 21 + "w", id="only ones"),
        pytest.param("fbefbefb-efbe-fbef-befb-efbefbefbefb", "-" * 21 + "w", id="hyphens"),
    ],
)
def test_an_id_takes_22_characters_and_reads_back_as_the_same_id(full: str, short: str) -> None:
    assert write_short_id(Id(UUID(full))) == short
    assert read_short_id(short) == Id(UUID(full))


@pytest.mark.parametrize("action", ButtonAction)
def test_the_data_of_every_button_fits_and_reads_back(action: ButtonAction) -> None:
    button = TransactionButton(
        action=action, transaction_id=TRANSACTION_ID, revision=LONGEST_REVISION
    )

    data = button.pack()

    assert len(data.encode()) <= 64
    assert SHORT_ID in data
    assert TransactionButton.unpack(data) == button


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(f"tx:burn:{SHORT_ID}:1", id="unknown action"),
        pytest.param(f"tx::{SHORT_ID}:1", id="no action"),
        pytest.param("tx:delete::1", id="no id"),
        pytest.param(f"tx:delete:{SHORT_ID[:-1]}:1", id="short id"),
        pytest.param(f"tx:delete:{SHORT_ID}A:1", id="long id"),
        pytest.param(f"tx:delete:{SHORT_ID}==:1", id="padding"),
        pytest.param("tx:delete:AYkKXayWd0u8zrMCCZqAX!:1", id="not Base64"),
        pytest.param("tx:delete:AYkKXayWd0u8zrMCCZqAX\u0416:1", id="not ASCII"),
        # The last character has 4 bits that the id doesn't use.
        pytest.param("tx:delete:AYkKXayWd0u8zrMCCZqAXR:1", id="another spelling of the id"),
        pytest.param(f"tx:delete:{TRANSACTION_ID.root}:1", id="plain id"),
        pytest.param(f"tx:delete:{SHORT_ID}:0", id="revision zero"),
        pytest.param(f"tx:delete:{SHORT_ID}:-1", id="negative revision"),
        pytest.param(f"tx:delete:{SHORT_ID}:01", id="leading zero"),
        pytest.param(f"tx:delete:{SHORT_ID}:+1", id="sign"),
        pytest.param(f"tx:delete:{SHORT_ID}: 1", id="space"),
        pytest.param(f"tx:delete:{SHORT_ID}:1\n", id="line break"),
        pytest.param(f"tx:delete:{SHORT_ID}:1_0", id="underscore"),
        pytest.param(f"tx:delete:{SHORT_ID}:1.0", id="decimal"),
        pytest.param(f"tx:delete:{SHORT_ID}:\u0661", id="Arabic digit"),
        pytest.param(f"tx:delete:{SHORT_ID}:", id="no revision"),
        pytest.param(f"tx:delete:{SHORT_ID}", id="too few parts"),
        pytest.param(f"tx:delete:{SHORT_ID}:1:2", id="too many parts"),
    ],
)
def test_data_that_the_bot_never_made_does_not_read(data: str) -> None:
    # `is_tap_with` drops a tap after either of these.
    with pytest.raises((TypeError, ValueError)):
        TransactionButton.unpack(data)


@pytest.mark.parametrize(
    ("revision", "written"),
    [
        pytest.param(1, "1", id="first"),
        pytest.param(26, "1a", id="hexadecimal"),
        pytest.param(LONGEST_REVISION, "7fffffffffffffff", id="longest"),
    ],
)
def test_the_data_of_an_account_fits_and_reads_back(revision: int, written: str) -> None:
    button = AccountButton(transaction_id=TRANSACTION_ID, account_id=ACCOUNT_ID, revision=revision)

    data = button.pack()

    assert data == f"a:{SHORT_ID}:{SHORT_ACCOUNT_ID}:{written}"
    assert len(data.encode()) <= 64
    assert AccountButton.unpack(data) == button


@pytest.mark.parametrize(
    "data",
    [
        pytest.param(f"a:{SHORT_ID}:{SHORT_ACCOUNT_ID}:0", id="revision zero"),
        pytest.param(f"a:{SHORT_ID}:{SHORT_ACCOUNT_ID}:01", id="leading zero"),
        pytest.param(f"a:{SHORT_ID}:{SHORT_ACCOUNT_ID}:0x1", id="prefix of a number"),
        pytest.param(f"a:{SHORT_ID}:{SHORT_ACCOUNT_ID}:1A", id="capital letter"),
        pytest.param(f"a:{SHORT_ID}:{SHORT_ACCOUNT_ID}:-1", id="negative revision"),
        pytest.param(f"a:{SHORT_ID}:{SHORT_ACCOUNT_ID}:1\n", id="line break"),
        pytest.param(f"a:{SHORT_ID}:{SHORT_ACCOUNT_ID}:", id="no revision"),
        pytest.param(f"a:{SHORT_ID}:{SHORT_ACCOUNT_ID[:-1]}:1", id="short Account id"),
        pytest.param(f"a:{SHORT_ID}::1", id="no Account id"),
        pytest.param(f"a:{SHORT_ID}:1", id="too few parts"),
        pytest.param(f"a:{SHORT_ID}:{SHORT_ACCOUNT_ID}:1:2", id="too many parts"),
    ],
)
def test_data_of_an_account_that_the_bot_never_made_does_not_read(data: str) -> None:
    with pytest.raises((TypeError, ValueError)):
        AccountButton.unpack(data)
