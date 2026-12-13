"""Deployment approvals are signed externally. Only scoped aggregate controls are mounted."""

import base64, os, datetime as dt, hashlib, json, re, math
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from common import require

GATES = (
    "ios",
    "android",
    "webpush",
    "apns",
    "fcm",
    "model_eval",
    "forecast",
    "geography",
    "portal_uat",
    "capacity",
)


def signed(name, tenant, day):
    try:
        base = Path(os.environ["MEDOPS_AI_DIR"])
        packet = json.loads((base / (name + ".json")).read_bytes())
        raw = base64.b64decode(packet["payload"], validate=True)
        public = base64.b64decode(os.environ["MEDOPS_RELEASE_PUBLIC"], validate=True)
        Ed25519PublicKey.from_public_bytes(public).verify(
            base64.b64decode(packet["signature"], validate=True), raw
        )
        doc = json.loads(raw)
        require(
            tenant
            and os.environ["IMAGE"]
            and doc["kind"] == name
            and doc["tenant"] == tenant
            and doc["image"] == os.environ["IMAGE"]
        )
        issued = dt.date.fromisoformat(doc["issued"])
        require(
            issued
            <= day
            < dt.date.fromisoformat(doc["expires"])
            <= issued + dt.timedelta(days=90)
        )
        require(
            doc["owner"]
            and doc["reviewer"]
            and doc["owner"] != doc["reviewer"]
            and doc["approved"] is True
        )
        return doc["data"]
    except Exception:
        raise ValueError("Missing or invalid " + name + " approval") from None


def registered(tenant, subject, role, day):
    if os.getenv("MODE") != "deployed":
        return True
    try:
        directory = signed("portal-directory", tenant, day)
        ident = hashlib.sha256(subject.encode()).hexdigest()
        return directory.get(ident) == role
    except (ValueError, AttributeError):
        return False


def distance(a, b):
    lat, lon = map(math.radians, a)
    x, y = map(math.radians, b)
    v = (
        math.sin((x - lat) / 2) ** 2
        + math.cos(lat) * math.cos(x) * math.sin((y - lon) / 2) ** 2
    )
    return 12742 * math.asin(math.sqrt(min(1, max(0, v))))


def geography(data, approved):
    require(
        set(data) == {"cohort", "sites", "cells", "threshold_km"}
        and data["cohort"] in approved
    )
    sites = data["sites"]
    cells = data["cells"]
    require(
        1 <= len(sites) <= 250
        and 1 <= len(cells) <= 5000
        and type(data["threshold_km"]) == int
        and 0 < data["threshold_km"] <= 500
    )
    for point in sites:
        require(
            len(point) == 2
            and all(type(x) in (int, float) for x in point)
            and -90 <= point[0] <= 90
            and -180 <= point[1] <= 180
        )
    seen = set()
    rows = []
    for lat, lon, n in cells:
        require(
            all(type(i) == int for i in (lat, lon, n))
            and -90 <= lat < 90
            and -180 <= lon < 180
            and n >= 11
            and (lat, lon) not in seen
        )
        seen.add((lat, lon))
        d = min(distance((lat + 0.5, lon + 0.5), p) for p in sites)
        rows.append(
            dict(
                lat=lat,
                lon=lon,
                members=n,
                km=round(d, 1),
                far=d > data["threshold_km"],
            )
        )
    require(sum(x["members"] for x in rows) <= approved[data["cohort"]])
    return dict(
        cells=sorted(rows, key=lambda x: -x["km"]),
        threshold=data["threshold_km"],
        remote=sum(x["members"] for x in rows if x["far"]),
    )


def check(tenant, day):
    failures = []
    try:
        evidence = signed("launch-evidence", tenant, day)
    except ValueError:
        return list(GATES)
    for k in GATES:
        try:
            raw = (
                Path(os.environ["MEDOPS_AI_DIR"]) / "evidence" / (k + ".json")
            ).read_bytes()
            require(hashlib.sha256(raw).hexdigest() == evidence[k])
            doc = json.loads(raw)
            require(
                doc["passed"] is True
                and doc["image"] == os.environ["IMAGE"]
                and doc["tenant"] == tenant
                and doc["environment"] in ("staging", "production")
                and doc["kind"] == k
                and doc["reference"]
            )
            require(
                day - dt.timedelta(days=90) <= dt.date.fromisoformat(doc["date"]) <= day
            )
            if k == "capacity":
                require(
                    doc["errors"] == 0
                    and doc["requests"] >= 1000
                    and doc["concurrency"] >= 20
                    and 0 < doc["p95_ms"] <= doc["target_ms"]
                )
            if k == "forecast":
                require(doc["holdout"] >= 3 and 0 <= doc["mae"] <= doc["baseline"])
            if k == "model_eval":
                require(
                    set(doc["evaluated"]) >= {"ergo", "qwen", "llama"}
                    and all(
                        m["correct"] == m["cases"] >= 10
                        for m in doc["evaluated"].values()
                    )
                )
        except Exception:
            failures.append(k)
    return failures


if __name__ == "__main__":
    failed = check(os.getenv("AUTOMATION_TENANT", ""), dt.date.today())
    print(json.dumps(dict(blocked=failed)))
    raise SystemExit(2 if failed else 0)
