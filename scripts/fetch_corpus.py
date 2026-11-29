"""Download the sample corpus into data/corpus/ (git-ignored).

The manifests in samples/ are committed and are the source of truth; the
contract files are not. This script rebuilds them on any machine:

  CUAD (80 contracts)        samples/cuad_manifest.json
      downloads CUAD_v1.zip once into data/cache/, checks its sha256,
      and copies the listed TXT files straight out of the zip
  Common Paper (10)          samples/commonpaper_manifest.json
      downloads each agreement at a pinned commit, checks its sha256,
      and converts its Markdown/HTML to plain text

Every file is checked against the manifest's sha256, so a changed source
stops the script instead of silently giving a different corpus. Re-running
is cheap: files already in place are skipped.

Usage: python scripts/fetch_corpus.py
"""

import hashlib
import html
import json
import re
import ssl
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "samples"
CACHE = ROOT / "data" / "cache"
CORPUS = ROOT / "data" / "corpus"


class ChecksumError(Exception):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check(data: bytes, expected: str, what: str) -> None:
    actual = sha256(data)
    if actual != expected:
        raise ChecksumError(f"{what}: expected sha256 {expected}, got {actual}")


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "corpus-fetch"})
    with urllib.request.urlopen(request, timeout=120, context=tls()) as response:
        return response.read()


def tls() -> ssl.SSLContext:
    """Verify HTTPS with certifi's CA bundle when available.

    Python from python.org on macOS ships without root certificates, so the
    default context fails there; certifi (in requirements.txt) fixes that.
    """
    try:
        import certifi
    except ImportError:
        return ssl.create_default_context()
    return ssl.create_default_context(cafile=certifi.where())


# ---------- CUAD ----------


def fetch_cuad() -> int:
    manifest = json.loads((SAMPLES / "cuad_manifest.json").read_text(encoding="utf-8"))
    archive = manifest["archive"]
    out_dir = CORPUS / "cuad"
    out_dir.mkdir(parents=True, exist_ok=True)

    wanted = [c for c in manifest["contracts"] if not (out_dir / c["file"]).exists()]
    if not wanted:
        return 0  # everything already in place; no need to touch the zip

    zip_path = CACHE / "CUAD_v1.zip"
    if not zip_path.exists():
        print(f"Downloading CUAD v1 (~106 MB) from {archive['url']}")
        CACHE.mkdir(parents=True, exist_ok=True)
        data = download(archive["url"])
        check(data, archive["sha256"], "CUAD_v1.zip")
        zip_path.write_bytes(data)
    # (A cached zip was checked when it was downloaded; each file is checked below.)

    with zipfile.ZipFile(zip_path) as zf:
        for c in wanted:
            data = zf.read(archive["folder"] + c["file"])
            check(data, c["sha256"], c["file"])
            (out_dir / c["file"]).write_bytes(data)
    return len(wanted)


# ---------- Common Paper ----------


def fetch_commonpaper() -> int:
    manifest = json.loads(
        (SAMPLES / "commonpaper_manifest.json").read_text(encoding="utf-8")
    )
    out_dir = CORPUS / "commonpaper"
    out_dir.mkdir(parents=True, exist_ok=True)

    written = 0
    for a in manifest["agreements"]:
        out = out_dir / (a["repo"].split("/")[1] + ".txt")
        if out.exists():
            continue
        url = f"https://raw.githubusercontent.com/{a['repo']}/{a['commit']}/{a['path']}"
        data = download(url)
        check(data, a["sha256"], url)  # checks the original, before conversion
        out.write_text(
            markdown_to_text(data.decode("utf-8"), a["title"]), encoding="utf-8"
        )
        written += 1
    return written


def markdown_to_text(md: str, title: str) -> str:
    """Plain text from Common Paper's Markdown: the words stay, the markup goes.

    Their files use <span> tags for cross-references, **bold** headings,
    [text](url) and <https://...> links, # headings, and nested Markdown
    lists for clause numbering. CC BY: this conversion is noted in
    ATTRIBUTION.md.
    """
    text = number_subsections(md)
    text = re.sub(r"<(https?://[^>]+)>", r"\1", text)  # <https://x> -> https://x
    text = re.sub(r"<[^>]+>", "", text)  # every other tag (<span ...>, </span>)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)  # [text](url) -> text
    text = text.replace("**", "")
    text = re.sub(r"(?m)^#+\s*", "", text)  # "# Heading" -> "Heading"
    text = re.sub(r"(?m)^[ \t]+", "", text)  # nesting indentation
    text = html.unescape(text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip() + "\n"
    if not text.startswith(title):
        text = title + "\n\n" + text  # e.g. the NDA's file starts "Standard Terms"
    return text


def number_subsections(md: str) -> str:
    """Write out the numbers that Markdown list nesting only implies.

    A section is a numbered item at the margin ("1. Service"); a subsection
    is a numbered item indented 4 spaces under it ("    2. Support"), which
    becomes "1.2 Support". Lettered items ("a.") already carry their label.
    """
    section = None
    lines = []
    for line in md.splitlines():
        if m := re.match(r"(\d+)\.\s", line):
            section = m.group(1)
        elif section and (m := re.match(r" {4}(\d+)\.\s+", line)):
            line = f"{section}.{m.group(1)} " + line[m.end() :]
        lines.append(line)
    return "\n".join(lines)


def main() -> None:
    try:
        cuad = fetch_cuad()
        commonpaper = fetch_commonpaper()
    except ChecksumError as e:
        sys.exit(f"Checksum mismatch, nothing more written. {e}")
    print(f"CUAD: {cuad} new, Common Paper: {commonpaper} new -> {CORPUS}")


if __name__ == "__main__":
    main()
