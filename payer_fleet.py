"""Indexed workers for immutable monthly exports on separate input and scratch volumes."""

import argparse, base64, hmac, json, os, tempfile
from pathlib import Path
from common import require
from cms_v28 import digest
from payer_population import partitions, shard, combine


def publish(dest, value):
    with tempfile.NamedTemporaryFile(dir=dest.parent, mode="w", delete=False) as f:
        json.dump(value, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, dest)


def run(root, out, manifest, n, index=None):
    parts = partitions(manifest)
    require(1 <= n <= min(len(parts), 256))
    key = base64.b64decode(os.environ["IQ_BATCH_KEY"], validate=True)
    require(len(key) >= 32)
    job = digest(["fleet-v1", manifest, n])

    def seal(i, rows):
        return hmac.digest(key, digest([job, i, rows]).encode(), "sha256").hex()

    files = [out / f"{job}-{i}.json" for i in range(n)]
    if index is not None:
        require(0 <= index < n)
        rows = [[name, shard((root / name, sha))] for name, sha in parts[index::n]]
        publish(files[index], dict(rows=rows, mac=seal(index, rows)))
        if not all(f.is_file() for f in files):
            return None
    results = []
    for i, f in enumerate(files):
        require(f.is_file() and not f.is_symlink() and f.stat().st_size < 16_000_000)
        packet = json.loads(f.read_bytes())
        rows = packet["rows"]
        require(hmac.compare_digest(packet["mac"], seal(i, rows)))
        require([name for name, row in rows] == [name for name, sha in parts[i::n]])
        results.extend(row for name, row in rows)
    report = combine(manifest, results)
    publish(out / f"{job}-report.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("workers", type=int)
    parser.add_argument("--finalize", action="store_true")
    args = parser.parse_args()
    m = json.loads((args.root / "manifest.json").read_bytes())
    require(
        m["tenant"] == os.environ["IQ_TENANT"]
        and digest(m) == os.environ["IQ_BATCH_MANIFEST"]
    )
    result = run(
        args.root,
        args.out,
        m,
        args.workers,
        None if args.finalize else int(os.environ["JOB_COMPLETION_INDEX"]),
    )
    print("Published" if result else "Partition complete")
