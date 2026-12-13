"""Test external ledger leases on a disposable database with a simulated destination."""

import os, uuid
from unittest.mock import Mock

assert os.environ["DATABASE_URL"] == "postgresql://fixture@127.0.0.1:15437/postgres"
os.environ.update(TB_WORKER="external", LEDGER_DATABASE_URL=os.environ["DATABASE_URL"])
import ledger_worker, main, integrations

t = uuid.uuid4().hex
s, _ = main.change(t, "demo")
r = s["items"][0]
main.change(t, "demo", "payment", dict(id=r["id"], amount="84.24", ref="trace"))
with main.db() as q:
    eid = q("SELECT id FROM journals WHERE tenant=?", (t,)).fetchone()[0]
    assert q(
        "SELECT state FROM fanout WHERE tenant=? AND source=?", (t, eid)
    ).fetchone() == ("queued",)
    # Restrict this fixture exercise to its new journal by deferring older synthetic rows.
    q("UPDATE fanout SET due=4102444800 WHERE dest='tigerbeetle' AND tenant<>?", (t,))
assert integrations.publish() == 0
sink = Mock()
sink.send.side_effect = RuntimeError()
assert ledger_worker.cycle(ledger_worker.db, sink) == 0
with main.db() as q:
    assert q(
        "SELECT state,tries FROM fanout WHERE tenant=? AND source=?", (t, eid)
    ).fetchone() == ("queued", 1)
    q("UPDATE fanout SET due=0 WHERE tenant=? AND source=?", (t, eid))
sink.send.side_effect = None
assert ledger_worker.cycle(ledger_worker.db, sink) == 1
assert ledger_worker.cycle(ledger_worker.db, sink) == 0
assert sink.send.call_count == 2
sink.send.assert_called_with(
    "tigerbeetle", (t, eid, "RecoveryClearing", "ClaimReceivables", 8424)
)
print("PASS external ledger queue, retry and acknowledgment with simulated destination")
