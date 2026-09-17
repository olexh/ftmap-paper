"""Check reference validation and scoring against the FollowTheMoney ontology."""

from __future__ import annotations

import copy
import hashlib
import os

import pytest
import yaml

from ftmap.etalon import EtalonError, load
from ftmap.etalon.document import parse
from ftmap.etalon.score import (AGREE, DEFENSIBLE, EDGE_AGREE, EDGE_EXTRA,
                                EDGE_MISSING, ENTITY_EMPTY,
                                INSTANCES_OVER,
                                as_markdown,
                                EDGE_UNPRODUCIBLE, ENTITY_MISSING, KEY_ONLY,
                                KEYS_AGREE, KEYS_DIFFER, KEYS_EMPTY, KEYS_NONE_EMITTED, MISSED,
                                STRETCHED,
                                SUBJECT_ACCEPTABLE, SUBJECT_AGREE,
                                SUBJECT_WRONG, WRONG, find_summary, score)
from ftmap.vocab.catalogue import Catalogue

CAT = Catalogue.load()
ETALONS = os.path.join(os.path.dirname(os.path.dirname(__file__)),
                       "docs", "measurements", "etalon")

MINIMAL = {
    "etalon": 2,
    "source": {"path": "x.csv", "sha256": "a" * 64, "sheet": ""},
    "subject": {"answer": "Airplane", "accept": ["Vehicle"]},
    "entities": [
        {"key": "plane", "schema": "Airplane", "keys": ["c0"]},
        {"key": "owner", "schema": "Company", "keys": ["c2"]},
    ],
    "edges": [{"key": "own", "kind": "link", "schema": "Ownership",
               "source": "owner", "target": "plane"}],
    "columns": [
        {"id": "c0", "header": "mark", "role": "key+property",
         "answer": "Airplane:registrationNumber"},
        {"id": "c1", "header": "serial", "role": "property",
         "answer": "Airplane:serialNumber"},
        {"id": "c2", "header": "owner", "role": "key+property",
         "answer": "Company:name"},
        {"id": "c3", "header": "mass", "role": "unmappable"},
        {"id": "c4", "header": "n/n", "role": "not-data"},
    ],
}


def doc(**changes):
    raw = copy.deepcopy(MINIMAL)
    raw.update(changes)
    return parse(raw, CAT)


def refuses(match, **changes):
    with pytest.raises(EtalonError, match=match):
        doc(**changes)


def shipped(active_only: bool = False):
    """Find every reference distributed with this checkout."""
    out = []
    for dirpath, _dirs, files in os.walk(ETALONS):
        if active_only and dirpath != ETALONS:
            continue
        out += [os.path.join(dirpath, f) for f in files if f.endswith(".etalon.yaml")]
    return sorted(out)


def test_every_shipped_etalon_loads():
    files = shipped()
    assert files, "no etalons found"
    for path in files:
        assert load(path, CAT).columns, path


def test_a_version_1_etalon_is_refused_rather_than_half_read():
    refuses("version 1", **{"etalon": 1})


def test_every_layer_must_be_answered_explicitly():
    """An empty list explicitly states that the source has no relationships."""
    raw = copy.deepcopy(MINIMAL)
    del raw["edges"]
    with pytest.raises(EtalonError, match="missing 'edges'"):
        parse(raw, CAT)


def test_an_entity_must_say_what_it_is_keyed_on():
    raw = copy.deepcopy(MINIMAL)
    del raw["entities"][0]["keys"]
    with pytest.raises(EtalonError, match="`keys` is required"):
        parse(raw, CAT)


def test_a_property_the_schema_does_not_carry_is_refused():
    """A valid property on another schema is still an invalid answer here."""
    assert CAT.prop("Airplane:serialNumber") is not None
    assert CAT.prop("Vehicle:serialNumber") is None
    cols = copy.deepcopy(MINIMAL["columns"])
    cols[1]["answer"] = "Vehicle:serialNumber"
    ents = copy.deepcopy(MINIMAL["entities"])
    ents[0]["schema"] = "Vehicle"
    refuses("does not carry 'serialNumber'", columns=cols, entities=ents,
            subject="Vehicle", edges=[])


def test_an_answer_no_declared_entity_could_hold_is_refused():
    cols = copy.deepcopy(MINIMAL["columns"])
    cols[1]["answer"] = "Vessel:imoNumber"
    refuses("no declared entity is a Vessel", columns=cols)


def test_a_column_that_identifies_the_row_must_be_some_entity_s_key():
    ents = copy.deepcopy(MINIMAL["entities"])
    ents[0]["keys"] = []
    refuses("no declared entity keys on it", entities=ents)


def test_a_role_with_no_property_home_may_not_carry_an_answer():
    cols = copy.deepcopy(MINIMAL["columns"])
    cols[3]["answer"] = "Airplane:model"
    refuses("carries no property", columns=cols)


def test_a_relation_followthemoney_does_not_declare_is_refused():
    """A text property such as CourtCase:court cannot represent an entity link."""
    refuses("is not an edge schema",
            edges=[{"key": "e", "schema": "CourtCase",
                    "source": "owner", "target": "plane"}])


def test_an_edge_endpoint_out_of_range_is_refused():
    refuses("ranges on",
            edges=[{"key": "own", "schema": "Ownership",
                    "source": "plane", "target": "owner"}])


def test_a_property_edge_must_name_an_entity_typed_property():
    refuses("is not entity-typed",
            edges=[{"key": "op", "kind": "property", "prop": "Airplane:model",
                    "source": "plane", "target": "owner"}])


def test_a_property_edge_is_accepted_and_keeps_its_qname():
    d = doc(edges=[{"key": "op", "kind": "property",
                    "prop": "Airplane:operator",
                    "source": "plane", "target": "owner"}])
    assert d.edges[0].prop == "Airplane:operator"
    assert d.edges[0].schema == "Airplane"


def test_an_etalon_without_a_sha256_is_refused():
    refuses("sha256 is required", source={"path": "x.csv"})


def summary(structure, coverage=None, subject="Airplane", entities=None):
    """Build a run summary with both declared participants and actual entity counts."""
    if entities is None:
        entities = {}
        for e in structure.get("entities") or ():
            entities[e["schema"]] = entities.get(e["schema"], 0) + 1
    return {"subject_declared": subject, "subject": subject,
            "structure": structure, "coverage": coverage or {},
            "entities": entities,
            "source": {"sha256": "a" * 64, "sheet": ""}}


PERFECT = {
    "entities": [{"id": "e0", "schema": "Airplane", "keys": ["c0"]},
                 {"id": "e1", "schema": "Company", "keys": ["c2"]}],
    "edges": [{"id": "g0", "schema": "Ownership", "source": "e1",
               "target": "e0"}],
    "bindings": {
        "c0": {"on": "e0", "prop": "Airplane:registrationNumber", "type": "identifier"},
        "c1": {"on": "e0", "prop": "Airplane:serialNumber", "type": "identifier"},
        "c2": {"on": "e1", "prop": "Company:name", "type": "name"},
    },
}


def test_a_list_shaped_binding_scores_like_the_dict_it_extends():
    """Older summaries can store a single binding without a list."""
    st = copy.deepcopy(PERFECT)
    st["bindings"] = {c: [b] for c, b in st["bindings"].items()}
    assert score(doc(), summary(st), CAT).totals() == \
        score(doc(), summary(PERFECT), CAT).totals()


def test_a_column_bound_on_several_blocs_scores_its_best_binding():
    """A column can have different bindings for different subsets of rows."""
    st = copy.deepcopy(PERFECT)
    st["bindings"]["c2"] = [
        {"on": "e0", "prop": "Airplane:name", "type": "name"},
        {"on": "e1", "prop": "Company:name", "type": "name", "replica": True},
    ]
    s = score(doc(), summary(st), CAT)
    # Only the copy on the company matches the reference for c2.
    assert s.columns[2].verdict == AGREE
    # Count a wrong sibling even when another binding earns credit.
    assert s.columns[2].bindings_produced == 2
    assert s.columns[2].siblings_acceptable == 1
    assert s.columns[2].extra_siblings == 1
    assert s.totals()["columns"]["extra_sibling_claims"] == 1
    company = [r for r in s.entities if r.etalon_schema == "Company"][0]
    assert company.verdict != ENTITY_EMPTY


def test_two_acceptable_bloc_bindings_are_both_counted():
    """Two accepted bindings still cover one column."""
    st = copy.deepcopy(PERFECT)
    st["bindings"]["c2"] = [
        {"on": "e1", "prop": "Company:name", "type": "name"},
        {"on": "e0", "prop": "LegalEntity:name", "type": "name",
         "replica": True},
    ]
    s = score(doc(), summary(st), CAT)
    assert s.columns[2].verdict == AGREE
    assert s.columns[2].siblings_acceptable == 2
    assert s.columns[2].extra_siblings == 0
    assert s.totals()["columns"]["extra_sibling_claims"] == 0


def test_the_report_identifies_its_evaluator_and_etalon_versions():
    from ftmap.etalon.score import as_markdown

    s = score(doc(), summary(copy.deepcopy(PERFECT)), CAT)
    t = s.totals()
    # Use the version declared by the loader.
    from ftmap.etalon.document import VERSION

    assert t["versions"] == {"evaluator": 6, "etalon_schema": VERSION}
    text = as_markdown(s).replace("\n", " ")
    assert "evaluator v6" in text and f"etalon schema v{VERSION}" in text
    assert "not binding precision" in text


def test_a_fully_engine_refused_selected_claim_is_marked_invalid():
    """Check rejection on the selected claim, independently of other claims on the column."""
    st = copy.deepcopy(PERFECT)
    smry = summary(st)
    smry["claims"] = [
        {"column": "c2", "on": ["e1"], "prop": "Company:name",
         "type": "name", "canonical_type": "name", "filters": [],
         "expected": 5, "emitted": 0, "rejected": 5,
         "shortfall": 0, "over_emission": 0},
    ]
    s = score(doc(), smry, CAT)
    assert s.columns[2].verdict == AGREE
    assert s.columns[2].invalid is True


def test_an_emitting_sibling_cannot_vouch_for_a_refused_selected_claim():
    """Emission by a sibling must not hide rejection of the selected binding."""
    st = copy.deepcopy(PERFECT)
    st["bindings"]["c2"] = [
        {"on": "e0", "prop": "Airplane:name", "type": "name"},
        {"on": "e1", "prop": "Company:name", "type": "name"},
    ]
    smry = summary(st)
    smry["claims"] = [
        {"column": "c2", "on": ["e0"], "prop": "Airplane:name",
         "type": "name", "canonical_type": "name", "filters": [],
         "expected": 5, "emitted": 5, "rejected": 0,
         "shortfall": 0, "over_emission": 0},
        {"column": "c2", "on": ["e1"], "prop": "Company:name",
         "type": "name", "canonical_type": "name", "filters": [],
         "expected": 5, "emitted": 0, "rejected": 5,
         "shortfall": 0, "over_emission": 0},
    ]
    s = score(doc(), smry, CAT)
    # Credit the accepted company property and flag the failed emission.
    assert s.columns[2].verdict == AGREE
    assert s.columns[2].invalid is True
    smry["claims"][1]["emitted"], smry["claims"][1]["rejected"] = 5, 0
    assert score(doc(), smry, CAT).columns[2].invalid is False


def test_an_invalid_ledger_is_carried_and_shouted():
    from ftmap.etalon.score import as_markdown

    st = copy.deepcopy(PERFECT)
    smry = summary(st)
    smry["coverage_totals"] = {"accounting_valid": False}
    s = score(doc(), smry, CAT)
    assert s.accounting_valid is False
    assert s.totals()["accounting_valid"] is False
    assert "LEDGER DOES NOT CLOSE" in as_markdown(s)
    # An archived version-1 summary predates the flag: unvouched, not broken.
    s_old = score(doc(), summary(copy.deepcopy(PERFECT)), CAT)
    assert s_old.accounting_valid is None
    assert "LEDGER DOES NOT CLOSE" not in as_markdown(s_old)


def test_a_property_edge_scores_against_the_run_s_attachments():
    """Check the endpoints of an entity-valued property as well as its name."""
    d = doc(edges=[{"key": "op", "kind": "property",
                    "prop": "Airplane:operator",
                    "source": "plane", "target": "owner"}])
    st = copy.deepcopy(PERFECT)
    st["edges"] = []
    st["attachments"] = [{"prop": "Airplane:operator", "on": "e0",
                          "target": "e1"}]
    s = score(d, summary(st), CAT)
    assert [(r.etalon_key, r.verdict) for r in s.edges] == [("op", EDGE_AGREE)]

    st["attachments"] = []
    s = score(d, summary(st), CAT)
    assert [r.verdict for r in s.edges] == [EDGE_MISSING]

    st["attachments"] = [{"prop": "Airplane:operator", "on": "e0",
                          "target": "e1"},
                         {"prop": "Sanction:entity", "on": "e1",
                          "target": "e0"}]
    s = score(d, summary(st), CAT)
    assert sorted(r.verdict for r in s.edges) == sorted([EDGE_AGREE, EDGE_EXTRA])


def test_a_bloc_pairs_on_its_row_selector_when_no_column_is_its_own():
    """A row selector distinguishes roles with shared columns."""
    d = doc(entities=[
        {"key": "plane", "schema": "Airplane", "keys": ["c9"],
         "rows": {"column": "c4", "value": "Airplane"}},
        {"key": "owner", "schema": "Company", "keys": ["c9"],
         "rows": {"column": "c4", "value": "Company"}},
    ], edges=[], columns=[
        {"id": "c9", "header": "id", "role": "key"},
        {"id": "c4", "header": "kind", "role": "unmappable"},
        {"id": "c2", "header": "name", "role": "property",
         "answer": "Airplane:name"},
    ])
    st = {
        "entities": [
            {"id": "e0", "schema": "Airplane", "keys": ["c2"], "filter": "c4",
             "instances": 5},
            {"id": "e1", "schema": "Company", "keys": ["c2"], "filter": "c4",
             "instances": 7},
        ],
        "edges": [],
        "bindings": {"c2": [{"on": "e0", "prop": "Airplane:name",
                             "type": "name"},
                            {"on": "e1", "prop": "Company:name",
                             "type": "name", "replica": True}]},
    }
    s = score(d, summary(st), CAT)
    got = {r.etalon_key: (r.pipeline_id, r.verdict) for r in s.entities
           if r.etalon_key}
    assert got["plane"] == ("e0", "ENTITY-AGREE")
    assert got["owner"] == ("e1", "ENTITY-AGREE")


def test_a_run_that_matches_the_etalon_scores_clean():
    s = score(doc(), summary(PERFECT), CAT)
    assert s.subject_verdict == SUBJECT_AGREE
    assert [r.verdict for r in s.columns] == [AGREE] * 5
    assert [r.keys_verdict for r in s.entities] == [KEYS_AGREE, KEYS_AGREE]
    t = s.totals()
    assert t["columns"]["acceptable_of_bound"] == 1.0 and t["columns"]["acceptable_of_mappable"] == 1.0
    assert t["no_home"]["stretched"] == 0
    assert t["edges"] == {"expected": 1, "found": 1, "acceptable": 0,
                          "endpoints_wrong": 0, "missing": 0, "extra": 0,
                          "unproducible": 0}


def test_an_accepted_alternative_is_defensible_not_agreement():
    st = copy.deepcopy(PERFECT)
    st["bindings"]["c1"]["prop"] = "Airplane:model"
    cols = copy.deepcopy(MINIMAL["columns"])
    cols[1]["accept"] = ["Airplane:model"]
    s = score(doc(columns=cols), summary(st), CAT)
    assert s.columns[1].verdict == DEFENSIBLE
    assert s.totals()["columns"]["acceptable_of_bound"] == 1.0


def test_a_generalised_subject_is_acceptable_and_a_foreign_one_is_not():
    assert score(doc(), summary(PERFECT, subject="Vehicle"),
                 CAT).subject_verdict == SUBJECT_ACCEPTABLE
    assert score(doc(), summary(PERFECT, subject="Audio"),
                 CAT).subject_verdict == SUBJECT_WRONG


def test_a_column_kept_as_identity_and_never_emitted_is_not_a_plain_miss():
    """A key can identify an entity without supplying a property."""
    st = copy.deepcopy(PERFECT)
    del st["bindings"]["c0"]
    s = score(doc(), summary(st), CAT)
    assert s.columns[0].verdict == KEY_ONLY
    assert s.columns[0].keyed is True
    t = s.totals()
    assert t["columns"]["key_only"] == 1 and t["columns"]["missed"] == 0
    # It is not counted as an attempted binding, so it cannot flatter precision.
    assert t["columns"]["bound"] == 2 and t["columns"]["acceptable_of_bound"] == 1.0
    assert t["columns"]["acceptable_of_mappable"] == round(2 / 3, 4)


def test_a_mappable_column_neither_bound_nor_keyed_is_missed():
    st = copy.deepcopy(PERFECT)
    del st["bindings"]["c1"]
    assert score(doc(), summary(st), CAT).columns[1].verdict == MISSED


def test_a_pre_registered_abstention_is_defensible():
    """An allowed abstention earns no property coverage."""
    st = copy.deepcopy(PERFECT)
    del st["bindings"]["c1"]
    cols = copy.deepcopy(MINIMAL["columns"])
    cols[1]["accept_decline"] = True
    s = score(doc(columns=cols), summary(st), CAT)
    assert s.columns[1].verdict == DEFENSIBLE
    t = s.totals()
    assert t["columns"]["bound"] == 2 and t["columns"]["correct"] == 2
    assert t["columns"]["declined_defensibly"] == 1
    assert t["columns"]["acceptable_of_mappable"] == round(2 / 3, 4)


def test_binding_a_column_with_no_home_is_stretching():
    st = copy.deepcopy(PERFECT)
    st["bindings"]["c3"] = {"on": "e0", "prop": "Airplane:model", "type": "string"}
    s = score(doc(), summary(st), CAT)
    assert s.columns[3].verdict == STRETCHED
    assert s.totals()["no_home"]["stretched"] == 1
    assert s.totals()["no_home"]["specificity"] == 0.5


def test_a_wrong_property_is_wrong_and_costs_precision():
    st = copy.deepcopy(PERFECT)
    st["bindings"]["c1"]["prop"] = "Airplane:model"
    s = score(doc(), summary(st), CAT)
    assert s.columns[1].verdict == WRONG
    assert s.totals()["columns"]["acceptable_of_bound"] == round(2 / 3, 4)


def test_an_entity_with_no_key_is_visible_even_when_its_columns_agree():
    """An empty key list gives one identity per row."""
    st = copy.deepcopy(PERFECT)
    st["entities"][1]["keys"] = []
    s = score(doc(), summary(st), CAT)
    assert [r.verdict for r in s.columns] == [AGREE] * 5
    assert s.entities[1].keys_verdict == KEYS_EMPTY
    assert s.totals()["entities"]["keys_empty"] == 1


def test_a_missing_edge_is_visible_even_when_every_column_agrees():
    st = copy.deepcopy(PERFECT)
    st["edges"] = []
    s = score(doc(), summary(st), CAT)
    assert [r.verdict for r in s.columns] == [AGREE] * 5
    assert s.edges[0].verdict == EDGE_MISSING
    assert s.totals()["edges"]["missing"] == 1


def test_a_relation_ftm_models_as_a_property_now_counts_and_can_be_missed():
    s = score(doc(edges=[*MINIMAL["edges"],
                         {"key": "op", "kind": "property",
                          "prop": "Airplane:operator",
                          "source": "plane", "target": "owner"}]),
              summary(PERFECT), CAT)
    verdicts = {r.verdict for r in s.edges}
    assert EDGE_UNPRODUCIBLE not in verdicts
    t = s.totals()
    assert t["edges"]["expected"] == 2 and t["edges"]["unproducible"] == 0
    assert t["edges"]["missing"] == 1


def test_an_expected_entity_the_run_never_produced_is_missing():
    st = copy.deepcopy(PERFECT)
    st["entities"] = st["entities"][:1]
    st["edges"] = []
    s = score(doc(), summary(st), CAT)
    assert s.entities[1].verdict == ENTITY_MISSING
    assert s.totals()["entities"]["missing"] == 1


def test_an_exact_schema_match_is_never_consumed_by_a_generalisation():
    """Reserve the exact schema match before considering broader alternatives."""
    raw = copy.deepcopy(MINIMAL)
    raw["entities"] = [{"key": "body", "schema": "PublicBody",
                        "accept": ["Organization"], "keys": ["c2"]},
                       {"key": "plane", "schema": "Airplane", "keys": ["c0"]}]
    raw["columns"][2]["answer"] = "PublicBody:name"
    raw["edges"] = []
    st = copy.deepcopy(PERFECT)
    st["edges"] = []
    st["entities"] = [{"id": "e0", "schema": "Organization", "keys": ["c2"]},
                      {"id": "e1", "schema": "PublicBody", "keys": ["c2"]},
                      {"id": "e2", "schema": "Airplane", "keys": ["c0"]}]
    st["bindings"]["c2"]["prop"] = "PublicBody:name"
    s = score(parse(raw, CAT), summary(st), CAT)
    assert s.entities[0].pipeline_schema == "PublicBody"


def test_a_binding_whose_every_value_was_refused_is_flagged():
    s = score(doc(), summary(PERFECT, coverage={
        "c1": {"status": "bound", "values": 872, "emitted": 0, "rejected": 872,
               "declined": 0, "unaccounted": 0}}), CAT)
    assert s.columns[1].invalid is True
    assert s.totals()["columns"]["invalid"] == 1


def test_a_summary_without_the_structure_block_cannot_be_scored():
    with pytest.raises(ValueError, match="predates"):
        score(doc(), {"subject_declared": "Airplane", "coverage": {}}, CAT)


def test_an_empty_denominator_reports_nothing_rather_than_perfection():
    raw = copy.deepcopy(MINIMAL)
    raw["columns"] = [{"id": "c0", "header": "x", "role": "key"},
                      {"id": "c2", "header": "y", "role": "key"}]
    raw["edges"] = []
    t = score(parse(raw, CAT), summary(PERFECT), CAT).totals()
    assert t["columns"]["with_a_property_home"] == 0
    assert t["columns"]["acceptable_of_bound"] is None and t["columns"]["acceptable_of_mappable"] is None


def _commit(workspace, safe_id, sha256, structure=PERFECT):
    """Commit a summary through the workspace API to match the on-disk layout."""
    import json

    staged = workspace.staging_dir(safe_id)
    with open(os.path.join(staged, "summary.json"), "w", encoding="utf-8") as fh:
        json.dump({"source": {"sha256": sha256, "sheet": ""},
                   "structure": structure}, fh)
    workspace.commit_source(safe_id, staged, {})


def test_the_run_is_found_by_content_not_by_path(tmp_path):
    from ftmap.workspace import create_workspace

    workspace = create_workspace(str(tmp_path / "work"))
    _commit(workspace, "a", "b" * 64)
    _commit(workspace, "b", "a" * 64)

    assert find_summary(doc(), str(tmp_path / "work"))["source"]["sha256"] == "a" * 64
    with pytest.raises(FileNotFoundError, match="did not read"):
        find_summary(doc(source={"path": "x", "sha256": "c" * 64}),
                     str(tmp_path / "work"))


def test_a_legacy_flat_run_still_scores(tmp_path):
    """Retained workspaces can predate the manifest."""
    import json

    out = tmp_path / "legacy"
    (out / "a").mkdir(parents=True)
    (out / "a" / "summary.json").write_text(json.dumps(
        {"source": {"sha256": "a" * 64, "sheet": ""}, "structure": PERFECT}))

    assert find_summary(doc(), str(out))["source"]["sha256"] == "a" * 64


def test_the_current_generation_is_scored_not_a_superseded_one(tmp_path):
    from ftmap.workspace import create_workspace

    workspace = create_workspace(str(tmp_path / "work"))
    _commit(workspace, "a", "a" * 64, structure=PERFECT)
    _commit(workspace, "a", "d" * 64, structure=PERFECT)   # rerun, new bytes

    assert find_summary(doc(source={"path": "x", "sha256": "d" * 64}),
                        str(tmp_path / "work"))["source"]["sha256"] == "d" * 64
    with pytest.raises(FileNotFoundError, match="did not read"):
        find_summary(doc(), str(tmp_path / "work"))


def test_every_etalon_names_bytes_that_are_actually_in_the_corpus():
    root = os.path.dirname(ETALONS.rstrip("/"))
    repo = os.path.dirname(os.path.dirname(root))
    for f in shipped():
        d = load(f, CAT)
        path = os.path.join(repo, d.path)
        if not d.path or not os.path.exists(path):
            continue
        with open(path, "rb") as fh:
            digest = hashlib.sha256(fh.read()).hexdigest()
        assert digest == d.sha256, f"{f} names {d.path} but not its bytes"


def test_two_entities_of_one_schema_are_paired_by_their_keys():
    """Use column evidence to distinguish two participants with the same schema."""
    raw = copy.deepcopy(MINIMAL)
    raw["entities"] = [
        {"key": "plane", "schema": "Airplane", "keys": ["c0"]},
        {"key": "owner", "schema": "Company", "accept": ["Organization"],
         "keys": ["c2"]},
        {"key": "operator", "schema": "Company", "accept": ["Organization"],
         "keys": ["c1"]},
    ]
    raw["columns"][1] = {"id": "c1", "header": "operator", "role": "key+property",
                         "answer": "Company:name"}
    st = copy.deepcopy(PERFECT)
    st["entities"] = [
        {"id": "e0", "schema": "Airplane", "keys": ["c0"]},
        # The first candidate has no key.
        {"id": "e1", "schema": "Organization", "keys": []},
        {"id": "e2", "schema": "Organization", "keys": ["c2"]},
    ]
    st["edges"] = [{"id": "g0", "schema": "Ownership", "source": "e2",
                    "target": "e0"}]
    st["bindings"]["c1"] = {"on": "e1", "prop": "Company:name", "type": "name"}
    st["bindings"]["c2"] = {"on": "e2", "prop": "Company:name", "type": "name"}
    s = score(parse(raw, CAT), summary(st), CAT)
    by_key = {r.etalon_key: r for r in s.entities}
    assert by_key["owner"].pipeline_id == "e2"
    assert by_key["owner"].keys_verdict == KEYS_AGREE
    assert by_key["operator"].keys_verdict == KEYS_EMPTY
    assert s.edges[0].verdict == "EDGE-AGREE"


def test_one_property_under_two_spellings_is_agreement_not_disagreement():
    """An inherited description has a single definition across both schemas."""
    st = copy.deepcopy(PERFECT)
    st["bindings"]["c2"]["prop"] = "LegalEntity:name"
    s = score(doc(), summary(st), CAT)
    assert s.columns[2].verdict == AGREE


def test_a_shared_local_name_across_unrelated_schemata_is_still_wrong():
    """The same local name can denote different properties on unrelated schemas."""
    raw = copy.deepcopy(MINIMAL)
    raw["entities"] = [{"key": "body", "schema": "PublicBody", "keys": ["c0"]}]
    raw["columns"] = [{"id": "c0", "header": "code", "role": "key+property",
                       "answer": "PublicBody:registrationNumber"},
                      {"id": "c1", "header": "name", "role": "property",
                       "answer": "PublicBody:name"}]
    raw["edges"] = []
    st = {"entities": [{"id": "e0", "schema": "CourtCase", "keys": ["c0"]}],
          "edges": [],
          "bindings": {"c1": {"on": "e0", "prop": "CourtCase:name",
                              "type": "name"}}}
    assert score(parse(raw, CAT), summary(st), CAT).columns[1].verdict == WRONG


def test_two_sheets_of_one_workbook_do_not_collide_in_a_report():
    """Worksheets share the file digest but have independent references."""
    a = doc(source={"path": "wb.xlsx", "sha256": "a" * 64, "sheet": "S1"})
    b = doc(source={"path": "wb.xlsx", "sha256": "a" * 64, "sheet": "S2"})
    sa, sb = score(a, summary(PERFECT), CAT), score(b, summary(PERFECT), CAT)
    assert sa.source != sb.source
    assert len({sa.source: 1, sb.source: 1}) == 2
    assert score(doc(), summary(PERFECT), CAT).source == "x.csv"


def test_a_declined_column_may_pre_register_a_binding_that_beats_declining():
    """A reference can allow a specific binding even when abstention is preferred."""
    cols = copy.deepcopy(MINIMAL["columns"])
    cols[3]["accept_binding"] = ["Vessel:imoNumber"]
    st = copy.deepcopy(PERFECT)
    st["bindings"]["c3"] = {"on": "e0", "prop": "Vessel:imoNumber",
                            "type": "identifier"}
    s = score(doc(columns=cols), summary(st), CAT)
    assert s.columns[3].verdict == DEFENSIBLE
    assert s.totals()["no_home"]["stretched"] == 0
    # An unlisted binding still counts as an error.
    st["bindings"]["c3"]["prop"] = "Airplane:model"
    assert score(doc(columns=cols), summary(st), CAT).columns[3].verdict == STRETCHED


def test_accept_binding_is_refused_on_a_column_that_carries_a_property():
    cols = copy.deepcopy(MINIMAL["columns"])
    cols[1]["accept_binding"] = ["Airplane:model"]
    refuses("`accept_binding` is for a column the etalon DECLINES",
            columns=cols)


def test_an_entity_no_column_can_produce_is_not_counted_as_missing():
    """Exclude an entity that can only be read from the title."""
    ents = copy.deepcopy(MINIMAL["entities"])
    ents.append({"key": "buyer", "schema": "PublicBody", "producible": False,
                 "why": "lives in a merged title cell above the header"})
    s = score(doc(entities=ents), summary(PERFECT), CAT)
    by = {r.etalon_key: r for r in s.entities}
    assert by["buyer"].verdict == "ENTITY-UNPRODUCIBLE"
    t = s.totals()["entities"]
    assert t["unproducible"] == 1 and t["missing"] == 0
    assert t["expected"] == 2, "the unproducible one is out of the denominator"


def test_an_unproducible_entity_may_not_also_be_keyed():
    ents = copy.deepcopy(MINIMAL["entities"])
    ents.append({"key": "buyer", "schema": "PublicBody", "producible": False,
                 "keys": ["c3"]})
    refuses("cannot also be keyed", entities=ents)


def test_a_table_scoped_entity_is_judged_on_how_many_came_out():
    """A table-scoped participant should produce exactly one instance."""
    ents = copy.deepcopy(MINIMAL["entities"])
    ents[1] = {"key": "owner", "schema": "Company", "keys": ["c2"],
               "scope": "table"}
    one = summary(PERFECT); one["entities"] = {"Company": 1, "Airplane": 30}
    many = summary(PERFECT); many["entities"] = {"Company": 30, "Airplane": 30}
    # Read counts under the schema actually used by the run.
    gen = copy.deepcopy(PERFECT)
    gen["entities"][1]["schema"] = "Organization"
    gen["bindings"]["c2"]["prop"] = "Organization:name"
    g = summary(gen); g["entities"] = {"Organization": 30, "Airplane": 30}
    ents_acc = copy.deepcopy(ents)
    ents_acc[1]["accept"] = ["Organization"]
    assert score(doc(entities=ents_acc), g, CAT).entities[1].keys_verdict == KEYS_DIFFER
    assert score(doc(entities=ents), one, CAT).entities[1].keys_verdict == KEYS_AGREE
    assert score(doc(entities=ents), many, CAT).entities[1].keys_verdict == KEYS_DIFFER
    # Same census, but the run declared no key at all: named, not softened.
    st = copy.deepcopy(PERFECT)
    st["entities"][1]["keys"] = []
    m2 = summary(st); m2["entities"] = {"Company": 30}
    assert score(doc(entities=ents), m2, CAT).entities[1].keys_verdict == KEYS_EMPTY


def test_a_table_whose_correct_output_is_no_entity_may_say_so():
    """A sheet of code definitions can legitimately produce no entities."""
    raw = copy.deepcopy(MINIMAL)
    raw["entities"] = []
    raw["edges"] = []
    raw["produces_nothing"] = "a codelist consumed during the sibling sheets' ingest"
    raw["columns"] = [{"id": "c0", "header": "Символ", "role": "unmappable"},
                      {"id": "c1", "header": "Значення", "role": "unmappable"}]
    d = parse(raw, CAT)
    assert d.entities == ()
    st = {"entities": [], "edges": [], "bindings": {}}
    quiet = summary(st); quiet["entities"] = {}
    assert score(d, quiet, CAT).produces_nothing_verdict == "PRODUCES-NOTHING-AGREE"
    noisy = summary(st); noisy["entities"] = {"Thing": 209}
    assert score(d, noisy, CAT).produces_nothing_verdict == "PRODUCES-NOTHING-WRONG"


def test_an_empty_entity_list_without_a_reason_is_still_an_omission():
    raw = copy.deepcopy(MINIMAL)
    raw["entities"] = []
    raw["edges"] = []
    with pytest.raises(EtalonError, match="entities is empty"):
        parse(raw, CAT)


def test_produces_nothing_may_not_contradict_a_column_answer():
    raw = copy.deepcopy(MINIMAL)
    raw["entities"] = []
    raw["edges"] = []
    raw["produces_nothing"] = "a codelist"
    with pytest.raises(EtalonError, match="but a column is answered"):
        parse(raw, CAT)


def test_a_caveat_is_carried_and_printed_but_never_scored():
    """A caveat explains a choice without changing its score."""
    cols = copy.deepcopy(MINIMAL["columns"])
    cols[1]["caveat"] = "inverted on the 989 de-registration rows"
    s = score(doc(columns=cols), summary(PERFECT), CAT)
    assert s.columns[1].verdict == AGREE
    assert "inverted on the 989" in as_markdown(s)


def test_the_effective_subject_is_scored_beside_the_declared_one():
    st = summary(PERFECT, subject="Audio")
    st["subject"] = "Airplane"
    s = score(doc(), st, CAT)
    assert s.subject_verdict == SUBJECT_WRONG
    assert s.subject_effective_verdict == SUBJECT_AGREE


def test_an_accepted_reading_is_still_accepted_on_a_subschema():
    d = doc(columns=[
        {"id": "c0", "header": "mark", "role": "key+property",
         "answer": "Airplane:registrationNumber"},
        {"id": "c1", "header": "type", "role": "property",
         "answer": "Airplane:model", "accept": ["Vehicle:type"]},
        {"id": "c2", "header": "owner", "role": "key+property",
         "answer": "Company:name"},
    ])
    col = d.columns[1]
    from ftmap.etalon.score import _accepted
    assert _accepted(col, "Vehicle:type", CAT), "the spelling written down"
    assert _accepted(col, "Airplane:type", CAT), "the spelling a run produces"
    assert not _accepted(col, "CourtCase:type", CAT)


def test_entities_sharing_a_schema_do_not_share_their_columns():
    """Shared schema names alone cannot establish ownership of a column."""
    d = doc(
        entities=[
            {"key": "debtor", "schema": "Person", "keys": ["c0"]},
            {"key": "chief", "schema": "Person", "keys": ["c1"]},
            {"key": "office", "schema": "PublicBody", "keys": ["c2"]},
        ],
        edges=[],
        columns=[
            {"id": "c0", "header": "debtor", "role": "key+property",
             "answer": "Person:name"},
            {"id": "c1", "header": "chief", "role": "key+property",
             "answer": "Person:name"},
            {"id": "c2", "header": "office", "role": "key+property",
             "answer": "PublicBody:name"},
            {"id": "c3", "header": "office addr", "role": "property",
             "answer": "PublicBody:address"},
        ])
    owned = {e.key: set(e.columns) for e in d.entities}
    assert owned["debtor"] == {"c0"}, owned
    assert owned["chief"] == {"c1"}, owned
    assert owned["office"] == {"c2", "c3"}, owned


def test_a_column_is_owned_by_an_entity_spelled_at_another_height():
    d = doc(
        entities=[{"key": "firm", "schema": "Company", "keys": ["c0"]}],
        edges=[],
        columns=[
            {"id": "c0", "header": "name", "role": "key+property",
             "answer": "LegalEntity:name"},
            {"id": "c1", "header": "code", "role": "property",
             "answer": "LegalEntity:taxNumber"},
        ])
    assert set(d.entities[0].columns) == {"c0", "c1"}


def test_a_declared_entity_the_run_never_emitted_is_a_key_failure():
    """Zero emitted instances cannot satisfy a table-scoped reference."""
    want = copy.deepcopy(MINIMAL)
    want["entities"][1]["scope"] = "table"
    st = copy.deepcopy(PERFECT)

    one = score(doc(entities=want["entities"]),
                summary(st) | {"entities": {"Airplane": 3, "Company": 1}}, CAT)
    assert one.entities[1].keys_verdict == KEYS_AGREE

    none = score(doc(entities=want["entities"]),
                 summary(st) | {"entities": {"Airplane": 3}}, CAT)
    assert none.entities[1].keys_verdict == KEYS_NONE_EMITTED, (
        "a declared entity with zero emitted instances scored as agreement")

    assert one.totals()["entities"]["keys_agree"] - \
        none.totals()["entities"]["keys_agree"] == 1


def test_the_emission_guard_applies_to_a_row_scoped_entity_too(tmp_path):
    st = copy.deepcopy(PERFECT)
    s = score(doc(), summary(st) | {"entities": {"Company": 1}}, CAT)
    airplane = next(r for r in s.entities if r.etalon_schema == "Airplane")
    assert airplane.keys_verdict == KEYS_NONE_EMITTED
    # Correct key columns alone do not prove that an entity was emitted.
    assert set(airplane.pipeline_keys) == set(airplane.etalon_keys)
    assert s.totals()["entities"]["keys_none_emitted"] == 1

    s = score(doc(), summary(st) | {"entities": {"Airplane": 3, "Company": 1}},
              CAT)
    airplane = next(r for r in s.entities if r.etalon_schema == "Airplane")
    assert airplane.keys_verdict == KEYS_AGREE


def test_an_entity_the_run_declared_and_bound_nothing_to_is_not_a_match():
    """Require at least one bound property before crediting a declared role."""
    empty = copy.deepcopy(PERFECT)
    del empty["bindings"]["c2"]          # nothing is bound to e1 any more
    s = score(doc(), summary(empty), CAT)
    owner = [r for r in s.entities if r.etalon_key == "owner"][0]
    assert owner.verdict == ENTITY_EMPTY
    t = s.totals()
    assert t["entities"]["matched"] == 1
    assert t["entities"]["empty"] == 1


def test_an_entity_may_say_how_many_instances_the_source_holds():
    doc = parse({**MINIMAL, "entities": [
        {**MINIMAL["entities"][0], "instances": 3},
        MINIMAL["entities"][1]]}, CAT)
    assert doc.entities[0].instances == 3
    assert doc.entities[1].instances is None


def test_an_instance_count_that_is_not_a_positive_number_is_refused():
    with pytest.raises(EtalonError) as e:
        parse({**MINIMAL, "entities": [
            {**MINIMAL["entities"][0], "instances": 0},
            MINIMAL["entities"][1]]}, CAT)
    assert "instances" in str(e.value)


def test_a_declaration_built_from_every_row_is_visible_against_its_count():
    """Instance counts distinguish one shared object from a new object on every row."""
    doc = parse({**MINIMAL, "entities": [
        {**MINIMAL["entities"][0], "instances": 3},
        MINIMAL["entities"][1]]}, CAT)
    over = summary({**PERFECT, "entities": [
        {**PERFECT["entities"][0], "instances": 30},
        PERFECT["entities"][1]]})
    s = score(doc, over, CAT)
    plane = [r for r in s.entities if r.etalon_key == "plane"][0]
    assert plane.instances_verdict == INSTANCES_OVER
    assert s.totals()["entities"]["instances_over"] == 1

    right = summary({**PERFECT, "entities": [
        {**PERFECT["entities"][0], "instances": 3},
        PERFECT["entities"][1]]})
    ok = score(doc, right, CAT)
    assert ok.totals()["entities"]["instances_agree"] == 1


def test_an_entity_may_name_the_rows_it_is_built_from():
    """A row selector limits which source records can produce the entity."""
    doc = parse({**MINIMAL, "entities": [
        {**MINIMAL["entities"][0], "rows": {"column": "c1", "value": "SU"}},
        MINIMAL["entities"][1]]}, CAT)
    assert doc.entities[0].rows == ("c1", "SU")
    assert doc.entities[1].rows is None


def test_a_row_selector_naming_an_undeclared_column_is_refused():
    with pytest.raises(EtalonError) as e:
        parse({**MINIMAL, "entities": [
            {**MINIMAL["entities"][0], "rows": {"column": "c9", "value": "x"}},
            MINIMAL["entities"][1]]}, CAT)
    assert "c9" in str(e.value)


def test_a_pairing_with_nothing_in_common_is_not_a_pairing():
    """Reserve a candidate for a role that actually shares its keys or columns."""
    doc = parse({**MINIMAL, "edges": [], "entities": [
        {"key": "elsewhere", "schema": "Company", "keys": ["c1"]},
        {"key": "owner", "schema": "Company", "keys": ["c2"]}],
        "columns": [
            {"id": "c0", "header": "code", "role": "unmappable"},
            {"id": "c1", "header": "інше", "role": "unmappable"},
            {"id": "c2", "header": "власник", "role": "key+property",
             "answer": "Company:name"},
            {"id": "c3", "header": "mass", "role": "unmappable"},
            {"id": "c4", "header": "n/n", "role": "not-data"}]}, CAT)
    structure = {
        "entities": [{"id": "e0", "schema": "Company", "keys": ["c2"]}],
        "edges": [],
        "bindings": {"c2": {"on": "e0", "prop": "Company:name", "type": "name"}},
    }
    s = score(doc, summary(structure), CAT)
    by_key = {r.etalon_key: r for r in s.entities}
    assert by_key["elsewhere"].verdict == ENTITY_MISSING
    assert by_key["owner"].pipeline_id == "e0"


def test_instance_tolerance_is_configuration_not_a_constant():
    """The tolerance affects instance verdicts and must travel with the run."""
    from ftmap.config import Config
    from ftmap.etalon.score import (INSTANCES_AGREE, INSTANCES_OVER,
                                    _instances_verdict)

    cfg = Config.load(None)
    assert cfg.instance_tolerance == 0.05
    assert cfg.as_manifest()["etalon"]["instance_tolerance"] == 0.05
    assert _instances_verdict(100, 104, tolerance=0.05) == INSTANCES_AGREE
    assert _instances_verdict(100, 104, tolerance=0.0) == INSTANCES_OVER


def test_a_want_with_no_twin_does_not_take_the_twin_of_the_want_after_it():
    etalon = doc(
        entities=[{"key": "plane", "schema": "Airplane", "keys": ["c0"]},
                  {"key": "owner", "schema": "Company", "keys": ["c2"]},
                  {"key": "lessor", "schema": "Company", "keys": ["c1"]}],
        edges=[{"key": "own", "kind": "link", "schema": "Ownership",
                "source": "owner", "target": "plane"},
               {"key": "lease", "kind": "link", "schema": "Ownership",
                "source": "lessor", "target": "plane"}],
        columns=[{"id": "c0", "header": "mark", "role": "key+property",
                  "answer": "Airplane:registrationNumber"},
                 {"id": "c1", "header": "lessor", "role": "key+property",
                  "answer": "Company:name"},
                 {"id": "c2", "header": "owner", "role": "key+property",
                  "answer": "Company:name"}])
    st = {
        "entities": [{"id": "e0", "schema": "Airplane", "keys": ["c0"]},
                     {"id": "e1", "schema": "Company", "keys": ["c2"]},
                     {"id": "e2", "schema": "Company", "keys": ["c1"]}],
        # Only the lessor's edge was produced.
        "edges": [{"id": "g0", "schema": "Ownership", "source": "e2", "target": "e0"}],
        "bindings": {
            "c0": {"on": "e0", "prop": "Airplane:registrationNumber", "type": "identifier"},
            "c1": {"on": "e2", "prop": "Company:name", "type": "name"},
            "c2": {"on": "e1", "prop": "Company:name", "type": "name"},
        },
    }
    s = score(etalon, summary(st), CAT)
    got = {r.etalon_key: r.verdict for r in s.edges if r.etalon_key}
    assert got == {"own": EDGE_MISSING, "lease": EDGE_AGREE}


def test_an_edge_to_an_unproducible_entity_is_a_ceiling_not_a_miss():
    """An unreachable endpoint also excludes the relationship."""
    etalon = doc(
        entities=[{"key": "plane", "schema": "Airplane", "keys": ["c0"]},
                  {"key": "owner", "schema": "Company", "keys": ["c2"]},
                  {"key": "registrar", "schema": "PublicBody", "keys": [],
                   "scope": "table", "producible": False}],
        edges=[{"key": "own", "kind": "link", "schema": "Ownership",
                "source": "owner", "target": "plane"},
               {"key": "registered", "kind": "property", "prop": "Airplane:operator",
                "source": "plane", "target": "registrar"}])
    s = score(etalon, summary(copy.deepcopy(PERFECT)), CAT)
    got = {r.etalon_key: r.verdict for r in s.edges if r.etalon_key}
    assert got == {"own": EDGE_AGREE, "registered": EDGE_UNPRODUCIBLE}
    assert s.totals()["edges"]["unproducible"] == 1
    assert s.totals()["edges"]["missing"] == 0


def test_an_etalon_entity_of_an_edge_schema_pairs_with_the_run_s_edge():
    """A link can itself play the role described by a reference entity."""
    cols = copy.deepcopy(MINIMAL["columns"])
    cols[1] = {"id": "c1", "header": "proceeding", "role": "key+property",
               "answer": "Debt:recordId"}
    d = doc(entities=MINIMAL["entities"] + [{"key": "proceeding", "schema": "Debt",
                                             "keys": ["c1"]}],
            columns=cols)
    st = copy.deepcopy(PERFECT)
    st["edges"].append({"id": "g1", "schema": "Debt", "source": "e1", "target": "e0",
                        "keys": ["c1"]})
    st["bindings"]["c1"] = {"on": "g1", "prop": "Debt:recordId", "type": "identifier"}
    got = score(d, summary(st, entities={"Airplane": 1, "Company": 1, "Debt": 1}), CAT)
    row = next(r for r in got.entities if r.etalon_key == "proceeding")
    assert row.verdict != ENTITY_MISSING and row.pipeline_id == "g1"
    assert row.keys_verdict == KEYS_AGREE
    # An edge nobody wanted as an entity is not an extra entity.
    assert not any(r.pipeline_id == "g0" for r in got.entities)


def test_an_edge_may_accept_another_schema_the_endpoints_can_satisfy():
    d = doc(edges=[{"key": "own", "kind": "link", "schema": "Ownership",
                    "source": "owner", "target": "plane",
                    "accept": ["UnknownLink"]}])
    assert d.edges[0].accept == ("UnknownLink",)


def test_an_edge_s_accept_must_name_an_edge_schema_the_endpoints_fit():
    refuses("not an edge schema",
            edges=[{"key": "own", "kind": "link", "schema": "Ownership",
                    "source": "owner", "target": "plane", "accept": ["Person"]}])
    refuses("cannot satisfy",
            edges=[{"key": "own", "kind": "link", "schema": "Ownership",
                    "source": "owner", "target": "plane",
                    "accept": ["Directorship"]}])
    refuses("property edge is one qname",
            edges=[{"key": "op", "kind": "property", "prop": "Airplane:operator",
                    "source": "plane", "target": "owner",
                    "accept": ["Ownership"]}])


def test_a_run_s_edge_under_an_accepted_schema_is_found_not_missing_and_extra():
    """An accepted alternative schema still requires the correct endpoints."""
    from ftmap.etalon.score import EDGE_ACCEPTABLE
    d = doc(edges=[{"key": "own", "kind": "link", "schema": "Ownership",
                    "source": "owner", "target": "plane",
                    "accept": ["UnknownLink"]}])
    st = copy.deepcopy(PERFECT)
    st["edges"] = [{"id": "g0", "schema": "UnknownLink", "source": "e1",
                    "target": "e0"}]
    s = score(d, summary(st), CAT)
    assert [r.verdict for r in s.edges] == [EDGE_ACCEPTABLE]
    assert s.edges[0].schema == "UnknownLink"
    t = s.totals()["edges"]
    assert (t["found"], t["acceptable"], t["missing"], t["extra"]) == (1, 1, 0, 0)
    assert "under an accepted schema" in as_markdown(s)


def test_the_etalon_s_own_schema_takes_the_exact_twin_before_an_accepted_one():
    """Prefer an exact schema match when both readings appear."""
    from ftmap.etalon.score import EDGE_ACCEPTABLE
    d = doc(edges=[{"key": "own", "kind": "link", "schema": "Ownership",
                    "source": "owner", "target": "plane",
                    "accept": ["UnknownLink"]}])
    st = copy.deepcopy(PERFECT)
    st["edges"] = [{"id": "g1", "schema": "UnknownLink", "source": "e1",
                    "target": "e0"},
                   {"id": "g0", "schema": "Ownership", "source": "e1",
                    "target": "e0"}]
    s = score(d, summary(st), CAT)
    assert [r.verdict for r in s.edges] == [EDGE_AGREE, EDGE_EXTRA]
    assert EDGE_ACCEPTABLE not in {r.verdict for r in s.edges}


def test_an_accepted_schema_with_the_wrong_endpoints_is_endpoints_wrong_under_its_own_name():
    from ftmap.etalon.score import EDGE_ENDPOINTS_WRONG
    d = doc(edges=[{"key": "own", "kind": "link", "schema": "Ownership",
                    "source": "owner", "target": "plane",
                    "accept": ["UnknownLink"]}])
    st = copy.deepcopy(PERFECT)
    st["edges"] = [{"id": "g0", "schema": "UnknownLink", "source": "e0",
                    "target": "e1"}]
    s = score(d, summary(st), CAT)
    assert [r.verdict for r in s.edges] == [EDGE_ENDPOINTS_WRONG]
    assert s.edges[0].schema == "UnknownLink"
