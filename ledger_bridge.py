"""Replicate accepted USD journal entries, never payment instructions. No subscriber identifiers leave the service."""

import os, uuid, sys, json

CODES = {
    "Processor": 1,
    "Subscriptions": 2,
    "RecoveryClearing": 3,
    "ClaimReceivables": 4,
    "DisputeClearing": 5,
}


def stable(*parts):
    return uuid.uuid5(
        uuid.NAMESPACE_URL,
        json.dumps(["medops-global", "v1", *parts], separators=(",", ":")),
    ).int


def build(row):
    import tigerbeetle as tb

    t, ref, d, c, amount = row
    ledger = int(os.environ["TB_LEDGER"])
    if (
        not 0 < ledger < 2**32
        or not t
        or not ref
        or d == c
        or type(amount) != int
        or amount <= 0
    ):
        raise ValueError("Invalid USD journal")
    accounts = [
        tb.Account(id=stable("account", ledger, t, k), ledger=ledger, code=CODES[k])
        for k in (d, c)
    ]
    transfer = tb.Transfer(
        id=stable("transfer", t, ref),
        debit_account_id=accounts[0].id,
        credit_account_id=accounts[1].id,
        amount=amount,
        ledger=ledger,
        code=100 * CODES[d] + CODES[c],
    )
    return accounts, transfer


def verify(client, row, create=True):
    import tigerbeetle as tb

    accounts, x = build(row)
    if create and os.getenv("TB_CREATE_ACCOUNTS") == "yes":
        results = client.create_accounts(accounts)
        if len(results) != 2 or any(
            r.status
            not in (tb.CreateAccountStatus.CREATED, tb.CreateAccountStatus.EXISTS)
            for r in results
        ):
            raise ValueError("Account creation rejected")
    remote = {a.id: a for a in client.lookup_accounts([a.id for a in accounts])}
    for a in accounts:
        b = remote.get(a.id)
        if not b or (b.ledger, b.code, b.flags) != (a.ledger, a.code, a.flags):
            raise ValueError("Account mapping mismatch")
    if create:
        result = client.create_transfers([x])
        if len(result) != 1 or result[0].status not in (
            tb.CreateTransferStatus.CREATED,
            tb.CreateTransferStatus.EXISTS,
        ):
            raise ValueError("Transfer rejected")
    rows = client.lookup_transfers([x.id])
    fields = (
        "id",
        "ledger",
        "code",
        "amount",
        "debit_account_id",
        "credit_account_id",
        "flags",
        "pending_id",
    )
    if len(rows) != 1 or any(getattr(rows[0], k) != getattr(x, k) for k in fields):
        raise ValueError("Transfer readback mismatch")
    return str(x.id)


def run(rows, create):
    import tigerbeetle as tb

    client = tb.ClientSync(
        cluster_id=int(os.environ["TB_CLUSTER_ID"]),
        replica_addresses=os.environ["TB_ADDRESSES"],
    )
    try:
        return [verify(client, row, create) for row in rows]
    finally:
        client.close()


if __name__ == "__main__":
    print(json.dumps(run(json.load(sys.stdin), sys.argv[1] == "post")))
