"""One authorized partner operation. Submit once, then reconcile by stable job key."""

import argparse, os, json
from pathlib import Path
from urllib.parse import urlsplit
import requests
from common import require
from revenue_portfolio import ref


def endpoint(url):
    u = urlsplit(url)
    require(
        u.scheme == "https"
        and u.hostname
        and not (u.username or u.password or u.query or u.fragment)
    )
    return url.rstrip("/")


def send(url, token, method, body=None, key=None):
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json"}
    if key:
        headers["Idempotency-Key"] = key
    result = requests.request(
        method, url, headers=headers, json=body, timeout=(5, 25), allow_redirects=False
    )
    require(result.status_code in (200, 201, 202))
    return result.json()


def process(case, rev, rates, lookup=False):
    api = endpoint(os.environ["MEDOPS_REVENUE_URL"]) + "/revenue"
    partner = endpoint(os.environ["MEDOPS_PARTNER_URL"])

    def post(p):
        return send(
            api,
            os.environ["MEDOPS_REVENUE_TOKEN"],
            "POST",
            dict(id=ref(case), rev=rev, **p),
        )

    message = post(dict(op="pull"))
    require(message["synthetic"] is False and partner == message["endpoint"])
    job = message["request"]
    key = ref(job["key"])
    target = partner + "/jobs/" + key
    # An uncertain request must be queried by key. No automatic resend.
    if lookup or message.get("tracking"):
        envelope = send(target, os.environ["MEDOPS_PARTNER_TOKEN"], "GET")
    else:
        envelope = send(target, os.environ["MEDOPS_PARTNER_TOKEN"], "PUT", job, key)
    result = post(dict(op="receive", response=envelope, rates=rates))
    return dict(
        rev=result["rev"],
        state=result["case"]["state"],
        replay=result.get("replay", False),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case")
    parser.add_argument("revision", type=int)
    parser.add_argument("rates", type=Path)
    parser.add_argument("--lookup", action="store_true")
    args = parser.parse_args()
    try:
        print(
            json.dumps(
                process(args.case, args.revision, args.rates.read_text(), args.lookup)
            )
        )
    except Exception:
        raise SystemExit(
            "Unconfirmed operation. Reconcile with the partner by job key before retrying."
        )
