"""Test parent and child relationships using synthetic organisation records."""

from ftmap.config import Config
from ftmap.io.layout import build_frame
from ftmap.io.frame import column_values
from ftmap.io.tabular import Grid
from ftmap.plan.hierarchy import nest_organisations, nested, organisation_tree
from ftmap.plan.propose import Plan
from ftmap.plan.validate import validate
from ftmap.profile.columns import profile_frame
from ftmap.vocab.catalogue import Catalogue

CFG = Config.load(None)
CAT = Catalogue.load()

# The final row places one section under a different parent.
ROWS = [["ПІБ", "Отделение", "Подразделение", "Підрозділ"],
        ["Коваленко Іван", "1 група", "1 відділ", "Офіс 9000"],
        ["Шевченко Ольга", "1 група", "1 відділ", "Офіс 9000"],
        ["Бондаренко Ігор", "2 група", "1 відділ", "Офіс 9000"],
        ["Мельник Петро", "2 група", "1 відділ", "Офіс 9000"],
        ["Ткаченко Ніна", "3 група", "2 відділ", "Офіс 9000"],
        ["Гончар Олесь", "3 група", "2 відділ", "Офіс 9000"],
        ["Кравець Марія", "4 група", "2 відділ", "Офіс 9000"],
        ["Лисенко Юрій", "4 група", "2 відділ", "Офіс 9000"],
        ["Поліщук Анна", "5 група", "3 відділ", "Офіс 9000"],
        ["Савченко Дмитро", "5 група", "3 відділ", "Офіс 9000"],
        ["Руденко Олена", "1 група", "3 відділ", "Офіс 9000"]]


def _setup(rows=ROWS):
    f = build_frame(Grid(rows=rows, sheet="s", merges=[]), "/x.xlsx", "0" * 64, "sid/s", CFG)
    cache = {}

    def values(col):
        if col not in cache:
            cache[col] = column_values(f, col)
        return cache[col]
    return f, profile_frame(f, CFG), values


ENTITIES = [{"key": "person", "schema": "Person", "keys": ["c0"]},
            {"key": "team", "schema": "Organization", "keys": ["c1"]},
            {"key": "department", "schema": "Organization", "keys": ["c2"]},
            {"key": "unit", "schema": "Organization", "keys": ["c3"]}]


def test_a_section_nests_in_its_department_within_the_floor_and_not_the_other_way():
    _f, _p, values = _setup()
    # Ten of eleven rows agree on the parent.
    assert nested(values, "c1", "c2", 0.9) == (10, 11)
    assert nested(values, "c1", "c2", 0.95) is None
    # A department names several sections: the outer has fewer values, never more.
    assert nested(values, "c2", "c1", 0.5) is None
    assert nested(values, "c2", "c3", 0.9) == (11, 11)


def test_two_constants_nest_neither_way():
    rows = [["ПІБ", "Подразделение", "Підрозділ"],
            ["Коваленко Іван", "2 центр", "Офіс 9000"],
            ["Шевченко Ольга", "2 центр", "Офіс 9000"]]
    _f, _p, values = _setup(rows)
    assert nested(values, "c1", "c2", 0.9) is None
    assert nested(values, "c2", "c1", 0.9) is None


def test_the_tree_names_the_nearest_ancestor_as_parent():
    _f, profiles, values = _setup()
    parents, notes = organisation_tree(ENTITIES, values, CAT, 0.9, profiles)
    assert parents == {"team": "department", "department": "unit"}
    assert any("nested in department" in n and "10 of the 11 rows" in n
               for _k, n in notes)


def test_a_person_s_relation_into_the_tree_keeps_the_leaf_and_the_parents_say_the_rest():
    edges = [{"key": "e1", "schema": "Employment", "source": "person", "target": "unit"},
             {"key": "e2", "schema": "Employment", "source": "person", "target": "team"},
             {"key": "e3", "schema": "Employment", "source": "person", "target": "department"},
             {"key": "m1", "schema": "Membership", "source": "unit", "target": "team"}]
    _f, profiles, values = _setup()
    kept, attachments, notes, _tree = nest_organisations(
        ENTITIES, edges, [], values, CAT, 0.9, profiles=profiles)
    assert [e["key"] for e in kept] == ["e2"]
    assert attachments == [
        {"entity": "team", "prop": "Organization:parent", "target": "department"},
        {"entity": "department", "prop": "Organization:parent", "target": "unit"}]
    verdicts = {k: v for k, v, _n in notes}
    assert verdicts["e1"] == "rejected" and verdicts["e3"] == "rejected"
    assert verdicts["m1"] == "rejected"
    assert any("containment said as a relation" in n for _k, _v, n in notes)


def test_two_unrelated_organisations_are_left_to_the_fan_gate():
    rows = [["ПІБ", "Партія", "Комісія"],
            ["Коваленко Іван", "Слуга Народу", "бюджетна"],
            ["Шевченко Ольга", "Батьківщина", "бюджетна"],
            ["Бондаренко Ігор", "Слуга Народу", "земельна"]]
    _f, profiles, values = _setup(rows)
    ents = [{"key": "p", "schema": "Person", "keys": ["c0"]},
            {"key": "party", "schema": "Organization", "keys": ["c1"]},
            {"key": "commission", "schema": "Organization", "keys": ["c2"]}]
    edges = [{"key": "m1", "schema": "Membership", "source": "p", "target": "party"},
             {"key": "m2", "schema": "Membership", "source": "p", "target": "commission"}]
    kept, attachments, notes, _tree = nest_organisations(
        ents, edges, [], values, CAT, 0.9, profiles=profiles)
    assert kept == edges and attachments == [] and notes == []


def test_values_that_nest_under_headers_that_name_no_level_do_not_nest():
    """Repeated values alone do not establish a hierarchy."""
    rows = [["ПІБ", "party_text", "party_name"],
            ["Коваленко Іван", "Слуга Народу", "Безпартійний"],
            ["Шевченко Ольга", "Слуга Народу", "Слуга Народу"],
            ["Мельник Андрій", "Голос", "Голос"],
            ["Бойко Сергій", "Слуга Народу", "Безпартійний"]]
    _f, profiles, values = _setup(rows)
    ents = [{"key": "p", "schema": "Person", "keys": ["c0"]},
            {"key": "nominator", "schema": "Organization", "keys": ["c1"]},
            {"key": "party", "schema": "Organization", "keys": ["c2"]}]
    assert nested(values, "c2", "c1", 0.9) is not None
    parents, _notes = organisation_tree(ents, values, CAT, 0.9, profiles)
    assert parents == {}


def test_validate_keeps_the_leaf_relation_through_the_fan_gate_and_attaches_the_parents():
    """Keep the direct relation at the leaf and attach ancestors through parent links."""
    frame, profiles, _values = _setup()
    v = validate(Plan(
        subject="Person", entities=ENTITIES, shortlists={},
        edges=[{"key": "e1", "schema": "Employment", "source": "person", "target": "unit"},
               {"key": "e2", "schema": "Employment", "source": "person", "target": "team"},
               {"key": "e3", "schema": "Employment", "source": "person", "target": "department"},
               {"key": "m1", "schema": "Membership", "source": "unit", "target": "team"}],
        bindings=[{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
                  {"column": "c1", "prop": "Organization:name", "entity": "team", "why": "x"},
                  {"column": "c2", "prop": "Organization:name", "entity": "department", "why": "x"},
                  {"column": "c3", "prop": "Organization:name", "entity": "unit", "why": "x"}],
    ), profiles, CAT, CFG, frame)
    assert [e["key"] for e in v.edges] == ["e2"]
    assert {(a["entity"], a["prop"], a["target"]) for a in v.attachments} >= {
        ("team", "Organization:parent", "department"),
        ("department", "Organization:parent", "unit")}
    assert not any("every counterpart" in d.reason for d in v.decisions)
    assert "nesting_floor" in CFG.as_manifest()["plan"]


def test_two_constants_above_the_tree_are_both_implied_by_the_leaf():
    """Constant ancestors give no evidence of their order."""
    rows = [["ПІБ", "Отделение", "Подразделение", "Підрозділ"],
            ["Коваленко Іван", "1 група", "2 центр", "Офіс 9000"],
            ["Шевченко Ольга", "1 група", "2 центр", "Офіс 9000"],
            ["Бондаренко Ігор", "2 група", "2 центр", "Офіс 9000"]]
    _f, profiles, values = _setup(rows)
    ents = [{"key": "person", "schema": "Person", "keys": ["c0"]},
            {"key": "team", "schema": "Organization", "keys": ["c1"]},
            {"key": "company", "schema": "Organization", "keys": ["c2"]},
            {"key": "unit", "schema": "Organization", "keys": ["c3"]}]
    from ftmap.plan.hierarchy import organisation_ancestors
    assert organisation_ancestors(ents, values, CAT, 0.9, profiles) == {
        "team": {"company", "unit"}}
    edges = [{"key": "e1", "schema": "Employment", "source": "person", "target": "unit"},
             {"key": "e2", "schema": "Employment", "source": "person", "target": "team"},
             {"key": "e3", "schema": "Employment", "source": "person", "target": "company"}]
    kept, attachments, notes, _tree = nest_organisations(
        ents, edges, [], values, CAT, 0.9, profiles=profiles)
    assert [e["key"] for e in kept] == ["e2"]
    # Break the tie by choosing the leftmost constant.
    assert attachments == [{"entity": "team", "prop": "Organization:parent",
                            "target": "company"}]


def test_a_relative_level_is_keyed_on_its_path_under_the_nearest_coarser_level(monkeypatch):
    from ftmap.plan import hierarchy
    from ftmap.plan.roles import load_roles

    levels = ["мережа", "округ", "центр", "відділ"]
    roles = {**load_roles(), "Organization:parent": {"source": levels}}
    monkeypatch.setattr(hierarchy, "load_levels", lambda: levels)
    monkeypatch.setattr(hierarchy, "load_roles", lambda: roles)
    """The same local name can recur under several parents."""
    rows = [["ПІБ", "Мережа", "Округ", "Центр", "Відділ"]]
    units = ["Офіс 9000", "Офіс 9001"]
    for u in range(2):
        for b in range(2):
            for r in range(2):
                for v in range(2):
                    rows.append([f"Особа {u}{b}{r}{v}", units[u], f"{u * 2 + b + 1} округ",
                                 f"{r + 1} центр", f"{v + 1} відділ"])
    _f, profiles, values = _setup(rows)
    ents = [{"key": "person", "schema": "Person", "keys": ["c0"]},
            {"key": "unit", "schema": "Organization", "keys": ["c1"]},
            {"key": "subunit", "schema": "Organization", "keys": ["c2"]},
            {"key": "company", "schema": "Organization", "keys": ["c3"]},
            {"key": "department", "schema": "Organization", "keys": ["c4"]}]
    edges = [{"key": "m1", "schema": "Membership", "source": "person", "target": "unit"},
             {"key": "m2", "schema": "Membership", "source": "person", "target": "department"}]
    kept, attachments, notes, tree = nest_organisations(
        ents, edges, [], values, CAT, 0.9, profiles=profiles)
    by_key = {e["key"]: e["keys"] for e in ents}
    assert by_key["subunit"] == ["c2"]
    assert by_key["company"] == ["c2", "c3"]
    assert by_key["department"] == ["c2", "c3", "c4"]
    assert tree == {"subunit": "unit", "company": "subunit", "department": "company"}
    assert [e["key"] for e in kept] == ["m2"]
    assert any("keyed on its path" in n for _k, _v, n in notes)
    assert {(a["entity"], a["target"]) for a in attachments} == {
        ("subunit", "unit"), ("company", "subunit"), ("department", "company")}
