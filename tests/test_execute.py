import json
import os

from ftmap.build.emit import (summarise, write_entities, write_statements)
from ftmap.build.execute import Statement, execute
from ftmap.config import Config
from ftmap.io.layout import build_frame
from ftmap.io.tabular import Grid
from ftmap.normalize.canonical import MULTIVALUE_JOIN
from ftmap.plan.compile import compile_mapping, normalize_frame
from ftmap.plan.validate import Decision, ValidatedPlan
from ftmap.vocab.catalogue import Catalogue

CFG = Config.load(None)
CAT = Catalogue.load()

ROWS = [["ПІБ", "Дата народження", "Фракція"],
        ["Коваленко Іван Петрович", "17.09.1980", "Слуга народу"]]


def _frame():
    return build_frame(Grid(rows=ROWS, sheet="арк1", merges=[]),
                       "/corpus/dep.xlsx", "a" * 64, "aaaaaaaaaaaa/арк1", CFG)


def _vplan():
    return ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "party", "schema": "Organization", "keys": ["c2"]}],
        edges=[{"key": "member", "schema": "Membership",
                "source": "person", "target": "party"}],
        bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""},
            {"column": "c1", "prop": "Person:birthDate", "entity": "person",
             "type_name": "date", "why": ""},
            {"column": "c2", "prop": "Organization:name", "entity": "party",
             "type_name": "name", "why": ""},
        ],
        decisions=[Decision("c0", "Person:name", "person", "accepted", "", "model")],
    )


def _run(tmp_path):
    frame, vplan = _frame(), _vplan()
    csv_path = str(tmp_path / "n.csv")
    rejects = normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    entities, statements, emit_rejects = execute(
        mapping, vplan, frame, CAT, "run1", {"c0": "model"})
    return frame, vplan, entities, statements, rejects + emit_rejects


def test_entities_carry_canonical_values(tmp_path):
    _, _, entities, _, _ = _run(tmp_path)
    person = [e for e in entities if e["schema"] == "Person"][0]
    assert person["properties"]["birthDate"] == ["1980-09-17"]
    assert person["properties"]["name"] == ["Коваленко Іван Петрович"]


def test_every_statement_points_back_at_a_cell(tmp_path):
    _, _, _, statements, _ = _run(tmp_path)
    birth = [s for s in statements if s.prop == "birthDate"][0]
    assert birth.value == "1980-09-17"
    assert birth.value_raw == "17.09.1980"
    assert birth.column_id == "c1"
    assert birth.header == "Дата народження"
    assert birth.row == 1
    assert birth.sheet == "арк1"
    assert birth.sha256 == "a" * 64
    assert birth.canonicalizer == "date"
    assert birth.decided_by in {"model", "rule", "analyst"}


def test_a_multi_valued_property_is_ordered_the_same_way_every_run(tmp_path):
    """FollowTheMoney can return an unordered set of values."""
    _, _, entities, statements, _ = _run(tmp_path)
    for e in entities:
        for prop, values in e["properties"].items():
            assert values == sorted(set(values)), (e["schema"], prop)


def test_a_second_row_adds_to_an_entity_rather_than_being_lost(tmp_path):
    """Rows with the same key contribute to one entity."""
    rows = [["ПІБ", "Фракція", "Сайт"],
            ["Коваленко Іван", "Слуга народу", None],
            ["Шевченко Ольга", "Слуга народу", "https://example.org"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/x.csv", "b" * 64, "bbbbbbbbbbbb/", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "party", "schema": "Organization", "keys": ["c1"]}],
        edges=[],
        bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""},
            {"column": "c1", "prop": "Organization:name", "entity": "party",
             "type_name": "name", "why": ""},
            {"column": "c2", "prop": "Organization:website", "entity": "party",
             "type_name": "url", "why": ""},
        ],
        decisions=[],
    )
    csv_path = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    entities, statements, _ = execute(mapping, vplan, frame, CAT, "run1", {})
    party = [e for e in entities if e["schema"] == "Organization"]
    assert len(party) == 1, "both rows name one organization"
    # FollowTheMoney adds a trailing slash to a URL with no path.
    assert party[0]["properties"]["website"] == ["https://example.org/"]


def test_the_summary_s_subject_is_what_validate_read(tmp_path):
    """Binding counts can favour a different schema from the validated subject."""
    frame, vplan, entities, statements, rejects = _run(tmp_path)
    vplan.bindings = [{**b, "entity": "member"} for b in vplan.bindings]
    s = summarise(frame, vplan, entities, statements, rejects, CAT, CFG,
                  {"run_id": "run1"})
    assert s["subject"] == "Person"
    vplan.bindings = []
    s = summarise(frame, vplan, entities, statements, rejects, CAT, CFG,
                  {"run_id": "run1"})
    assert s["subject"] is None


def test_an_edge_reference_is_not_counted_as_unfalsifiable(tmp_path):
    """A generated reference has no source cell to credit."""
    frame, vplan, entities, statements, rejects = _run(tmp_path)
    s = summarise(frame, vplan, entities, statements, rejects, CAT, CFG,
                  {"run_id": "run1"})
    refs = [st for st in statements if st.column_id is None]
    assert refs, "the fixture declares an edge"
    entity_typed = [st for st in statements
                    if CAT.prop(f"{st.schema}:{st.prop}").type_name == "entity"]
    assert entity_typed, "the fixture's edge produces entity-typed statements"
    assert s["unfalsifiable"]["of_statements"] == len(statements) - len(entity_typed)


def test_statements_carry_the_ontology_s_matchable_flag(tmp_path):
    _, _, _, statements, _ = _run(tmp_path)
    by_prop = {s.prop: s for s in statements if s.schema == "Person"}
    assert by_prop["name"].matchable is True
    assert by_prop["birthDate"].matchable is True


def test_edge_properties_produce_no_cell_provenance(tmp_path):
    """member/organization are entity references, not cells. Do not invent one."""
    _, _, _, statements, _ = _run(tmp_path)
    refs = [s for s in statements if s.prop in ("member", "organization")]
    assert refs and all(s.column_id is None for s in refs)


def test_written_files_are_owner_only(tmp_path):
    _, _, entities, statements, _ = _run(tmp_path)
    ep = str(tmp_path / "entities.ftm.json")
    sp = str(tmp_path / "statements.csv")
    write_entities(entities, ep)
    write_statements(statements, sp)
    assert oct(os.stat(ep).st_mode)[-3:] == "600"
    assert oct(os.stat(sp).st_mode)[-3:] == "600"
    with open(ep, encoding="utf-8") as fh:
        first = json.loads(fh.readline())
    assert set(first) == {"id", "schema", "properties"}


def test_summary_contains_no_value_from_the_source(tmp_path):
    frame, vplan, entities, statements, rejects = _run(tmp_path)
    s = summarise(frame, vplan, entities, statements, rejects, CAT, CFG,
                  {"run_id": "run1"})
    blob = json.dumps(s, ensure_ascii=False)
    for forbidden in ("Коваленко", "Слуга народу", "17.09.1980", "1980-09-17"):
        assert forbidden not in blob
    # name-typed bindings rest on a validator that accepts anything
    assert s["unfalsifiable"]["bindings"] == 2
    assert s["unfalsifiable"]["of_bindings"] == 3
    assert s["columns"]["total"] == 3
    assert s["columns"]["mapped"] == 3
    assert s["entities"]["Person"] == 1
    assert s["config"]["model"]["seed"] == 20260810


def test_summary_carries_the_graph_the_plan_describes(tmp_path):
    frame, vplan, entities, statements, rejects = _run(tmp_path)
    st = summarise(frame, vplan, entities, statements, rejects, CAT, CFG,
                   {"run_id": "run1"})["structure"]
    assert st["entities"] == [{"id": "e0", "schema": "Person", "keys": ["c0"],
                               "filter": None, "instances": 1},
                              {"id": "e1", "schema": "Organization",
                               "keys": ["c2"], "filter": None,
                               "instances": 1}]
    assert st["edges"] == [{"id": "g0", "schema": "Membership",
                            "source": "e0", "target": "e1", "keys": []}]
    # Every column holds a list, even with a single binding.
    assert st["bindings"]["c1"] == [{"on": "e0", "prop": "Person:birthDate",
                                     "type": "date"}]


def test_the_model_s_own_entity_keys_stay_off_the_publishable_artefact(tmp_path):
    """Model-generated labels may contain cell values."""
    frame, vplan, entities, statements, rejects = _run(tmp_path)
    st = summarise(frame, vplan, entities, statements, rejects, CAT, CFG,
                   {"run_id": "run1"})["structure"]
    for declared in (e["key"] for e in (*vplan.entities, *vplan.edges)):
        assert f'"{declared}"' not in json.dumps(st, ensure_ascii=False)


# FollowTheMoney checks the Wikidata format after local identifier validation.
ENGINE_ROWS = [["id"],
               ["Q6319"],
               ["NK-26WkuEefVYLmYk8aTHMC9E"],
               ["NKAnkFpprSmpkrtMWnsUASAk"]]


def _engine_frame():
    return build_frame(Grid(rows=ENGINE_ROWS, sheet="s", merges=[]),
                       "/corpus/os.csv", "b" * 64, "bbbbbbbbbbbb/s", CFG)


def _engine_vplan():
    return ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=[{"column": "c0", "prop": "Person:wikidataId",
                   "entity": "person", "type_name": "identifier", "why": ""}],
        decisions=[Decision("c0", "Person:wikidataId", "person", "accepted",
                            "", "model")],
    )


def _engine_run(tmp_path):
    frame, vplan = _engine_frame(), _engine_vplan()
    csv_path = str(tmp_path / "e.csv")
    rejects = normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    entities, statements, emit_rejects = execute(
        mapping, vplan, frame, CAT, "run1", {})
    return frame, vplan, entities, statements, rejects + emit_rejects


def test_a_value_the_engine_refuses_gets_a_reject_line_of_its_own(tmp_path):
    _, _, _, statements, rejects = _engine_run(tmp_path)
    assert [s.value for s in statements] == ["Q6319"]
    refused = [r for r in rejects if r["stage"] == "emit"]
    # Local normalization removes internal punctuation from the identifier.
    assert [r["value"] for r in refused] == ["NK26WkuEefVYLmYk8aTHMC9E"]
    assert refused[0]["reason"] == (
        "not in the wikidata format this property is declared to carry")
    assert refused[0]["canonicalizer"] == "followthemoney"
    assert refused[0]["column"] == "c0"
    assert refused[0]["row"] == 2
    assert refused[0]["prop"] == "Person:wikidataId"


def test_the_two_stages_are_told_apart_on_one_column(tmp_path):
    """Distinguish local rejection from a later rejection by FollowTheMoney."""
    _, _, _, _, rejects = _engine_run(tmp_path)
    by_stage = {r["stage"]: r for r in rejects}
    assert set(by_stage) == {"normalize", "emit"}
    assert by_stage["normalize"]["canonicalizer"] == "identifier"
    assert by_stage["normalize"]["row"] == 3
    assert by_stage["emit"]["canonicalizer"] == "followthemoney"


def test_every_bound_column_adds_up(tmp_path):
    """Reconcile source values and emitted claims separately."""
    frame, vplan, _, statements, rejects = _engine_run(tmp_path)
    s = summarise(frame, vplan, [], statements, rejects, CAT, CFG,
                  {"run_id": "run1"})
    cov, claims = s["coverage"], s["claims"]
    assert cov["c0"] == {"status": "bound", "role": "key", "values": 3,
                         "offered": 2, "rejected": 1, "declined": 0,
                         "structural": 0, "outside_selection": 0,
                         "unaccounted": 0}
    (claim,) = claims
    assert claim["column"] == "c0" and claim["prop"] == "Person:wikidataId"
    assert claim["expected"] == 2 and claim["emitted"] == 1
    assert claim["rejected"] == 1
    assert claim["shortfall"] == 0 and claim["over_emission"] == 0

    for col, acc in cov.items():
        assert acc["status"] == "bound", col
        assert acc["offered"] + acc["rejected"] == acc["values"], col
        assert acc["unaccounted"] == 0, col
    assert s["coverage_totals"]["accounting_valid"] is True


def test_coverage_covers_a_multi_valued_cell(tmp_path):
    """Two identifiers in one cell count as two values."""
    rows = [["id"], ["12345 67890"], ["Q6319"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/corpus/m.csv", "c" * 64, "cccccccccccc/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=[{"column": "c0", "prop": "Person:idNumber",
                   "entity": "person", "type_name": "identifier", "why": ""}],
        decisions=[],
    )
    csv_path = str(tmp_path / "m.csv")
    rejects = normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    _, statements, emit_rejects = execute(mapping, vplan, frame, CAT, "run1", {})
    s = summarise(frame, vplan, [], statements, rejects + emit_rejects, CAT,
                  CFG, {"run_id": "run1"})
    assert s["coverage"]["c0"]["values"] == 3
    assert s["coverage"]["c0"]["offered"] == 3
    assert s["coverage"]["c0"]["unaccounted"] == 0
    (claim,) = s["claims"]
    assert claim["expected"] == 3 and claim["emitted"] == 3


def _debris_run(tmp_path, rows, bindings):
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/corpus/sep.csv", "f" * 64, "ffffffffffff/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=bindings,
        decisions=[],
    )
    csv_path = str(tmp_path / "sep.csv")
    rejects = normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    entities, statements, emit_rejects = execute(
        mapping, vplan, frame, CAT, "run1", {})
    cov = summarise(frame, vplan, entities, statements, rejects + emit_rejects,
                    CAT, CFG, {"run_id": "run1"})["coverage"]
    return entities, statements, rejects + emit_rejects, cov


def test_a_stray_separator_is_not_an_extra_value(tmp_path):
    rows = [["ПІБ", "Код"],
            ["Іван;", "1025400524313;"],
            [";Петро", ";5401103595"],
            ["Ольга; ", "76403757; "],
            ["Марія;;", "12345678;;"],
            [" ; Ганна ; ", " ; 87654321 ; "]]
    entities, statements, _, cov = _debris_run(tmp_path, rows, [
        {"column": "c0", "prop": "Person:name", "entity": "person", "why": "",
         "type_name": "name"},
        {"column": "c1", "prop": "Person:idNumber", "entity": "person",
         "type_name": "identifier", "why": ""}])

    for col in ("c0", "c1"):
        assert cov[col] == {"status": "bound",
                            "role": "key" if col == "c0" else None,
                            "values": 5, "offered": 5, "rejected": 0,
                            "declined": 0, "structural": 0,
                            "outside_selection": 0, "unaccounted": 0}, col
    names = [v for e in entities for v in e["properties"].get("name", [])]
    assert set(names) == {"Іван", "Петро", "Ольга", "Марія", "Ганна"}
    assert len(names) == 5
    assert all(s.value.strip() for s in statements)


def test_a_cell_that_is_nothing_but_separators_is_reported_not_dropped(tmp_path):
    """A cell with separators but no content still needs a recorded outcome."""
    rows = [["ПІБ", "Код"],
            ["Іван", "1025400524313"],
            [";", ";;"]]
    _, statements, rejects, cov = _debris_run(tmp_path, rows, [
        {"column": "c0", "prop": "Person:name", "entity": "person", "why": "",
         "type_name": "name"},
        {"column": "c1", "prop": "Person:idNumber", "entity": "person",
         "type_name": "identifier", "why": ""}])

    for col in ("c0", "c1"):
        assert cov[col] == {"status": "bound",
                            "role": "key" if col == "c0" else None,
                            "values": 2, "offered": 1, "rejected": 1,
                            "declined": 0, "structural": 0,
                            "outside_selection": 0, "unaccounted": 0}, col
    refused = {r["column"]: r for r in rejects if r["row"] == 2}
    assert set(refused) == {"c0", "c1"}
    assert refused["c0"]["stage"] == "normalize"
    assert refused["c0"]["canonicalizer"] == "namex0"
    assert refused["c1"]["canonicalizer"] == "identifierx0"
    assert all("separator" in r["reason"] for r in refused.values())
    assert len(statements) == 2


def test_a_bad_part_of_a_pack_is_rejected_without_costing_the_pack(tmp_path):
    """A malformed part should leave its valid neighbours intact."""
    rows = [["ПІБ", "Код"],
            ["Коваленко Іван", "1025400524313"],
            ["Іван; - ; Петро", "1025400524313;ІПН"]]
    entities, statements, rejects, cov = _debris_run(tmp_path, rows, [
        {"column": "c0", "prop": "Person:name", "entity": "person", "why": "",
         "type_name": "name"},
        {"column": "c1", "prop": "Person:idNumber", "entity": "person",
         "type_name": "identifier", "why": ""}])

    assert cov["c0"] == {"status": "bound", "role": "key", "values": 4,
                         "offered": 3, "rejected": 1, "declined": 0,
                         "structural": 0, "outside_selection": 0,
                         "unaccounted": 0}
    assert cov["c1"] == {"status": "bound", "role": None, "values": 3,
                         "offered": 2, "rejected": 1, "declined": 0,
                         "structural": 0, "outside_selection": 0,
                         "unaccounted": 0}
    # Identify each rejected part so the original cell can be reconciled.
    refused = {r["column"]: r for r in rejects if r["row"] == 2}
    assert set(refused) == {"c0", "c1"}
    assert refused["c0"]["value"] == "-"
    assert refused["c1"]["value"] == "ІПН"
    assert all(r["stage"] == "normalize" for r in refused.values())
    assert refused["c0"]["canonicalizer"] == "namex2of3"
    assert refused["c1"]["canonicalizer"] == "identifierx1of2"
    assert len(statements) == 5
    assert all(MULTIVALUE_JOIN not in s.value for s in statements)
    values = {v for e in entities for vs in e["properties"].values() for v in vs}
    assert {"Іван", "Петро", "1025400524313"} <= values
    assert "ІПН" not in values and "-" not in values


def test_a_pack_no_part_of_which_is_a_value_still_closes(tmp_path):
    rows = [["ПІБ", "Код"],
            ["Коваленко Іван", "1025400524313"],
            ["-;+", "ab;cd"]]
    _, statements, rejects, cov = _debris_run(tmp_path, rows, [
        {"column": "c0", "prop": "Person:name", "entity": "person", "why": "",
         "type_name": "name"},
        {"column": "c1", "prop": "Person:idNumber", "entity": "person",
         "type_name": "identifier", "why": ""}])

    for col in ("c0", "c1"):
        assert cov[col] == {"status": "bound",
                            "role": "key" if col == "c0" else None,
                            "values": 2, "offered": 1, "rejected": 1,
                            "declined": 0, "structural": 0,
                            "outside_selection": 0, "unaccounted": 0}, col
    refused = {r["column"]: r for r in rejects if r["row"] == 2}
    assert refused["c0"]["value"] == "-;+"
    assert refused["c1"]["value"] == "ab;cd"
    assert len(statements) == 2


def test_the_reject_summary_is_still_value_free(tmp_path):
    frame, vplan, entities, statements, rejects = _engine_run(tmp_path)
    s = summarise(frame, vplan, entities, statements, rejects, CAT, CFG,
                  {"run_id": "run1"})
    blob = json.dumps(s, ensure_ascii=False)
    for forbidden in ("NK-26WkuEefVYLmYk8aTHMC9E", "NKAnkFpprSmpkrtMWnsUASAk",
                      "Q6319"):
        assert forbidden not in blob
    assert s["rejects"]["by_stage"] == {"normalize": 1, "emit": 1}


def test_a_row_that_produced_no_entity_still_accounts_for_its_values(tmp_path):
    """An empty key suppresses the entity but leaves source values to account for."""
    rows = [["Код", "ПІБ"],
            ["k1", "Коваленко Іван Петрович"],
            ["", "Шевченко Ольга Миколаївна"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/corpus/k.csv", "d" * 64, "dddddddddddd/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=[{"column": "c1", "prop": "Person:name", "entity": "person",
                   "type_name": "name", "why": ""}],
        decisions=[],
    )
    csv_path = str(tmp_path / "k.csv")
    rejects = normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    _, statements, emit_rejects = execute(mapping, vplan, frame, CAT, "run1", {})
    assert len(statements) == 1
    assert [r["row"] for r in emit_rejects] == [2]
    assert emit_rejects[0]["column"] == "c1"
    assert emit_rejects[0]["reason"] == (
        "no entity was produced for this row, so every value on it was dropped")
    cov = summarise(frame, vplan, [], statements, rejects + emit_rejects, CAT,
                    CFG, {"run_id": "run1"})["coverage"]
    assert cov["c1"]["unaccounted"] == 0


def test_two_columns_on_one_property_do_not_vanish_without_a_word(tmp_path):
    rows = [["first_seen", "last_seen"],
            ["2021-03-01", "2024-01-05"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/corpus/d.csv", "e" * 64, "eeeeeeeeeeee/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=[{"column": "c0", "prop": "Person:retrievedAt", "entity": "person",
                   "type_name": "date", "why": ""},
                  {"column": "c1", "prop": "Person:retrievedAt", "entity": "person",
                   "type_name": "date", "why": ""}],
        decisions=[],
    )
    csv_path = str(tmp_path / "d.csv")
    rejects = normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    _, statements, emit_rejects = execute(mapping, vplan, frame, CAT, "run1", {})
    lost = {b["column"] for b in vplan.bindings} - {s.column_id for s in statements}
    assert len(lost) == 1
    assert {r["column"] for r in emit_rejects} == lost
    assert emit_rejects[0]["reason"] == (
        "the compiled mapping reads no column for this property, so nothing "
        "on this column was ever offered to the engine")
    cov = summarise(frame, vplan, [], statements, rejects + emit_rejects, CAT,
                    CFG, {"run_id": "run1"})["coverage"]
    assert all(a["unaccounted"] == 0 for a in cov.values())


def test_two_columns_feeding_one_property_each_keep_their_provenance(tmp_path):
    """A shared output property still needs attribution to its source columns."""
    rows = [["name", "countries", "country_codes"],
            ["Kyiv, Khreshchatyk 1", "Ukraine", "UKR"],
            ["Limassol, Makariou 5", "Cyprus", None],
            ["Valletta, Republic St", None, "MLT"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/corpus/a.csv", "a" * 64, "aaaaaaaaaaaa/s", CFG)
    vplan = ValidatedPlan(
        subject="Address",
        entities=[{"key": "addr", "schema": "Address", "keys": ["c0"]}],
        edges=[],
        bindings=[{"column": "c0", "prop": "Address:full", "entity": "addr",
                   "type_name": "address", "why": ""},
                  {"column": "c1", "prop": "Address:country", "entity": "addr",
                   "type_name": "country", "why": ""},
                  {"column": "c2", "prop": "Address:country", "entity": "addr",
                   "type_name": "country", "why": ""}],
        decisions=[],
    )
    csv_path = str(tmp_path / "a.csv")
    rejects = normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    assert mapping["entities"]["addr"]["properties"]["country"] == {
        "columns": ["c1", "c2"], "split": MULTIVALUE_JOIN}
    entities, statements, emit_rejects = execute(mapping, vplan, frame, CAT,
                                                 "run1", {})
    assert emit_rejects == []
    by_row = {}
    for s in statements:
        if s.prop == "country":
            by_row.setdefault(s.row, []).append((s.column_id, s.value))
    assert sorted(by_row[1]) == [("c1", "ua"), ("c2", "ua")]
    assert by_row[2] == [("c1", "cy")]
    assert by_row[3] == [("c2", "mt")]
    assert {e["properties"]["country"][0] for e in entities} == {"ua", "cy", "mt"}
    s = summarise(frame, vplan, entities, statements, rejects + emit_rejects,
                  CAT, CFG, {"run_id": "run1"})
    claims = {c["column"]: c for c in s["claims"] if c["prop"] == "Address:country"}
    assert claims["c1"]["expected"] == 2 and claims["c1"]["emitted"] == 2
    assert claims["c2"]["expected"] == 2 and claims["c2"]["emitted"] == 2
    assert all(c["shortfall"] == 0 and c["over_emission"] == 0
               for c in claims.values())
    assert s["coverage"]["c1"]["status"] == "bound"
    assert s["coverage"]["c2"]["status"] == "bound"
    assert s["coverage_totals"]["accounting_valid"] is True


def test_a_displaced_duplicate_binding_is_voiced_even_when_the_column_is_tapped(tmp_path):
    """Account for each participant, property and source column together."""
    rows = [["Прізвище", "Код", "Опис"],
            ["Коваленко", "1025400524313", "справа"],
            ["Шевченко", "5401103595", "провадження"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/corpus/dup.csv", "9" * 64, "999999999999/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "note", "schema": "Note", "keys": ["c0"]}],
        edges=[],
        bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""},
            # Both columns claim the same property on the same participant.
            {"column": "c1", "prop": "Person:idNumber", "entity": "person",
             "type_name": "identifier", "why": ""},
            {"column": "c2", "prop": "Person:idNumber", "entity": "person",
             "type_name": "string", "why": ""},
            # A different entity also reads the displaced column.
            {"column": "c1", "prop": "Note:description", "entity": "note",
             "type_name": "string", "why": ""},
        ],
        decisions=[],
    )
    csv_path = str(tmp_path / "dup.csv")
    rejects = normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    _, statements, emit_rejects = execute(mapping, vplan, frame, CAT, "run1", {})
    displaced = [r for r in emit_rejects
                 if r["column"] == "c1" and r["prop"] == "Person:idNumber"]
    assert len(displaced) == 2, emit_rejects
    assert all("reads no column" in r["reason"] for r in displaced)
    s = summarise(frame, vplan, [], statements, rejects + emit_rejects, CAT,
                  CFG, {"run_id": "r"})
    claim = next(c for c in s["claims"]
                 if c["column"] == "c1" and c["prop"] == "Person:idNumber")
    assert claim["emitted"] == 0 and claim["rejected"] == 2
    assert claim["shortfall"] == 0
    assert s["coverage_totals"]["accounting_valid"] is True


def test_a_binding_dropped_before_emission_is_still_accounted_for(tmp_path):
    """Report bindings removed before emission even if none survive."""
    frame = _frame()
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=[],
        decisions=[
            Decision("c0", "Organization:name", "person", "rejected",
                     "schema Person does not carry Organization:name", "rule"),
            Decision("c1", "unmapped", "none", "unmapped", "a row ordinal",
                     "model"),
            # The key decision concerns the column without claiming a property.
            Decision("c0", None, "person", "accepted", "key fill 1.00", "rule"),
        ],
    )
    cov = summarise(frame, vplan, [], [], [], CAT, CFG, {"run_id": "r"})["coverage"]
    assert cov["c0"] == {"status": "structural", "role": "key", "values": 1,
                         "offered": 0, "rejected": 0, "declined": 0,
                         "structural": 1, "outside_selection": 0,
                         "unaccounted": 0}
    assert cov["c1"] == {"status": "unmapped", "role": None, "values": 1,
                         "offered": 0, "rejected": 0, "declined": 1,
                         "structural": 0, "outside_selection": 0,
                         "unaccounted": 0}


def test_a_dropped_column_no_survivor_consumes_is_still_a_loss(tmp_path):
    frame = _frame()
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=[],
        decisions=[
            Decision("c1", "Organization:name", "org", "rejected",
                     "the declaration this bound to was dropped", "rule"),
        ],
    )
    cov = summarise(frame, vplan, [], [], [], CAT, CFG, {"run_id": "r"})["coverage"]
    assert cov["c1"] == {"status": "dropped", "role": None, "values": 1,
                         "offered": 0, "rejected": 0, "declined": 0,
                         "structural": 0, "outside_selection": 0,
                         "unaccounted": 1}


def test_a_repaired_column_is_not_reported_as_lost(tmp_path):
    """Use the last decision after repair."""
    frame = _frame()
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=[{"column": "c0", "prop": "Person:name", "entity": "person",
                   "type_name": "name", "why": ""}],
        decisions=[
            Decision("c0", "Person:birthDate", "person", "rejected",
                     "acceptance 0.00 below 0.90 for type date", "rule"),
            Decision("c0", "Person:name", "person", "accepted", "names",
                     "model-repair"),
            Decision("c1", "Person:name", "person", "rejected",
                     "acceptance 0.00 below 0.90 for type name", "rule"),
            Decision("c1", None, None, "unmapped", "nothing fits",
                     "model-repair"),
        ],
    )
    cov = summarise(frame, vplan, [], [], [], CAT, CFG, {"run_id": "r"})["coverage"]
    assert cov["c0"]["status"] == "bound"
    assert cov["c1"]["status"] == "unmapped"
    assert cov["c1"]["unaccounted"] == 0


def test_a_run_that_binds_nothing_does_not_report_a_reconciled_run(tmp_path):
    frame = _frame()
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=[],
        decisions=[Decision(c, "unmapped", "none", "unmapped",
                            "no answer from the model for this column", "model")
                   for c in ("c0", "c1", "c2")],
    )
    s = summarise(frame, vplan, [], [], [], CAT, CFG, {"run_id": "r"})
    assert s["statements"] == 0
    assert set(s["coverage"]) == {"c0", "c1", "c2"}
    # The surviving entity still consumes c0 as a key.
    assert s["coverage"]["c0"]["status"] == "structural"
    assert all(a == {"status": "unmapped", "role": None, "values": 1,
                     "offered": 0, "rejected": 0, "declined": 1,
                     "structural": 0, "outside_selection": 0, "unaccounted": 0}
               for c, a in s["coverage"].items() if c != "c0")
    assert s["coverage_totals"] == {
        "columns": 3,
        "statuses": {"bound": 0, "structural": 1, "dropped": 0,
                     "unmapped": 2, "undecided": 0},
        "values": 3, "offered": 0, "rejected": 0, "declined": 2,
        "structural": 1, "outside_selection": 0,
        "unaccounted": 0,
        "claims": {"claims": 0, "expected": 0, "emitted": 0, "rejected": 0,
                   "shortfall": 0, "over_emission": 0},
        "accounting_valid": True,
    }


def test_a_column_no_decision_mentions_is_unaccounted_not_declined(tmp_path):
    """Silent omission and explicit abstention have different accounting outcomes."""
    frame = _frame()
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=[],
        decisions=[],
    )
    s = summarise(frame, vplan, [], [], [], CAT, CFG, {"run_id": "r"})
    assert all(a["status"] == "undecided" and a["declined"] == 0
               and a["unaccounted"] == a["values"] == 1
               for c, a in s["coverage"].items() if c != "c0")
    assert s["coverage"]["c0"]["status"] == "structural"
    assert s["coverage_totals"]["unaccounted"] == 2


def test_every_coverage_row_states_where_each_value_went(tmp_path):
    frame, vplan, _, statements, rejects = _engine_run(tmp_path)
    s = summarise(frame, vplan, [], statements, rejects, CAT, CFG,
                  {"run_id": "run1"})
    for col, a in s["coverage"].items():
        assert a["status"] in ("bound", "structural", "dropped", "unmapped",
                               "undecided"), col
        assert a["values"] == (a["offered"] + a["rejected"] + a["declined"]
                               + a["structural"] + a["outside_selection"]
                               + a["unaccounted"]), col
        assert all(a[f] >= 0 for f in ("values", "offered", "rejected",
                                       "declined", "structural",
                                       "outside_selection", "unaccounted")), col
    totals = s["coverage_totals"]
    assert totals["columns"] == len(s["coverage"])
    assert sum(totals["statuses"].values()) == len(s["coverage"])
    for field in ("values", "offered", "rejected", "declined", "structural",
                  "unaccounted"):
        assert totals[field] == sum(a[field] for a in s["coverage"].values())
    assert totals["accounting_valid"] is True


def test_a_value_the_cell_did_not_produce_carries_no_cell_address(tmp_path):
    """FollowTheMoney can derive a property without reading a source cell."""
    rows = [["ПІБ", "Організація", "Підписант"],
            ["Коваленко Іван", "ТОВ Ромашка", "Шевченко Ольга"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]), "/x.csv",
                        "a" * 64, "aaaaaaaaaaaa/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "org", "schema": "Organization", "keys": ["c1"]}],
        edges=[{"key": "member", "schema": "Membership",
                "source": "person", "target": "org"}],
        bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""},
            {"column": "c1", "prop": "Organization:name", "entity": "org",
             "type_name": "name", "why": ""},
            {"column": "c2", "prop": "Membership:namesMentioned",
             "entity": "member", "type_name": "name", "why": ""},
        ],
        decisions=[])
    csv_path = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    _entities, statements, _rej = execute(mapping, vplan, frame, CAT, "run1", {})

    named = [s for s in statements if s.prop == "namesMentioned"]
    assert len(named) > 1, "the engine derives captions beside the bound value"
    from_cell = [s for s in named if s.value == "Шевченко Ольга"]
    derived = [s for s in named if s.value != "Шевченко Ольга"]
    assert from_cell and derived, "one bound value and at least one derived"
    # The bound one keeps its address.
    assert from_cell[0].column_id == "c2" and from_cell[0].row is not None
    assert from_cell[0].value_raw == "Шевченко Ольга"
    # The derived ones must not claim a cell they never came from.
    for s in derived:
        assert s.column_id is None, f"{s.value!r} claims column {s.column_id}"
        assert s.row is None and s.header is None and s.value_raw is None
        assert s.canonicalizer is None, (
            f"{s.value!r} credits the canonicalizer {s.canonicalizer!r} of a "
            "column that did not produce it")
    assert from_cell[0].canonicalizer

    from ftmap.build.emit import ledgers, _fold_output, coverage_totals
    cov, claims = ledgers(frame, vplan, _fold_output(statements, []))
    c2 = next(c for c in claims if c["column"] == "c2")
    assert c2["over_emission"] == 0
    assert coverage_totals(cov, claims)["accounting_valid"] is True


def test_the_streaming_core_and_the_collecting_wrapper_agree_exactly(tmp_path):
    from ftmap.build.execute import Statement, execute_into

    rows = [["ПІБ", "Дата народження", "Фракція"],
            ["Коваленко Іван Петрович", "17.09.1980", "Слуга народу"],
            ["Шевченко Ольга Іванівна", "не вказано", "Слуга народу"],
            ["Мельник Петро", "01.02.1990", "Голос"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]), "/x.csv",
                        "a" * 64, "aaaaaaaaaaaa/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "party", "schema": "Organization", "keys": ["c2"]}],
        edges=[{"key": "member", "schema": "Membership",
                "source": "person", "target": "party"}],
        bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""},
            {"column": "c1", "prop": "Person:birthDate", "entity": "person",
             "type_name": "date", "why": ""},
            {"column": "c2", "prop": "Organization:name", "entity": "party",
             "type_name": "name", "why": ""},
        ], decisions=[])
    csv_path = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)

    collected = execute(mapping, vplan, frame, CAT, "run1", {})

    streamed_statements, streamed_rejects, streamed_entities = [], [], []
    entities = execute_into(mapping, vplan, frame, CAT, "run1", {},
                            on_statement=streamed_statements.append,
                            on_reject=streamed_rejects.append,
                            on_entity=streamed_entities.append)

    assert entities == collected[0]
    assert streamed_statements == collected[1]
    assert streamed_rejects == collected[2]
    # The callback receives each distinct entity ID once.
    assert [e["id"] for e in streamed_entities] == [e["id"] for e in entities]
    assert streamed_statements, "the fixture produced no statements"


def test_the_streamed_files_are_byte_identical_to_the_collected_ones(tmp_path):
    """Compare serialized output as well as in-memory counts."""
    from ftmap.build.emit import statement_writer, write_statements
    from ftmap.normalize.report import reject_writer, write_rejects

    statements = [Statement(entity_id="e1", schema="Person", prop="name",
                            value="Коваленко Іван", value_raw="Коваленко Іван",
                            file="/x.csv", sheet="", column_id="c0",
                            header="ПІБ", row=1, sha256="a" * 64,
                            run_id="run1", decided_by="model",
                            canonicalizer="whitespace", matchable=True)]
    rejects = [{"row": 2, "column": "c1", "prop": "Person:birthDate",
                "value": "не вказано", "reason": "unparseable",
                "canonicalizer": "date", "stage": "normalize"}]

    bulk_s, bulk_r = str(tmp_path / "b.csv"), str(tmp_path / "b.jsonl")
    write_statements(statements, bulk_s)
    write_rejects(rejects, bulk_r)

    stream_s, stream_r = str(tmp_path / "s.csv"), str(tmp_path / "s.jsonl")
    with statement_writer(stream_s) as write:
        for s in statements:
            write(s)
    with reject_writer(stream_r) as write:
        for r in rejects:
            write(r)

    import pathlib as _pathlib

    assert _pathlib.Path(stream_s).read_bytes() == _pathlib.Path(bulk_s).read_bytes()
    assert _pathlib.Path(stream_r).read_bytes() == _pathlib.Path(bulk_r).read_bytes()
    assert oct(os.stat(stream_s).st_mode)[-3:] == "600"
    assert oct(os.stat(stream_r).st_mode)[-3:] == "600"


def test_a_filtered_entity_says_which_column_selects_it_and_not_which_value(tmp_path):
    """Report the selector column without revealing its value."""
    frame, vplan, entities, statements, rejects = _run(tmp_path)
    filtered = ValidatedPlan(
        subject=vplan.subject,
        entities=[{**vplan.entities[0],
                   "filter": {"column": "c2", "value": "Слуга народу"}}]
        + list(vplan.entities[1:]),
        edges=vplan.edges, bindings=vplan.bindings)
    st = summarise(frame, filtered, entities, statements, rejects, CAT, CFG,
                   {"run_id": "run1"})["structure"]
    assert st["entities"][0]["filter"] == "c2"
    assert st["entities"][1].get("filter") is None
    assert "Слуга народу" not in json.dumps(st, ensure_ascii=False)


def test_the_summary_says_how_many_instances_each_declared_entity_produced(tmp_path):
    frame, vplan, entities, statements, rejects = _run(tmp_path)
    st = summarise(frame, vplan, entities, statements, rejects, CAT, CFG,
                   {"run_id": "run1"})["structure"]
    assert [e["instances"] for e in st["entities"]] == [1, 1]


def test_a_hand_deleted_entity_block_still_writes_no_source_rejects(tmp_path):
    """Detect a missing source even if a mapping was edited after compilation."""
    frame, vplan = _frame(), _vplan()
    csv_path = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    del mapping["entities"]["party"]
    del mapping["entities"]["member"]  # the edge that referenced it
    _, _, rejects = execute(mapping, vplan, frame, CAT, "run1", {})
    orphaned = [r for r in rejects if r["column"] == "c2"]
    assert orphaned, "the deleted entity's column wrote no reject at all"
    assert all("reads no column" in r["reason"] for r in orphaned)


def test_a_quoted_cell_the_engine_unquotes_is_still_its_own_column_s(tmp_path):
    """Credit the correct input even when the engine removes surrounding quotes."""
    # Keep headers and the first row in the same script for layout detection.
    rows = [["ПІБ", "Попередня посада"],
            ["Дмитрук Артем Геннадійович", '"Фітнес-центр"'],
            ["Ісаєнко Дмитро Валерійович", "доцент кафедри"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/corpus/m.csv", "b" * 64, "bbbbbbbbbbbb/s", CFG)
    assert len(frame.rows) == 2
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "mp", "schema": "Person", "keys": ["c0"]}],
        edges=[],
        bindings=[{"column": "c0", "prop": "Person:name", "entity": "mp",
                   "type_name": "name", "why": ""},
                  {"column": "c1", "prop": "Person:name", "entity": "mp",
                   "type_name": "name", "why": ""}],
        decisions=[],
    )
    csv_path = str(tmp_path / "m.csv")
    rejects = normalize_frame(frame, vplan, csv_path)
    mapping = compile_mapping(vplan, frame, csv_path)
    entities, statements, emit_rejects = execute(mapping, vplan, frame, CAT,
                                                 "run1", {})
    by_row = {}
    for st in statements:
        if st.prop == "name":
            by_row.setdefault(st.row, []).append(st.column_id)
    assert sorted(by_row[1]) == ["c0", "c1"], by_row
    s = summarise(frame, vplan, entities, statements, rejects + emit_rejects,
                  CAT, CFG, {"run_id": "run1"})
    claims = {c["column"]: c for c in s["claims"] if c["prop"] == "Person:name"}
    assert claims["c0"]["emitted"] == 2 and claims["c0"]["over_emission"] == 0
    assert claims["c1"]["emitted"] == 2 and claims["c1"]["shortfall"] == 0
    assert s["coverage_totals"]["accounting_valid"] is True
