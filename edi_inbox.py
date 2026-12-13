"""One bounded Stedi page per cycle. Commit records and cursor together."""

import json, os, time, uuid
from urllib.parse import urlsplit
import requests
from x12 import check
import edi_links as links, edi_release, edi_deposits

BASE = "https://core.us.stedi.com/2023-08-01"


def init(q):
    q(
        """CREATE TABLE IF NOT EXISTS edi_cursor(tenant TEXT,scope TEXT,token TEXT,updated BIGINT,
        PRIMARY KEY(tenant,scope))"""
    )
    q(
        """CREATE TABLE IF NOT EXISTS edi_downloads(tenant TEXT,scope TEXT,execution TEXT,uid TEXT,
        PRIMARY KEY(tenant,scope,execution))"""
    )


def bounded(r):
    check(r.status_code == 200)
    data = bytearray()
    for part in r.iter_content(65536):
        data.extend(part)
        check(len(data) <= 1900000)
    return bytes(data)


def fetch(path, params=None):
    with requests.get(
        BASE + path,
        headers={"Authorization": os.environ["EDI_KEY"]},
        params=params,
        allow_redirects=False,
        timeout=(4, 12),
        stream=True,
    ) as r:
        if r.status_code != 302:
            return bounded(r)
        check(path.startswith("/executions/"))
        url = r.headers["Location"]
        p = urlsplit(url)
        check(
            p.scheme == "https"
            and p.hostname
            and p.hostname in os.environ["EDI_DOWNLOAD_HOSTS"].split(",")
            and not p.username
            and p.port in (None, 443)
        )
    with requests.get(url, allow_redirects=False, timeout=(4, 12), stream=True) as r:
        return bounded(r)


def poll(db):
    import exchange as e

    env = os.environ
    if env.get("EDI_POLL") != "1" or env.get("EDI_ENABLED") != "1":
        return
    check(env["EDI_PROVIDER"] == "stedi" and env["EDI_PARTNERSHIP"].strip())
    t = env["EDI_TENANT"]
    scope = links.scope()
    live = env.get("EDI_USAGE", "T") == "P"
    if live:
        edi_release.verify(e.route())
    with db() as q:
        q(
            "INSERT INTO edi_cursor VALUES(?,?,?,0) ON CONFLICT DO NOTHING",
            (t, scope, ""),
        )
        token = q(
            "SELECT token FROM edi_cursor WHERE tenant=? AND scope=?", (t, scope)
        ).fetchone()[0]
    params = (
        {"pageToken": e.read(token)} if token else {"startDateTime": env["EDI_START"]}
    )
    page = json.loads(fetch("/polling/transactions", dict(params, pageSize=10)))
    nxt = page["nextPageToken"]
    check(
        isinstance(nxt, str)
        and 0 < len(nxt) <= 1024
        and isinstance(page["items"], list)
        and len(page["items"]) <= 10
    )
    batch = {}
    for item in page["items"]:
        if (
            item["direction"] != "INBOUND"
            or (item.get("partnership") or {}).get("partnershipId")
            != env["EDI_PARTNERSHIP"]
        ):
            continue
        check(item["mode"] in ("test", "production"))
        if item["mode"] != ("production" if live else "test"):
            continue
        execution = str(uuid.UUID(item["fileExecutionId"]))
        if execution in batch:
            continue
        with db() as q:
            if q(
                "SELECT uid FROM edi_downloads WHERE tenant=? AND scope=? AND execution=?",
                (t, scope, execution),
            ).fetchone():
                continue
        raw = fetch("/executions/" + execution + "/input").decode("ascii")
        try:
            check(item["status"] == "succeeded")
            kind, _, fp = e.inspect(raw, False)
            batch[execution] = (raw, kind, fp, "received")
        except (ValueError, IndexError, TypeError):
            batch[execution] = (raw, "review", e.sha("review:" + raw), "quarantined")
    now = int(time.time())
    with db() as q:
        if not q(
            "UPDATE edi_cursor SET token=?,updated=? WHERE tenant=? AND scope=? AND token=?",
            (e.seal(nxt), now, t, scope, token),
        ).rowcount:
            return
        for execution, (raw, kind, fp, state) in batch.items():
            uid = uuid.uuid4().hex
            old = q(
                "SELECT id,payload FROM edi_files WHERE tenant=? AND fingerprint=?",
                (t, fp),
            ).fetchone()
            if old and e.read(old[1]) != raw:
                fp = e.sha("review:" + raw)
                kind, state = "review", "quarantined"
            if q(
                """INSERT INTO edi_files VALUES(?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(tenant,fingerprint) DO NOTHING""",
                (t, uid, fp, kind, state, "mailbox", e.route(), e.seal(raw), "", now),
            ).rowcount:
                if state == "received":
                    links.index(q, t, uid, raw, False)
                    if kind == "835":
                        edi_deposits.register(q, t, uid, raw)
                e.log(q, t, uid, "mailbox", state)
            else:
                uid = q(
                    "SELECT id FROM edi_files WHERE tenant=? AND fingerprint=?", (t, fp)
                ).fetchone()[0]
            q("INSERT INTO edi_downloads VALUES(?,?,?,?)", (t, scope, execution, uid))
