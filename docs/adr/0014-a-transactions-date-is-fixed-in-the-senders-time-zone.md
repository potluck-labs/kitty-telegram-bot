# A Transaction's date is fixed in the sender's time zone when it is written

Ana in Berlin and Ben in Lisbon share Flat 3B. An Expense at 00:30 Berlin time on 1 December is still 30 November in Lisbon. If each Member's view turned the timestamp into a date in their own zone, they would see different totals for November, and a User who changed zone would see past months change. So each revision of a Transaction stores two values: `happened_at`, the exact moment in UTC, and `happened_on`, its calendar date. The backend computes `happened_on` once, from the time zone of the User who sends the revision, and never computes it again.

- Statistics, receipts, Notifications, and the export use `happened_on`. Ordering, the opening check in ADR 0012, and the check against future dates use `happened_at`.
- Each User has a time zone, stored in the backend because it is durable User data (ADR 0005). The default is `Europe/Berlin`. A User changes it with `/timezone`, and the change applies only to revisions written after it.
- An edit that doesn't change the date keeps both values. An edit that re-dates the Transaction computes `happened_on` in the zone of the User who sends the edit.
- A `/stats` month is a plain date range on `happened_on`: from the 1st, inclusive, to the 1st of the next month, exclusive. Every Member of a Group sees the same totals for the same month.
- An opening balance gets `happened_on` from the owner's zone when the Account is made.

Decided in [Dates and time zones for Transactions and statistics](https://github.com/potluck-labs/kitty/issues/43).

## Considered Options

- Computing the date at read time, in the reader's zone. Members in different zones would see different monthly totals for one Group, and past months would change after a zone change.
- One time zone per Group. Personal statistics would then mix dates from several zones, and a Group whose Members live in different zones would still need a rule for who picks it.
- One fixed zone, such as UTC, for everyone. Late evening Expenses in Europe would count toward the next day, and sometimes the next month.

## Consequences

- Correcting a wrong time zone doesn't fix old dates. Each Transaction with a wrong date needs its own edit.
- Stored dates came from zones that may have changed since, so going back to dates computed at read time would change past totals. This decision is hard to reverse.
- A stats query needs no zone. It is a date range on an indexed column, and the bot needs no zone to show a stored date.
