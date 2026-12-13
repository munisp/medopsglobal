"""Optional, digest-pinned terminology for one approved tenant. Context only."""

import csv, hashlib, io, os, re
from pathlib import Path
from functools import lru_cache
from common import require


@lru_cache(maxsize=1)
def index(path, expected):
    data = Path(path).read_bytes()
    require(
        hashlib.sha256(data).hexdigest() == expected,
        "Medication catalog digest mismatch",
    )
    rows = csv.DictReader(io.StringIO(data.decode("utf-8-sig")))
    require(rows.fieldnames == ["term", "code"], "Check medication catalog header")
    trie = {}
    for row in rows:
        name = row["term"].strip().lower()
        code = row["code"].strip()
        require(
            0 < len(name) <= 100
            and name.isascii()
            and name[0].isalnum()
            and name[-1].isalnum()
            and re.fullmatch("[A-Z0-9.-]{1,24}", code)
        )
        node = trie
        for ch in name:
            node = node.setdefault(ch, {})
        require(node.get("", code) == code, "Ambiguous medication name")
        node[""] = code
    require(trie)
    return trie


def annotate(chart, body, tenant):
    path = os.getenv("MEDOPS_MEDICATION_FILE")
    if not path:
        return
    require(
        tenant and tenant == os.getenv("MEDOPS_MEDICATION_TENANT"),
        "Check authorized medication tenant",
    )
    sha = os.environ["MEDOPS_MEDICATION_SHA256"]
    try:
        trie = index(path, sha)
    except Exception:
        raise ValueError("Check medication catalog and digest") from None
    chart["medication_catalog"] = sha
    spans = chart["spans"]

    def word(x):
        return x.isalnum() or x == "_"

    for n, page in enumerate(body.split("\f"), 1):
        i = 0
        while i < len(page):
            if (
                not page[i].isascii()
                or not page[i].isalnum()
                or (i and word(page[i - 1]))
            ):
                i += 1
                continue
            node = trie
            best = None
            for j in range(i, min(len(page), i + 100)):
                node = node.get(page[j].lower())
                if not node:
                    break
                if "" in node and (j + 1 == len(page) or not word(page[j + 1])):
                    best = (j + 1, node[""])
            if not best:
                i += 1
                continue
            end, code = best
            # An overlapping diagnosis alias cannot turn medication context into support.
            for span in spans:
                if (
                    span["page"] == n
                    and span["offset"] < end
                    and span["offset"] + span["length"] > i
                ):
                    span["caution"] = True
            if not any(
                x["page"] == n
                and x["offset"] == i
                and x["category"] == "Medication"
                and x["code"] == code
                for x in spans
            ):
                spans.append(
                    dict(
                        page=n,
                        offset=i,
                        length=end - i,
                        section="Catalog",
                        category="Medication",
                        code=code,
                        caution=True,
                    )
                )
                require(len(spans) <= 150, "Split long charts for review")
            i = end
    spans.sort(key=lambda x: (x["page"], x["offset"]))
