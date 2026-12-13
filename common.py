import datetime as dt, uuid, subprocess, os
from decimal import Decimal, InvalidOperation


def uid():
    return uuid.uuid4().hex[:12]


def text(p, key, limit=250):
    v = p.get(key, "")
    require(isinstance(v, str), "Invalid field")
    v = v.strip()
    if not v or len(v) > limit:
        raise ValueError("Check " + key)
    return v


def date(p, key):
    return dt.date.fromisoformat(text(p, key))


def cents(p, key):
    try:
        x = Decimal(text(p, key))
        if (
            not x.is_finite()
            or not 0 < x <= 100000000
            or x != x.quantize(Decimal(".01"))
        ):
            raise ValueError("Enter a positive amount with up to two decimals")
        return int(x * 100)
    except InvalidOperation:
        raise ValueError("Invalid amount")


def money(n):
    return f"${n/100:,.2f}"


def find(rows, p):
    for r in rows:
        if r["id"] == p.get("id"):
            return r
    raise ValueError("Unknown record")


def require(ok, msg="This action is unavailable"):
    if not ok:
        raise ValueError(msg)


def engine(values, fallback):
    if os.path.isfile("./engine"):
        return int(subprocess.check_output(["./engine", *map(str, values)], timeout=3))
    return fallback
