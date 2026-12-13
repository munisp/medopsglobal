"""Bounded 5010 interchange parser. Structural checks precede guide validation."""
import datetime as dt
import re
import subprocess
import sys

# ST01, GS01 and minimum segment presence for each implementation
GUIDES = {
    "270": ("270", "HS", "279A1", "HL NM1 TRN EQ"),
    "271": ("271", "HB", "279A1", "HL NM1 EB|AAA"),
    "276": ("276", "HR", "212", "HL NM1 TRN"),
    "277": ("277", "HN", "212", "HL NM1 STC"),
    "277CA": ("277", "HN", "214", "HL NM1 STC"),
    "278": ("278", "HI", "217", "HL NM1"),
    "820": ("820", "RA", "218", "BPR"),
    "834": ("834", "BE", "220A1", "BGN INS"),
    "835": ("835", "HP", "221A1", "BPR TRN CLP|PLB"),
    "837P": ("837", "HC", "222A1", "BHT HL NM1 CLM SV1"),
    "837I": ("837", "HC", "223A2", "BHT HL NM1 CLM SV2"),
    "837D": ("837", "HC", "224A2", "BHT HL NM1 CLM SV3"),
    "999": ("999", "FA", "231A1", "AK1 AK9"),
}


class ValidationError(ValueError):
    """Safe message with no transaction content."""


def check(ok, msg="Invalid X12 envelope"):
    if not ok:
        raise ValidationError(msg)


def parse(raw):
    check(isinstance(raw, str) and 106 < len(raw) <= 1900000 and raw.isascii())
    check(raw.startswith("ISA") and raw[84:89] == "00501")
    sep, rep, comp, term = (raw[i] for i in (3, 82, 104, 105))
    chars = {sep, rep, comp, term}
    check(len(chars) == 4 and all("!" <= c <= "~" and not c.isalnum() for c in chars))
    check([i for i, c in enumerate(raw[:106]) if c == sep] ==
          [3,6,17,20,31,34,50,53,69,76,81,83,89,99,101,103])
    raw = raw.rstrip("\r\n")
    check(raw.endswith(term) and raw.count(term) <= 20000 and raw.count(sep) < 200000)
    rows = [x.lstrip("\r\n").split(sep) for x in raw[:-1].split(term)]
    for row in rows:
        check(re.fullmatch("[A-Z][A-Z0-9]{1,2}", row[0]) and len(row) <= 100
              and all(x.isprintable() for x in row) and row[0] != "BIN")
    isa, end = rows[0], rows[-1]
    check(len(isa) == 17 and isa[16] == comp and isa[15] in ("T", "P")
          and isa[6].strip() and isa[8].strip() and isa[13].isdigit())
    check(len(end) == 3 and end[0] == "IEA" and end[2] == isa[13])
    groups, transactions = set(), []
    gs = st = None
    for i, row in enumerate(rows[1:-1], 1):
        tag = row[0]
        if tag == "GS":
            check(gs is None and len(row) == 9 and row[6].isdigit()
                  and row[6] not in groups and row[7] == "X")
            gs, controls = row, set()
            groups.add(gs[6])
        elif tag == "ST":
            check(gs and st is None and len(row) in (3,4)
                  and re.fullmatch(r"\d{4,9}", row[2]) and row[2] not in controls)
            controls.add(row[2])
            kind = next((k for k,(code,group,version,_) in GUIDES.items()
                         if (code,group,"005010X"+version) == (row[1],gs[1],gs[8])), None)
            check(kind and (len(row)==3 or row[3]==gs[8]), "Unsupported guide or version")
            st, start = row, i
        elif tag == "SE":
            check(st and row == ["SE",str(i-start+1),st[2]])
            body = rows[start:i+1]
            tags = {a[0] for a in body}
            for required in GUIDES[kind][3].split():
                check(tags.intersection(required.split("|")), "Missing "+required)
            transactions.append((kind, body))
            st = None
        elif tag == "GE":
            check(gs and controls and st is None and row == ["GE",str(len(controls)),gs[6]])
            gs = None
        else:
            check(st and tag not in ("ISA","IEA"))
    check(transactions and gs is None and end[1] == str(len(groups)))
    return isa, transactions, comp


def assemble(kind, sender, receiver, number, segments, usage="T", when=None):
    """Wrap a billing system's segment arrays in one interchange."""
    check(kind in GUIDES and isinstance(number,int) and 0 < number <= 999999999)
    check(all(re.fullmatch("[A-Z0-9_-]{2,15}", x) for x in (sender,receiver)))
    check(usage in ("T","P") and isinstance(segments,list))
    for row in segments:
        check(isinstance(row,list) and row and row[0] not in
              ("ISA","GS","ST","SE","GE","IEA") and all(isinstance(x,str)
              and x.isprintable() and "*" not in x and "~" not in x for x in row))
    now = when or dt.datetime.now(dt.timezone.utc)
    code, group, version, _ = GUIDES[kind]
    guide = "005010X"+version
    n = str(number)
    lines = [
        f"ISA*00*          *00*          *ZZ*{sender:<15}*ZZ*{receiver:<15}*{now:%y%m%d}*{now:%H%M}*^*00501*{number:09d}*1*{usage}*:",
        f"GS*{group}*{sender}*{receiver}*{now:%Y%m%d}*{now:%H%M}*{n}*X*{guide}",
        f"ST*{code}*0001*{guide}",
        *("*".join(row) for row in segments),
        f"SE*{len(segments)+2}*0001", "GE*1*"+n, f"IEA*1*{number:09d}",
    ]
    raw = "~".join(lines)+"~"
    parse(raw)
    return raw


def guide_check(raw):
    # Validator diagnostics can contain member data. Never print them.
    try:
        p = subprocess.run([sys.executable, "-c",
            "import pyx12.params,pyx12.x12n_document,sys,io;"
            "sys.exit(0 if pyx12.x12n_document.x12n_document("
            "pyx12.params.params(),io.StringIO(sys.stdin.read()),None,None,None) else 1)"],
            text=True, input=raw, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=20)
        return p.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


if __name__ == "__main__":
    import json
    print(assemble(**json.load(sys.stdin)))
