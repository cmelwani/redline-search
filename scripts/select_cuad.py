"""Pick 80 CUAD contracts for the sample corpus and write samples/cuad_manifest.json.

Run once, by hand, when choosing the corpus; the manifest it writes is
committed, and scripts/fetch_corpus.py uses it to rebuild data/corpus/.
Deterministic: the same CUAD_v1.zip always gives the same manifest.

Rules:
  - skip fragments (under 5,000 characters) and amendments
  - 3 large contracts (150k-350k characters), each of a different type,
    to exercise the big-document path
  - the other 77 are dealt round-robin across contract types, so every
    type is represented; within a type, contracts with the most lawyer
    labels come first (richer evals)

Usage: python scripts/select_cuad.py data/cache/CUAD_v1.zip
"""

import argparse
import hashlib
import itertools
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

ARCHIVE_URL = "https://zenodo.org/records/4595826/files/CUAD_v1.zip?download=1"
TXT_FOLDER = "CUAD_v1/full_contract_txt/"
MANIFEST = Path(__file__).resolve().parent.parent / "samples" / "cuad_manifest.json"

TOTAL = 80
LARGE = 3
MIN_CHARS = 5_000
MAX_CHARS = 150_000  # normal picks stay under this
MAX_LARGE_CHARS = 350_000


def contract_types(names: list[str]) -> dict[str, str]:
    """File stem (lowercased) -> contract type, from the PDF folder layout.

    PDFs live in CUAD_v1/full_contract_pdf/Part_*/<Type>/, e.g.
    "License_Agreements"; the TXT files are flat, so the type comes from here.
    """
    types = {}
    for name in names:
        path = PurePosixPath(name)
        if "full_contract_pdf" in path.parts and path.suffix.lower() == ".pdf":
            folder = path.parent.name  # "License_Agreements", "Joint Venture _ Filing"
            kind = re.sub(r"[ _]*(Agreements?|_ Filing)$", "", folder)
            types[path.stem.lower()] = kind.replace("_", " ").strip()
    return types


def label_counts(zf) -> Counter:
    """Contract title -> number of labeled clause spans."""
    data = json.loads(zf.read("CUAD_v1/CUAD_v1.json"))["data"]
    counts = Counter()
    for doc in data:
        for para in doc["paragraphs"]:
            for qa in para["qas"]:
                counts[doc["title"]] += len(qa["answers"])
    return counts


def candidates(zf) -> list[dict]:
    names = zf.namelist()
    types = contract_types(names)
    labels = label_counts(zf)
    found = []
    for name in sorted(
        n for n in names if n.startswith(TXT_FOLDER) and n.endswith(".txt")
    ):
        stem = PurePosixPath(name).stem
        kind = types.get(stem.lower())
        if kind is None or "amend" in stem.lower():
            continue  # no known type, or an amendment (not a whole contract)
        data = zf.read(name)
        chars = len(data.decode("utf-8"))  # code points, like every position in the API
        if not MIN_CHARS <= chars <= MAX_LARGE_CHARS:
            continue
        found.append(
            {
                "file": name.removeprefix(TXT_FOLDER),
                "type": kind,
                "chars": chars,
                "labels": labels[stem],
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        )
    return found


def best_first(c: dict) -> tuple:
    return (-c["labels"], c["file"])  # most labels first; name breaks ties


def select(cands: list[dict]) -> list[dict]:
    # 1. A few large contracts, one per type.
    large = []
    for c in sorted((c for c in cands if c["chars"] > MAX_CHARS), key=best_first):
        if len(large) < LARGE and c["type"] not in {p["type"] for p in large}:
            large.append(c)

    # 2. Deal the rest round-robin: one per type per round, best first.
    by_type = defaultdict(list)
    for c in sorted((c for c in cands if c["chars"] <= MAX_CHARS), key=best_first):
        by_type[c["type"]].append(c)
    # Bigger types go first in each round, so they get any leftover places.
    order = sorted(by_type, key=lambda t: (-len(by_type[t]), t))

    picked = list(large)
    for round_ in itertools.count():
        if not any(round_ < len(by_type[t]) for t in order):
            break  # every type is exhausted
        for t in order:
            if len(picked) == TOTAL:
                return picked
            if round_ < len(by_type[t]):
                picked.append(by_type[t][round_])
    return picked


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "zip", type=Path, help="CUAD_v1.zip (fetch_corpus.py caches it in data/cache/)"
    )
    args = parser.parse_args()

    with zipfile.ZipFile(args.zip) as zf:
        picked = select(candidates(zf))
    picked.sort(key=lambda c: (c["type"], c["file"]))
    manifest = {
        "source": "CUAD v1, The Atticus Project, https://www.atticusprojectai.org/cuad",
        "license": "CC BY 4.0",
        "archive": {
            "url": ARCHIVE_URL,
            "sha256": hashlib.sha256(args.zip.read_bytes()).hexdigest(),
            "folder": TXT_FOLDER,
        },
        "contracts": picked,
    }
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    per_type = Counter(c["type"] for c in picked)
    total = sum(c["chars"] for c in picked)
    print(
        f"{len(picked)} contracts, {len(per_type)} types, {total / 1e6:.1f}M characters"
    )
    for t, n in sorted(per_type.items()):
        print(f"  {n}  {t}")


if __name__ == "__main__":
    main()
