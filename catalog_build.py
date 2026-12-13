"""Build a dated CSV from reviewed, extracted CMS files plus supplemental edits."""
import argparse
import csv
from hashlib import sha256
from pathlib import Path
import re
from coding import catalog
from x12 import check


def records(system, lines):
    for line in lines:
        if not line.strip():
            continue
        if system=="DX":
            check(re.match(r"^\d{5} .{7} [01] ",line), "Expected ICD-10-CM order file")
            if line[14]=="0":
                continue
            code = line[6:13].strip()
            check(re.fullmatch("[A-Z][0-9][A-Z0-9]{1,5}",code), "Invalid DX record")
        else:
            code = line.split()[0]
            check(re.fullmatch("[0-9A-HJ-NP-Z]{7}",code), "Invalid PCS record")
        yield code


def build(manifest, output):
    import json
    import io
    inputs = json.loads(Path(manifest).read_text())
    buf = io.StringIO()
    writer = csv.writer(buf,lineterminator="\n")
    writer.writerow(["system","code","start","end","max_units"])
    for source in inputs:
        path = Path(manifest).parent / source["file"]
        digest = source["sha256"]
        system = source["system"]
        if system=="CSV":
            for (kind,code),periods in catalog(path,digest).items():
                for start,end,cap in periods:
                    writer.writerow([kind,code,start,end,cap or ""])
        else:
            check(system in ("DX","PCS"), "Unknown input")
            raw = path.read_bytes()
            check(sha256(raw).hexdigest()==digest,"Source digest mismatch")
            codes = list(records(system,raw.decode("utf-8-sig").splitlines()))
            check(len(codes)==source["count"] and codes,"Unexpected code count")
            for code in codes:
                writer.writerow([system,code,source["start"],source["end"],""])
    raw = buf.getvalue().encode()
    digest = sha256(raw).hexdigest()
    with Path(output).open("xb") as f:
        try:
            f.write(raw)
            f.flush()
            catalog(output,digest)
        except Exception:
            Path(output).unlink()
            raise
    return digest


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest")
    parser.add_argument("output")
    print(build(**vars(parser.parse_args())))
