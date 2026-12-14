"""Rotating, separately mounted IdP offboarding policy, rechecked for every request."""

import datetime as dt, json, os, re
from pathlib import Path
from payer_origin import principal
from common import require


def policy(tenant, t):
    path = os.getenv("IQ_ACCESS_POLICY")
    if not path:
        require(os.getenv("IQ_HARDENED") != "1")
        return None
    raw = Path(path).read_bytes()
    require(len(raw) <= 2_000_000)
    record = json.loads(raw)
    require(
        record["tenant"] == tenant
        and set(record) == {"tenant", "issued", "expires", "blocked", "valid_after"}
    )
    start, end = map(dt.date.fromisoformat, (record["issued"], record["expires"]))
    require(start <= t < end <= start + dt.timedelta(days=7))
    require(
        isinstance(record["blocked"], list) and isinstance(record["valid_after"], dict)
    )
    require(
        all(
            re.fullmatch("[0-9a-f]{64}", k)
            for k in [*record["blocked"], *record["valid_after"]]
        )
    )
    require(all(type(v) == int and v >= 0 for v in record["valid_after"].values()))
    return record


def ready(tenant, t):
    try:
        policy(tenant, t)
        return True
    except (TypeError, ValueError, KeyError, OSError, RecursionError, OverflowError):
        return False


def authorized(tenant, claims, t):
    try:
        p = policy(tenant, t)
        if p is None:
            return True
        who = principal(tenant, claims["sub"])
        return (
            who not in p["blocked"]
            and type(claims.get("iat")) == int
            and claims["iat"] > p["valid_after"].get(who, 0)
        )
    except (TypeError, ValueError, KeyError, OSError, RecursionError, OverflowError):
        return False
