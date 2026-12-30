"""Exercise the no-model checks and the numeric export used in the paper."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
try:
    import paper_results as paper
finally:
    sys.path.pop(0)


def test_reported_counts():
    report = paper.results()
    assert [list(row.values()) for row in report["table_3"].values()] == [
        [156, 56, 30, 15], [137, 50, 19, 16], [137, 49, 24, 15], [134, 52, 5, 14],
        [83, 24, 4, 9], [93, 49, 24, 14], [104, 30, 8, 9],
    ]
    assert report["execution"] == dict(
        files=16, sources=19, records=268106, columns=337, cells=3323852, values=3378037,
        instances=782137, schemas=27, statements=3255511, expected=2076243, emitted=2057920,
        rejected=18323, unaccounted=7530, derived=1197591,
    )
    assert report["table_2"] == dict(
        missed_roles=6, extra_roles=13, missed_relations=11, extra_relations=1, keys_differ=12,
        schema_errors=4, reachable=22, unreachable=22, lost=12, recovered=11,
    )
    methods = report["table_5_and_S5"]
    assert [methods[m]["accepted"] for m in (
        "ftmap-A-first", "ftmap-E-first", "prompt", "coma-bilingual", "coma-en"
    )] == [156, 82, 96, 38, 18]
    assert report["pilot"] == {"A": [15, 24], "E": [4, 24]}
    assert report["run_history"] == {"original": [162, 58, 31, 17], "fresh": [156, 56, 30, 15]}
    assert [list(row.values()) for row in report["withheld_headers"].values()] == [
        [139, 55, 29, 15], [54, 21, 4, 9],
    ]
    assert report["sensitivity"] == {12: 153, 24: 156, 48: 152}
    assert len(report["table_S3"]) == 18


def test_execution_export_omits_private_fields(tmp_path):
    root = tmp_path / "work-A"
    folder = root / "sources" / "source"
    folder.mkdir(parents=True)
    (root / "validated.json").write_text(json.dumps(dict(arm="A", run_id="r", failed=[])))
    (folder / "profile.json").write_text(json.dumps([dict(filled=1, samples=["sample"])]))
    claims = dict(expected=2, emitted=1, rejected=1)
    ledger = dict(accounting_valid=True, columns=1, values=2, unaccounted=0, claims=claims)
    summary = dict(run_id="r", source=dict(records=1, sha256="hash", sheet="sheet"),
                   declined=False, statements=3, entities={"Example": 1},
                   path="private", coverage_totals=ledger)
    (folder / "summary.json").write_text(json.dumps(summary))
    labels = {"table#sheet": {}}
    inputs = {"table": "hash"}
    rows = paper.execution_rows(tmp_path, inputs, labels)
    assert rows == {"table#sheet": dict(records=1, columns=1, cells=1, values=2, unaccounted=0,
                                       expected=2, emitted=1, rejected=1, statements=3, instances=1)}
    rows["table#sheet"]["rejected"] = 0
    with pytest.raises(ValueError, match="Unbalanced"):
        paper.execution_totals(rows, labels, {})
    with pytest.raises(ValueError, match="Unexpected"):
        paper.execution_rows(tmp_path, inputs, {"table#different": {}})
    summary["run_id"] = "another"
    (folder / "summary.json").write_text(json.dumps(summary))
    with pytest.raises(ValueError, match="Mixed runs"):
        paper.execution_rows(tmp_path, inputs, labels)
