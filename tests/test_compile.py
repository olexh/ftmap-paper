import csv as csvmod
import os

import pytest
import yaml
from followthemoney import model as ftm_model
from followthemoney.exc import InvalidMapping
from followthemoney.mapping import QueryMapping

from ftmap.config import Config
from ftmap.io.layout import build_frame
from ftmap.io.tabular import Grid
from ftmap.build.execute import execute
from ftmap.plan.compile import (NO_ENTITY_REASON, UnsafeWorkspacePath,
                                compile_mapping, compile_queries,
                                ensure_mappable_root,
                                normalize_frame, unmappable_reason,
                                write_mapping)
from ftmap.plan.validate import ValidatedPlan
from ftmap.vocab.catalogue import Catalogue

CFG = Config.load(None)
CAT = Catalogue.load()

ROWS = [["ПІБ", "Дата народження", "Фракція", "Посада"],
        ["Коваленко Іван Петрович", "17.09.1980", "Слуга народу", "депутат"],
        ["Шевченко Ольга Іванівна", "не вказано", "Слуга народу", "секретар"]]


def _vplan():
    return ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0", "c1"]},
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
            {"column": "c3", "prop": "Membership:role", "entity": "member",
             "type_name": "string", "why": ""},
        ],
    )


def _frame():
    return build_frame(Grid(rows=ROWS, sheet="s", merges=[]),
                       "/x.csv", "0" * 64, "sid/s", CFG)


def test_a_plan_with_no_entity_is_refused_by_followthemoney_and_caught_first(tmp_path):
    empty = ValidatedPlan(subject="Vehicle", entities=[], edges=[], bindings=[])
    mapping = compile_mapping(empty, _frame(), str(tmp_path / "n.csv"))
    assert mapping["entities"] == {}
    with pytest.raises(InvalidMapping):
        QueryMapping(ftm_model, mapping, key_prefix="sid/s")

    assert unmappable_reason(empty) == NO_ENTITY_REASON
    assert unmappable_reason(_vplan()) is None


def test_an_attachment_compiles_to_the_same_entity_reference_an_edge_gets(tmp_path):
    """A property that refers to another entity must point to its compiled alias."""
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "sanction", "schema": "Sanction", "keys": []}],
        edges=[],
        bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""},
            {"column": "c2", "prop": "Sanction:program", "entity": "sanction",
             "type_name": "string", "why": ""},
        ],
        attachments=[{"entity": "sanction", "prop": "Sanction:entity",
                      "target": "person"}],
    )
    mapping = compile_mapping(vplan, _frame(), str(tmp_path / "n.csv"))
    assert mapping["entities"]["sanction"]["properties"]["entity"] == \
        {"entity": "person"}
    QueryMapping(ftm_model, mapping, key_prefix="sid/s")


def test_normalized_csv_holds_canonical_values_and_reports_rejects(tmp_path):
    out = str(tmp_path / "n.csv")
    rejects = normalize_frame(_frame(), _vplan(), out)
    with open(out, encoding="utf-8") as fh:
        rows = list(csvmod.DictReader(fh))
    assert rows[0]["c1"] == "1980-09-17"
    assert rows[1]["c1"] == ""
    assert rows[0]["_row"] == "1"
    assert [r["value"] for r in rejects] == ["не вказано"]
    assert oct(os.stat(out).st_mode)[-3:] == "600"


def test_mapping_is_valid_ftm_and_produces_the_three_entities(tmp_path):
    out = str(tmp_path / "n.csv")
    normalize_frame(_frame(), _vplan(), out)
    mapping = compile_mapping(_vplan(), _frame(), out)
    qm = QueryMapping(ftm_model, mapping, key_prefix="sid/s")
    schemata = []
    for record in qm.source.records:
        schemata.append(sorted(e.schema.name for e in qm.map(record).values()))
    assert schemata[0] == ["Membership", "Organization", "Person"]


def test_edge_endpoints_are_wired_to_the_entity_ids(tmp_path):
    out = str(tmp_path / "n.csv")
    normalize_frame(_frame(), _vplan(), out)
    qm = QueryMapping(ftm_model, compile_mapping(_vplan(), _frame(), out),
                      key_prefix="sid/s")
    record = next(iter(qm.source.records))
    ents = qm.map(record)
    assert ents["member"].get("member") == [ents["person"].id]
    assert ents["member"].get("organization") == [ents["party"].id]


def test_entity_ids_are_stable_across_runs(tmp_path):
    out = str(tmp_path / "n.csv")
    normalize_frame(_frame(), _vplan(), out)
    mapping = compile_mapping(_vplan(), _frame(), out)
    ids = []
    for _ in range(2):
        qm = QueryMapping(ftm_model, mapping, key_prefix="sid/s")
        ids.append([e.id for r in qm.source.records for e in qm.map(r).values()])
    assert ids[0] == ids[1]


def test_written_yaml_is_the_document_the_ftm_cli_expects(tmp_path):
    """The ftm CLI expects a named mapping that contains a list of queries."""
    out = str(tmp_path / "n.csv")
    normalize_frame(_frame(), _vplan(), out)
    path = str(tmp_path / "m.yml")
    write_mapping(compile_mapping(_vplan(), _frame(), out), path,
                  _frame().source_id)
    with open(path, encoding="utf-8") as fh:
        got = yaml.safe_load(fh)
    query = got[_frame().source_id]["queries"][0]
    assert "entities" in query and "csv_url" in query


def test_an_edge_carries_its_own_properties(tmp_path):
    """The role belongs to the membership itself."""
    out = str(tmp_path / "n.csv")
    normalize_frame(_frame(), _vplan(), out)
    qm = QueryMapping(ftm_model, compile_mapping(_vplan(), _frame(), out),
                      key_prefix="sid/s")
    record = next(iter(qm.source.records))
    ents = qm.map(record)
    assert ents["member"].get("role") == ["депутат"]


def test_a_keyless_entity_falls_back_to_the_row_number(tmp_path):
    vplan = _vplan()
    vplan.entities[0]["keys"] = []
    out = str(tmp_path / "n.csv")
    normalize_frame(_frame(), vplan, out)
    mapping = compile_mapping(vplan, _frame(), out)
    assert mapping["entities"]["person"]["keys"] == ["_row"]


def test_two_keyless_entities_do_not_share_an_id(tmp_path):
    """A row number alone cannot distinguish two keyless entities on the same row."""
    vplan = _vplan()
    for e in vplan.entities:
        e["keys"] = []
    out = str(tmp_path / "n.csv")
    normalize_frame(_frame(), vplan, out)
    qm = QueryMapping(ftm_model, compile_mapping(vplan, _frame(), out),
                      key_prefix="sid/s")
    record = next(iter(qm.source.records))
    ids = {k: v.id for k, v in qm.map(record).items()}
    assert len(set(ids.values())) == len(ids), ids


# The first ID fails the property format check but can still identify a row.
OSINT_ROWS = [["id", "name"],
              ["NKAnkFpprSmpkrtMWnsUASAk", "Товариство Схід"],
              ["NK-228jBYSTdUSvbZvsKsiHh6", "Товариство Захід"]]


def _osint_frame(rows=None):
    return build_frame(Grid(rows=rows or OSINT_ROWS, sheet="s", merges=[]),
                       "/x.csv", "0" * 64, "sid/s", CFG)


def _osint_plan(bind_the_key: bool):
    """Toggle property binding while keeping c0 as the organisation key."""
    bindings = [{"column": "c1", "prop": "Organization:name", "entity": "org",
                 "type_name": "name", "why": ""}]
    if bind_the_key:
        bindings.insert(0, {"column": "c0", "prop": "Organization:registrationNumber",
                            "entity": "org", "type_name": "identifier", "why": ""})
    return ValidatedPlan(
        subject="Organization",
        entities=[{"key": "org", "schema": "Organization", "keys": ["c0"]}],
        edges=[], bindings=bindings)


def test_a_key_refused_as_a_property_still_identifies_its_row(tmp_path):
    """Rejecting an identifier as a property must preserve its use as a key."""
    frame = _osint_frame()
    vplan = _osint_plan(bind_the_key=True)
    out = str(tmp_path / "n.csv")
    rejects = normalize_frame(frame, vplan, out)
    # The first ID is valid as a key only.
    assert [(r["column"], r["row"]) for r in rejects] == [("c0", 1)]

    qm = QueryMapping(ftm_model, compile_mapping(vplan, frame, out),
                      key_prefix="sid/s")
    mapped = [qm.map(record) for record in qm.source.records]
    assert [sorted(m) for m in mapped] == [["org"], ["org"]], mapped
    assert [m["org"].get("name") for m in mapped] == [["Товариство Схід"],
                                                      ["Товариство Захід"]]
    assert mapped[0]["org"].get("registrationNumber") == []
    assert mapped[1]["org"].get("registrationNumber") == ["NK228jBYSTdUSvbZvsKsiHh6"]
    assert len({m["org"].id for m in mapped}) == 2


def test_binding_a_key_column_does_not_move_the_entity_id(tmp_path):
    frame = _osint_frame()
    ids = []
    for bound, name in ((True, "bound.csv"), (False, "unbound.csv")):
        vplan = _osint_plan(bind_the_key=bound)
        out = str(tmp_path / name)
        normalize_frame(frame, vplan, out)
        qm = QueryMapping(ftm_model, compile_mapping(vplan, frame, out),
                          key_prefix="sid/s")
        ids.append([qm.map(r)["org"].id for r in qm.source.records])
    assert ids[0] == ids[1]


def test_the_key_collapses_whitespace_and_nothing_else(tmp_path):
    """Collapse whitespace without altering other distinctions between keys."""
    rows = [["id", "name"],
            ["NK-228 jBYST", "a"], ["  NK-228  jBYST  ", "b"],
            ["NK228jBYST", "c"]]
    frame = _osint_frame(rows)
    vplan = _osint_plan(bind_the_key=True)
    out = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, out)
    qm = QueryMapping(ftm_model, compile_mapping(vplan, frame, out),
                      key_prefix="sid/s")
    ids = [qm.map(r)["org"].id for r in qm.source.records]
    assert ids[0] == ids[1]
    assert ids[2] != ids[0]


def test_an_empty_key_cell_still_produces_no_entity(tmp_path):
    rows = [["id", "name"], ["", "Товариство Схід"]]
    frame = _osint_frame(rows)
    vplan = _osint_plan(bind_the_key=True)
    out = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, out)
    qm = QueryMapping(ftm_model, compile_mapping(vplan, frame, out),
                      key_prefix="sid/s")
    assert [qm.map(r) for r in qm.source.records] == [{}]


def test_key_literal_boundary_is_unambiguous_when_one_key_prefixes_another(tmp_path):
    """Without a boundary, ("x", "21") and ("x2", "1") both yield "x21"."""
    rows = [["A", "B"], ["21", "1"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/x.csv", "0" * 64, "sid/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "x", "schema": "Person", "keys": ["c0"]},
                  {"key": "x2", "schema": "Person", "keys": ["c1"]}],
        edges=[],
    )
    out = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, out)
    qm = QueryMapping(ftm_model, compile_mapping(vplan, frame, out),
                      key_prefix="sid/s")
    record = next(iter(qm.source.records))
    ids = {k: v.id for k, v in qm.map(record).items()}
    assert len(set(ids.values())) == len(ids), ids


def test_a_year_column_survives_normalization_and_a_measurement_column_does_not(tmp_path):
    rows = [["MAKE_YEAR", "CAPACITY"],
            ["2015", "3471"],
            ["2013", "1956"],
            ["1949", "2993"],
            ["2026", "998"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/x.csv", "0" * 64, "sid/s", CFG)
    vplan = ValidatedPlan(
        subject="Vehicle",
        entities=[{"key": "car", "schema": "Vehicle", "keys": ["c0"]}],
        edges=[],
        bindings=[
            {"column": "c0", "prop": "Vehicle:buildDate", "entity": "car",
             "type_name": "date", "why": ""},
            {"column": "c1", "prop": "Vehicle:registrationDate",
             "entity": "car", "type_name": "date", "why": ""},
        ],
    )
    out = str(tmp_path / "n.csv")
    rejects = normalize_frame(frame, vplan, out)
    with open(out, encoding="utf-8") as fh:
        got = list(csvmod.DictReader(fh))
    assert [r["c0"] for r in got] == ["2015", "2013", "1949", "2026"]
    assert [r["c1"] for r in got] == ["", "", "", ""]
    assert {r["column"] for r in rejects} == {"c1"}
    assert len(rejects) == 4
    assert all("column" in r["reason"] for r in rejects)

    qm = QueryMapping(ftm_model, compile_mapping(vplan, frame, out),
                      key_prefix="sid/s")
    record = next(iter(qm.source.records))
    assert qm.map(record)["car"].get("buildDate") == ["2015"]


def _two_column_key_plan():
    """Build one entity identified by a pair of columns."""
    return ValidatedPlan(
        subject="Person", entities=[
            {"key": "person", "schema": "Person", "keys": ["c0", "c1"]}],
        edges=[], bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""}])


def _ids_for(tmp_path, rows, vplan, name="n.csv"):
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/x.csv", "0" * 64, "sid/s", CFG)
    out = str(tmp_path / name)
    normalize_frame(frame, vplan, out)
    qm = QueryMapping(ftm_model, compile_mapping(vplan, frame, out),
                      key_prefix="sid/s")
    return [{k: e.id for k, e in qm.map(record).items()}
            for record in qm.source.records]


def test_distinct_composite_key_tuples_do_not_share_an_id(tmp_path):
    """Plain concatenation would collapse ("a", "bc") and ("ab", "c")."""
    rows = [["Перше", "Друге"], ["a", "b"], ["a", "bc"], ["ab", "c"]]
    ids = _ids_for(tmp_path, rows, _two_column_key_plan())
    assert ids[1]["person"] != ids[2]["person"], "distinct tuples merged"
    assert len({row["person"] for row in ids}) == 3


def test_a_single_column_key_keeps_the_id_it_already_had(tmp_path):
    """Keep existing IDs when the key has only one component."""
    rows = [["ПІБ", "Друге"],
            ["Коваленко Іван Петрович", "x"], ["Шевченко Ольга", "y"]]
    plan = ValidatedPlan(
        subject="Person", entities=[
            {"key": "person", "schema": "Person", "keys": ["c0"]}],
        edges=[], bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""}])
    ids = _ids_for(tmp_path, rows, plan)

    mapping = compile_mapping(plan, build_frame(
        Grid(rows=rows, sheet="s", merges=[]), "/x.csv", "0" * 64, "sid/s", CFG),
        str(tmp_path / "n.csv"))
    assert mapping["entities"]["person"]["keys"] == ["c0__key"]
    assert len({row["person"] for row in ids}) == 2


def test_a_composite_key_of_entirely_empty_cells_still_produces_no_entity(tmp_path):
    """Even a tuple of empty parts has a nonempty length-prefixed encoding."""
    # Keep the row visible to layout detection by filling an unrelated column.
    plan = ValidatedPlan(
        subject="Person", entities=[
            {"key": "person", "schema": "Person", "keys": ["c0", "c1"]}],
        edges=[], bindings=[
            {"column": "c2", "prop": "Person:position", "entity": "person",
             "type_name": "string", "why": ""}])
    rows = [["ПІБ", "Друге", "Посада"],
            ["Коваленко Іван", "х", "депутат"],
            ["", "", "секретар"]]
    ids = _ids_for(tmp_path, rows, plan)
    assert len(ids) == 2
    assert "person" in ids[0]
    assert "person" not in ids[1], "an all-empty composite key made an entity"


def test_an_edge_over_two_multi_column_endpoints_is_unambiguous(tmp_path):
    """A link must reuse the exact encoded keys of its participants."""
    plan = ValidatedPlan(
        subject="Person", entities=[
            {"key": "person", "schema": "Person", "keys": ["c0", "c1"]},
            {"key": "party", "schema": "Organization", "keys": ["c2"]}],
        edges=[{"key": "member", "schema": "Membership",
                "source": "person", "target": "party"}],
        bindings=[{"column": "c0", "prop": "Person:name", "entity": "person",
                   "type_name": "name", "why": ""}])
    rows = [["Перше", "Друге", "Третє"],
            ["a", "bc", "org"], ["ab", "c", "org"]]
    ids = _ids_for(tmp_path, rows, plan)
    assert ids[0]["member"] != ids[1]["member"], "distinct edges merged"
    assert ids[0]["person"] != ids[1]["person"]


# Check paths with FollowTheMoney’s own loader.
UNSAFE_ROOTS = ["a#b", "a?b", "a$HOME", "a\tb", "a\rb", "a\nb"]
SAFE_ROOTS = ["plain", "with space", "Кирилиця", "pct%20here", "star*x"]


@pytest.mark.parametrize("name", SAFE_ROOTS)
def test_a_supported_workspace_path_round_trips_through_the_ftm_loader(
        tmp_path, name):
    root = tmp_path / name
    root.mkdir()
    out = str(root / "n.csv")
    normalize_frame(_frame(), _vplan(), out)
    mapping = compile_mapping(_vplan(), _frame(), out)
    qm = QueryMapping(ftm_model, mapping, key_prefix="sid/s")
    assert sum(1 for _ in qm.source.records) == 2


@pytest.mark.parametrize("name", UNSAFE_ROOTS)
def test_an_unsafe_workspace_root_is_refused_before_anything_runs(tmp_path, name):
    with pytest.raises(UnsafeWorkspacePath) as excinfo:
        ensure_mappable_root(str(tmp_path / name))
    # The diagnostic must identify the character to remove.
    assert repr(name[1]) in str(excinfo.value)
    ensure_mappable_root(str(tmp_path / "fine"))


def test_the_synthetic_key_field_is_invisible_to_profiling_and_accounting(
        tmp_path):
    """A synthetic key field has no source column to score."""
    from ftmap.build.emit import coverage, coverage_totals
    from ftmap.build.execute import execute
    from ftmap.plan.compile import composite_field
    from ftmap.profile.columns import profile_frame

    frame, vplan = _frame(), _vplan()
    out = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, out)

    # Check the positive case before looking for leaked synthetic fields.
    with open(out, encoding="utf-8") as fh:
        fields = next(csvmod.reader(fh))
    assert composite_field("person") in fields

    profiles = profile_frame(frame, CFG)
    assert all(not p.id.startswith("__ck_") for p in profiles)

    mapping = compile_mapping(vplan, frame, out)
    _ents, statements, _rej = execute(mapping, vplan, frame, CAT, "run1", {})
    cov = coverage(frame, vplan, statements, [])
    assert all(not column.startswith("__ck_") for column in cov)
    totals = coverage_totals(cov)
    assert totals["columns"] == len(frame.columns) == 4
    assert totals["values"] == 8


def _split_plan():
    """Build one table with two kinds of rows and a shared selection column."""
    return ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"],
                   "filter": {"column": "c1", "value": "Person"}},
                  {"key": "org", "schema": "Organization", "keys": ["c0"],
                   "filter": {"column": "c1", "value": "Organization"}}],
        edges=[],
        bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""},
            {"column": "c0", "prop": "Organization:name", "entity": "org",
             "type_name": "name", "why": ""},
        ],
    )


SPLIT_ROWS = [["name", "schema"],
              ["Коваленко Іван Петрович", "Person"],
              ["ТОВ Ромашка", "Organization"],
              ["Шевченко Ольга Іванівна", "Person"]]


def _split_frame():
    return build_frame(Grid(rows=SPLIT_ROWS, sheet="s", merges=[]),
                       "/x.csv", "0" * 64, "sid/s", CFG)


def test_entities_that_filter_on_different_values_compile_to_separate_queries(tmp_path):
    """FollowTheMoney applies the row filter to an entire query."""
    out = str(tmp_path / "n.csv")
    normalize_frame(_split_frame(), _split_plan(), out)
    queries = compile_queries(_split_plan(), _split_frame(), out)
    assert len(queries) == 2
    assert [sorted(q["entities"]) for q in queries] == [["org"], ["person"]]
    assert [q["filters"] for q in queries] == [{"c1__is": "Organization"},
                                               {"c1__is": "Person"}]


def test_the_filter_column_is_written_verbatim_for_the_engine_to_match_on(tmp_path):
    """The filter value has to match the string the engine reads."""
    out = str(tmp_path / "n.csv")
    normalize_frame(_split_frame(), _split_plan(), out)
    with open(out, encoding="utf-8") as fh:
        rows = list(csvmod.DictReader(fh))
    assert [r["c1__is"] for r in rows] == ["Person", "Organization", "Person"]


def test_a_filtered_entity_is_built_from_its_own_rows_only(tmp_path):
    out = str(tmp_path / "n.csv")
    frame, vplan = _split_frame(), _split_plan()
    normalize_frame(frame, vplan, out)
    entities, _statements, _rejects = execute(
        compile_queries(vplan, frame, out), vplan, frame, CAT, "run1", {})
    by_schema = {}
    for e in entities:
        by_schema.setdefault(e["schema"], []).append(e)
    assert len(by_schema["Person"]) == 2
    assert len(by_schema["Organization"]) == 1


def test_a_row_thing_follows_every_bloc_and_its_attachment_stays_home(tmp_path):
    """A row-level object can span multiple participant groups."""
    plan = _split_plan()
    plan.entities.append({"key": "sanction", "schema": "Sanction", "keys": []})
    plan.bindings.append({"column": "c1", "prop": "Sanction:program",
                          "entity": "sanction", "type_name": "string",
                          "why": ""})
    plan.attachments.extend([
        {"entity": "sanction", "prop": "Sanction:entity", "target": "person"},
        {"entity": "sanction", "prop": "Sanction:entity", "target": "org"},
    ])
    out = str(tmp_path / "n.csv")
    normalize_frame(_split_frame(), plan, out)
    queries = compile_queries(plan, _split_frame(), out)
    assert [sorted(q["entities"]) for q in queries] == \
        [["org", "sanction"], ["person", "sanction"]]
    for q in queries:
        target = "org" if "org" in q["entities"] else "person"
        assert q["entities"]["sanction"]["properties"]["entity"] == \
            {"entity": target}
    for q in queries:
        QueryMapping(ftm_model, q, key_prefix="sid/s")


def test_a_binding_in_another_query_is_not_reported_as_read_by_nothing(tmp_path):
    """Check every query before treating a binding as unused."""
    rows = [["name", "schema", "case"],
            ["Коваленко Іван Петрович", "Person", "справа 1"],
            ["Шевченко Ольга Іванівна", "Person", "справа 2"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/x.csv", "0" * 64, "sid/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"],
                   "filter": {"column": "c1", "value": "Person"}},
                  {"key": "case", "schema": "CourtCase", "keys": ["c2"]}],
        edges=[],
        bindings=[
            {"column": "c0", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""},
            {"column": "c2", "prop": "CourtCase:name", "entity": "case",
             "type_name": "name", "why": ""},
        ],
    )
    out = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, out)
    _entities, statements, rejects = execute(
        compile_queries(vplan, frame, out), vplan, frame, CAT, "run1", {})
    emitted = {(s.column_id, s.value) for s in statements if s.column_id}
    for reject in rejects:
        assert (reject["column"], reject["value"]) not in emitted, (
            f"{reject['column']} was both emitted and rejected: {reject['reason']}")
    assert not [r for r in rejects if r["column"] == "c0"]


def test_values_on_rows_outside_every_selection_are_counted_as_such(tmp_path):
    """Keep values outside the filter separate from rejected values."""
    rows = [["name", "schema"],
            ["Коваленко Іван Петрович", "Person"],
            ["ТОВ Ромашка", "Organization"],
            ["Судно Дніпро", "Vessel"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/x.csv", "0" * 64, "sid/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"],
                   "filter": {"column": "c1", "value": "Person"}}],
        edges=[],
        bindings=[{"column": "c0", "prop": "Person:name", "entity": "person",
                   "type_name": "name", "why": ""}],
    )
    out = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, out)
    _entities, statements, rejects = execute(
        compile_queries(vplan, frame, out), vplan, frame, CAT, "run1", {})
    assert [s.value for s in statements] == ["Коваленко Іван Петрович"]

    from ftmap.build.emit import coverage
    row = coverage(frame, vplan, statements, rejects)["c0"]
    assert row["offered"] == 1
    assert row["outside_selection"] == 2
    assert row["unaccounted"] == 0


def test_a_column_bound_on_two_kinds_is_outside_neither(tmp_path):
    """Use the union of selected rows when counting a shared source column."""
    rows = [["name", "schema"],
            ["Коваленко Іван Петрович", "Person"],
            ["ТОВ Ромашка", "Organization"],
            ["Судно Дніпро", "Vessel"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/x.csv", "0" * 64, "sid/s", CFG)
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"],
                   "filter": {"column": "c1", "value": "Person"}},
                  {"key": "org", "schema": "Organization", "keys": ["c0"],
                   "filter": {"column": "c1", "value": "Organization"}}],
        edges=[],
        bindings=[{"column": "c0", "prop": "Person:name", "entity": "person",
                   "type_name": "name", "why": ""},
                  {"column": "c0", "prop": "Organization:name", "entity": "org",
                   "type_name": "name", "why": ""}],
    )
    out = str(tmp_path / "n.csv")
    normalize_frame(frame, vplan, out)
    _entities, statements, rejects = execute(
        compile_queries(vplan, frame, out), vplan, frame, CAT, "run1", {})
    from ftmap.build.emit import ledgers, _fold_output
    cov, claims = ledgers(frame, vplan, _fold_output(statements, rejects))
    row = cov["c0"]
    assert row["offered"] == 2 and row["outside_selection"] == 1
    assert row["unaccounted"] == 0
    # Reconcile each claim against its own selection.
    by_prop = {c["prop"]: c for c in claims}
    assert by_prop["Person:name"]["expected"] == 1
    assert by_prop["Person:name"]["emitted"] == 1
    assert by_prop["Organization:name"]["expected"] == 1
    assert by_prop["Organization:name"]["emitted"] == 1


def test_an_edge_bound_column_is_counted_outside_its_endpoints_selection():
    """An edge can inherit its participants’ row selection."""
    from ftmap.build.emit import ledgers, _fold_output

    rows = [["Тип", "Назва", "Роль"],
            ["член", "Коваленко Іван", "голова"],
            ["інше", "Шевченко Ольга", "секретар"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]),
                        "/x.csv", "0" * 64, "sid/s", CFG)
    sel = {"column": "c0", "value": "член"}
    vplan = ValidatedPlan(
        subject="Person",
        entities=[{"key": "person", "schema": "Person", "keys": ["c1"],
                   "filter": sel},
                  {"key": "party", "schema": "Organization", "keys": ["c1"],
                   "filter": sel}],
        edges=[{"key": "member", "schema": "Membership",
                "source": "person", "target": "party"}],
        bindings=[
            {"column": "c1", "prop": "Person:name", "entity": "person",
             "type_name": "name", "why": ""},
            {"column": "c2", "prop": "Membership:role", "entity": "member",
             "type_name": "string", "why": ""},
        ],
    )
    cov, _claims = ledgers(frame, vplan, _fold_output([], []))
    assert cov["c1"]["outside_selection"] == 1
    assert cov["c2"]["outside_selection"] == 1


def test_the_written_mapping_reproduces_the_ids_not_only_the_entities(tmp_path):
    """The mapping name supplies the key prefix used to reproduce entity IDs."""
    frame = _frame()
    out = str(tmp_path / "n.csv")
    normalize_frame(frame, _vplan(), out)
    path = str(tmp_path / "m.yml")
    write_mapping(compile_mapping(_vplan(), frame, out), path,
                  dataset=frame.source_id)
    with open(path, encoding="utf-8") as fh:
        document = yaml.safe_load(fh)

    [dataset] = list(document)
    standalone = set()
    for query in document[dataset]["queries"]:
        qm = QueryMapping(ftm_model, query, key_prefix=dataset)
        with open(out, encoding="utf-8") as fh:
            for record in csvmod.DictReader(fh):
                for proxy in qm.map(record).values():
                    standalone.add(proxy.id)

    vplan = _vplan()
    entities, _statements, _rejects = execute(
        compile_mapping(vplan, frame, out), vplan, frame, CAT, "run1", {})
    ours = {e["id"] for e in entities}
    assert ours and standalone == ours


def test_a_thing_stays_in_the_base_query_when_a_party_is_still_there():
    """An unfiltered object can still need its own base query."""
    from ftmap.plan.compile import compile_queries
    frame = build_frame(Grid(rows=[["tin_s", "name", "shot_name"],
                                   ["14360570", "ТОВ «Ромашка»", "податок на прибуток"],
                                   ["**********", "Коваленко Іван", "земельний податок"]],
                             sheet="s", merges=[]), "/x.csv", "0" * 64, "sid/s", CFG)
    vplan = ValidatedPlan(
        subject="LegalEntity",
        entities=[{"key": "debtor", "schema": "Organization", "keys": ["c0"]},
                  {"key": "debtor_redacted", "schema": "Person", "keys": ["c1"],
                   "filter": {"column": "c0", "value": "**********"}},
                  {"key": "asset", "schema": "Asset", "keys": ["c2"]}],
        edges=[],
        bindings=[{"column": "c1", "prop": "Organization:name", "entity": "debtor", "type_name": "name", "why": ""},
                  {"column": "c1", "prop": "Person:name", "entity": "debtor_redacted", "type_name": "name", "why": ""},
                  {"column": "c2", "prop": "Asset:name", "entity": "asset", "type_name": "name", "why": ""}],
        decisions=[])
    queries = compile_queries(vplan, frame, "/x.csv")
    holders = [q for q in queries if "asset" in q["entities"]]
    assert len(holders) == 1 and "filters" not in holders[0]


def test_an_edge_s_own_key_joins_its_endpoints_fields():
    """A proceeding number distinguishes debts between the same participants."""
    from ftmap.plan.compile import key_layout
    v = _vplan()
    v.edges.append({"key": "debt", "schema": "Debt", "source": "person",
                    "target": "party", "keys": ["c3"]})
    layout = key_layout(v)
    assert set(layout["member"]) == set(layout["person"]) | set(layout["party"])
    assert set(layout["debt"]) == set(layout["member"]) | {"c3__key"}
