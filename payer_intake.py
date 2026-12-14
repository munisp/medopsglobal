"""Restricted Medplum evidence snapshots and offline quality test-deck comparison."""

import argparse, datetime as dt, json, os, re, tempfile
from pathlib import Path
from common import require
from cms_v28 import digest
from medplum_client import rid
from medplum_bridge import linked
from population import token
import payer_exchange, payer_origin, iq_bridge, payer_prepare


def authorize(packet, kind, day):
    r = iq_bridge.signed(packet)
    require(
        r["tenant"] == os.environ["IQ_TENANT"]
        and r["image"] == os.environ["IMAGE"]
        and r["kind"] == kind
    )
    start, end = map(dt.date.fromisoformat, (r["issued"], r["expires"]))
    require(
        start <= day < end <= start + dt.timedelta(days=30)
        and day <= dt.date.fromisoformat(os.environ["IQ_CONTRACT_END"])
    )
    require(re.fullmatch("[0-9a-f]{64}", r["permission"]))
    return r


def deck(bundle, day):
    r = authorize(bundle["authorization"], "iq-deck-v1", day)
    doc = bundle["document"]
    reference = payer_origin.signed(bundle["reference"])
    require(r["input"] == digest(doc) and r["reference"] == digest(reference))
    require(
        reference["kind"] == "iq-expected-v1"
        and reference["tenant"] == r["tenant"]
        and reference["input"] == r["input"]
    )
    require(
        r["year"] == doc["plan"]["period"]
        and r["segment"] == doc["plan"]["segment"]
        and r["rules"] == digest(doc["rules"])
    )
    output = payer_prepare.prepare(doc)
    members = output["cohort"]["members"]
    expected = reference["results"]
    labels = {"Met", "Gap", "Excluded", "Outside"}
    require(set(expected) == {m["key"] for m in members})
    measures = set(output["summary"]["measures"])
    matrix = {
        k: {a: {b: 0 for b in sorted(labels)} for a in sorted(labels)} for k in measures
    }
    failures = 0
    for member in members:
        actual = member["measures"]
        target = expected[member["key"]]
        require(set(target) == measures and set(actual) <= measures)
        for key in measures:
            a, b = target[key], actual.get(key, "Outside")
            require(a in labels and b in labels)
            matrix[key][a][b] += 1
            failures += int(a != b)
    return dict(
        kind="iq-deck-results-v1",
        authorization=digest(r),
        input=r["input"],
        reference=r["reference"],
        rules=r["rules"],
        year=r["year"],
        segment=r["segment"],
        image=r["image"],
        comparisons=len(measures) * len(members),
        discrepancies=failures,
        expected_by_observed=matrix,
        matched=failures == 0,
        certified=False,
        submission=False,
    )


def fetch(bundle, day, connect=payer_exchange.client, clock=None):
    auth = authorize(bundle["authorization"], "iq-feed-v1", day)
    grant = payer_origin.signed(bundle["manifest"])
    doc = bundle["document"]
    require(
        digest(grant) == auth["manifest"]
        and grant["tenant"] == auth["tenant"]
        and grant["kind"] == "iq-observations-v1"
    )
    require(
        grant["input"] == digest(doc)
        and not doc["observations"]
        and grant["project"] == os.environ["IQ_MEDPLUM_PROJECT"]
    )
    require(
        grant["origin"] == os.environ["IQ_MEDPLUM_ORIGIN"].rstrip("/")
        and type(grant["sequence"]) == int
        and grant["sequence"] > 0
    )
    rows = grant["observations"]
    require(isinstance(rows, list) and 1 <= len(rows) <= 20000)
    keys = {token(m["key"]) for m in doc["plan"]["members"]}
    codes = {
        c
        for rule in doc["rules"]
        for k in ("denominator", "exclude", "numerator")
        for c in rule[k]
    }
    require(1 <= len(keys) <= 1000 and len(keys) == len(doc["plan"]["members"]))
    c = connect()
    require(
        c.project() == grant["project"] and "read" in c.capabilities()["Observation"]
    )
    seen = set()
    people = {}
    patients = {}
    observations = []
    for row in rows:
        if clock:
            require(clock() == day)
        ident = rid(row["id"])
        patient = rid(row["patient"])
        member = token(row["member"])
        require(ident not in seen and member in keys and row["event"] in codes)
        require(
            people.setdefault(member, patient) == patient
            and patients.setdefault(patient, member) == member
        )
        seen.add(ident)
        obs = c.read("Observation", ident)
        linked(obs, "Patient/" + patient)
        require(
            obs["status"] in ("final", "amended", "corrected")
            and not obs.get("dataAbsentReason")
            and not obs.get("modifierExtension")
        )
        require(
            obs["meta"]["versionId"] == rid(row["version"])
            and digest(obs) == row["fingerprint"]
        )
        require(
            any(
                v.get("system") == row["system"] and v.get("code") == row["code"]
                for v in obs["code"]["coding"]
            )
        )
        when = obs["effectiveDateTime"]
        if len(when) > 10:
            stamp = dt.datetime.fromisoformat(when)
            require(stamp.tzinfo is not None and when[10] == "T")
        date = dt.date.fromisoformat(when[:10]).isoformat()
        require(doc["start"] <= date <= doc["end"])
        observations.append(
            dict(
                member=member,
                event=row["event"],
                id=digest([grant["project"], ident]),
                day=date,
            )
        )
    document = dict(doc, observations=observations)
    result = payer_prepare.prepare(document)
    return dict(
        sequence=grant["sequence"],
        manifest=digest(grant),
        authorization=digest(auth),
        document=document,
        **result
    )


def publish(root, result):
    # Immutable sequence files, no in-place replacement of reviewed data.
    name = root / (str(result["sequence"]) + ".json")
    if name.exists():
        require(
            not name.is_symlink()
            and digest(json.loads(name.read_bytes())) == digest(result)
        )
        return
    if result["sequence"] > 1:
        require((root / (str(result["sequence"] - 1) + ".json")).is_file())
    with tempfile.NamedTemporaryFile(dir=root, mode="w", delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(result, f, allow_nan=False, sort_keys=True)
            f.flush()
            os.fsync(f.fileno())
            os.link(tmp, name)
        finally:
            tmp.unlink()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["deck", "feed"])
    parser.add_argument("bundle", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    try:
        require(
            not args.bundle.is_symlink() and args.bundle.stat().st_size <= 32 * 1024**2
        )
        bundle = json.loads(args.bundle.read_bytes())
        today = dt.datetime.now(dt.timezone.utc).date()
        if args.mode == "feed":
            publish(
                args.destination,
                fetch(
                    bundle, today, clock=lambda: dt.datetime.now(dt.timezone.utc).date()
                ),
            )
        else:
            report = deck(bundle, today)
            with args.destination.open("x") as f:
                json.dump(report, f, sort_keys=True)
            if not report["matched"]:
                raise SystemExit(2)
    except Exception:
        raise SystemExit(
            "Intake held. Check signed scope, connectivity, sequence and evidence in the protected workspace."
        ) from None
