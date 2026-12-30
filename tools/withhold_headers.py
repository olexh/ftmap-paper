"""Repeat E or A with exact file-header matches withheld from property retrieval."""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
from unittest.mock import patch

from run_revision import ROOT, Config, digest, need, preflight, seed, snapshot, verify_distribution
from revision_evidence import documents, item_record
from ftmap import pipeline
from ftmap.etalon.score import find_summary, score
from ftmap.inventory import inventory
from ftmap.io.layout import build_frame
from ftmap.io.tabular import read_source
from ftmap.plan.client import LlamaClient, server_fingerprint
from ftmap.vocab.catalogue import Catalogue
from ftmap.vocab.shortlist import fold, fold_header, load_lexicon
from ftmap.workspace import open_workspace
import baseline_report as br


def withheld(dictionary, headers):
    # Keep ontology names, labels, role rules, other spellings and fuzzy scoring.
    omit = {fold_header(s) for s in headers if s} - {""}
    return {key: [s for s in words if fold(s) not in omit]
            for key, words in dictionary.items()}


def file_lexicons(cfg, destination):
    """Combine headers across sheets before scoring the file."""
    dictionary = load_lexicon()
    paths, counts = {}, {}
    for ref in inventory("corpus-external"):
        if ref.sha256 in paths:
            continue
        headers = []
        for grid in read_source(ref.path):
            frame = build_frame(grid, ref.path, ref.sha256, ref.source_id, cfg)
            headers.extend(c.header for c in frame.columns)
        kept = withheld(dictionary, headers)
        counts[ref.sha256] = sum(len(dictionary[k]) - len(v) for k, v in kept.items())
        path = destination / (ref.sha256 + ".json")
        path.write_text(json.dumps(kept, ensure_ascii=False))
        paths[ref.sha256] = str(path)
    return paths, counts


def evaluate(arm, work, parent):
    cat = Catalogue.load()
    ws = open_workspace(str(work))
    original = open_workspace(str(parent / "work-A")) if arm == "A" else None
    items = {}
    for label, doc in documents(cat).items():
        summary = find_summary(doc, str(work))
        plan = br._plan_of(ws, summary)
        if original:
            before = find_summary(doc, str(parent / "work-A"))
            prev = br._plan_of(original, before)
            left, right = br.binding_inputs(prev), br.binding_inputs(plan)
            left.pop("shortlists")
            right.pop("shortlists")
            need(left == right, "Upstream decisions differ")
            need(digest(Path(original.source_dir(before["safe_id"])) / "profile.json") ==
                 digest(Path(ws.source_dir(summary["safe_id"])) / "profile.json"), "Profile drift")
        result = score(doc, summary, cat)
        need(result.accounting_valid, "Invalid source ledger")
        record = item_record(doc, result, summary, plan, arm, cat)
        items[label] = {k: record[k] for k in ("columns", "roles", "relations", "schema_ok")}
    return items


def run(arm, parent):
    os.chdir(ROOT)
    need(not parent.is_relative_to(ROOT), "Use a private workspace outside this checkout")
    _, files = preflight()
    version = snapshot()["sha256"]
    cfg = Config.load(str(ROOT / "configs" / (arm + ".toml")))
    out = parent / ("masked-" + arm)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    dictionaries = out / "lexicons"
    dictionaries.mkdir()
    paths, counts = file_lexicons(cfg, dictionaries)
    need(set(paths) == set(files.values()), "Unexpected set of files")
    if arm == "A":
        import httpx
        original = json.loads((parent / "work-A/validated.json").read_bytes())
        if original["snapshot"] != version:
            verify_distribution(original["snapshot"])
        need(original["arm"] == "A" and not original["failed"] and original["cache_sha256"] == digest(parent / "work-A/prompts.jsonl"),
             "A's saved responses are incomplete")
        with httpx.Client(trust_env=False, timeout=10) as client:
            props = client.get(cfg.model_url + "/props").raise_for_status().json()
        need(original["server"] == server_fingerprint(props), "Changed model or server")
        cfg = replace(cfg, live_stages=("binding", "repair"))
        seed("C", out, parent)  # Structure and relation responses only.
    else:
        need(arm == "E" and not cfg.live_stages, "Expected E without a model")
    client = LlamaClient(cfg, cache_path=str(out / "prompts.jsonl"))
    run_source = pipeline.run_source

    def per_file(ref, config, *args, **kwargs):
        return run_source(ref, replace(config, lexicon_path=paths[ref.sha256]), *args, **kwargs)

    with patch.object(pipeline, "run_source", per_file):
        rep = pipeline.run_corpus("corpus-external", cfg, Catalogue.load(), client, str(out))
    need(rep["accounting_valid"] and not rep["incomplete"] and not rep["failed"] and
         not rep["cancelled"] and not rep["duplicates"], "Incomplete or invalid run")
    if arm == "E":
        need(not rep["model_calls"] and not rep["cache_hits"], "Unexpected model use")
    else:
        need(rep["cache_hits"] == original["generated"] - sum(
            x["generated"] for st, x in open_workspace(str(parent / "work-A")).report()["stages"].items()
            if st in cfg.live_stages), "Different structure or relation requests")
        need(rep["model_server"] == original["server"], "Different generating server")
        for stage, row in rep["stages"].items():
            if stage in cfg.live_stages:
                need(not row["hits"], "Unexpected reused property response")
            else:
                need(not row["generated"], "New upstream generation")
    items = evaluate(arm, out, parent)
    need(snapshot()["sha256"] == version, "Implementation changed during the run")
    totals = {m: sum(sum(i[m].values()) for i in items.values())
              for m in ("columns", "roles", "relations")}
    totals["schemas"] = sum(i["schema_ok"] for i in items.values())
    results = dict(arm=arm, removed_per_file=counts, items=items,
                   calls=rep["model_calls"], reused=rep["cache_hits"], totals=totals)
    (out / "results.json").write_text(json.dumps(results, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    print(arm, totals, flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("arm", choices=("A", "E"))
    cli.add_argument("--work", type=Path, required=True)
    args = cli.parse_args()
    os.umask(0o077)
    run(args.arm, args.work.resolve())
