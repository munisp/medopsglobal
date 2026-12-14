"""Package a reviewed organization batch on a separate signing host."""

import argparse, base64, datetime as dt, json, os, tempfile
from pathlib import Path
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import outreach
from common import require, text


def package(rows, tenant, owner, sequence, t, key):
    require(
        isinstance(key, Ed25519PrivateKey) and type(sequence) == int and sequence > 0
    )
    outreach.business(
        {}, "lead_import", dict(packet=json.dumps(rows), owner=owner), "review", t
    )
    doc = dict(
        kind="organization-feed-v1",
        tenant=tenant,
        owner=owner,
        sequence=sequence,
        issued=str(t),
        expires=str(t + dt.timedelta(days=3)),
        rows=rows,
    )
    text(doc, "tenant", 128)
    payload = json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    return dict(
        payload=base64.b64encode(payload).decode(),
        signature=base64.b64encode(key.sign(payload)).decode(),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("batch", type=Path)
    p.add_argument("directory", type=Path)
    p.add_argument("--tenant", required=True)
    p.add_argument("--owner", required=True)
    p.add_argument("--sequence", type=int, required=True)
    p.add_argument("--key", type=Path, required=True, help="Secret-mounted Ed25519 PEM")
    a = p.parse_args()
    require(a.key.stat().st_mode & 0o077 == 0)
    key = load_pem_private_key(a.key.read_bytes(), password=None)
    envelope = package(
        json.loads(a.batch.read_bytes()),
        a.tenant,
        a.owner,
        a.sequence,
        dt.datetime.now(dt.timezone.utc).date(),
        key,
    )
    target = a.directory / "current.json"
    with tempfile.NamedTemporaryFile(dir=a.directory, delete=False) as f:
        f.write(json.dumps(envelope).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, target)
