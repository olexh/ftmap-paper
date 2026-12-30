"""Check the paper against the seven configurations in evidence/repeat. Standard library only."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import median

from revision_stats import compare, require, summarize

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"
METRICS = ("columns", "roles", "relations", "schemas")


def read(path):
    return json.loads(path.read_bytes())


def execution_rows(work, inputs, labels):
    """Export only counts from A. Do not copy samples, prompts, identifiers or paths."""
    rows = {}
    root = work / "work-A"
    run = read(root / "validated.json")
    require(run["arm"] == "A" and not run["failed"], "Expected a completed run of A")
    for path in (root / "sources").rglob("summary.json"):
        summary = read(path)
        source = summary["source"]
        require(summary["run_id"] == run["run_id"], "Mixed runs in work-A")
        if summary["declined"]:
            require(source["records"] == 0, "Nonempty source declined")
            continue
        matches = [key for key in labels
                   if inputs[key.partition("#")[0]] == source["sha256"]
                   and ("#" not in key or key.partition("#")[2] == source["sheet"])]
        require(len(matches) == 1 and matches[0] not in rows, "Unexpected or repeated input")
        ledger = summary["coverage_totals"]
        claims = ledger["claims"]
        profile = read(path.with_name("profile.json"))
        require(ledger["accounting_valid"] and len(profile) == ledger["columns"],
                "Invalid accounting or profile")
        counts = dict(records=source["records"], columns=ledger["columns"],
                      cells=sum(column["filled"] for column in profile),
                      values=ledger["values"], unaccounted=ledger["unaccounted"],
                      expected=claims["expected"], emitted=claims["emitted"],
                      rejected=claims["rejected"], statements=summary["statements"],
                      instances=sum(summary["entities"].values()))
        require(all(type(n) is int and n >= 0 for n in counts.values()), "Invalid counter")
        rows[matches[0]] = counts
    require(rows.keys() == labels.keys(), "Incomplete set of summaries for A")
    return rows


def execution_totals(rows, labels, run):
    require(rows.keys() == labels.keys(), "Different sources in the execution ledger")
    totals = Counter()
    for counts in rows.values():
        require(all(type(n) is int and n >= 0 for n in counts.values()), "Invalid counter")
        require(counts["emitted"] + counts["rejected"] == counts["expected"]
                and counts["emitted"] <= counts["statements"]
                and counts["unaccounted"] <= counts["values"], "Unbalanced ledger")
        totals.update(counts)
    require(totals["instances"] == sum(run["entities"].values())
            and totals["statements"] == run["statements"]
            and totals["columns"] == run["columns"]["total"], "Run totals disagree")
    totals.update(schemas=len(run["entities"]), sources=len(rows),
                  files=len({key.partition("#")[0] for key in rows}),
                  derived=totals["statements"] - totals["emitted"])
    return dict(totals)


def matching_scores(methods, labels):
    scores = {}
    for name, method in methods.items():
        predictions = method["predictions"]
        counts = method["counts"]
        require(predictions.keys() == labels.keys(), "Missing matching source")
        selected = [predictions[s][c] for s, row in labels.items() for c in row["columns"]]
        require(len(selected) == counts["eligible"]
                and sum(p["correct"] for p in selected) == counts["accepted"]
                and sum(p["prediction"] is not None for p in selected) == counts["bound"]
                and counts["bound"] + counts["abstain"] == counts["eligible"]
                and counts["bound"] - counts["accepted"] == counts["wrong"]
                and sum(p["prediction"] is not None for s, row in predictions.items()
                        for c, p in row.items() if c not in labels[s]["columns"])
                == counts["other_assigned"],
                "One-choice counts disagree for " + name)
        scores[name] = counts
    return scores


def totals(rows):
    return [sum(sum(row[key].values()) for row in rows.values()) for key in METRICS[:3]] + [
        sum(row["schema_ok"] for row in rows.values())
    ]


def sensitivity_checks(evidence, items, inputs):
    history = read(evidence / "initial/ablations.json")
    first = totals(read(evidence / "initial/items.json")["A"])
    fresh = history["all"]["A_cold"]
    require(first == history["all"]["A"] and fresh == totals(items["A"])
            and len(set(history["cold"]["same_totals_across_seeds"])) == 3,
            "Initial run or fresh-run summary differs")
    withheld = {}
    for arm in "AE":
        masked = read(evidence / "sensitivity" / f"withhold-{arm}.json")
        rows = masked["items"]
        require(masked["arm"] == arm and set(rows) == set(items[arm])
                and set(masked["removed_per_file"]) == set(inputs.values()),
                "Header-withholding inputs differ")
        for label, row in rows.items():
            require(all(row[key].keys() == items[arm][label][key].keys() for key in METRICS[:3]),
                    "Header-withholding denominators differ")
        counts = dict(zip(METRICS, totals(rows)))
        require(counts == masked["totals"], "Inconsistent header-withholding counts")
        withheld[arm] = counts
    return {"original": first, "fresh": fresh}, withheld


def results(evidence=EVIDENCE, work=None):
    base = evidence / "repeat"
    items = read(base / "items.json")
    stats = compare(items)
    require(stats == read(base / "statistics.json"), "Statistics differ from item records")
    checks, runs, scores = (read(base / name) for name in ("checks.json", "runs.json", "score.json"))
    for arm, rows in items.items():
        require(runs[arm]["snapshot"] == checks["snapshot"]["sha256"], "Wrong snapshot")
        require(set(scores[arm]) == {s for s, r in rows.items() if not r["failed"]},
                "Different scored sources for " + arm)
        for source, score in scores[arm].items():
            row = rows[source]
            require(score["accounting_valid"]
                    and score["columns"]["correct"] == sum(row["columns"].values())
                    and score["entities"]["matched"] == sum(row["roles"].values())
                    and score["edges"]["found"] == sum(row["relations"].values())
                    and (score["subject_effective"] in ("SUBJECT-AGREE", "SUBJECT-ACCEPTABLE"))
                    == row["schema_ok"],
                    "Evaluator totals differ for " + arm)
    replay = read(evidence / "sensitivity/replay.json")
    require(replay["parent"] == runs["A"]["run_id"] and replay["generated"] == 0
            and replay["items"] == items["A"] and replay["scores_equal"]
            and replay["final_structures_equal"] and replay["intermediate_plans_equal"],
            "Replay differs from A")
    ledger = read(base / "execution.json")
    if work is not None:
        require(execution_rows(work, checks["inputs"], items["A"]) == ledger,
                "Execution counts differ from the published run")
        require(read(work / "repeat/items.json") == items, "Fresh decisions differ")
    execution = execution_totals(ledger, items["A"], runs["A"])
    arms = stats["arms"]
    a = arms["A"]
    retrieval = a["retrieval"]
    group = {key: retrieval[key + "_correct"] + retrieval[key + "_lost"]
             for key in ("reachable", "unreachable")}
    errors = dict(missed_roles=a["roles"]["n"] - a["roles"]["x"],
                  extra_roles=a["counts"]["extra_roles"],
                  missed_relations=a["relations"]["n"] - a["relations"]["x"],
                  extra_relations=a["counts"]["extra_relations"],
                  keys_differ=a["counts"]["keys_differ"],
                  schema_errors=a["schemas"]["n"] - a["schemas"]["x"],
                  **group, lost=retrieval["removed_or_replaced"],
                  recovered=retrieval["reachable_correct"] + retrieval["unreachable_correct"])
    histogram = checks["binding_sizes_A"]
    sizes = [int(k) for k, n in histogram["histogram"].items() for _ in range(n)]
    require([len(sizes), median(sizes), max(sizes), sum(x > 24 for x in sizes)] ==
            [histogram[k] for k in ("column_occurrences", "median", "maximum", "above_24")],
            "Inconsistent pair histogram")
    methods = matching_scores(read(base / "matching.json")["methods"], items["A"])
    caps = {24: a}
    for k in (12, 48):
        trial = read(evidence / "sensitivity" / f"k{k}.json")
        require(trial["parent"] == runs["A"]["run_id"], "Different parent run")
        caps[k] = summarize(trial["items"])
        require(caps[k] == trial["summary"], "Inconsistent shortlist results")
    history, withheld = sensitivity_checks(evidence, items, checks["inputs"])
    pilot = {}
    reviewed = evidence / "pilot/reviewed"
    review = read(reviewed / "review.json")
    for arm in "AE":
        before = read(evidence / "pilot" / f"pilot-{arm}.json")
        after = read(reviewed / f"pilot-{arm}.json")
        tables = after["tables"]
        require(after["human_review"] and after["reviewed_reference_hashes"] == review["hashes"]
                and after["run_id"] == before["run_id"] and tables == before["tables"]
                and sum(len(t["items"]) for t in tables.values()) == review["columns_reviewed"]
                and sum(t["n"]["columns"] for t in tables.values()) == review["eligible_columns"],
                "Review record and pilot evaluations disagree")
        pilot[arm] = [sum(row["correct"] for row in tables.values()),
                      sum(row["n"]["columns"] for row in tables.values())]
    return {
        "execution": execution, "figure_2": histogram,
        "table_1_and_figure_4": {arm: arms[arm] for arm in "AE"},
        "table_2": errors,
        "table_3": {arm: {k: arms[arm][k]["x"] for k in METRICS} for arm in sorted(arms)},
        "table_4": stats["conditional_coverage"], "table_5_and_S5": methods,
        "table_S2c": stats["common_AB"]["cells"], "table_S3": stats["paired"],
        "sensitivity": {k: caps[k]["columns"]["x"] for k in sorted(caps)},
        "pilot": pilot, "run_history": history, "withheld_headers": withheld,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print the detailed counts")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--work", type=Path, help="Also check a completed reproduction workspace")
    mode.add_argument("--export-execution", type=Path, metavar="WORK",
                      help="Print the numeric ledger from WORK/work-A and exit")
    args = parser.parse_args()
    if args.export_execution:
        base = EVIDENCE / "repeat"
        data = execution_rows(args.export_execution, read(base / "checks.json")["inputs"],
                              read(base / "items.json")["A"])
        print(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))
        return
    data = results(work=args.work)
    if args.json:
        print(json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))
        return
    a = data["table_1_and_figure_4"]["A"]
    print("Table 3. Counts from evidence/repeat")
    print("Arm", *(f"{k}/{a[k]['n']}" for k in METRICS))
    for arm, row in data["table_3"].items():
        print(arm, *(row[k] for k in METRICS))
    for arm in "AE":
        col = data["table_1_and_figure_4"][arm]["columns"]
        print(f"{arm} covered {col['x']}/{col['n']} eligible columns ({100*col['x']/col['n']:.1f}%)")
    print("Table 5. One choice per column")
    for method in ("ftmap-A-first", "ftmap-E-first", "prompt", "coma-bilingual", "coma-en"):
        print(method, data["table_5_and_S5"][method]["accepted"])
    print("Shortlist limits and matches", data["sensitivity"])
    print("Original A and three fresh runs (columns, roles, relations, schemas)", data["run_history"])
    print("With exact file header matches withheld", data["withheld_headers"])
    print("Additional registers (matches, eligible columns)", data["pilot"])
    print("Recalculated all 18 paired comparisons. The checks passed.")
    if args.work:
        print("The workspace matches the published decisions and execution counts.")


if __name__ == "__main__":
    main()
