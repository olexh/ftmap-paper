"""Read only the item and metadata fields needed for the example in Sections 3.2–3.5.

python trace.py /path/to/main-experiments
Workspaces produced by a fresh generation can give different answers. Do not distribute
the workspaces. This script exports no cell contents, model explanations or local paths.
"""
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

SOURCE = "50562a64134ef007c959eb08a82f94f162b16d11d78c542754b4ff2005f360d2"


def read(path):
    return json.loads(path.read_bytes())


def selected(row, *fields):
    return {k: row[k] for k in fields}


def check(test, reason):
    if not test:
        raise ValueError(reason)


def one(work):
    marker = read(work / "validated.json")
    check(marker["sources_scored"] == 19 and not marker["failed"], "Incomplete workspace")
    for filename, key in (("score.json", "score_sha256"), ("prompts.jsonl", "cache_sha256")):
        with (work / filename).open("rb") as stream:
            check(hashlib.file_digest(stream, "sha256").hexdigest() == marker[key], "Changed input")
    roots = [p.parent for p in (work / "sources").rglob("summary.json")
             if read(p).get("source", {}).get("sha256") == SOURCE]
    check(len(roots) == 1, "Expected exactly one matching table")
    root = roots[0]
    summary = read(root / "summary.json")
    check(summary["run_id"] == marker["run_id"], "Unexpected run")
    plan, final = read(root / "plan.json"), read(root / "plan.validated.json")
    decisions = final["decisions"]
    column_log = [selected(r, "column", "entity", "prop", "decided_by", "verdict")
                  for r in decisions if r["column"] == "c6" and r["entity"] == "c6"]
    rejected = [r["column"] for r in decisions
                if r["prop"] == "Associate" and r["verdict"] == "rejected"]
    with (root / "statements.csv").open(encoding="utf-8", newline="") as src:
        fields = ("schema", "prop", "column_id", "plan_entity", "decided_by")
        totals = Counter(tuple(r[name] for name in fields)
                         for r in csv.DictReader(src) if r["column_id"] == "c6")
        meta = [dict(zip(fields, key), count=n) for key, n in sorted(totals.items())]
    result = {
        "run_id": marker["run_id"], "effective_schema": final["subject"],
        "initial_link_types": dict(Counter(r["schema"] for r in plan["edges"])),
        "rejected_associate_links": len(rejected),
        "final_links": [selected(r, "schema", "source", "target") for r in final["edges"]],
        "decisions_for_officer": column_log, "officer_statement_groups": meta,
    }
    return plan, result


def extract(runs):
    first, a = one(runs / "work-A")
    other, d = one(runs / "work-D")
    for field in ("subject", "entities", "edges", "rounds", "bindings"):
        check(first[field] == other[field], "Initial plans differ for " + field)
    offers = [pair for cycle in first["rounds"] for pair in cycle["pairs"].get("c6", [])]
    return {
        "source_sha256": SOURCE, "same_initial_plan": True,
        "declared_schema": first["subject"], "officer_options": len(offers),
        "person_name_options": [t for t in offers if t.endswith("|Person:name")],
        "initial_binding": [selected(r, "column", "entity", "prop") for r in first["bindings"]
                            if r["column"] == "c6"],
        "A": a, "D": d,
    }


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(json.dumps(extract(Path(sys.argv[1])), ensure_ascii=False, sort_keys=True, indent=2))
