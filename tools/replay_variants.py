"""Verify a strict replay or measure 12/48 candidates on A's original structure."""
from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import httpx
from ftmap.config import Config
from ftmap.etalon.score import find_summary, score
from ftmap.plan.client import server_fingerprint
from ftmap.vocab.catalogue import Catalogue
from ftmap.workspace import open_workspace
import baseline_report as br
from revision_evidence import documents, item_record, write
from revision_stats import summarize
from run_revision import ROOT, GOLD, UPSTREAM, check, digest, need, preflight, seed, snapshot, verify_distribution


def variant_config(a_path, dest, k):
    stages = () if k == 24 else ("binding", "repair")
    base = a_path.read_text()
    changed = re.sub(r"(?m)^live_stages = .*", "live_stages = " + json.dumps(stages), base)
    changed = changed.replace("shortlist_size = 24", f"shortlist_size = {k}")
    with dest.open("x") as f:
        f.write(changed)
    cfg = Config.load(str(dest))
    need(cfg == replace(Config.load(str(a_path)), live_stages=stages, shortlist_size=k),
         "Only the size and generation permission may change")
    return cfg


def compare_plans(orig, out, scores, replay):
    cat = Catalogue.load()
    a = open_workspace(str(orig))
    b = open_workspace(str(out))
    items = {}
    for name, doc in documents(cat).items():
        if name not in scores:
            items[name] = item_record(doc)
            continue
        old, new = find_summary(doc, str(orig)), find_summary(doc, str(out))
        p, q = br._plan_of(a, old), br._plan_of(b, new)
        x, y = br.binding_inputs(p), br.binding_inputs(q)
        x.pop("shortlists")
        y.pop("shortlists")
        need(x == y, "Upstream decisions changed")
        need(digest(Path(a.source_dir(old["safe_id"])) / "profile.json") ==
             digest(Path(b.source_dir(new["safe_id"])) / "profile.json"), "Profile drift")
        fresh = score(doc, new, cat)
        need(fresh.accounting_valid is True and fresh.totals() == scores[name], "Score differs from the evaluator")
        items[name] = item_record(doc, fresh, new, q, "A", cat)
        if replay:
            need(p == q, "Different intermediate plan on replay")
            need(old["structure"] == new["structure"], "Different final plan on replay")
    return items


def run(parent, k, export):
    os.chdir(ROOT)
    expected, _ = preflight()
    frozen = snapshot()["sha256"]
    a = parent / "work-A"
    ref = json.loads((a / "validated.json").read_bytes())
    if frozen != ref["snapshot"]:
        verify_distribution(ref["snapshot"])
    need(not ref["failed"] and
         ref["cache_sha256"] == digest(a / "prompts.jsonl") and
         ref["score_sha256"] == digest(a / "score.json"), "A has changed")
    replay = k == 24
    variant = "replay" if replay else f"k{k}"
    out = parent / ("work-" + variant)
    target = export / (variant + ".json")
    need(not out.exists() and not target.exists(), "Refusing to overwrite an experiment")
    need(shutil.disk_usage(parent).free >= 10_000_000_000, "Insufficient working space")
    out.mkdir(mode=0o700)
    path = out / "ftmap.toml"
    cfg = variant_config(ROOT / "configs/A.toml", path, k)
    if replay:
        shutil.copyfile(a / "prompts.jsonl", out / "prompts.jsonl")
    else:
        with httpx.Client(timeout=10, trust_env=False) as c:
            props = c.get(cfg.model_url + "/props").raise_for_status().json()
            need(server_fingerprint(props) == ref["server"], "Deployment changed")
        # The sensitivity variants share C's cache policy, but use A's pair binding.
        seed("C", out, parent)
    start = datetime.now(timezone.utc).isoformat()
    print("Starting", variant, start, flush=True)
    env = dict(os.environ, NO_PROXY="*", no_proxy="*", PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=str(ROOT / "src"))
    cmd = [sys.executable, "-m", "ftmap.cli"]
    with (out / "run.log").open("xb") as log:
        subprocess.run([*cmd, "run", "corpus-external", "--config", str(path), "--out", str(out)],
                       stdout=log, stderr=subprocess.STDOUT, env=env, check=True)
    with (out / "score.json").open("xb") as dst, (out / "score.err").open("xb") as err:
        subprocess.run([*cmd, "etalon", str(GOLD), "--out", str(out), "--json"],
                       stdout=dst, stderr=err, env=env, check=True)
    report = open_workspace(str(out)).report()
    scores = json.loads((out / "score.json").read_bytes())
    need(report["model_server"] == ref["server"], "Different generating server")
    if replay:
        need(report["model_calls"] == 0 and report["cache_hits"] == ref["generated"]
             and report["accounting_valid"] and not report["incomplete"] and not report["cancelled"]
             and report["config"] == cfg.as_manifest() and report["declined"] == ref["declined"]
             and not report["failed"] and expected == scores.keys(), "Incomplete replay")
        need(scores == json.loads((a / "score.json").read_bytes()), "Different scores on replay")
        need(ref["cache_sha256"] == digest(out / "prompts.jsonl"), "Replay wrote to cache")
        failed = []
    else:
        failed = check("C", report, cfg, scores, expected)
        counts = open_workspace(str(a)).report()["stages"]
        for stage in UPSTREAM:
            need(counts[stage]["generated"] == report["stages"][stage]["hits"],
                 "Missed upstream request")
    items = compare_plans(a, out, scores, replay)
    summary = summarize(items)
    need(frozen == snapshot()["sha256"], "Frozen implementation changed")
    meta = dict(variant=variant, k=k, started_utc=start, snapshot=frozen,
                run_id=report["run_id"], parent=ref["run_id"], failed=failed,
                config_sha256=digest(path), script_sha256=digest(Path(__file__)),
                sources_scored=len(scores), stages=report["stages"], server=report["model_server"],
                generated=report["model_calls"], hits=report["cache_hits"],
                score_sha256=digest(out / "score.json"), summary=summary,
                upstream_inputs_equal=True, items=items)
    if replay:
        meta.update(scores_equal=True, intermediate_plans_equal=True, final_structures_equal=True)
    export.mkdir(mode=0o700, parents=True, exist_ok=True)
    write(target, meta)
    print(variant, "columns", summary["columns"]["x"], "generated", meta["generated"],
          "hits", meta["hits"], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("parent", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("sizes", type=int, nargs="+", choices=(12, 24, 48),
                        help="24 strictly replays the complete cache of A")
    args = parser.parse_args()
    os.umask(0o077)
    for size in args.sizes:
        run(args.parent.resolve(), size, args.out.resolve())
