"""Verify and stage the three frozen pilot inputs outside the source tree."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
from urllib.parse import urljoin, urlparse

import httpx
from run_revision import ROOT, digest, need, snapshot

PILOT = ROOT / "evidence/pilot"
MAX_BYTES = 5_000_000


def download(url):
    with httpx.Client(follow_redirects=False, timeout=60, trust_env=False) as client:
        for _ in range(5):
            u = urlparse(url)
            need(u.scheme in ("http", "https") and u.hostname in {"data.gov.ua", "files.data.gov.ua"}
                 and not u.username and not u.password and not u.port, "Unexpected portal address")
            with client.stream("GET", u._replace(scheme="https").geturl()) as response:
                if response.is_redirect:
                    url = urljoin(str(response.url), response.headers["location"])
                    continue
                response.raise_for_status()
                buf = bytearray()
                for part in response.iter_bytes(65536):
                    buf.extend(part)
                    need(len(buf) <= MAX_BYTES, "Pilot exceeds the prespecified size")
                return bytes(buf)
    raise ValueError("Too many redirects")


def stage(out, local=None):
    freeze = json.loads((PILOT / "freeze.json").read_bytes())
    need(freeze["snapshot"] == snapshot()["sha256"], "Implementation has changed")
    for file in ("selection.json", "screening.json", "sources.json"):
        need(digest(PILOT / file) == freeze["hashes"][file], "Pilot metadata has changed")
    need(not out.is_relative_to(ROOT), "Choose an output directory outside this repository")
    sources = json.loads((PILOT / "sources.json").read_bytes())
    need(len(sources) == 3, "Pilot source count changed")
    staged = {}
    for s in sources:
        fn, label = s["file"], s["reference"]
        need(Path(fn).name == fn and Path(label).name == label, "Invalid filename")
        f = PILOT / "reference" / label
        need(digest(f) == freeze["hashes"]["reference/" + label], "Pilot reference has changed")
        raw = (local / fn).read_bytes() if local else download(s["url"])
        need(len(raw) == s["bytes"] <= MAX_BYTES and hashlib.sha256(raw).hexdigest() ==
             s["sha256"] == freeze["hashes"]["inputs/" + fn], "Input changed at publisher: " + fn)
        staged[fn] = (raw, f)
    need(len(staged) == 3, "Duplicate pilot input")
    out.mkdir(mode=0o700, parents=True)
    (out / "inputs").mkdir(mode=0o700)
    (out / "reference").mkdir(mode=0o700)
    for fn, (raw, ref) in staged.items():
        (out / "inputs" / fn).write_bytes(raw)
        shutil.copyfile(ref, out / "reference" / ref.name)
    print("Staged three verified sources and provisional reference files")


if __name__ == "__main__":
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("out", type=Path)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local", type=Path, help="Directory containing the three named files")
    mode.add_argument("--fetch", action="store_true", help="Fetch the public resources over HTTPS")
    args = ap.parse_args()
    stage(args.out.resolve(), args.local)
