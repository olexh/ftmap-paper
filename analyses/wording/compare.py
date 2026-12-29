"""Check the two C runs or re-tabulate the value-free evidence in this directory.

    python compare.py
    python compare.py /path/to/primary-runs /path/to/wording-test > fresh.json
Run the second command from the reconstructed ftmap-paper root, in the locked environment.
"""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
METRICS = ("columns", "roles", "relations", "schemas")


def check(ok, message):
    if not ok:
        raise ValueError(message)


def compare(evidence):
    first = evidence["original"]
    second = evidence["reworded"]
    check(first.keys() == second.keys(), "Source sets differ")
    data = {}
    for metric in METRICS:
        outcomes = Counter()
        for source, original in first.items():
            x, y = original[metric], second[source][metric]
            check(x.keys() == y.keys(), "Item sets differ")
            for item, p in x.items():
                q = y[item]
                check(type(p) is bool and type(q) is bool, "Non-binary outcome")
                outcomes[p, q] += 1
        both, left, right, neither = (outcomes[p] for p in [(True, True), (True, False),
                                                              (False, True), (False, False)])
        data[metric] = dict(both=both, original_only=left, reworded_only=right, neither=neither,
                            original=both + left, reworded=both + right, n=sum(outcomes.values()))
    return data


def audit(original, reworded):
    sys.path.insert(0, str(Path.cwd() / "tools"))
    import revision_evidence as ev
    from cwording import BINDING_SYSTEM, NEW

    from ftmap.plan.client import stage_of
    cat = ev.Catalogue.load()
    docs = ev.documents(cat)
    ev.preflight()
    output = {"runs": {}}
    upstream, prompts = {}, {}
    for label, base, prompt in (("original", original, BINDING_SYSTEM), ("reworded", reworded, NEW)):
        items, plans, metadata, _ = ev.analyze_one("C", base, docs, cat)
        check(not metadata["failed"] and metadata["accounting_valid"], "Incomplete run")
        output[label] = {
            source: dict(columns=d["columns"], roles=d["roles"], relations=d["relations"],
                         schemas={"row": d["schema_ok"]}) for source, d in items.items()
        }
        upstream[label] = plans
        requests = defaultdict(list)
        with (base / "work-C" / "prompts.jsonl").open(encoding="utf-8") as src:
            for line in src:
                row = json.loads(line)
                stage = stage_of(row["user"])
                if stage in {"binding", "repair"}:
                    check(row["system"] == prompt, "Incorrect system message")
                    check(all("|" not in entry["binding"] for entry in row["response"]["bindings"]),
                          "Entity-property pair in property mode")
                requests[stage].append(row)
        prompts[label] = requests
        output["runs"][label] = {k: metadata[k] for k in ("snapshot", "run_id", "sources_scored",
            "config_sha256", "model_revision", "server", "generated", "hits", "score_sha256")}
        output["runs"][label]["binding_requests"] = len(requests["binding"])
        output["runs"][label]["repair_requests"] = len(requests["repair"])
    check(upstream["original"] == upstream["reworded"], "Profiles, plans or candidates differ")
    for k in ["config_sha256", "model_revision", "server", "snapshot"]:
        check(output["runs"]["original"][k] == output["runs"]["reworded"][k], k + " changed")
    for stage in ("structure", "edge", "split"):
        check(prompts["original"][stage] == prompts["reworded"][stage], "Different stage " + stage)
    for c in prompts.values():
        c["binding"] = [r["user"] for r in c["binding"]]
    check(prompts["original"]["binding"] == prompts["reworded"]["binding"],
          "Initial data messages differ")
    output["paired"] = compare(output)
    return output


if __name__ == "__main__":
    if len(sys.argv) == 1:
        payload = json.loads((HERE / "comparison.json").read_bytes())
        result = compare(payload)
        check(payload["paired"] == result, "Published counts differ from underlying items")
    elif len(sys.argv) == 3:
        result = audit(*(Path(s).resolve() for s in sys.argv[1:]))
    else:
        sys.exit(__doc__)
    print(json.dumps(result, sort_keys=True, ensure_ascii=False, indent=2))
