"""Create an unsigned product evidence manifest from controlled files."""

import json, hashlib, sys
from pathlib import Path
from iq_bridge import SHARED, PRODUCTS
from common import require


def assemble(root):
    r = json.loads((root / "scope.json").read_bytes())
    require(
        set(r)
        == {"tenant", "image", "product", "scope", "issued", "expires", "approved"}
        and r["approved"] is True
    )
    evidence = {}
    for k in SHARED + PRODUCTS[r["product"]]:
        f = root / (k + ".pdf")
        require(f.is_file() and not f.is_symlink())
        with f.open("rb") as stream:
            require(stream.read(5) == b"%PDF-")
            stream.seek(0)
            evidence[k] = hashlib.file_digest(stream, "sha256").hexdigest()
    require(len(set(evidence.values())) == len(evidence))
    qualification = root / "qualification.json"
    if qualification.exists():
        require(not qualification.is_symlink())
        result = json.loads(qualification.read_bytes())
        from iq_qualification import validate

        validate(r["product"], result)
        r["qualification"] = result
    return dict(r, evidence=evidence)


if __name__ == "__main__":
    print(json.dumps(assemble(Path(sys.argv[1])), sort_keys=True))
