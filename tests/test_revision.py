"""Value-free checks for the analyses supplied with the revision."""
from itertools import product
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
try:
    from match_prompt import parse
    import revision_stats as stats
    from revision_evidence import documents, Catalogue, gold_keys, item_record, project_offers
    from run_revision import seed
    import score_pilot
finally:
    sys.path.pop(0)


def test_archived_september_records_and_discordances():
    folder = ROOT / "evidence/september"
    arms = json.loads((folder / "items.json").read_bytes())
    report = stats.historical(arms)
    assert report == json.loads((folder / "paired.json").read_bytes())
    assert [(r["A_only"], r["other_only"]) for r in report.values()] == [(82, 3), (34, 0), (27, 0)]
    gold = documents(Catalogue.load())
    for arm, expected in zip("AEF", [(162, 58, 31, 17), (83, 24, 4, 9), (94, 49, 25, 14)]):
        sources = arms[arm]
        assert set(gold) == sources.keys()
        for source, record in sources.items():
            for layer, keys in gold_keys(gold[source]).items():
                assert keys.keys() == record[layer].keys()
        totals = [sum(sum(r[k].values()) for r in sources.values()) for k in stats.LAYERS]
        assert tuple([*totals, sum(r["schema_ok"] for r in sources.values())]) == expected


def test_availability_is_conditioned_on_what_was_offered():
    arms = json.loads((ROOT / "evidence/september/items.json").read_bytes())
    supported = {}
    for k, expected in (("A", (149, 173)), ("E", (62, 87))):
        supported[k] = {(s, c): r["columns"][c] for s, r in arms[k].items()
                        for c, a in r["retrieval"].items() if a["group"] == "offered"}
        assert (sum(supported[k].values()), len(supported[k])) == expected
    shared = supported["A"].keys() & supported["E"].keys()
    assert len(shared) == 85
    assert [sum(supported[k][i] for i in shared) for k in "AE"] == [74, 60]


def test_exact_conditional_binomial_and_holm():
    assert stats.mcnemar(0, 0) == 1
    assert stats.mcnemar(2, 3) == 1
    assert stats.mcnemar(0, 5) == stats.mcnemar(5, 0) == 2 / 32
    assert stats.mcnemar(1, 7) == 18 / 256
    assert stats.holm([.05, .01, .012, .9]) == pytest.approx([.1, .04, .04, .9])
    assert stats.holm([.5, .5, .55]) == [1, 1, 1]
    assert stats.wilson(0, 0) is None
    assert stats.wilson(162, 215) == pytest.approx([.692, .806], abs=.0006)
    with pytest.raises(ValueError):
        stats.holm([-0.3])


@pytest.mark.parametrize("values", [[], [0, 0], [3, 3, -2, 0, 4], [-2, 5, 1, 3, 0, 0, -1]])
def test_block_swaps_match_direct_enumeration(values):
    signs = product((-1, 1), repeat=len(values))
    extreme = sum(abs(sum(x * s for x, s in zip(values, sign))) >= abs(sum(values))
                  for sign in signs)
    assert stats.sign_flip(values) == extreme / 2 ** len(values)


def test_sheets_from_the_same_file_share_one_swap():
    left = {f: {"columns": {"c1": True}} for f in ("a#x", "a#y", "b")}
    right = {f: {"columns": {"c1": False}} for f in left}
    row = stats.paired(left, right, "columns")
    assert (row["sources"], row["files"]) == (3, 2)
    assert (row["p_source"], row["p_file"]) == (.25, .5)
    right["a#x"]["columns"] = {"c2": False}
    with pytest.raises(ValueError, match="reference IDs"):
        stats.paired(left, right, "columns")
    right["a#x"]["columns"] = {"c1": 0}
    with pytest.raises(ValueError, match="binary"):
        stats.paired(left, right, "columns")


def test_failure_accounts_for_every_eligible_item():
    docs = documents(Catalogue.load())
    failed = {name: item_record(doc) for name, doc in docs.items()}
    s = stats.summarize(failed)
    for layer, den in {**stats.LAYERS, "schemas": 19, "other_wrong": 122}.items():
        assert (s[layer]["x"], s[layer]["n"]) == (0, den)
    assert len(s["failed"]) == 19
    assert s["retrieval"] == {"failed_lost": 215}


@pytest.mark.parametrize(("response", "expected"), [
    ('{"yes":[2,1]}', ("b", "match", 2)),
    (chr(96)*3 + 'json\n{"yes":[1]}\n' + chr(96)*3, ("a", "match", 1)),
    ('{"yes":[]}', (None, "abstain", 0)),
    ('{"yes":[3,2]}', (None, "invalid", 2)),
    ('{"yes":[true]}', (None, "invalid", 1)),
    ('{"yes":["1"]}', (None, "invalid", 1)),
    ('[1,2]', (None, "invalid", 0)),
    ('no answer', (None, "malformed", 0))
])
def test_top_one_has_no_fallback(response, expected):
    assert parse(response, ["a", "b"]) == expected


def test_property_only_condition_uses_first_compatible_participant():
    cat = Catalogue.load()
    plan = {"rounds": [{"declared": [["first", "PublicBody"], ["second", "Person"]],
                        "pairs": {"c1": ["Person:name"]}}]}
    assert project_offers(plan, "C", cat) == {"c1": {"PublicBody:name"}}


@pytest.mark.parametrize(("arm", "size"), [("A", 0), ("B", 0), ("C", 3), ("D", 4),
                                          ("E", 0), ("F", 3), ("G", 0)])
def test_no_downstream_cache_leakage(tmp_path, arm, size):
    from ftmap.plan.prompt import (STRUCTURE_MARKER, SPLIT_MARKER, EDGE_MARKER,
                                   BINDING_MARKER, REPAIR_MARKER)
    markers = [STRUCTURE_MARKER, SPLIT_MARKER, EDGE_MARKER, BINDING_MARKER, REPAIR_MARKER]
    source = tmp_path / "work-A"
    source.mkdir()
    lines = [json.dumps({"user": marker}) + "\n" for marker in markers]
    (source / "prompts.jsonl").write_text("".join(lines))
    new = tmp_path / "result"
    new.mkdir()
    seed(arm, new, tmp_path)
    assert (new / "prompts.jsonl").read_text() == "".join(lines[:size])


def test_excluding_failed_sheet_preserves_the_correct_denominators():
    folder = ROOT / "evidence/september"
    history = json.loads((folder / "ablations.json").read_bytes())
    removed = history["common_AB"]["excluded"]
    records = json.loads((folder / "items.json").read_bytes())["A"]
    assert removed.endswith("#ДРСУ")
    rows = [r for s, r in records.items() if s != removed]
    n = [sum(len(r[k]) for r in rows) for k in stats.LAYERS] + [len(rows)]
    hits = [sum(sum(r[k].values()) for r in rows) for k in stats.LAYERS]
    assert n == history["common_AB"]["denominators"] == [192, 57, 37, 18]
    assert hits + [sum(r["schema_ok"] for r in rows)] == history["common_AB"]["A"]
    assert history["all"]["B"] == history["common_AB"]["B"] == [137, 50, 19, 16]
    assert history["common_AB"]["A_cold"] == [138, 51, 26, 14]


def test_table_two_examples_refer_to_the_archived_run():
    archive = json.loads((ROOT / "evidence/september/items.json").read_bytes())["A"]
    docs = documents(Catalogue.load())

    def find(pattern, headers):
        source, = [s for s in archive if pattern in s]
        actual = {c.id: c.header for c in docs[source].columns}
        for key, name in headers.items():
            assert actual[key] == name
        return archive[source]

    council = find("ivano-frankivsk", {"c18": "commissionName"})
    assert any(r["etalon_key"] == "commission" and r["verdict"] == "ENTITY-MISSING"
               for r in council["roles_evidence"])
    rada = find("rada_mps", {"c2": "nreg", "c13": "district_name"})
    assert any(r["pipeline_schema"] == "Position" and r["verdict"] == "ENTITY-EXTRA" and
               r["pipeline_keys"] == ["c2", "c13"] for r in rada["roles_evidence"])
    tax = find("tax_debtors", {"c7": "sti_name"})
    assert tax["roles"]["debtor_org"] and tax["roles"]["tax_office"]
    assert any(r["schema"] == "Debt" and r["verdict"] == "EDGE-MISSING" and
               r["etalon_endpoints"] == ["debtor_org", "tax_office"] for r in tax["relations_evidence"])
    nacp = find("#DISCIPLINARY_P", {"c3": "CORR_WORK_PLACE", "c7": "PUNISHMENT"})
    roles = {r["pipeline_id"]: r for r in nacp["roles_evidence"]}
    assert roles["e3"]["pipeline_keys"] == ["c7"]
    assert roles["e1"]["etalon_key"] == "employer" and roles["e1"]["pipeline_keys"] == ["c3"]
    assert any(r["schema"] == "Sanction:entity" and r["verdict"] == "EDGE-EXTRA" and
               r["pipeline_endpoints"] == ["e3", "e1"] for r in nacp["relations_evidence"])
    court = find("court_decisions", {"c1": "court_code", "c8": "judge"})
    assert any(r["etalon_key"] == "judge" and r["etalon_keys"] == ["c1", "c8"] and
               r["pipeline_keys"] == ["c8"] and r["keys_verdict"] == "KEYS-DIFFER"
               for r in court["roles_evidence"])


def _evidence(section, name):
    return json.loads((ROOT / "evidence" / section / (name + ".json")).read_bytes())


def test_all_repeat_pairs_and_margins_recompute_from_distributed_items():
    arms = _evidence("repeat", "items")
    observed = _evidence("repeat", "statistics")
    scores = _evidence("repeat", "score")
    runs = _evidence("repeat", "runs")
    assert stats.compare(arms) == observed
    assert len(observed["paired"]) == 18
    expected = documents(Catalogue.load())
    for arm, rows in arms.items():
        assert rows.keys() == expected.keys()
        assert set(runs[arm]["failed"]) == set(expected) - set(scores[arm])
        assert runs[arm]["sources_scored"] == len(scores[arm])
        for name, row in rows.items():
            for layer, keys in gold_keys(expected[name]).items():
                assert row[layer].keys() == keys.keys()
            assert row["failed"] == (name not in scores[arm])
            if row["failed"]:
                assert not row["schema_ok"] and not row["property_decisions"]
                assert all(not any(row[k].values()) for k in stats.LAYERS)
                continue
            sc = scores[arm][name]
            assert sc["accounting_valid"] and sc["versions"]["evaluator"] == 6
            assert sum(row["columns"].values()) == sc["columns"]["correct"]
            assert sum(row["roles"].values()) == sc["entities"]["matched"]
            assert sum(row["relations"].values()) == sc["edges"]["found"]
            assert set(row["property_decisions"]) == {col.id for col in expected[name].columns}
    subset = observed["common_AB"]
    assert subset["sources"] == 18 and len(subset["excluded"]) == 1
    assert subset["excluded"] == runs["B"]["failed"]
    assert [subset["cells"][k]["n"] for k in stats.LAYERS] == [192, 57, 37]
    assert [subset["cells"]["columns"][k] for k in ("A_only", "other_only")] == [12, 11]
    assert scores["E"] == _evidence("september", "score")["E"]


def test_repeat_identifiers_connect_the_pilot_and_shortlist_experiments():
    checks = _evidence("repeat", "checks")
    runs = _evidence("repeat", "runs")
    ref = _evidence("repeat", "items")["A"]
    availability = _evidence("repeat", "shortlist")
    digest = checks["snapshot"]["sha256"]
    assert {r["snapshot"] for r in runs.values()} == {digest}
    assert len(checks["inputs"]) == 16
    binding = checks["binding_sizes_A"]
    assert binding["plan_and_prompt_distributions_equal"]
    assert binding["requests"] == runs["A"]["stages"]["binding"]["generated"] == 25
    assert (binding["column_occurrences"], binding["median"], binding["maximum"]) == (293, 13, 72)
    assert sum(binding["histogram"].values()) == 293
    assert sum(v for k,v in binding["histogram"].items() if int(k) > 24) == binding["above_24"] == 59
    assert all(checks["paired_inputs"][k]["verified"] == 19 for k in ("A-F", "A-C", "A-D", "E-G"))
    assert checks["paired_inputs"]["A-B"]["common_profiles"] == 18
    assert availability["totals"] == {"12": 168, "24": 171, "48": 171}
    for k in (12, 24, 48):
        trial = _evidence("sensitivity", "replay" if k == 24 else f"k{k}")
        assert trial["snapshot"] == digest and trial["parent"] == runs["A"]["run_id"]
        assert trial["upstream_inputs_equal"] and trial["k"] == k
        assert trial["summary"] == stats.summarize(trial["items"])
        for label, row in trial["items"].items():
            if row["failed"]:
                continue
            offered = {c: v["group"] == "offered" for c, v in row["retrieval"].items()}
            assert offered == availability["items"][label][str(k)]
        if k == 24:
            assert trial["generated"] == 0 and trial["hits"] == runs["A"]["generated"]
            assert trial["scores_equal"] and trial["intermediate_plans_equal"]
            assert trial["final_structures_equal"] and trial["items"] == ref
    frozen = _evidence("pilot", "freeze")
    assert frozen["snapshot"] == digest and not frozen["human_review"]
    for arm in "AE":
        result = _evidence("pilot", "pilot-" + arm)
        assert result["snapshot"] == digest
        assert result["started_utc"] > result["reference_frozen"] == frozen["frozen_utc"]
        assert not result["human_review"] and len(result["tables"]) == 3
        tables = list(result["tables"].values())
        assert all(r["header_alignment"] for r in tables)
        assert sum(r["records"] for r in tables) == 856
        assert sum(r["n"]["columns"] for r in tables) == 24
        assert sum(len(r["items"]) for r in tables) == 35


def test_matching_uses_one_decision_per_position_and_common_denominators():
    matching = _evidence("repeat", "matching")
    assert (matching["feasible"], matching["candidates"]) == (215, 426)
    assert matching["implementations"]["prompt"]["server"] == _evidence("repeat", "runs")["A"]["server"]
    items = _evidence("repeat", "items")
    for label, method in matching["methods"].items():
        counts = method["counts"]
        assert counts["eligible"] == counts["bound"] + counts["abstain"] == 215
        assert counts["bound"] == counts["accepted"] + counts["wrong"]
        assert counts["other_error"] <= counts["other_assigned"] <= counts["other"] == 122
        assert method["predictions"].keys() == items["A"].keys()
        successes, other, blank = 0, 0, 0
        for name, predictions in method["predictions"].items():
            src = items["A"][name]
            assert predictions.keys() == src["property_decisions"].keys()
            for cid, guess in predictions.items():
                assert not guess["correct"] or (cid in src["columns"] and guess["prediction"])
                successes += guess["correct"]
                other += cid not in src["columns"] and bool(guess["prediction"])
                blank += guess["status"] == "blank"
                if label in ("ftmap-A-first", "ftmap-E-first"):
                    stored = items[label.split("-")[1]][name]["property_decisions"][cid]["properties"]
                    assert guess["prediction"] == (stored[0] if stored else None)
        assert (successes, other) == (counts["accepted"], counts["other_assigned"])
        if label == "prompt":
            assert blank + matching["generation"]["calls"] == 337



def test_coverage_conditional_on_participant_availability():
    trial = _evidence("repeat", "items")
    grouped = stats.conditional_coverage(trial)
    assert grouped["both"] == {"n": 87, "covered": {"A": 75, "F": 41, "E": 62, "G": 77}}
    assert grouped["model_only"] == {"n": 84, "covered": {"A": 70, "F": 40, "E": 13, "G": 19}}
    assert grouped["heuristic_only"]["n"] == 0
    assert sum(r["n"] for r in grouped.values()) == 215
    projected_out = []
    for source, row in trial["A"].items():
        assert row["retrieval"] == trial["D"][source]["retrieval"]
        prop = trial["C"][source]
        for cid, a in row["retrieval"].items():
            offered = a["group"] == "offered"
            other = prop["retrieval"][cid]["group"] == "offered"
            assert not other or offered
            if offered and not other:
                projected_out.append((row["columns"][cid], prop["columns"][cid]))
    assert len(projected_out) == 44
    assert tuple(map(sum, zip(*projected_out))) == (36, 22)
    trial["F"][source]["failed"] = True
    assert stats.conditional_coverage(trial) is None



def test_reference_format_example_is_loadable():
    import yaml
    from ftmap.etalon.document import parse as parse_reference

    schema = (ROOT / "docs/measurements/etalon/SCHEMA.md").read_text(encoding="utf-8")
    tick = chr(96) * 3
    example = schema.split(tick + "yaml\n", 1)[1].split(tick, 1)[0]
    reference = parse_reference(yaml.safe_load(example))
    assert reference.subject == "PublicBody"
    assert reference.entities[0].keys == (reference.columns[0].id,)
    assert reference.columns[0].carries_property
    assert reference.edges == ()


def test_pilot_exports_require_complete_frozen_inputs(tmp_path):
    import hashlib

    reference = ROOT / "evidence/pilot/reference"
    hashes = _evidence("pilot", "freeze")["hashes"]
    for path in reference.glob("*.etalon.yaml"):
        assert hashlib.sha256(path.read_bytes()).hexdigest() == hashes["reference/" + path.name]
    # The export must stop before it opens any workspace on a partial input set.
    for group in ("reference", "inputs"):
        (tmp_path / group).mkdir()
    with pytest.raises(ValueError, match="missing pilot files"):
        score_pilot.frozen_files(tmp_path)


def test_worked_example_distinguishes_property_choice_from_key_check():
    example = json.loads((ROOT / "analyses/example/trace.json").read_bytes())
    runs = _evidence("repeat", "runs")
    assert example["same_initial_plan"]
    assert all(example[k]["run_id"] == runs[k]["run_id"] for k in ("A", "D"))
    assert example["initial_binding"] == [{"column": "c6", "entity": "c6", "prop": "Person:name"}]
    decisions = example["A"]["decisions_for_officer"]
    assert [(d["decided_by"], d["prop"]) for d in decisions] == [("model", "Person:name"), ("rule", None)]
    assert example["A"]["rejected_associate_links"] == 6
    assert {r["schema"] for r in example["A"]["final_links"]} == {"Employment", "Debt"}


def test_wording_check_matches_original_c_and_recomputes_the_pairs():
    import runpy

    folder = ROOT / "analyses/wording"
    check = json.loads((folder / "comparison.json").read_bytes())
    base = _evidence("repeat", "items")["C"]
    assert check["runs"]["original"]["run_id"] == _evidence("repeat", "runs")["C"]["run_id"]
    assert check["original"] == {
        k: dict(columns=v["columns"], roles=v["roles"], relations=v["relations"],
                schemas={"row": v["schema_ok"]}) for k, v in base.items()
    }
    compare = runpy.run_path(str(folder / "compare.py"))["compare"]
    paired = compare(check)
    assert paired == check["paired"]
    assert (paired["columns"]["original_only"], paired["columns"]["reworded_only"]) == (3, 9)
    assert (paired["relations"]["original"], paired["relations"]["reworded"]) == (24, 23)
