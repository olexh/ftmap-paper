"""Execute one or more paper configurations in new, private workspaces."""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

import httpx
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import baseline_report as br
from prepare_debtors import SAMPLE
from ftmap.config import Config
from ftmap.plan.client import stage_of, server_fingerprint
from ftmap.workspace import open_workspace

GOLD = ROOT / "docs/measurements/etalon"
UPSTREAM = {"structure", "split", "edge"}
REUSE = {"C": UPSTREAM, "D": UPSTREAM | {"binding"}, "F": UPSTREAM}
ARMS = "ABCDEFG"
MODEL = "gemma-4-26B-A4B-it-UD-Q4_K_XL.gguf"
MODEL_HASH = "ef728c8e0c337fd1067b947af006e38a9ef2419e56feced4fd29b4bf0636e30c"


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def snapshot():
    """Fingerprint executable sources, configuration and the exact inputs."""
    paths = [p for p in (ROOT / "src/ftmap").rglob("*")
             if p.is_file() and p.suffix in (".py", ".toml", ".json")]
    paths += list((ROOT / "configs").glob("*.toml"))
    paths += [ROOT / "uv.lock", ROOT / "pyproject.toml", ROOT / "configs/PROTOCOL.md"]
    paths += list(GOLD.glob("*.etalon.yaml"))
    paths += [ROOT / "tools/baseline_sources.json", ROOT / "tools/baseline_report.py"]
    hashes = {p.relative_to(ROOT).as_posix(): digest(p) for p in sorted(paths)}
    return {"files": hashes, "sha256": hashlib.sha256(
        json.dumps(hashes, sort_keys=True).encode()).hexdigest()}


def verify_distribution(study_digest):
    """Keep the original run hashes and check the documented distribution separately."""
    info = json.loads((ROOT / "evidence/distribution.json").read_bytes())
    need(study_digest == info["study_sha256"] and snapshot()["sha256"] == info["checkout_sha256"],
         "Implementation differs from the recorded release")


def preflight():
    """A run must not accidentally include any file outside the frozen corpus."""
    fixture = br.load_fixture()
    br.check_etalons(str(GOLD), fixture)
    files, labels = {}, set()
    for entry in fixture["etalons"]:
        source = yaml.safe_load((GOLD / entry["file"]).read_bytes())["source"]
        label = source["path"] + ("#" + source["sheet"] if source.get("sheet") else "")
        need(label == entry["source"] and label not in labels, "Duplicate or changed source")
        labels.add(label)
        path = ROOT / source["path"]
        need(path.resolve().is_relative_to(ROOT / "corpus-external"), "Unexpected input path")
        need(files.setdefault(source["path"], source["sha256"]) == source["sha256"],
             "Different hashes for sheets of one file")
    need(SAMPLE.is_file(), "Missing local input. Run python tools/prepare_debtors.py --download")
    actual = {p.relative_to(ROOT).as_posix() for p in (ROOT / "corpus-external").rglob("*")
              if p.is_file() and p.name not in {".DS_Store", "SOURCES.md"}}
    need(len(labels) == 19 and len(files) == 16 and set(files) == actual,
         "Expected exactly the public measurement corpus and 19 gold sources")
    for name, expected in files.items():
        need(digest(ROOT / name) == expected, "Corpus file changed: " + name)
    return labels, files


def seed(arm, out, parent):
    """Never seed live binding or repair with a cache entry from A."""
    allowed = REUSE.get(arm, set())
    with (out / "prompts.jsonl").open("x", encoding="utf-8") as dst:
        if allowed:
            with (parent / "work-A/prompts.jsonl").open(encoding="utf-8") as src:
                for line in src:
                    record = json.loads(line)
                    if stage_of(record["user"]) in allowed:
                        dst.write(line)


def check(arm, rep, cfg, scores, expected):
    need(rep["config"] == cfg.as_manifest(), "Unexpected runtime configuration")
    need(rep["accounting_valid"] is True and not rep["cancelled"], "Invalid or cancelled run")
    need(rep["sources"] + rep["failed"] == 21 and not rep["duplicates"], "Source drift")
    need(rep["incomplete"] == bool(rep["failed"]), "Inconsistent completion flag")
    failed = set()
    for row in rep["failures"]:
        path = Path(row["path"]).resolve().relative_to(ROOT).as_posix()
        failed.add(path + ("#" + row["sheet"] if row.get("sheet") else ""))
    need(len(failed) == rep["failed"] and failed == expected - scores.keys()
         and scores.keys() <= expected, "Unexplained missing, failed or extra sources")
    need(all(s["accounting_valid"] is True and s["versions"]["evaluator"] == 6
             for s in scores.values()), "Invalid score or ledger")
    for stage, row in rep["stages"].items():
        if stage not in cfg.live_stages:
            need(row["generated"] == 0, "Unexpected model generation")
        if stage not in REUSE.get(arm, set()):
            need(row["hits"] == 0, "Unexpected cache reuse")
        if stage not in cfg.live_stages and stage not in REUSE.get(arm, set()):
            need(row["attempts"] == 0, "Forbidden model stage")
        if stage in REUSE.get(arm, set()):
            need(row["hits"] == row["attempts"], "Incomplete replay")
    need(bool(rep["model_calls"]) == (arm in "ABCG" or
         (arm == "D" and bool(rep["stages"]["repair"]["generated"]))),
         "Unexpected generation count")
    if arm in REUSE:
        need(rep["cache_hits"] > 0, "Upstream results were not reused")
    if arm != "E":
        need(rep["model_id"] == cfg.model_identity, "Wrong model")
    return sorted(failed)


def execute(arm, parent):
    os.chdir(ROOT)
    cfgpath = ROOT / "configs" / (arm + ".toml")
    cfg = Config.load(str(cfgpath))
    expected, files = preflight()
    frozen = snapshot()
    out = parent / ("work-" + arm)
    need(not out.exists(), f"Refusing to overwrite {out}")
    if arm in REUSE:
        a = json.loads((parent / "work-A/validated.json").read_text())
        need(not a["failed"] and a["snapshot"] == frozen["sha256"], "A is incomplete or changed")
    if cfg.live_stages:
        with httpx.Client(trust_env=False, timeout=10) as client:
            props = client.get(cfg.model_url + "/props").raise_for_status().json()
        need(props.get("model_alias") == cfg.model_identity
             and Path(props["model_path"]).name == MODEL
             and props["total_slots"] == 1
             and props["default_generation_settings"]["n_ctx"] == 32768
             and "10360" in str(props["build_info"]), "Wrong model deployment")
        if arm != "A":
            reference = json.loads((parent / "work-A/validated.json").read_text())
            need(reference["server"] == server_fingerprint(props), "Changed model server")
    if shutil.disk_usage(parent).free < 10_000_000_000:
        raise RuntimeError("Insufficient working space")
    out.mkdir(mode=0o700)
    seed(arm, out, parent)
    shutil.copyfile(cfgpath, out / "ftmap.toml")
    provenance = {
        "arm": arm, "started_utc": datetime.now(timezone.utc).isoformat(),
        "input_sha256": files, "snapshot": frozen, "runner_sha256": digest(Path(__file__)),
        "python": platform.python_version(),
        "packages": {p: importlib.metadata.version(p) for p in
                     ("followthemoney", "rigour", "rapidfuzz", "openpyxl", "xlrd", "httpx", "PyICU")},
        "cache_sha256_before": digest(out / "prompts.jsonl"),
    }
    (out / "arm.json").write_text(json.dumps(provenance, indent=2) + "\n")
    start = time.monotonic()
    env = dict(os.environ, NO_PROXY="*", no_proxy="*", PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=str(ROOT / "src"))
    cmd = [sys.executable, "-m", "ftmap.cli"]
    print(f"Starting {arm} at {provenance['started_utc']}", flush=True)
    with (out / "run.log").open("xb") as log:
        subprocess.run([*cmd, "run", "corpus-external", "--config", str(cfgpath), "--out", str(out)],
                       stdout=log, stderr=subprocess.STDOUT, check=True, env=env)
    elapsed = time.monotonic() - start
    with (out / "score.json").open("xb") as score, (out / "score.err").open("xb") as err:
        subprocess.run([*cmd, "etalon", str(GOLD), "--out", str(out), "--json"],
                       stdout=score, stderr=err, check=True, env=env)
    scores = json.loads((out / "score.json").read_text())
    report = open_workspace(str(out)).report()
    failed = check(arm, report, cfg, scores, expected)
    need(frozen == snapshot(), "Sources or configuration changed during this run")
    info = dict(arm=arm, snapshot=frozen["sha256"], run_id=report["run_id"],
                sources_scored=len(scores), failed=failed, declined=report["declined"],
                seconds=round(elapsed, 2), server=report["model_server"],
                generated=report["model_calls"], hits=report["cache_hits"],
                cache_sha256=digest(out / "prompts.jsonl"), score_sha256=digest(out / "score.json"),
                columns=sum(s["columns"]["correct"] for s in scores.values()),
                roles=sum(s["entities"]["matched"] for s in scores.values()),
                relations=sum(s["edges"]["found"] for s in scores.values()),
                subjects=sum(s["subject_effective"] in ("SUBJECT-AGREE", "SUBJECT-ACCEPTABLE")
                             for s in scores.values()))
    (out / "validated.json").write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(info, ensure_ascii=False), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True, help="Private parent of work-A etc.")
    ap.add_argument("arms", nargs="+", choices=list(ARMS))
    args = ap.parse_args()
    os.umask(0o077)
    parent = args.out.resolve()
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    for arm in args.arms:
        execute(arm, parent)


if __name__ == "__main__":
    main()
