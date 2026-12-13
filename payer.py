"""Explicit practice-authorized partner gateway. No automatic retries of POST."""

import os, uuid, re, requests, hashlib
from urllib.parse import urlsplit
from common import require, text, find


def configured(t):
    url = urlsplit(os.getenv("PAYER_URL", ""))
    return bool(
        t
        and t == os.getenv("PAYER_TENANT")
        and os.getenv("PAYER_TOKEN")
        and os.getenv("PAYER_ENABLED") == "yes"
        and url.scheme == "https"
        and url.hostname
        and not (url.username or url.password or url.query or url.fragment)
    )


def queue(r, a, p, t, actor):
    require(
        p.get("check") == "Authorized" and not pending(r),
        "Approve release and resolve existing requests first",
    )
    require(r["state"] != "Closed")
    if a == "dispatch":
        require(
            r["state"] == "Approved" and r["due"] >= str(t),
            "Check approval and filing deadline",
        )
    elif a == "status":
        require(r["state"] == "Filed")
    else:
        require(r["state"] == "Investigate")
    r.setdefault("requests", []).append(
        dict(
            id=uuid.uuid4().hex,
            kind={
                "dispatch": "appeal",
                "authorization": "authorization",
                "status": "status",
                "inquiry": "eligibility",
            }[a],
            state="queued",
            authorized=actor,
            destination=hashlib.sha256(
                os.environ["PAYER_URL"].rstrip("/").encode()
            ).hexdigest(),
            reference=text(p, "reference"),
            due=0,
            attempts=0,
        )
    )


def pending(r):
    return bool(
        r.get("requests")
        and r["requests"][-1]["state"] in ("queued", "sending", "pending", "review")
    )


def outcomes(kind):
    return {
        "appeal": ("accepted", "rejected"),
        "eligibility": ("active", "inactive", "unknown"),
        "authorization": ("accepted", "rejected"),
        "status": ("processing", "paid", "denied", "unknown"),
    }[kind]


def update(r, p, t):
    require(pending(r))
    x = r["requests"][-1]
    require(x["id"] == p["request"])
    if p["action"] == "cancel":
        require(x["state"] == "queued")
        x.update(state="cancelled")
        return
    if p["action"] == "recheck":
        require(x["state"] == "review")
        x.update(state="pending", attempts=0, due=0)
        return
    if p["action"] == "start":
        require(x["state"] == "queued")
        if (
            (x["kind"] == "authorization" and r["service"] < str(t.date()))
            or (
                x["kind"] == "status"
                and x.get("until", r.get("follow", {}).get("until", "")) < str(t.date())
            )
            or (x["kind"] == "appeal" and r["due"] < str(t.date()))
        ):
            x.update(state="expired")
            return
        x.update(state="sending", due=int(t.timestamp()) + 90)
        return
    if p["action"] == "resolve":
        require(
            x["state"] == "review"
            and p["reviewer"] != x["authorized"]
            and p.get("check") == "Verified",
            "A separate reviewer must verify the partner evidence",
        )
        require(p.get("result") in (*outcomes(x["kind"]), "not_received"))
        ticket = text(p, "ticket")
        receipt = text(p, "receipt")
        require(re.fullmatch(r"[A-Za-z0-9_.:/-]{1,120}", receipt))
        x.update(reviewer=p["reviewer"], ticket=ticket, reviewed=t.isoformat())
        if p["result"] == "not_received":
            x.update(state="not_received", receipt=receipt)
            if x["kind"] == "appeal":
                r.update(state="Review")
            return
    else:
        require(x["state"] in ("sending", "pending"))
    x["attempts"] += 1
    state = p["result"]
    if state == "pending":
        x.update(
            state="review" if x["attempts"] >= 12 else "pending",
            due=int(t.timestamp()) + 300,
        )
        return
    require(state in outcomes(x["kind"]))
    receipt = text(p, "receipt")
    x.update(state=state, receipt=receipt)
    if x["kind"] == "status" and state in ("paid", "denied", "unknown"):
        r.setdefault("follow", {}).update(auto=False, alert=True, next=str(t.date()))
    if x["kind"] == "authorization":
        r.update(
            decision="Awaiting decision" if state == "accepted" else "Request rejected"
        )
    if x["kind"] == "appeal":
        if state == "accepted":
            r.update(state="Filed", confirmation=receipt)
        else:
            r.update(state="Review")


def request(r, send):
    x = r["requests"][-1]
    require(
        x["destination"]
        == hashlib.sha256(os.environ["PAYER_URL"].rstrip("/").encode()).hexdigest()
    )
    key = x["id"]
    url = os.environ["PAYER_URL"].rstrip("/") + "/requests"
    headers = {
        "Authorization": "Bearer " + os.environ["PAYER_TOKEN"],
        "Accept": "application/json",
    }
    args = dict(headers=headers, timeout=(4, 12), allow_redirects=False)
    if send:
        headers["Idempotency-Key"] = key
        payload = dict(
            id=key,
            kind=x["kind"],
            claim=r["name"],
            payer=r["payer"],
            partner_reference=x["reference"],
        )
        if x["kind"] == "appeal":
            payload.update(
                reason=r["reason"],
                evidence=r["proof"],
                outstanding_cents=r["amount"] - r["paid"],
                currency="USD",
            )
        if x["kind"] == "authorization":
            payload.update(
                service=r["service"], procedure=r["procedure"], units=r["units"]
            )
        response = requests.post(url, json=payload, **args)
    else:
        response = requests.get(url + "/" + key, **args)
    require(response.status_code in (200, 201, 202))
    data = response.json()
    require(
        isinstance(data, dict)
        and data.get("id") == key
        and data.get("kind") == x["kind"]
    )
    allowed = outcomes(x["kind"])
    require(
        data.get("state") in allowed
        and response.status_code != 202
        and re.fullmatch(r"[A-Za-z0-9_.:/-]{1,120}", text(data, "receipt"))
    )
    return dict(result=data["state"], receipt=data["receipt"])


def work(db, change, paid):
    import billing, json, time

    tenant = os.getenv("PAYER_TENANT")
    if not configured(tenant):
        return
    with db() as q:
        row = q("SELECT rev,body FROM spaces WHERE tenant=?", (tenant,)).fetchone()
        if not row:
            return
    ids = [
        r["id"]
        for r in json.loads(row[1])["items"] + json.loads(row[1]).get("screens", [])
        if pending(r)
        and r["requests"][-1]["state"] != "review"
        and r["requests"][-1]["due"] <= time.time()
    ]
    for rid in ids[:10]:
        with db() as q:
            rev, body = q(
                "SELECT rev,body FROM spaces WHERE tenant=?", (tenant,)
            ).fetchone()
            active = not paid or billing.valid(q, tenant)
        r = find(
            json.loads(body)["items"] + json.loads(body).get("screens", []),
            dict(id=rid),
        )
        if not pending(r):
            continue
        x = r["requests"][-1]
        if x["state"] == "review" or x["due"] > time.time():
            continue
        send = x["state"] == "queued"
        p = dict(id=rid, request=x["id"])
        if send:
            if (
                x["destination"]
                != hashlib.sha256(
                    os.environ["PAYER_URL"].rstrip("/").encode()
                ).hexdigest()
            ):
                continue
            if (
                x["kind"] in ("authorization", "status")
                and os.getenv(
                    "MEDOPS_AUTH" if x["kind"] == "authorization" else "MEDOPS_STATUS"
                )
                != "enabled"
            ):
                continue
            if not active:
                continue
            try:
                s, rev = change(
                    tenant,
                    "partner-worker",
                    "payer_start",
                    dict(p, action="start"),
                    rev,
                )
            except ValueError:
                continue
            r = find(s["items"] + s.get("screens", []), p)
            if r["requests"][-1]["state"] != "sending":
                continue
        try:
            out = request(r, send)
        except (ValueError, TypeError, KeyError, requests.RequestException):
            out = dict(result="pending")
        try:
            change(
                tenant,
                "partner-worker",
                "payer_result",
                dict(p, action="result", **out),
                rev,
            )
        except ValueError:
            continue
