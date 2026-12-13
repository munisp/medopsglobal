"""Offline chart preparation. Use only in an authorized, isolated workspace."""

import argparse, json, subprocess, tempfile
from pathlib import Path


def run(*args):
    result = subprocess.run(args, capture_output=True, check=True, timeout=90)
    if len(result.stdout) > 1000000:
        raise ValueError("Oversize extraction")
    return result.stdout.decode("utf-8")


def prepare(path, claim, source, ocr=False):
    path = Path(path).resolve(strict=True)
    if not path.is_file() or not 0 < path.stat().st_size <= 10000000:
        raise ValueError("Check size")
    ext = path.suffix.lower()
    if ext == ".txt":
        body = path.read_text(encoding="utf-8")
    elif ext == ".pdf":
        import re

        count = int(re.search(r"Pages:\s+(\d+)", run("pdfinfo", str(path)))[1])
        if not 0 < count <= 20:
            raise ValueError("Split document")
        pages = []
        with tempfile.TemporaryDirectory() as tmp:
            for i in range(1, count + 1):
                opts = ("-f", str(i), "-l", str(i))
                content = "" if ocr else run("pdftotext", *opts, str(path), "-").strip()
                if not content:
                    prefix = str(Path(tmp) / "scan")
                    run(
                        "pdftoppm",
                        *opts,
                        "-scale-to",
                        "2400",
                        "-singlefile",
                        "-png",
                        str(path),
                        prefix
                    )
                    content = run("tesseract", prefix + ".png", "stdout").strip()
                if not content:
                    raise ValueError("Unreadable page")
                pages.append(content)
        body = "\f".join(pages)
    elif ext in (".tif", ".tiff", ".png", ".jpg", ".jpeg"):
        body = run("tesseract", str(path), "stdout")
    else:
        raise ValueError("Unsupported format")
    if not body.strip() or len(body) > 180000:
        raise ValueError("Review extraction length")
    return dict(claim=claim, source=source, body=body)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    for key in ("file", "claim", "source", "output"):
        ap.add_argument(key)
    ap.add_argument("--ocr", action="store_true")
    args = ap.parse_args()
    import os

    os.umask(0o077)
    result = prepare(args.file, args.claim, args.source, args.ocr)
    with open(args.output, "x", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False)
