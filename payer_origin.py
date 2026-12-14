"""Signed cohort provenance and explicit study access. Never infer source from deployment."""

import base64, json, os, datetime as dt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from common import require
from cms_v28 import digest

ROLES = ("sponsor", "director", "reader1", "reader2", "adjudicator", "compliance")


def principal(tenant, subject):
    require(
        isinstance(subject, str)
        and subject.strip() == subject
        and 0 < len(subject) <= 256
    )
    return digest([tenant, subject])


def roster(tenant, subjects):
    require(set(subjects) == set(ROLES))
    out = {k: principal(tenant, v) for k, v in subjects.items()}
    require(len(set(out.values())) == len(ROLES))
    return out


def signed(packet, key="IQ_STEWARD_KEY"):
    try:
        raw = base64.b64decode(packet["payload"], validate=True)
        public = base64.b64decode(os.environ[key], validate=True)
        require(
            public != base64.b64decode(os.environ["MEDOPS_IQ_AUTHORITY"], validate=True)
        )
        Ed25519PublicKey.from_public_bytes(public).verify(
            base64.b64decode(packet["signature"], validate=True), raw
        )
        return json.loads(raw)
    except Exception:
        raise ValueError("Invalid source authority") from None


def origin(packet, cohort, tenant, t):
    r = signed(packet)
    require(
        r["kind"] == "iq-source-v1"
        and r["tenant"] == tenant
        and r["cohort"] == digest(cohort)
    )
    require(
        r["classification"] in ("synthetic", "retrospective")
        and r["permitted_use"] == "validation"
    )
    require(r["source"] and isinstance(r["source"], str) and len(r["source"]) <= 120)
    issued, expiry = map(dt.date.fromisoformat, (r["issued"], r["expires"]))
    require(issued <= t < expiry <= issued + dt.timedelta(days=90))
    return r


def permitted(scope, role, actor):
    return scope.get("roster", {}).get(role) == principal(scope["tenant"], actor)
