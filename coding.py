"""Dated, organization-supplied billing catalogs. No embedded licensed codes."""

import csv
import hashlib
import io
import os
import re
from pathlib import Path
from decimal import Decimal
from datetime import date, datetime
from functools import lru_cache
from x12 import check


def catalog(path, digest):
    return _approved_catalog(Path(path).read_bytes(), digest)


@lru_cache(maxsize=2)
def _approved_catalog(raw, digest):
    check(hashlib.sha256(raw).hexdigest() == digest, "Unapproved catalog")
    result = {}
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    check(reader.fieldnames == ["system", "code", "start", "end", "max_units"])
    for r in reader:
        key = r["system"], r["code"]
        a, b = date.fromisoformat(r["start"]), date.fromisoformat(r["end"])
        cap = Decimal(r["max_units"] or "0")
        check(a <= b and cap.is_finite() and cap >= 0 and key[1] and None not in r)
        if key[0] in ("MUE", "LINE_MUE"):
            check(cap > 0, "Missing unit ceiling")
        periods = result.setdefault(key, [])
        check(all(b < lo or a > hi for lo, hi, _ in periods), "Overlapping dates")
        periods.append((a, b, cap))
    check(result, "Empty catalog")
    return result


def npi(value):
    if not re.fullmatch("[12][0-9]{9}", value):
        return False
    return (
        sum(
            sum(map(int, str(int(c) * (1 + i % 2))))
            for i, c in enumerate(reversed("80840" + value))
        )
        % 10
        == 0
    )


def amount(x):
    check(re.fullmatch(r"(?:\d{1,10}(?:\.\d{1,2})?|\.\d{1,2})", x), "Invalid charge")
    return Decimal(x)


def audit(kind, rows, comp, codes, payer):
    errors = set()

    def require(ok, label):
        if not ok:
            errors.add(label)

    def valid(system, value, day, units=0):
        periods = codes.get((system, value), [])
        for start, end, cap in periods:
            if start <= day <= end:
                require(not cap or units <= cap, "Exceeds unit limit")
                return True
        return False

    def code(system, value, day, units=0):
        require(
            valid(system, value, day, units), "Check " + system + " for service date"
        )

    for r in rows:
        if r[0] == "NM1" and r[8:9] == ["XX"]:
            require(npi(r[9]), "Invalid NPI")
    require(
        any(r[:2] == ["NM1", "85"] and r[8:9] == ["XX"] for r in rows),
        "Billing NPI required",
    )
    payers = {r[9] for r in rows if r[:2] == ["NM1", "PR"] and len(r) > 9}
    require(payers == {payer}, "Payer mismatch")
    claims = [i for i, r in enumerate(rows) if r[0] == "CLM"]
    check(0 < len(claims) <= 500, "Claim count")
    seen = set()
    for first, last in zip(claims, claims[1:] + [len(rows)]):
        claim = rows[first:last]
        clm = claim[0]
        require(clm[1] and clm[1] not in seen, "Duplicate claim control")
        seen.add(clm[1])
        lines = [i for i, r in enumerate(claim) if r[0] in ("SV1", "SV2", "SV3")]
        check(0 < len(lines) <= 500, "Service line count")
        diagnoses, procedures = [], []
        for r in claim[: lines[0]]:
            if r[0] == "HI":
                for part in r[1:]:
                    fields = part.split(comp)
                    if fields[0] in (
                        "ABK",
                        "ABF",
                        "ABJ",
                        "APR",
                        "ABN",
                        "ABU",
                        "ABV",
                        "ABY",
                    ):
                        diagnoses.append(fields[1])
                    if fields[0] in ("BBQ", "BBR"):
                        procedures.append(fields[1])
        check(len(diagnoses) <= 100 and len(procedures) <= 100, "Too many claim codes")
        require(diagnoses or kind == "837D", "Missing diagnosis")
        total = Decimal(0)
        usage = {}

        def dates(block, qualifiers):
            for r in block:
                if r[0] == "DTP" and r[1] in qualifiers:
                    check(r[2] in ("D8", "RD8"))
                    span = [
                        datetime.strptime(v, "%Y%m%d").date() for v in r[3].split("-")
                    ]
                    check(
                        len(span) == (1 if r[2] == "D8" else 2) and span[0] <= span[-1]
                    )
                    return set(span)

        for start, stop in zip(lines, lines[1:] + [len(claim)]):
            line = claim[start]
            require(
                line[0] == {"837P": "SV1", "837I": "SV2", "837D": "SV3"}[kind],
                "Wrong service line",
            )
            days = dates(claim[start:stop], {"472"}) or dates(
                claim[: lines[0]], {"434", "472"}
            )
            check(days, "Missing service dates")
            inst = kind == "837I"
            total += amount(line[3 if inst else 2])
            units = Decimal(
                (line[6] if len(line) > 6 and line[6] else "1")
                if kind == "837D"
                else line[5 if inst else 4]
            )
            check(units.is_finite() and 0 < units <= 1000000, "Invalid units")
            parts = line[2 if inst else 1].split(comp)
            for day in days:
                for dx in diagnoses:
                    code("DX", dx, day)
                for pcs in procedures:
                    code("PCS", pcs, day)
                if inst:
                    code("REV", line[1], day)
                    if not parts[0]:
                        continue
                if kind == "837P":
                    code("POS", line[5] or clm[5].split(comp)[0], day)
                    pointers = line[7].split(comp)
                    require(
                        all(
                            p.isdigit() and 0 < int(p) <= len(diagnoses)
                            for p in pointers
                        ),
                        "Invalid diagnosis pointer",
                    )
                require(
                    parts[0] == ("AD" if kind == "837D" else "HC"),
                    "Procedure qualifier",
                )
                proc = parts[1]
                for mod in filter(None, parts[2:6]):
                    code("MOD", mod, day)
                used = usage.setdefault(day, {})
                used[proc] = used.get(proc, 0) + units
                code("CDT" if kind == "837D" else "PROC", proc, day, used[proc])
                code_key = payer + "/" + proc
                if valid("DX_REQUIRED", code_key, day):
                    relevant = (
                        [
                            diagnoses[int(p) - 1]
                            for p in pointers
                            if p.isdigit() and 0 < int(p) <= len(diagnoses)
                        ]
                        if kind == "837P"
                        else diagnoses
                    )
                    require(
                        any(
                            valid("DX_ALLOWED", code_key + "/" + dx, day)
                            for dx in relevant
                        ),
                        "Diagnosis coverage review",
                    )
                if valid("MUE", proc, day):
                    valid("MUE", proc, day, used[proc])
                if valid("LINE_MUE", proc, day):
                    valid("LINE_MUE", proc, day, units)
                require(not valid("DENY", payer + "/" + proc, day), "Payer restriction")
                for other in used:
                    if other != proc:
                        pair = "/".join(sorted([proc, other]))
                        require(
                            not valid("PTP0", pair, day), "Prohibited procedure pair"
                        )
                        require(
                            not valid("PTP1", pair, day),
                            "Modifier exception requires review",
                        )
                        require(
                            not valid("PAIR", "/".join(sorted([proc, other])), day),
                            "Procedure conflict",
                        )
        require(total == amount(clm[2]), "Claim total mismatch")
    return sorted(errors)
