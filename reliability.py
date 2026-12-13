"""Independent rolling-window measurements. No release or signing credentials."""

import base64, hashlib, json, os, re
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from common import require

DAY = 86400
WINDOW = 30 * DAY
TARGETS = {
    "availability": ("Availability", ">=", 9995, "%"),
    "accuracy": ("Transaction accuracy", ">=", 9990, "%"),
    "duplicates": ("Duplicate postings", "=", 0, ""),
    "unauthorized": ("Unauthorized submissions", "=", 0, ""),
    "missed": ("Missed filing deadlines", "=", 0, ""),
    "unexplained": ("Unexplained payment differences", "=", 0, ""),
    "precision": ("Denial precision", ">=", 9000, "%"),
    "recall": ("Denial recall", ">=", 9500, "%"),
    "rpo": ("Recovery point", "<=", 300, "s"),
    "rto": ("Recovery time", "<=", 1800, "s"),
}
ZERO = ("duplicates", "unauthorized", "missed", "unexplained")
FIELDS = (
    "unavailable_seconds",
    "transactions",
    "incorrect",
    "tp",
    "fp",
    "fn",
    "rpo",
    "rto",
    "restore_at",
    "end",
    *ZERO,
)


def route():
    import exchange

    return hashlib.sha256(
        json.dumps(
            [
                exchange.route(),
                os.getenv("PAYER_URL"),
                os.getenv("PUBLIC_URL"),
                os.getenv("MEDOPS_STATUS"),
                os.getenv("MEDOPS_AUTH"),
            ]
        ).encode()
    ).hexdigest()


def validate(d):
    require(all(type(d[k]) is int and 0 <= d[k] < 10**12 for k in FIELDS))
    require(d["unavailable_seconds"] <= WINDOW and d["incorrect"] <= d["transactions"])
    require(
        d["end"] - WINDOW <= d["restore_at"] <= d["end"],
        "Recovery drill outside observation window",
    )
    require(
        all(
            type(d[k]) is bool
            for k in ("verified_restore", "financial_reconciled", "complete")
        )
    )
    require(d["phase"] in ("shadow", "supervised", "exception", "mixed"))
    require(re.fullmatch("[0-9a-f]{64}", d["source_digest"]))
    require(d["kind"] in ("production", "exercise"))


def evaluate(d=None):
    def pct(x, total):
        return x * 10000 // total if total else None

    values = {}
    if d:
        validate(d)
        values = dict(
            availability=pct(WINDOW - d["unavailable_seconds"], WINDOW),
            accuracy=pct(d["transactions"] - d["incorrect"], d["transactions"]),
            precision=pct(d["tp"], d["tp"] + d["fp"]),
            recall=pct(d["tp"], d["tp"] + d["fn"]),
            **{k: d[k] for k in (*ZERO, "rpo", "rto")},
        )
    result = []
    for k, (label, op, limit, unit) in TARGETS.items():
        value = values.get(k)
        status = (
            "Unknown"
            if value is None
            else (
                "Pass" if (value >= limit if op == ">=" else value <= limit) else "Fail"
            )
        )

        def show(x):
            if x is None:
                return "Missing"
            return f"{x/100:.2f}%" if unit == "%" else str(x) + unit

        result.append(
            dict(
                key=k,
                label=label,
                target=op + " " + show(limit),
                observed=show(value),
                status=status,
            )
        )
    return result


def decode(packet, tenant, now):
    try:
        wrapper = json.loads(packet)
        raw = base64.b64decode(wrapper["payload"], validate=True)
        key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(os.environ["MEDOPS_SLO_AUTHORITY"], validate=True)
        )
        key.verify(base64.b64decode(wrapper["signature"], validate=True), raw)
        d = json.loads(raw)
        validate(d)
        require(
            d["target"] == os.environ["PUBLIC_URL"]
            and d["tenant"] == tenant
            and d["image"] == os.environ["IMAGE"]
            and d["route"] == route()
        )
        require(
            set(d)
            == set(FIELDS)
            | {
                "target",
                "phase",
                "tenant",
                "image",
                "route",
                "source_digest",
                "verified_restore",
                "financial_reconciled",
                "complete",
                "kind",
            }
        )
        require(0 <= now - d["end"] < DAY)
        return d
    except Exception:
        raise ValueError(
            "Missing, stale or invalid signed reliability evidence"
        ) from None


def aggregate(rows, summary):
    """One independent probe per UTC minute. Missing intervals count as downtime."""
    end = summary["end"]
    require(type(end) is int and end % 60 == 0)
    seen = set()
    for r in rows:
        stamp = int(r["minute"])
        require(stamp % 60 == 0 and end - WINDOW <= stamp < end and stamp not in seen)
        require(r["ready"] in ("0", "1"))
        seen.add(stamp)
    up = sum(int(r["ready"]) for r in rows)
    doc = dict(summary, unavailable_seconds=WINDOW - 60 * up)
    validate(doc)
    return doc


if __name__ == "__main__":
    print(route())
