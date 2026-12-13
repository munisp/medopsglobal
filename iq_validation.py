"""Offline chart candidate ranker and end-to-end extraction validation."""

import json, math, re, sys
from pathlib import Path
from collections import Counter, defaultdict
from chart_intelligence import extract
from common import require, text
from cms_v28 import digest


def position(span):
    return tuple(span[k] for k in ("page", "offset", "length", "code"))


def features(span, pages):
    page = pages[span["page"] - 1]
    i = span["offset"]
    words = re.findall(r"[a-z]+", page[max(0, i - 90) : i].lower())[-5:]
    words += ["TARGET"] + re.findall(
        r"[a-z]+", page[i + span["length"] :][:60].lower()
    )[:3]
    phrases = words + [a + " " + b for a, b in zip(words, words[1:])]
    return sorted(
        {
            "bias",
            span["section"],
            span["category"],
            span["code"],
            *("f" + digest(x)[:8] for x in phrases),
        }
    )


def eligible(span):
    return not span["caution"] and span["category"] == "Diagnosis"


def predict(w, x):
    z = sum(w.get(k, 0) for k in x)
    return 1 / (1 + math.exp(-max(-35, min(35, z))))


def samples(records, lib):
    seen, owners = set(), {}
    for r in records:
        patient = text(r, "patient")
        body = r["body"]
        require(
            isinstance(body, str)
            and 0 < len(body) <= 180000
            and digest(body) not in seen
        )
        seen.add(digest(body))
        split = r["split"]
        require(
            split in ("train", "test") and owners.setdefault(patient, split) == split,
            "Patient overlap",
        )
        require(text(r, "annotator") != text(r, "reviewer"))
        pages = body.split("\f")
        gold = set()
        for a in r["affirmed"]:
            page, offset, length, code = position(a)
            require(
                1 <= page <= len(pages)
                and offset >= 0
                and length > 0
                and offset + length <= len(pages[page - 1])
                and code
            )
            gold.add(position(a))
        rows = [
            (features(s, pages), int(position(s) in gold))
            for s in extract(body, lib)
            if eligible(s)
        ]
        yield split, text(r, "group"), rows, len(gold), patient


def evaluate(records, lib, model=None, *, teacher=None):
    baseline = None
    if model is not None and "model" in model:
        require(model["model_digest"] == digest(model["model"]))
        baseline, model = model["metrics"], model["model"]
    data = list(samples(records, lib))
    if model is None:
        train = [x for split, _, rows, _, _ in data if split == "train" for x in rows]
        require({y for _, y in train} == {0, 1}, "Need both classes")
        if teacher is not None:
            require(len(train) == len(teacher) and all(0 <= x <= 1 for x in teacher))
            train = [(x, 0.75 * y + 0.25 * z) for (x, y), z in zip(train, teacher)]
        w = {}
        for epoch in range(12):
            for x, y in train:
                delta = (y - predict(w, x)) * 0.15 / math.sqrt(epoch + 1)
                for k in x:
                    w[k] = w.get(k, 0) * 0.9999 + delta
        model = dict(
            library=digest(lib),
            weights=w,
            documents=sorted(
                digest(r["body"]) for r in records if r["split"] == "train"
            ),
            patients=sorted({digest(r[-1]) for r in data if r[0] == "train"}),
        )
    else:
        require(model["library"] == digest(lib) and all(r[0] == "test" for r in data))
        known = set(model["documents"])
        require(
            not any(digest(r["body"]) in known for r in records),
            "Training document replay",
        )
        w = model["weights"]
    counts = defaultdict(Counter)
    training = set(model["patients"])
    for split, group, rows, n, patient in data:
        if split != "test":
            continue
        require(digest(patient) not in training and group != "overall")
        for label in ("overall", group):
            c = counts[label]
            c["documents"] += 1
            c["gold"] += n
            for x, y in rows:
                score = predict(w, x)
                c["candidates"] += 1
                c["matches"] += y
                c["flagged"] += int(score >= 0.5)
                c["hits"] += int(score >= 0.5) * y
                c["squared_error"] += (score - y) ** 2
    require(counts, "No independent holdout")
    for c in counts.values():
        for k, a, b in [
            ("extraction_recall", "matches", "gold"),
            ("precision", "hits", "flagged"),
            ("recall", "hits", "gold"),
            ("brier", "squared_error", "candidates"),
        ]:
            c[k] = round(c[a] / c[b], 5) if c[b] else None
        c["missed"] = c["gold"] - c["hits"]
    drift = {}
    if baseline is not None:
        for group, c in counts.items():
            prior = baseline.get(group, {})
            drift[group] = {
                k: round(c[k] - prior[k], 5)
                for k in ("precision", "recall", "brier", "extraction_recall")
                if c[k] is not None and prior.get(k) is not None
            }
    return dict(
        drift=drift,
        model=model,
        model_digest=digest(model),
        metrics=dict(counts),
        dataset=digest(records),
    )


if __name__ == "__main__":
    args = [json.loads(Path(x).read_bytes()) for x in sys.argv[1:]]
    print(json.dumps(evaluate(*args), allow_nan=False))
