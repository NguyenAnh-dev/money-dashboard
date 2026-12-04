from __future__ import annotations

from datetime import date
from decimal import Decimal

import sync
from adapters.fingerprint import ContentIdMinter
from adapters.plaid_source import to_account, to_transaction
from core import store, users
from core.models import ConnectionRef, Provider, SyncResult


def _major(cents: int) -> str:
    return str(Decimal(cents).scaleb(-2))


def _day(value) -> date:
    return value if isinstance(value, date) else date.fromisoformat(value)


class StaticPlaidSource:
    def __init__(self, account: str, rows, balance_cents: int | None = None,
                 item_id: str | None = None,
                 kind: tuple[str, str] = ("depository", "checking")) -> None:
        self.account = account
        self.rows = [(_day(d), desc, cents) for d, desc, cents in rows]
        self.balance_cents = balance_cents
        self.item_id = item_id or f"item-{account}"
        self.kind = kind

    def connection(self) -> ConnectionRef:
        return ConnectionRef(provider=Provider.PLAID, connection_id=self.item_id)

    def account_raw(self) -> dict:
        balances = {"iso_currency_code": "USD", "available": None,
                    "current": None if self.balance_cents is None
                    else _major(self.balance_cents)}
        return {"account_id": self.account, "name": self.account,
                "type": self.kind[0], "subtype": self.kind[1],
                "mask": None, "balances": balances}

    def transaction_raws(self) -> list[dict]:
        minter = ContentIdMinter("txn")
        return [
            {"transaction_id": minter.mint(when.isoformat(), desc, cents,
                                           self.account),
             "account_id": self.account, "date": when.isoformat(),
             "name": desc, "merchant_name": None, "amount": _major(cents),
             "iso_currency_code": "USD", "pending": False,
             "personal_finance_category": None}
            for when, desc, cents in self.rows
        ]

    def fetch_accounts(self):
        return [to_account(self.account_raw(), self.item_id)]

    def fetch_transactions(self, cursor: str | None = None) -> SyncResult:
        added = [to_transaction(raw, self.item_id)
                 for raw in self.transaction_raws()]
        added.sort(key=lambda t: (t.date, t.id))
        return SyncResult(added=added)


def seed(source, path: str | None = None, user_id: str | None = None):
    conn = store.open_db(path)
    try:
        uid = user_id or users.ensure_local_user(conn)
        return sync.sync_source(conn, uid, source)
    finally:
        conn.close()
