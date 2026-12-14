"""Explicit, signed, synthetic-only PAS $submit transport for partner test routes."""

import argparse, json, os, re, datetime as dt, base64
from pathlib import Path
from urllib.parse import urlsplit
import requests
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from health_ops import instant, authorization
from common import require
from cms_v28 import digest
from revenue_portfolio import ref


def submit(packet, policy, approval, journal, secret, post=requests.post):
    # Input is a partner-validated bundle. No arbitrary URL, clinical data or live fallback.
    endpoint = policy["test_base"]
    u = urlsplit(endpoint)
    require(
        u.scheme == "https"
        and u.hostname
        and not (u.username or u.password or u.query or u.fragment)
    )
    require(policy["environment"] == "sandbox" and policy["synthetic"] is True)
    require(
        policy["packet"] == digest(packet)
        and policy["tenant"] == os.environ["MEDOPS_PAS_TEST_TENANT"]
    )
    require(
        instant(policy["valid_from"])
        <= dt.datetime.now(dt.timezone.utc)
        < instant(policy["expires"])
        <= instant(policy["valid_from"]) + dt.timedelta(days=1)
    )
    Ed25519PublicKey.from_public_bytes(
        base64.b64decode(os.environ["MEDOPS_PAS_TEST_AUTHORITY"], validate=True)
    ).verify(base64.b64decode(approval, validate=True), digest(policy).encode())
    require(secret and not packet.get("response"))
    authorization(packet)
    bundle = packet["bundle"]
    require(
        "http://hl7.org/fhir/us/davinci-pas/StructureDefinition/profile-pas-request-bundle"
        in bundle["meta"]["profile"]
    )
    key = digest([policy["tenant"], endpoint, ref(bundle["id"])])
    with (journal / key).open("x") as handle:
        json.dump(dict(attempt=key, approval=digest(policy)), handle)
        handle.flush()
        os.fsync(handle.fileno())
    fd = os.open(journal, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    with post(
        endpoint.rstrip("/") + "/Claim/$submit",
        json=bundle,
        headers={
            "Authorization": "Bearer " + secret,
            "Content-Type": "application/fhir+json",
            "Accept": "application/fhir+json",
            "Idempotency-Key": key,
        },
        timeout=(5, 30),
        allow_redirects=False,
        stream=True,
    ) as response:
        require(response.status_code == 200)
        buf = bytearray()
        for b in response.iter_content(65536):
            require(len(buf) + len(b) <= 4000000)
            buf.extend(b)
        reply = json.loads(buf)
    require(reply["resourceType"] == "Bundle" and reply["type"] == "collection")
    result = reply["entry"][0]["resource"]
    claim = bundle["entry"][0]["resource"]
    require(
        result["resourceType"] == "ClaimResponse"
        and result["use"] == "preauthorization"
        and result["patient"] == claim["patient"]
        and result["request"]["reference"] == "Claim/" + claim["id"]
    )
    require(result["outcome"] in ("complete", "queued", "partial", "error"))
    receipt = dict(
        synthetic=True,
        production_approved=False,
        outcome=result["outcome"],
        response=digest(reply),
        attempt=key,
    )
    with (journal / (key + ".receipt")).open("x") as handle:
        json.dump(receipt, handle)
    return receipt


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("job", type=Path)
    cli.add_argument("--submit-to-sandbox", action="store_true")
    a = cli.parse_args()
    job = json.loads(a.job.read_bytes())
    if a.submit_to_sandbox:
        try:
            print(
                json.dumps(
                    submit(
                        job["packet"],
                        job["policy"],
                        job["approval"],
                        Path("/var/lib/medops/pas-test"),
                        os.environ["MEDOPS_PAS_TEST_TOKEN"],
                    )
                )
            )
        except Exception:
            raise SystemExit(
                "Held. Reconcile the test journal with the partner before any retry."
            )
    else:
        print(json.dumps(authorization(job["packet"])))
