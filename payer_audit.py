"""Verify payer study state and audit trails in a consistent read-only snapshot."""

import os, json, psycopg
from common import require
from cms_v28 import digest


def verify(s, events):
    require(
        s["id"] == digest(s["scope"])
        and digest(s["values"]) == s["scope"]["predictions"]
    )
    prev = s["id"]
    require(s["audit"] and s["audit"] == events)
    for item in events:
        require(
            item["previous"] == prev
            and digest({k: v for k, v in item.items() if k != "hash"}) == item["hash"]
        )
        prev = item["hash"]
    require(
        events[-1]["state"]
        == digest(
            {
                k: v
                for k, v in s.items()
                if k not in ("audit", "authorization", "provenance")
            }
        )
    )
    return prev


def checked(q, tenant, ident, rev, body):
    """Check the saved state before exposing data or extending the audit chain."""
    s = json.loads(body)
    require(
        s["scope"]["tenant"] == tenant and s["id"] == ident and len(s["audit"]) == rev
    )
    rows = q(
        "SELECT rev,event FROM iq_trail WHERE tenant=? AND id=? AND rev<=? ORDER BY rev",
        (tenant, ident, rev),
    ).fetchall()
    require([r[0] for r in rows] == list(range(1, rev + 1)))
    verify(s, [json.loads(r[1]) for r in rows])
    roster = q(
        "SELECT role,principal FROM iq_roster WHERE tenant=? AND id=?", (tenant, ident)
    ).fetchall()
    require(
        len(roster) == len(s["scope"]["roster"])
        and dict(roster) == s["scope"]["roster"]
    )
    return s


def snapshot(dsn):
    totals = {}
    with psycopg.connect(dsn) as c:
        c.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        for tenant, ident, rev, body in c.execute(
            "SELECT tenant,id,rev,body FROM iq_studies ORDER BY tenant,id"
        ):
            s = json.loads(body)
            require(s["scope"]["tenant"] == tenant and s["id"] == ident)
            events = c.execute(
                "SELECT rev,event FROM iq_trail WHERE tenant=%s AND id=%s ORDER BY rev",
                (tenant, ident),
            ).fetchall()
            require([x[0] for x in events] == list(range(1, rev + 1)))
            verify(s, [json.loads(x[1]) for x in events])
            roster = c.execute(
                "SELECT role,principal FROM iq_roster WHERE tenant=%s AND id=%s",
                (tenant, ident),
            ).fetchall()
            require(
                len(roster) == len(s["scope"]["roster"])
                and dict(roster) == s["scope"]["roster"]
            )
        for name in (
            "iq_studies",
            "iq_roles",
            "iq_roster",
            "iq_access",
            "iq_report_events",
            "iq_trail",
            "lab_runs",
            "iq_months",
            "iq_invoices",
            "iq_postings",
            "iq_bank",
            "iq_revisions",
        ):
            rows = c.execute(
                "SELECT row_to_json(t)::text FROM " + name + " t ORDER BY 1"
            )
            hashes = [digest(json.loads(row[0])) for row in rows]
            totals[name] = dict(count=len(hashes), hash=digest(sorted(hashes)))
    return totals


if __name__ == "__main__":
    print(json.dumps(snapshot(os.environ["DATABASE_URL"]), sort_keys=True))
