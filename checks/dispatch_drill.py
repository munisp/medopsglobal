"""Run from repository root with PYTHONPATH=. Synthetic, in-memory, no network."""

import os, sqlite3, json, collections
from contextlib import contextmanager
from unittest.mock import patch
from cryptography.fernet import Fernet
import exchange as e, assurance, x12


def drill(n=1000):
    conn = sqlite3.connect(":memory:")

    @contextmanager
    def db():
        with conn:
            yield conn.execute

    delivered = collections.Counter()

    def partner(url, key, data, uid):
        i = int(uid) % 5
        if url == "https://validator.invalid":
            return dict(
                valid=i != 0,
                sha256=data["sha256"],
                payer="P",
                kind="270",
                ruleset="test",
            )
        delivered[uid] += 1
        if i == 1:
            raise TimeoutError()
        return dict(id=uid, payer="OTHER" if i == 2 else "P", receipt="R")

    env = dict(
        EDI_TENANT="practice",
        EDI_SENDER="CLINIC",
        EDI_RECEIVER="HUB",
        EDI_PAYER="P",
        EDI_PROVIDER="partner",
        EDI_URL="https://gateway.invalid",
        EDI_KEY="synthetic",
        EDI_ENABLED="1",
        EDI_ENROLLMENT="test",
        EDI_GUIDES="270",
        EDI_VALIDATOR="https://validator.invalid",
        EDI_VALIDATOR_KEY="synthetic",
        EDI_FILE_KEY=Fernet.generate_key().decode(),
    )
    with patch.dict(os.environ, env, clear=True), patch(
        "exchange.post", side_effect=partner
    ):
        with db() as q:
            e.init(q)
            for i in range(n):
                raw = x12.assemble(
                    "270",
                    "CLINIC",
                    "HUB",
                    i + 1,
                    [
                        ["HL", "1", "", "20"],
                        ["NM1", "PR", "2", "Plan", "", "", "", "", "PI", "P"],
                        ["TRN", "1", str(i + 1)],
                        ["EQ", "30"],
                    ],
                )
                q(
                    "INSERT INTO edi_files VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (
                        "practice",
                        str(i),
                        e.sha(raw),
                        "270",
                        "queued",
                        "op",
                        e.route(),
                        e.seal(raw),
                        "",
                        i,
                    ),
                )
            assurance.control(
                q, "practice", {}, dict(mode="Pause", ticket="drill"), "a", True
            )
        e.work(db)
        assert not delivered
        with db() as q:
            assurance.control(
                q, "practice", {}, dict(mode="Resume", ticket="drill"), "b", True
            )
        for _ in range(n + 50):
            e.work(db)
        counts = collections.Counter()
        for uid, state in conn.execute("SELECT id,state FROM edi_files"):
            i = int(uid) % 5
            assert state == ["blocked", "uncertain", "review", "receipt", "receipt"][i]
            assert delivered[uid] == int(i != 0)
            counts[state] += 1
    conn.close()
    return dict(
        synthetic=n,
        states=dict(counts),
        duplicate_posts=sum(max(0, v - 1) for v in delivered.values()),
        extra_sweeps=50,
    )


if __name__ == "__main__":
    print(json.dumps(drill()))
