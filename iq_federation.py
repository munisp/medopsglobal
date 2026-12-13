"""All-member, signed, masked weighted sums for operator-coordinated training rounds."""

import argparse, base64, json, os, math
from pathlib import Path
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ed25519, x25519
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from common import require
from cms_v28 import digest
import analytic_lab as lab

MOD = 2**128
SCALE = 10**8


def decode(value):
    raw = base64.b64decode(value, validate=True)
    require(len(raw) == 32 and base64.b64encode(raw).decode() == value)
    return raw


def check(manifest):
    roster = manifest["sites"]
    require(
        3 <= len(roster) <= 100
        and manifest["model"] == lab.VERSION
        and manifest["tenant"]
        and len(decode(manifest["nonce"])) == 32
    )
    require(
        len(manifest["base"]) == 5
        and all(math.isfinite(x) and abs(x) <= 20 for x in manifest["base"])
    )
    require(all(isinstance(site, str) and site.strip() for site in roster))
    require(
        len(
            {
                decode(entry[k])
                for entry in roster.values()
                for k in ("exchange", "verify")
            }
        )
        == 2 * len(roster)
    )
    return digest(manifest)


def mask(manifest, site, keys, rows):
    rid = check(manifest)
    roster = manifest["sites"]
    signing = ed25519.Ed25519PrivateKey.from_private_bytes(decode(keys["sign"]))
    private = x25519.X25519PrivateKey.from_private_bytes(decode(keys["exchange"]))
    require(signing.public_key().public_bytes_raw() == decode(roster[site]["verify"]))
    require(private.public_key().public_bytes_raw() == decode(roster[site]["exchange"]))
    local = lab.local(rows, manifest["base"], site)
    n = local["n"]
    require(n <= 10**8)
    v = [round(x * SCALE) * n for x in local["delta"]]
    for name, peer in roster.items():
        if name == site:
            continue
        secret = private.exchange(
            x25519.X25519PublicKey.from_public_bytes(decode(peer["exchange"]))
        )
        stream = HKDF(
            algorithm=hashes.SHA256(),
            length=80,
            salt=bytes.fromhex(rid),
            info=b"medops/weighted-gradient/v1",
        ).derive(secret)
        v = [
            (
                x
                + (1 if site < name else -1)
                * int.from_bytes(stream[i * 16 : i * 16 + 16], "big")
            )
            % MOD
            for i, x in enumerate(v)
        ]
    body = dict(site=site, round=rid, n=n, masked=v)
    return dict(
        body=body,
        signature=base64.b64encode(signing.sign(bytes.fromhex(digest(body)))).decode(),
    )


def combine(manifest, packets):
    rid = check(manifest)
    roster = manifest["sites"]
    require(
        len(packets) == len(roster)
        and {p["body"]["site"] for p in packets} == set(roster)
    )
    total = 0
    sums = [0] * 5
    for packet in packets:
        b = packet["body"]
        require(b["round"] == rid and type(b["n"]) is int and 50 <= b["n"] <= 10**8)
        require(
            len(b["masked"]) == 5
            and all(type(x) is int and 0 <= x < MOD for x in b["masked"])
        )
        pub = ed25519.Ed25519PublicKey.from_public_bytes(
            decode(roster[b["site"]]["verify"])
        )
        pub.verify(
            base64.b64decode(packet["signature"], validate=True),
            bytes.fromhex(digest(b)),
        )
        sums = [(x + y) % MOD for x, y in zip(sums, b["masked"])]
        total += b["n"]
    delta = [(x if x < MOD // 2 else x - MOD) / (total * SCALE) for x in sums]
    require(all(abs(x) <= 1 for x in delta))
    weights = [round(x + y, 8) for x, y in zip(manifest["base"], delta)]
    require(all(abs(x) <= 20 for x in weights))
    return dict(
        model=lab.VERSION,
        weights=weights,
        version=digest(weights),
        rows=total,
        sites=len(roster),
        round=rid,
        protocol="masked-v1",
        transcript=digest(sorted(digest(x) for x in packets)),
    )


if __name__ == "__main__":
    os.umask(0o077)
    p = argparse.ArgumentParser()
    p.add_argument("action", choices=["mask", "combine"])
    p.add_argument("manifest", type=Path)
    p.add_argument("input", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--site")
    p.add_argument("--keys", type=Path)
    a = p.parse_args()
    m = json.loads(a.manifest.read_bytes())
    data = json.loads(a.input.read_bytes())
    if a.action == "mask":
        require(a.keys and a.site and not a.keys.stat().st_mode & 0o077)
        result = mask(m, a.site, json.loads(a.keys.read_bytes()), data["rows"])
    else:
        result = combine(m, data["packets"])
    with a.output.open("x") as f:
        json.dump(result, f, allow_nan=False, indent=2)
