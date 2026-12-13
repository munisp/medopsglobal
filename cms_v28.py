"""Offline PY2026 CMS-HCC v28 runner. Use a dedicated environment on a protected volume."""

import csv, datetime, hashlib, io, json, re, subprocess, sys, tempfile, zipfile
from decimal import Decimal
from pathlib import Path
from common import require

ARCHIVE = "b47ed086d8a1cae0bf860526168ecffee07cb8d46766825a72fc21d57dbd47be"
MODEL = "CMS_HCC_v28_2026_T_package_v3.zip"
SEGMENTS = "COMMUNITY_NA COMMUNITY_PBA COMMUNITY_FBA COMMUNITY_ND COMMUNITY_PBD COMMUNITY_FBD INSTITUTIONAL NE NE_SNP".split()


def digest(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def run(archive, cohort, people):
    require(hashlib.sha256(archive).hexdigest() == ARCHIVE, "Unrecognized CMS archive")
    require(cohort["segment"] == "Medicare Advantage" and cohort["period"] == "2026")
    keys = [m["key"] for m in cohort["members"]]
    require(
        len(keys) == len(set(keys)) == len(people)
        and 0 < len(keys) <= 1000
        and set(keys) == set(people)
    )
    with tempfile.TemporaryDirectory() as root:
        with zipfile.ZipFile(io.BytesIO(archive)) as z, zipfile.ZipFile(
            io.BytesIO(z.read(MODEL))
        ) as package:
            package.extractall(root)
        base = Path(root) / "software/CMS_HCC_v28"
        inputs = base / "data/input/user_defined"
        ids = {f"B{i}": key for i, key in enumerate(keys, 1)}
        with (inputs / "beneficiaries.csv").open("w", newline="") as b, (
            inputs / "diagnoses.csv"
        ).open("w", newline="") as d:
            bw, dw = csv.writer(b), csv.writer(d)
            bw.writerow("ID DOB SEX OREC LTIMCAID NEMCAID".split())
            dw.writerow(["ID", "ICD10"])
            for ident, key in ids.items():
                p = people[key]
                dob = datetime.date.fromisoformat(p["dob"])
                require(1895 <= dob.year <= 2026 and p["segment"] in SEGMENTS)
                fields = [p[k] for k in ("sex", "orec", "ltimcaid", "nemcaid")]
                require(
                    all(
                        type(v) is int and v in choices
                        for v, choices in zip(
                            fields, [(1, 2), range(4), (0, 1), (0, 1)]
                        )
                    )
                )
                bw.writerow([ident, dob.strftime("%m/%d/%Y"), *fields])
                require(
                    isinstance(p["diagnoses"], list) and 0 < len(p["diagnoses"]) <= 500
                )
                for code in sorted(set(p["diagnoses"])):
                    require(re.fullmatch("[A-Z][0-9][A-Z0-9]{1,5}", code))
                    dw.writerow([ident, code])
        subprocess.run(
            [sys.executable, "-I", str(base / "transform.py")],
            cwd=root,
            check=True,
            timeout=300,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        out = {}
        with (base / "data/output/CMS_HCC_v28_2026_T_scores.csv").open() as f:
            for row in csv.DictReader(f):
                key = ids[row["ID"]]
                require(key not in out)
                segment = people[key]["segment"]
                scores = {
                    k: int((Decimal(row["SCORE_" + k]) * 10000).to_integral_exact())
                    for k in SEGMENTS
                }
                out[key] = dict(
                    segment=segment,
                    scores=scores,
                    hcc=sorted(
                        k
                        for k, v in row.items()
                        if re.fullmatch(r"HCC[0-9]+", k) and v == "1"
                    ),
                )
        require(set(out) == set(keys))
        return dict(
            archive=ARCHIVE, cohort=digest(cohort), inputs=digest(people), results=out
        )


if __name__ == "__main__":
    archive, cohort, people = map(Path, sys.argv[1:])
    print(
        json.dumps(
            run(
                archive.read_bytes(),
                json.loads(cohort.read_bytes()),
                json.loads(people.read_bytes()),
            )
        )
    )
