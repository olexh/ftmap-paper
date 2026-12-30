"""Recreate the local debtor sample from the publisher's archived ZIP (Python 3.11+)."""
from __future__ import annotations

import argparse
import hashlib
from itertools import islice
import os
from pathlib import Path
import tempfile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "corpus-external/person-graph/ua_enforcement_debtors_2026-09-02_every200th.csv"
URL = ("https://data.gov.ua/dataset/783b9b50-faba-4cc9-a393-60485e395b1d/"
       "resource/e6ea76c1-01f4-4bd0-a282-7d92d6ecc2a1/versions/1016/download")
ARCHIVE_SIZE = 738342979
ARCHIVE_SHA = "64f61394a4a9029f2b93485e49e856c72bc46d4f4b11176bbceda2197a799cd0"
SAMPLE_SHA = "50562a64134ef007c959eb08a82f94f162b16d11d78c542754b4ff2005f360d2"
MEMBER = "29-ex_csv_erb.csv"


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sample(source, target):
    # The original extraction counted the header as line 1.
    target.write(next(source))
    count = 0
    for line in islice(source, 198, None, 200):
        target.write(line)
        count += 1
    return count


def prepare(archive, destination):
    if archive.stat().st_size != ARCHIVE_SIZE or sha256(archive) != ARCHIVE_SHA:
        raise ValueError("Archive differs from data.gov.ua version 1016")
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        partial = Path(tmp) / "sample"
        with ZipFile(archive) as z, z.open(MEMBER) as source, partial.open("xb") as target:
            count = sample(source, target)
        if count != 52737 or sha256(partial) != SAMPLE_SHA:
            raise ValueError("The extracted sample does not match the study")
        partial.chmod(0o600)
        os.link(partial, destination)  # Never overwrite an existing input.


def download(archive):
    import httpx

    with httpx.stream("GET", URL, timeout=180, trust_env=False) as source, archive.open("xb") as target:
        source.raise_for_status()
        for block in source.iter_bytes(1024 * 1024):
            if target.tell() + len(block) > ARCHIVE_SIZE:
                raise ValueError("Unexpected archive size")
            target.write(block)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    option = parser.add_mutually_exclusive_group(required=True)
    option.add_argument("--archive", type=Path, help="local copy of the archived ZIP")
    option.add_argument("--download", action="store_true", help="download version 1016 (738 MB)")
    args = parser.parse_args()
    if SAMPLE.exists():
        if sha256(SAMPLE) != SAMPLE_SHA:
            parser.error("A different local file exists. Move it aside before proceeding.")
    else:
        SAMPLE.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as tmp:
            archive = args.archive or Path(tmp) / "publisher.zip"
            if args.download:
                download(archive)
            prepare(archive, SAMPLE)
    print(f"Verified 52,737 records, SHA-256 {SAMPLE_SHA}")


if __name__ == "__main__":
    main()
