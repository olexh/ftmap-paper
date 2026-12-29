"""Rebuild the pilot item results from a private workspace and frozen references.

Run after prepare_pilot.py and the pilot CLI commands in REPRODUCING.md.
Only fixed reference identifiers, scoring decisions and run metadata are exported.
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from run_revision import ROOT, digest, need, snapshot

from ftmap.config import Config
from ftmap.etalon import load
from ftmap.etalon.score import _label, find_summary, score
from ftmap.vocab.catalogue import Catalogue
from ftmap.workspace import open_workspace


def frozen_files(folder):
    frozen = json.loads((ROOT / "evidence/pilot/freeze.json").read_bytes())
    need(snapshot()["sha256"] == frozen["snapshot"], "Implementation changed")
    expected = {
        k: h for k, h in frozen["hashes"].items() if k.startswith(("inputs/", "reference/"))
    }
    actual = {
        p.relative_to(folder).as_posix()
        for group in ("inputs", "reference")
        for p in (folder / group).iterdir()
    }
    need(actual == expected.keys(), "Unexpected or missing pilot files")
    for name, sha in expected.items():
        path = folder / name
        need(
            path.is_file() and path.resolve().is_relative_to(folder) and digest(path) == sha,
            "Pilot file changed: " + name,
        )
    return frozen


def table_result(doc, catalog, workspace, out, failures):
    n = dict(
        columns=sum(c.carries_property for c in doc.columns),
        other_columns=sum(not c.carries_property for c in doc.columns),
        roles=len(doc.entities),
        relations=len(doc.edges),
    )
    if (Path(doc.path).name, doc.sheet) in failures:
        return dict(n=n, failed=True, correct=0, roles=0, relations=0, subject=False)

    summary = find_summary(doc, str(out))
    result = score(doc, summary, catalog)
    need(result.accounting_valid is True, "Invalid scoring ledger")
    totals = result.totals()
    source = Path(workspace.source_dir(summary["safe_id"]))
    profile = json.loads((source / "profile.json").read_bytes())
    aligned = {p["id"]: p["header"] for p in profile} == {c.id: c.header for c in doc.columns}
    return dict(
        n=n,
        failed=False,
        header_alignment=aligned,
        records=summary["source"]["records"],
        correct=totals["columns"]["correct"],
        bound=totals["columns"]["bound"],
        stretched=totals["no_home"]["stretched"],
        roles=totals["entities"]["matched"],
        extra_roles=totals["entities"]["extra"],
        keys=totals["entities"]["keys_agree"],
        relations=totals["edges"]["found"],
        extra_relations=totals["edges"]["extra"],
        subject=totals["subject_effective"] in ("SUBJECT-AGREE", "SUBJECT-ACCEPTABLE"),
        items={r.id: r.verdict for r in result.columns},
        subject_verdict=totals["subject_effective"],
        entity_verdicts=[(r.etalon_key, r.verdict, r.keys_verdict) for r in result.entities],
        edge_verdicts=[(r.etalon_key, r.verdict) for r in result.edges],
    )


def evidence(folder, arm):
    frozen = frozen_files(folder)
    out = folder / ("work-" + arm)
    workspace = open_workspace(str(out))
    report = workspace.report()
    config = Config.load(str(ROOT / "configs" / (arm + ".toml")))
    need(
        report["config"] == config.as_manifest()
        and report["accounting_valid"] is True
        and not report["cancelled"]
        and report["cache_hits"] == 0,
        "Invalid pilot run",
    )
    need(bool(report["model_calls"]) == (arm == "A"), "Incorrect model use")
    need(
        datetime.fromisoformat(report["started_at"]) > datetime.fromisoformat(frozen["frozen_utc"]),
        "Pilot run predates reference freeze",
    )
    failures = {(Path(row["path"]).name, row.get("sheet") or "") for row in report["failures"]}
    catalog = Catalogue.load()
    tables = {}
    for ref in sorted((folder / "reference").glob("*.etalon.yaml")):
        doc = load(str(ref), catalog)
        tables[_label(doc)] = table_result(doc, catalog, workspace, out, failures)
    need(
        len(tables) == 3 and sum(t["failed"] for t in tables.values()) == report["failed"],
        "Unexpected pilot coverage or failed source",
    )
    return dict(
        arm=arm,
        run_id=report["run_id"],
        started_utc=report["started_at"],
        reference_frozen=frozen["frozen_utc"],
        snapshot=frozen["snapshot"],
        model_calls=report["model_calls"],
        failed_sources=report["failed"],
        declined=report["declined"],
        tables=tables,
        human_review=frozen["human_review"],
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("arm", choices=["A", "E"])
    args = parser.parse_args()
    print(json.dumps(evidence(args.folder.resolve(), args.arm), ensure_ascii=False, indent=2))
