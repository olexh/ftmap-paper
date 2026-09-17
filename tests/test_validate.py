from ftmap.config import Config
from ftmap.io.layout import build_frame
from ftmap.io.tabular import Grid
from ftmap.normalize.canonical import acceptance
from ftmap.plan.propose import Plan
from ftmap.plan.validate import validate
from ftmap.profile.columns import profile_frame
from ftmap.vocab.catalogue import Catalogue

CFG = Config.load(None)
CAT = Catalogue.load()


def _setup(rows):
    f = build_frame(Grid(rows=rows, sheet="s", merges=[]), "/x.csv", "0" * 64, "sid/s", CFG)
    return f, profile_frame(f, CFG)


def _plan(bindings, entities=None, edges=None, subject="Person"):
    return Plan(subject=subject,
                entities=entities or [{"key": "person", "schema": "Person", "keys": ["c0"]}],
                edges=edges or [], bindings=bindings, shortlists={})


def test_a_good_binding_survives_and_carries_its_type():
    frame, profiles = _setup([["ПІБ", "Дата"], ["Коваленко Іван", "17.09.1980"],
                              ["Шевченко Ольга", "01.02.1990"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"},
        {"column": "c1", "prop": "Person:birthDate", "entity": "person", "why": "dates"},
    ]), profiles, CAT, CFG, frame)
    by_col = {b["column"]: b for b in v.bindings}
    assert by_col["c1"]["type_name"] == "date"
    assert len(v.bindings) == 2


def test_a_property_the_schema_does_not_carry_is_dropped():
    frame, profiles = _setup([["ПІБ"], ["Коваленко Іван"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Vessel:imoNumber", "entity": "person", "why": "x"},
    ]), profiles, CAT, CFG, frame)
    assert v.bindings == []
    d = [d for d in v.decisions if d.column == "c0"][0]
    assert d.verdict == "rejected" and "does not carry" in d.reason


def test_a_property_only_a_reference_can_satisfy_is_dropped():
    """A literal column cannot supply an entity-valued reference."""
    frame, profiles = _setup([["Підрозділ"], ["ТСЦ 8045"], ["ТСЦ 6141"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:addressEntity", "entity": "person",
          "why": "the service centre"}],
    ), profiles, CAT, CFG, frame)
    assert v.bindings == []
    d = [d for d in v.decisions if d.column == "c0"][0]
    assert d.verdict == "rejected"
    assert "reference to another entity" in d.reason
    assert "does not carry" not in d.reason
    assert CAT.carries("Person", "Person:addressEntity")


# These values meet the identifier rule but have the wrong property format.
OS_IDS = [["id"], ["NK-228jBYSTdUSvbZvsKsiHh6"], ["NK-23p2d4vMT5sJtQ845GyzJt"],
          ["NK-24ZomtS59XsEEB94Qcqy7S"], ["NK-26WkuEefVYLmYk8aTHMC9E"]]
# The same property, on a column that really does hold Q-numbers.
QIDS = [["wikidata"], ["Q6319"], ["Q42"], ["Q7259"], ["Q123456789"]]


def test_a_column_that_cannot_meet_a_declared_format_is_rejected():
    """Identifier syntax alone cannot establish a valid Wikidata ID."""
    frame, profiles = _setup(OS_IDS)
    v = validate(_plan([
        {"column": "c0", "prop": "Person:wikidataId", "entity": "person",
         "why": "the record id"},
    ]), profiles, CAT, CFG, frame)
    assert v.bindings == []
    d = [d for d in v.decisions if d.column == "c0"][0]
    assert d.verdict == "rejected"
    assert "wikidata format" in d.reason
    assert CAT.bindable("Person", "Person:wikidataId")
    assert acceptance([r[0] for r in OS_IDS[1:]], "identifier")[0] >= \
        CFG.accept_thresholds["identifier"]


def test_a_column_that_meets_the_declared_format_still_binds():
    """Accept the column if its values meet the narrower property constraint."""
    frame, profiles = _setup(QIDS)
    v = validate(_plan([
        {"column": "c0", "prop": "Person:wikidataId", "entity": "person",
         "why": "Q-numbers"},
    ]), profiles, CAT, CFG, frame)
    assert [b["prop"] for b in v.bindings] == ["Person:wikidataId"]
    d = [d for d in v.decisions if d.column == "c0"][0]
    assert d.verdict == "accepted"


def test_a_property_with_no_format_is_judged_on_its_type_alone():
    frame, profiles = _setup(OS_IDS)
    v = validate(_plan([
        {"column": "c0", "prop": "Person:idNumber", "entity": "person",
         "why": "the record id"},
    ]), profiles, CAT, CFG, frame)
    assert [b["prop"] for b in v.bindings] == ["Person:idNumber"]
    assert CAT.prop("Person:idNumber").format is None


def test_values_that_fail_the_type_validator_reject_the_binding():
    frame, profiles = _setup([["Дата"], ["79253902086"], ["79114585963"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Person:birthDate", "entity": "person", "why": "header says date"},
    ]), profiles, CAT, CFG, frame)
    assert v.bindings == []
    d = [d for d in v.decisions if d.column == "c0"][0]
    assert d.verdict == "rejected" and "acceptance" in d.reason


def test_unmapped_is_recorded_not_omitted():
    frame, profiles = _setup([["№ з/п"], ["1"], ["2"]])
    v = validate(_plan([
        {"column": "c0", "prop": "unmapped", "entity": "none", "why": "row ordinal"},
    ]), profiles, CAT, CFG, frame)
    d = [d for d in v.decisions if d.column == "c0"][0]
    assert d.verdict == "unmapped" and d.reason == "row ordinal"


def test_a_key_column_that_is_mostly_empty_is_rejected():
    """Prefer a complete name when the proposed identifier is mostly empty."""
    frame, profiles = _setup([["ПІБ", "Код"], ["Коваленко Іван", "1"],
                              ["Шевченко Ольга", None], ["Мельник Петро", None]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c1"]}],
    ), profiles, CAT, CFG, frame)
    assert v.entities[0]["keys"] == ["c0"]
    assert any(d.column == "c1" and d.verdict == "rejected" and "key fill" in d.reason
               for d in v.decisions)
    assert any(d.column == "c0" and "too sparse" in d.reason for d in v.decisions)


def test_a_key_that_clears_the_floor_is_recorded_as_accepted():
    frame, profiles = _setup([["ПІБ", "Код"], ["Коваленко Іван", "1"],
                              ["Шевченко Ольга", "2"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c1"]}],
    ), profiles, CAT, CFG, frame)
    assert v.entities[0]["keys"] == ["c1"]
    accepted = [d for d in v.decisions if d.column == "c1" and d.verdict == "accepted"]
    assert accepted, v.decisions


def test_an_edge_that_validates_is_recorded_as_accepted():
    frame, profiles = _setup([["ПІБ", "Партія"], ["Коваленко Іван", "Слуга народу"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"},
         {"column": "c1", "prop": "Organization:name", "entity": "party", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "party", "schema": "Organization", "keys": ["c1"]}],
        edges=[{"key": "member", "schema": "Membership",
                "source": "person", "target": "party"}],
    ), profiles, CAT, CFG, frame)
    assert [e["key"] for e in v.edges] == ["member"]
    accepted = [d for d in v.decisions if d.column == "member" and d.verdict == "accepted"]
    assert accepted, v.decisions


def test_an_edge_may_not_reuse_an_entity_key():
    """Participant and relationship labels share a namespace."""
    frame, profiles = _setup([["ПІБ"], ["Коваленко Іван"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"}],
        edges=[{"key": "person", "schema": "Membership",
                "source": "person", "target": "person"}],
    ), profiles, CAT, CFG, frame)
    assert v.edges == []
    assert any("namespace" in d.reason for d in v.decisions)
    assert [b["prop"] for b in v.bindings] == ["Person:name"]


def test_key_collisions_are_renamed_not_dropped_for_entities_and_for_edges():
    # Give both participants bindings so validation retains them.
    frame, profiles = _setup([["ПІБ", "Компанія"], ["Коваленко Іван", "ТОВ Альфа"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "who", "why": "names"},
         {"column": "c1", "prop": "Organization:name", "entity": "who_2",
          "why": "companies"}],
        entities=[{"key": "who", "schema": "Person", "keys": ["c0"]},
                  {"key": "who", "schema": "Organization", "keys": []}],
    ), profiles, CAT, CFG, frame)

    assert len(v.entities) == 2
    assert {e["schema"] for e in v.entities} == {"Person", "Organization"}
    assert any("two entities declared the key" in d.reason for d in v.decisions)
    assert [b["prop"] for b in v.bindings] == ["Person:name", "Organization:name"]

    # Edge declarations must have distinct keys in the compiled mapping.
    frame2, profiles2 = _setup([["ПІБ", "Партія"], ["Коваленко Іван", "Слуга народу"]])
    v2 = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"},
         {"column": "c1", "prop": "Organization:name", "entity": "party", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "party", "schema": "Organization", "keys": ["c1"]}],
        edges=[{"key": "m", "schema": "Membership", "source": "person", "target": "party"},
               {"key": "m", "schema": "Membership", "source": "person", "target": "party"}],
    ), profiles2, CAT, CFG, frame2)

    assert len(v2.edges) == 1
    assert any("two edges declare the same key" in d.reason for d in v2.decisions)


def test_an_edge_with_an_undeclared_endpoint_is_dropped():
    frame, profiles = _setup([["ПІБ"], ["Коваленко Іван"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"}],
        edges=[{"key": "m", "schema": "Membership", "source": "person", "target": "party"}],
    ), profiles, CAT, CFG, frame)
    assert v.edges == []
    assert any("party" in d.reason for d in v.decisions)


def test_an_edge_whose_endpoint_range_is_wrong_is_dropped():
    frame, profiles = _setup([["ПІБ", "Фракція"], ["Коваленко Іван", "Слуга народу"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"},
         {"column": "c1", "prop": "Person:position", "entity": "other", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "other", "schema": "Person", "keys": ["c1"]}],
        edges=[{"key": "m", "schema": "Membership", "source": "person", "target": "other"}],
    ), profiles, CAT, CFG, frame)
    assert v.edges == []
    assert any("range" in d.reason for d in v.decisions)


def test_a_rejection_names_the_shapes_that_failed_not_the_values():
    """Include failed value shapes in the diagnostic without quoting the values."""
    frame, profiles = _setup([["Дата"], ["79253902086"], ["79114585963"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Person:birthDate", "entity": "person", "why": "x"},
    ]), profiles, CAT, CFG, frame)
    reason = [d for d in v.decisions if d.column == "c0"][0].reason
    assert "rejected shapes" in reason
    assert "d+" in reason
    assert "79253902086" not in reason


def test_an_entity_that_loses_every_key_says_so():
    frame, profiles = _setup([["Примітка", "Код"], ["має вищу освіту", "1"],
                              ["працює у раді", None], ["ветеран", None]])
    # Leave only a note, so there is no replacement identity.
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:notes", "entity": "person", "why": "notes"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c1"]}],
    ), profiles, CAT, CFG, frame)
    assert v.entities[0]["keys"] == []
    fallback = [d for d in v.decisions if d.entity == "person" and d.column is None]
    assert fallback and "row ordinal" in fallback[0].reason


def test_one_repair_round_at_most():
    frame, profiles = _setup([["Дата"], ["79253902086"], ["79114585963"]])

    class Repairer:
        def __init__(self):
            self.calls = 0

        def complete(self, system, user, schema, max_tokens=None):
            self.calls += 1
            return {"bindings": [{"column": "c0", "binding": "unmapped",
                                  "why": "phones, not dates"}]}

    client = Repairer()
    v = validate(_plan([
        {"column": "c0", "prop": "Person:birthDate", "entity": "person", "why": "x"},
    ]), profiles, CAT, CFG, frame, client=client)
    assert client.calls == 1
    assert v.bindings == []
    assert [d.verdict for d in v.decisions if d.decided_by == "model-repair"] == ["unmapped"]


def test_repair_round_also_enforces_structural_checks():
    """Apply the same structural constraints to repaired assignments."""
    frame, profiles = _setup([["Дата"], ["79253902086"], ["79114585963"]])

    class WrongEntityRepairer:
        def __init__(self):
            self.calls = 0

        def complete(self, system, user, schema, max_tokens=None):
            self.calls += 1
            return {"bindings": [{"column": "c0", "binding": "person|Address:full",
                                  "why": "actually an address"}]}

    client = WrongEntityRepairer()
    v = validate(_plan([
        {"column": "c0", "prop": "Person:birthDate", "entity": "person", "why": "x"},
    ]), profiles, CAT, CFG, frame, client=client)
    assert v.bindings == []
    repaired = [d for d in v.decisions if d.decided_by == "model-repair"][0]
    assert repaired.verdict == "rejected" and "does not carry" in repaired.reason


def test_a_plan_that_contradicts_its_own_subject_is_resolved_here_too():
    frame, profiles = _setup([["MODEL"], ["SENS"], ["OCTAVIA"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Vehicle:model", "entity": "vehicle",
          "why": "models"}],
        entities=[{"key": "veh", "schema": "Organization", "keys": ["c0"]}],
        subject="Vehicle",
    ), profiles, CAT, CFG, frame)
    assert [(e["key"], e["schema"]) for e in v.entities] == [("vehicle", "Vehicle")]
    # Keep the proposed subject alongside the effective one.
    assert v.subject == "Vehicle"
    assert [(b["entity"], b["prop"]) for b in v.bindings] == [
        ("vehicle", "Vehicle:model")]
    said = [d for d in v.decisions if "its only declared entity was" in d.reason]
    assert len(said) == 1 and said[0].verdict == "accepted"
    dropped = [d for d in v.decisions if "no accepted binding" in d.reason]
    assert len(dropped) == 1 and dropped[0].entity == "veh"


def test_a_promoted_reading_an_edge_needs_falls_with_its_edge():
    # A neutral header avoids triggering a role-specific rule.
    frame, profiles = _setup([["MODEL", "Назва"],
                              ["SENS", "ТОВ Ромашка"],
                              ["OCTAVIA", "ПАТ Мрія"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Vehicle:model", "entity": "vehicle",
          "why": "models"}],
        entities=[{"key": "veh", "schema": "Organization", "keys": ["c0"]}],
        edges=[{"key": "own", "schema": "Ownership",
                "source": "veh", "target": "vehicle"}],
        subject="Vehicle",
    ), profiles, CAT, CFG, frame)
    assert {e["key"] for e in v.entities} == {"vehicle"}
    assert v.edges == []
    # Not the reading rule: that one spared it because the edge referenced it.
    assert [d for d in v.decisions if "no accepted binding" in d.reason] == []
    assert any("carried no property" in d.reason for d in v.decisions)


def test_a_subject_the_ontology_does_not_have_promotes_nothing():
    frame, profiles = _setup([["ПІБ"], ["Коваленко Іван"], ["Шевченко Ольга"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"}],
        subject="Автомобіль",
    ), profiles, CAT, CFG, frame)
    assert [(e["key"], e["schema"]) for e in v.entities] == [("person", "Person")]
    assert [d for d in v.decisions if "its only declared entity was" in d.reason] == []
    assert len(v.bindings) == 1


def test_two_columns_may_not_both_claim_one_date_or_number_property():
    """A single-valued property can retain only one source column."""
    frame, profiles = _setup([["first_seen", "last_seen"],
                              ["2021-03-01", "2024-01-05"],
                              ["2022-07-09", None],
                              ["2023-01-01", None]])
    v = validate(_plan([
        {"column": "c0", "prop": "Person:retrievedAt", "entity": "person", "why": "a"},
        {"column": "c1", "prop": "Person:retrievedAt", "entity": "person", "why": "b"},
    ]), profiles, CAT, CFG, frame)
    assert [b["column"] for b in v.bindings] == ["c0"]
    declined = [d for d in v.decisions if d.column == "c1"][-1]
    assert declined.verdict == "unmapped" and declined.decided_by == "rule"
    assert "c0 already binds Person:retrievedAt" in declined.reason


def test_two_columns_of_a_multi_valued_type_both_feed_the_property():
    """A multi-valued property can legitimately draw on several columns."""
    frame, profiles = _setup([["countries", "country_codes"],
                              ["Ukraine", "UKR"],
                              ["Cyprus", "CYP"],
                              ["Malta", "MLT"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Address:country", "entity": "addr", "why": "a"},
        {"column": "c1", "prop": "Address:country", "entity": "addr", "why": "b"},
    ], entities=[{"key": "addr", "schema": "Address", "keys": []}],
        subject="Address"), profiles, CAT, CFG, frame)
    assert [b["column"] for b in v.bindings] == ["c0", "c1"]
    shared = [d for d in v.decisions if d.column == "c1" and d.decided_by == "rule"
              and d.verdict == "accepted"]
    assert shared and "c0 also binds Address:country" in shared[-1].reason
    assert not any(d.verdict == "unmapped" for d in v.decisions if d.column == "c1")


def test_two_string_columns_still_contest_one_property():
    frame, profiles = _setup([["Тип судна", "Тип головних механізмів"],
                              ["самохідне моторне", "Rotax"],
                              ["несамохідне", "Mercruiser"],
                              ["самохідне моторне", "Yamaha"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Vessel:type", "entity": "v", "why": "a"},
        {"column": "c1", "prop": "Vessel:type", "entity": "v", "why": "b"},
    ], entities=[{"key": "v", "schema": "Vessel", "keys": []}],
        subject="Vessel"), profiles, CAT, CFG, frame)
    assert [b["column"] for b in v.bindings] == ["c0"]
    assert "c0 already binds Vessel:type" in \
        [d for d in v.decisions if d.column == "c1"][-1].reason


def test_a_declined_column_is_declined_after_it_was_accepted():
    """Record the final disposition after earlier validation decisions."""
    frame, profiles = _setup([["first_seen", "last_seen"],
                              ["2021-03-01", "2024-01-05"],
                              ["2022-07-09", None]])
    v = validate(_plan([
        {"column": "c0", "prop": "Person:retrievedAt", "entity": "person", "why": "a"},
        {"column": "c1", "prop": "Person:retrievedAt", "entity": "person", "why": "b"},
    ]), profiles, CAT, CFG, frame)
    verdicts = [d.verdict for d in v.decisions if d.column == "c1"]
    assert verdicts == ["accepted", "unmapped"]


def test_a_contested_property_goes_to_the_column_with_more_values():
    frame, profiles = _setup([["Мало", "Багато"],
                              ["2021-03-01", "2024-01-05"],
                              [None, "2022-07-09"],
                              [None, "2023-01-01"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Person:retrievedAt", "entity": "person", "why": "a"},
        {"column": "c1", "prop": "Person:retrievedAt", "entity": "person", "why": "b"},
    ], entities=[{"key": "person", "schema": "Person", "keys": []}]),
        profiles, CAT, CFG, frame)
    assert [b["column"] for b in v.bindings] == ["c1"]
    reason = [d for d in v.decisions if d.column == "c0"][-1].reason
    assert "3 values against this column's 1" in reason


def test_a_tied_property_goes_to_the_earlier_column():
    """Use column order to resolve equal scores deterministically."""
    frame, profiles = _setup([["Перше", "Друге"],
                              ["2021-03-01", "2024-01-05"],
                              ["2022-07-09", "2023-01-01"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Person:retrievedAt", "entity": "person", "why": "a"},
        {"column": "c1", "prop": "Person:retrievedAt", "entity": "person", "why": "b"},
    ], entities=[{"key": "person", "schema": "Person", "keys": []}]),
        profiles, CAT, CFG, frame)
    assert [b["column"] for b in v.bindings] == ["c0"]
    assert "equally many" in [d for d in v.decisions if d.column == "c1"][-1].reason


def test_one_property_on_two_different_entities_is_not_a_collision():
    """A property belongs to a participant, so different participants can each use it."""
    frame, profiles = _setup([["ПІБ", "Установа"],
                              ["Коваленко Іван", "ТОВ Ромашка"],
                              ["Шевченко Ольга", "ТОВ Волошка"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Person:name", "entity": "person", "why": "a"},
        {"column": "c1", "prop": "Organization:name", "entity": "org", "why": "b"},
    ], entities=[{"key": "person", "schema": "Person", "keys": []},
                 {"key": "org", "schema": "Organization", "keys": []}]),
        profiles, CAT, CFG, frame)
    assert sorted(b["column"] for b in v.bindings) == ["c0", "c1"]


def test_two_qnames_for_one_property_are_one_claim():
    """Inherited and concrete spellings can describe one property."""
    frame, profiles = _setup([["ПІБ", "Друге ім'я"],
                              ["Коваленко Іван", "Шевченко Ольга"],
                              ["Мельник Петро", "Бондаренко Анна"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Thing:name", "entity": "person", "why": "a"},
        {"column": "c1", "prop": "Person:name", "entity": "person", "why": "b"},
    ], entities=[{"key": "person", "schema": "Person", "keys": []}]),
        profiles, CAT, CFG, frame)
    assert [b["column"] for b in v.bindings] == ["c0", "c1"]
    shared = [d for d in v.decisions if d.column == "c1" and d.decided_by == "rule"]
    assert shared and "c0 also binds" in shared[-1].reason


def test_a_row_ordinal_is_refused_every_property_and_asked_about_no_more():
    rows = [["№ з/п", "Площа, кв.м"]] + [[str(i + 1), "12.5" if i % 3 else None]
                                         for i in range(9)]
    frame, profiles = _setup(rows)
    v = validate(_plan([
        {"column": "c0", "prop": "RealEstate:area", "entity": "o", "why": "n"},
        {"column": "c1", "prop": "RealEstate:area", "entity": "o", "why": "a"},
    ], entities=[{"key": "o", "schema": "RealEstate", "keys": []}],
        subject="RealEstate"), profiles, CAT, CFG, frame)
    assert [b["column"] for b in v.bindings] == ["c1"]
    c0 = [d for d in v.decisions if d.column == "c0"]
    assert c0[0].verdict == "rejected" and "row ordinal" in c0[0].reason
    assert not any(d.decided_by == "model-repair" for d in c0)
    # Closed as declined so the accounting reads the column as passed over.
    assert c0[-1].verdict == "unmapped"


def test_a_register_s_own_numbers_are_not_mistaken_for_an_ordinal():
    """A sequence of unique numbers alone does not establish a row ordinal."""
    rows = [["Код", "Назва"]] + [[str(n), f"ТОВ {n}"]
                                 for n in (101, 102, 104, 105, 109)]
    frame, profiles = _setup(rows)
    v = validate(_plan([
        {"column": "c0", "prop": "Company:registrationNumber", "entity": "c", "why": ""},
        {"column": "c1", "prop": "Company:name", "entity": "c", "why": ""},
    ], entities=[{"key": "c", "schema": "Company", "keys": ["c0"]}],
        subject="Company"), profiles, CAT, CFG, frame)
    assert sorted(b["column"] for b in v.bindings) == ["c0", "c1"]


def test_a_column_whose_header_states_its_unit_is_refused_a_money_property():
    """Numeric values can satisfy a type check while contradicting the declared unit."""
    frame, profiles = _setup([["Назва", "Ширина, м"], ["Нептун", "4.2"],
                              ["Аврора", "5.1"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Vessel:name", "entity": "v", "why": "names"},
        {"column": "c1", "prop": "Vessel:amount", "entity": "v", "why": "number"},
    ], entities=[{"key": "v", "schema": "Vessel", "keys": ["c0"]}],
        subject="Vessel"), profiles, CAT, CFG, frame)
    assert [b["column"] for b in v.bindings] == ["c0"]
    d = [d for d in v.decisions if d.column == "c1"][0]
    assert d.verdict == "rejected"
    assert "'м'" in d.reason and "monetary" in d.reason
    # Value-free: the reason quotes the header's unit, never a cell.
    for value in ("4.2", "5.1", "Нептун"):
        assert value not in d.reason


def test_a_money_column_that_declares_no_unit_is_untouched():
    frame, profiles = _setup([["name", "zn_all"], ["ТОВ А", "1200,00"],
                              ["ТОВ Б", "980,50"]])
    v = validate(_plan([
        {"column": "c1", "prop": "Asset:amount", "entity": "a", "why": "debt"},
    ], entities=[{"key": "a", "schema": "Asset", "keys": ["c0"]}],
        subject="Asset"), profiles, CAT, CFG, frame)
    assert [b["column"] for b in v.bindings] == ["c1"]


def test_an_entity_that_declared_no_key_is_given_one_from_its_own_bindings():
    """Without a key, each row would create another instance."""
    frame, profiles = _setup([["ЄДРПОУ", "Назва"], ["42257456", "Суд"],
                              ["42257456", "Суд"], ["42257456", "Суд"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Organization:registrationNumber",
         "entity": "o", "why": "code"},
        {"column": "c1", "prop": "Organization:name", "entity": "o",
         "why": "name"},
    ], entities=[{"key": "o", "schema": "Organization", "keys": []}],
        subject="Organization"), profiles, CAT, CFG, frame)
    # The identifier wins over the name: an ЄДРПОУ identifies, a name describes.
    assert v.entities[0]["keys"] == ["c0"]
    d = [d for d in v.decisions
         if d.entity == "o" and d.column == "c0" and d.prop is None][0]
    assert d.verdict == "accepted" and "no key was declared" in d.reason


def test_a_proposed_key_is_never_taken_from_a_number_or_a_date():
    frame, profiles = _setup([["Рік", "Дата"], ["2006", "17.09.1980"],
                              ["2007", "01.02.1990"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Vehicle:buildDate", "entity": "v", "why": "y"},
        {"column": "c1", "prop": "Vehicle:registrationDate", "entity": "v",
         "why": "d"},
    ], entities=[{"key": "v", "schema": "Vehicle", "keys": []}],
        subject="Vehicle"), profiles, CAT, CFG, frame)
    assert v.entities[0]["keys"] == []


def test_a_key_the_evidence_rejected_is_not_quietly_replaced():
    frame, profiles = _setup([["id", "Опис"], ["", "суд першої інстанції"],
                              ["", "апеляційний суд"], ["7", "суд"]])
    v = validate(_plan([
        {"column": "c1", "prop": "Organization:description", "entity": "o", "why": "n"},
    ], entities=[{"key": "o", "schema": "Organization", "keys": ["c0"]}],
        subject="Organization"), profiles, CAT, CFG, frame)
    assert v.entities[0]["keys"] == []
    assert any("falls back to the row ordinal" in d.reason
               for d in v.decisions if d.entity == "o")
    frame, profiles = _setup([["id", "Назва"], ["", "Суд"], ["", "Суд"],
                              ["7", "Суд"]])
    v = validate(_plan([
        {"column": "c1", "prop": "Organization:name", "entity": "o", "why": "n"},
    ], entities=[{"key": "o", "schema": "Organization", "keys": ["c0"]}],
        subject="Organization"), profiles, CAT, CFG, frame)
    assert v.entities[0]["keys"] == ["c1"]
    assert any(d.column == "c0" and d.verdict == "rejected" and "key fill" in d.reason
               for d in v.decisions)
    assert any(d.column == "c1" and "too sparse" in d.reason and "rather than on the row ordinal" in d.reason
               for d in v.decisions)


def test_a_column_refused_for_what_it_is_is_declined_not_counted_as_lost():
    """A refusal must still leave a final disposition for the source column."""
    from ftmap.build.emit import coverage, coverage_totals

    frame, profiles = _setup([["Назва", "Ширина, м"], ["Нептун", "4.2"],
                              ["Аврора", "5.1"]])
    v = validate(_plan([
        {"column": "c0", "prop": "Vessel:name", "entity": "v", "why": "n"},
        {"column": "c1", "prop": "Vessel:amount", "entity": "v", "why": "n"},
    ], entities=[{"key": "v", "schema": "Vessel", "keys": ["c0"]}],
        subject="Vessel"), profiles, CAT, CFG, frame)

    cov = coverage(frame, v, [], [])
    assert cov["c1"]["status"] == "unmapped"
    assert cov["c1"]["declined"] == cov["c1"]["values"] == 2
    assert cov["c1"]["unaccounted"] == 0
    assert coverage_totals(cov)["statuses"]["dropped"] == 0
    reasons = [d.reason for d in v.decisions if d.column == "c1"]
    assert any("monetary value" in r for r in reasons)
    assert any("no other property was proposed" in r for r in reasons)


def test_a_key_that_repeats_is_reinstated_rather_than_left_with_none():
    """A repeated name can identify one participant across many rows."""
    rows = [["Підприємство", "Орган управління"]]
    rows += [[f"ДП {i}", "ФДМУ" if i % 2 else "Мінагро"] for i in range(20)]
    frame, profiles = _setup(rows)
    v = validate(_plan([
        {"column": "c0", "prop": "Company:name", "entity": "co", "why": "n"},
        {"column": "c1", "prop": "Organization:name", "entity": "mgr", "why": "n"},
    ], entities=[{"key": "co", "schema": "Company", "keys": ["c0"]},
                 {"key": "mgr", "schema": "Organization", "keys": ["c1"]}],
        subject="Company"), profiles, CAT, CFG, frame)
    mgr = [e for e in v.entities if e["key"] == "mgr"][0]
    assert mgr["keys"] == ["c1"], "two managers, not twenty"
    d = [d for d in v.decisions if d.entity == "mgr" and d.verdict == "accepted"
         and d.prop is None][0]
    assert "reinstated" in d.reason
    # Retain the rejected key in the decision history.
    assert any("below" in d.reason for d in v.decisions if d.entity == "mgr")


def test_a_repeating_key_is_not_reinstated_from_a_column_that_describes():
    rows = [["Модель", "PERSON"]]
    rows += [[f"Model {i}", "P" if i % 2 else "J"] for i in range(20)]
    frame, profiles = _setup(rows)
    v = validate(_plan([
        {"column": "c0", "prop": "Vehicle:model", "entity": "v", "why": "m"},
        {"column": "c1", "prop": "Vehicle:type", "entity": "v", "why": "flag"},
    ], entities=[{"key": "v", "schema": "Vehicle", "keys": ["c1"]}],
        subject="Vehicle"), profiles, CAT, CFG, frame)
    assert v.entities[0]["keys"] == []


def test_an_entity_no_column_is_bound_to_is_not_emitted():
    frame, profiles = _setup([["ПІБ", "Суд"], ["Коваленко Іван", "Конотопський"],
                              ["Шевченко Ольга", "Сумський"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "judge", "schema": "Person", "keys": ["c1"]}],
    ), profiles, CAT, CFG, frame)
    assert [e["key"] for e in v.entities] == ["person"]
    d = [d for d in v.decisions if d.entity == "judge" and d.verdict == "rejected"][0]
    assert "no column is bound to it" in d.reason


def test_an_edge_falls_with_the_empty_entity_it_pointed_at():
    """A relationship cannot supply a missing endpoint."""
    frame, profiles = _setup([["ПІБ", "Компанія"], ["Коваленко Іван", "ТОВ Альфа"],
                              ["Шевченко Ольга", "ПрАТ Бета"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "company", "schema": "Company", "keys": ["c1"]}],
        edges=[{"key": "job", "schema": "Directorship", "source": "person",
                "target": "company"}],
    ), profiles, CAT, CFG, frame)
    assert [e["key"] for e in v.entities] == ["person"]
    assert v.edges == []


def test_an_edge_fanned_to_every_counterparty_is_dropped_whole():
    """Linking every possible pair supplies no evidence for any one pair."""
    frame, profiles = _setup([["ПІБ", "Керівник", "Засновник"],
                              ["Коваленко Іван", "Шевченко Ольга", "Бондаренко Ігор"],
                              ["Мельник Петро", "Ткаченко Ніна", "Гончар Олесь"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "Person:name", "entity": "chief", "why": "x"},
         {"column": "c2", "prop": "Person:name", "entity": "founder", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "chief", "schema": "Person", "keys": ["c1"]},
                  {"key": "founder", "schema": "Person", "keys": ["c2"]}],
        edges=[{"key": "a1", "schema": "Associate", "source": "person",
                "target": "chief"},
               {"key": "a2", "schema": "Associate", "source": "person",
                "target": "founder"}],
    ), profiles, CAT, CFG, frame)
    assert v.edges == []
    reasons = [d.reason for d in v.decisions if "every counterpart" in d.reason]
    assert len(reasons) == 2


def test_a_single_counterpart_edge_survives_the_fan_gate():
    frame, profiles = _setup([["ПІБ", "Компанія"],
                              ["Коваленко Іван", "ТОВ Альфа"],
                              ["Шевченко Ольга", "ПрАТ Бета"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "Company:name", "entity": "company", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "company", "schema": "Company", "keys": ["c1"]}],
        edges=[{"key": "job", "schema": "Directorship", "source": "person",
                "target": "company"}],
    ), profiles, CAT, CFG, frame)
    assert [e["key"] for e in v.edges] == ["job"]


def test_a_thing_attaches_its_entity_typed_property_to_the_one_party_it_can_mean():
    """Resolve a reference from a thing to the party it describes."""
    frame, profiles = _setup([["ПІБ", "Програма"],
                              ["Коваленко Іван", "UA-WS-MILIND"],
                              ["Шевченко Ольга", "UA-WS-KAB"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "Sanction:programId", "entity": "sanction", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "sanction", "schema": "Sanction", "keys": []}],
    ), profiles, CAT, CFG, frame)
    assert v.attachments == [{"entity": "sanction", "prop": "Sanction:entity",
                              "target": "person"}]
    d = [d for d in v.decisions if "attached" in d.reason][0]
    assert d.decided_by == "rule"
    assert not any(a["prop"].endswith("riskSource") for a in v.attachments)


def test_two_readings_of_the_protagonist_attach_nothing():
    """A party can have two alternative readings under different schemas."""
    frame, profiles = _setup([["ПІБ", "Власник", "Програма"],
                              ["Коваленко Іван", "Шевченко Ольга", "UA-WS-1"],
                              ["Мельник Петро", "Ткаченко Ніна", "UA-WS-2"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "Person:name", "entity": "owner", "why": "x"},
         {"column": "c2", "prop": "Sanction:programId", "entity": "sanction", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "owner", "schema": "Person", "keys": ["c1"]},
                  {"key": "sanction", "schema": "Sanction", "keys": []}],
    ), profiles, CAT, CFG, frame)
    assert v.attachments == []


def test_a_bystander_party_is_no_attachment_target():
    frame, profiles = _setup([["Компанія", "Програма"],
                              ["ТОВ Альфа", "UA-WS-1"],
                              ["ПрАТ Бета", "UA-WS-2"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Company:name", "entity": "company", "why": "x"},
         {"column": "c1", "prop": "Sanction:programId", "entity": "sanction", "why": "x"}],
        entities=[{"key": "company", "schema": "Company", "keys": ["c0"]},
                  {"key": "sanction", "schema": "Sanction", "keys": []}],
        subject="Person",
    ), profiles, CAT, CFG, frame)
    assert v.attachments == []


def test_attachment_runs_thing_to_party_and_never_thing_to_thing():
    frame, profiles = _setup([["ПІБ", "Адреса", "Джерело"],
                              ["Коваленко Іван", "м. Київ, вул. Хрещатик 1", "A"],
                              ["Шевченко Ольга", "м. Львів, пл. Ринок 2", "B"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "Address:full", "entity": "addr", "why": "x"},
         {"column": "c2", "prop": "Document:title", "entity": "doc", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "addr", "schema": "Address", "keys": ["c1"]},
                  {"key": "doc", "schema": "Document", "keys": ["c2"]}],
    ), profiles, CAT, CFG, frame)
    assert all(a["target"] == "person" for a in v.attachments)


def test_an_unfiltered_thing_attaches_once_per_bloc_of_the_protagonist():
    """A row-level object may occur in several filtered groups."""
    frame, profiles = _setup([["назва", "тип", "програма"],
                              ["Коваленко Іван", "особа", "UA-1"],
                              ["Кравець Олег", "фізособа", "UA-2"]])
    v = validate(_filtered(
        [{"key": "p1", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c1", "value": "особа"}},
         {"key": "p2", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c1", "value": "фізособа"}},
         {"key": "sanction", "schema": "Sanction", "keys": []}],
        [{"column": "c0", "prop": "Person:name", "entity": "p1", "why": "x"},
         {"column": "c0", "prop": "Person:name", "entity": "p2", "why": "x"},
         {"column": "c2", "prop": "Sanction:programId", "entity": "sanction",
          "why": "x"}],
    ), profiles, CAT, CFG, frame)
    got = sorted((a["prop"], a["target"]) for a in v.attachments
                 if a["entity"] == "sanction")
    assert got == [("Sanction:entity", "p1"), ("Sanction:entity", "p2")]


def test_an_entity_s_own_filter_column_may_not_bind_on_it():
    """A selection column determines the group and should not double as a fact."""
    frame, profiles = _setup([["назва", "тип"],
                              ["ТОВ Ромашка", "Company"],
                              ["Коваленко Іван", "Person"],
                              ["ПрАТ Мрія", "Company"]])
    v = validate(_filtered(
        [{"key": "org", "schema": "Company", "keys": ["c0"],
          "filter": {"column": "c1", "value": "Company"}}],
        [{"column": "c0", "prop": "Company:name", "entity": "org", "why": "x"},
         {"column": "c1", "prop": "Company:name", "entity": "org", "why": "x"}],
    ), profiles, CAT, CFG, frame)
    got = {(b["column"], b["prop"]) for b in v.bindings}
    assert ("c0", "Company:name") in got
    assert not any(b["column"] == "c1" for b in v.bindings)
    d = [d for d in v.decisions if d.column == "c1"
         and "selection" in d.reason][0]
    assert d.verdict == "rejected"


def test_a_bloc_is_its_own_group_s_protagonist_whatever_its_schema():
    frame, profiles = _setup([["назва", "тип", "програма"],
                              ["Корабель Мрія", "Vessel", "UA-1"],
                              ["ТОВ Ромашка", "Organization", "UA-2"]])
    v = validate(_filtered(
        [{"key": "vessel", "schema": "Vessel", "keys": ["c0"],
          "filter": {"column": "c1", "value": "Vessel"}},
         {"key": "org", "schema": "Organization", "keys": ["c0"],
          "filter": {"column": "c1", "value": "Organization"}},
         {"key": "sanction", "schema": "Sanction", "keys": []}],
        [{"column": "c0", "prop": "Vessel:name", "entity": "vessel", "why": "x"},
         {"column": "c0", "prop": "Organization:name", "entity": "org", "why": "x"},
         {"column": "c2", "prop": "Sanction:programId", "entity": "sanction",
          "why": "x"}],
    ), profiles, CAT, CFG, frame)
    got = sorted(a["target"] for a in v.attachments
                 if a["entity"] == "sanction")
    assert got == ["org", "vessel"]


def test_a_filtered_thing_attaches_only_inside_its_own_selection():
    """A filtered object can link only to participants in the same row group."""
    frame, profiles = _setup([["назва", "тип", "програма"],
                              ["Коваленко Іван", "особа", "UA-1"],
                              ["ТОВ Ромашка", "організація", "UA-2"]])
    v = validate(_filtered(
        [{"key": "person", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c1", "value": "особа"}},
         {"key": "sanction", "schema": "Sanction", "keys": [],
          "filter": {"column": "c1", "value": "організація"}}],
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c2", "prop": "Sanction:programId", "entity": "sanction", "why": "x"}],
    ), profiles, CAT, CFG, frame)
    assert v.attachments == []


def _filtered(entities, bindings, edges=None):
    return _plan(bindings, entities=entities, edges=edges or [])


def test_a_binding_on_one_bloc_replicates_to_the_siblings_that_carry_it():
    """Replicate a binding only where the receiving schema carries the property."""
    frame, profiles = _setup([["назва", "тип", "дата"],
                              ["Коваленко Іван", "особа", "17.09.1980"],
                              ["ТОВ Ромашка", "організація", "01.02.1990"]])
    v = validate(_filtered(
        [{"key": "person", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c1", "value": "особа"}},
         {"key": "org", "schema": "Organization", "keys": ["c0"],
          "filter": {"column": "c1", "value": "організація"}}],
        [{"column": "c0", "prop": "Organization:name", "entity": "org", "why": "x"},
         {"column": "c2", "prop": "Person:birthDate", "entity": "person", "why": "x"}],
    ), profiles, CAT, CFG, frame)
    got = {(b["column"], b["entity"]): b for b in v.bindings}
    assert ("c0", "person") in got, v.bindings
    assert got[("c0", "person")]["prop"] == "Person:name"
    assert got[("c0", "person")].get("replica") is True
    assert got[("c0", "org")].get("replica") is None
    assert ("c2", "org") not in got


def test_a_replica_does_not_overwrite_the_model_s_own_binding():
    frame, profiles = _setup([["назва", "тип"],
                              ["Коваленко Іван", "особа"],
                              ["ТОВ Ромашка", "організація"]])
    v = validate(_filtered(
        [{"key": "person", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c1", "value": "особа"}},
         {"key": "org", "schema": "Organization", "keys": ["c0"],
          "filter": {"column": "c1", "value": "організація"}}],
        [{"column": "c0", "prop": "Organization:name", "entity": "org", "why": "x"},
         {"column": "c0", "prop": "Person:alias", "entity": "person", "why": "x"}],
    ), profiles, CAT, CFG, frame)
    got = {(b["column"], b["entity"]): b for b in v.bindings}
    assert got[("c0", "person")]["prop"] == "Person:alias"
    assert got[("c0", "person")].get("replica") is None


def test_a_replica_never_makes_a_second_claim_on_one_entity_property():
    """A replicated assignment must leave an existing local choice intact."""
    frame, profiles = _setup([["ід", "тип", "код"],
                              ["1234567890", "особа", "12345678"],
                              ["9876543210", "організація", "87654321"]])
    v = validate(_filtered(
        [{"key": "person", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c1", "value": "особа"}},
         {"key": "org", "schema": "Organization", "keys": ["c0"],
          "filter": {"column": "c1", "value": "організація"}}],
        [{"column": "c0", "prop": "Person:idNumber", "entity": "person",
          "why": "x"},
         {"column": "c2", "prop": "Organization:idNumber", "entity": "org",
          "why": "x"}],
    ), profiles, CAT, CFG, frame)
    by_entity_prop = {}
    for b in v.bindings:
        key = (b["entity"], b["prop"].split(":", 1)[1])
        by_entity_prop.setdefault(key, []).append(b["column"])
    assert all(len(cols) == 1 for cols in by_entity_prop.values()), \
        by_entity_prop
    assert by_entity_prop.get(("person", "idNumber")) == ["c0"]


def test_an_unfiltered_entity_gets_no_replicas():
    frame, profiles = _setup([["назва", "інша"],
                              ["Коваленко Іван", "щось"],
                              ["ТОВ Ромашка", "інше"]])
    v = validate(_filtered(
        [{"key": "person", "schema": "Person", "keys": ["c0"]},
         {"key": "org", "schema": "Organization", "keys": ["c1"]}],
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "Organization:name", "entity": "org", "why": "x"}],
    ), profiles, CAT, CFG, frame)
    assert not any(b.get("replica") for b in v.bindings)


def test_a_filter_naming_a_column_that_is_not_there_is_dropped_not_obeyed():
    """Discard a selector that refers to a missing column."""
    frame, profiles = _setup([["ПІБ", "тип"], ["Коваленко Іван", "особа"],
                              ["ТОВ Ромашка", "організація"]])
    v = validate(_filtered(
        [{"key": "person", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c9", "value": "особа"}}],
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"}],
    ), profiles, CAT, CFG, frame)
    assert v.entities[0].get("filter") is None
    assert any("filter column does not exist" in d.reason for d in v.decisions)


def test_a_filter_on_a_value_no_row_holds_drops_the_entity():
    """A selection with no matching rows cannot produce the entity."""
    frame, profiles = _setup([["ПІБ", "тип"], ["Коваленко Іван", "особа"],
                              ["ТОВ Ромашка", "організація"]])
    v = validate(_filtered(
        [{"key": "person", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c1", "value": "судно"}},
         {"key": "org", "schema": "Organization", "keys": ["c0"],
          "filter": {"column": "c1", "value": "організація"}}],
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c0", "prop": "Organization:name", "entity": "org", "why": "y"}],
    ), profiles, CAT, CFG, frame)
    assert [e["key"] for e in v.entities] == ["org"]
    assert any("no row holds" in d.reason for d in v.decisions)


def test_a_filter_every_row_satisfies_is_dropped_as_a_no_op():
    """A selector matching every row is redundant."""
    frame, profiles = _setup([["ПІБ", "тип"], ["Коваленко Іван", "особа"],
                              ["Шевченко Ольга", "особа"]])
    v = validate(_filtered(
        [{"key": "person", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c1", "value": "особа"}}],
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"}],
    ), profiles, CAT, CFG, frame)
    assert v.entities[0].get("filter") is None
    assert any("every row" in d.reason for d in v.decisions)


def test_an_edge_across_two_row_selections_is_refused():
    """Both endpoints must be available in the same query."""
    frame, profiles = _setup([["ПІБ", "тип"], ["Коваленко Іван", "особа"],
                              ["ТОВ Ромашка", "організація"]])
    v = validate(_filtered(
        [{"key": "person", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c1", "value": "особа"}},
         {"key": "org", "schema": "Organization", "keys": ["c0"],
          "filter": {"column": "c1", "value": "організація"}}],
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c0", "prop": "Organization:name", "entity": "org", "why": "y"}],
        edges=[{"key": "job", "schema": "Directorship", "source": "person",
                "target": "org"}],
    ), profiles, CAT, CFG, frame)
    assert v.edges == []
    assert any("different row selections" in d.reason for d in v.decisions)


def test_the_distinct_floor_is_the_row_entity_s_question_not_every_entity_s():
    """A secondary participant may legitimately occur in many records."""
    rows = [["ПІБ", "Орган"]] + [[f"Особа {i}", "ДПІ Сумська" if i % 2 else "ДПІ Львівська"]
                                 for i in range(10)]
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "PublicBody:name", "entity": "office", "why": "y"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "office", "schema": "PublicBody", "keys": ["c1"]}],
    ), profiles, CAT, CFG, frame)
    assert [e["keys"] for e in v.entities] == [["c0"], ["c1"]]
    assert not any("distinct" in d.reason and d.entity == "office"
                   for d in v.decisions if d.verdict == "rejected")


def test_a_party_named_on_some_rows_keeps_the_key_that_names_it():
    """A party can be absent from some rows."""
    rows = [["Судно", "Власник"]] + [
        [f"Судно {i}", f"Власник {i % 3}" if i % 3 else None] for i in range(12)]
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c0", "prop": "Vessel:name", "entity": "vessel", "why": "x"},
         {"column": "c1", "prop": "Person:name", "entity": "owner", "why": "y"}],
        entities=[{"key": "vessel", "schema": "Vessel", "keys": ["c0"]},
                  {"key": "owner", "schema": "Person", "keys": ["c1"]}],
        subject="Vessel",
    ), profiles, CAT, CFG, frame)
    assert [e["keys"] for e in v.entities] == [["c0"], ["c1"]]
    kept = [d for d in v.decisions if d.column == "c1" and d.entity == "owner"
            and d.prop is None and d.verdict == "accepted"]
    assert kept and "not the row" in kept[0].reason, v.decisions


def test_the_row_entity_still_loses_a_key_too_sparse_to_identify_a_row():
    rows = [["Судно", "Код"]] + [
        [f"Судно {i}", str(i) if i % 3 else None] for i in range(12)]
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c0", "prop": "Vessel:name", "entity": "vessel", "why": "x"}],
        entities=[{"key": "vessel", "schema": "Vessel", "keys": ["c1"]}],
        subject="Vessel",
    ), profiles, CAT, CFG, frame)
    assert v.entities[0]["keys"] == ["c0"]
    assert any(d.verdict == "rejected" and "key fill" in d.reason
               for d in v.decisions), v.decisions


def test_the_row_entity_still_loses_a_key_too_coarse_to_identify_a_row():
    rows = [["Тип", "Модель"]] + [["Легковий" if i % 2 else "Вантажний", f"Модель {i}"]
                                  for i in range(10)]
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c0", "prop": "Vehicle:type", "entity": "car", "why": "x"},
         {"column": "c1", "prop": "Vehicle:model", "entity": "car", "why": "y"}],
        entities=[{"key": "car", "schema": "Vehicle", "keys": ["c0"]}],
        subject="Vehicle",
    ), profiles, CAT, CFG, frame)
    assert any("distinct" in d.reason for d in v.decisions
               if d.verdict == "rejected")


def test_the_distinct_floor_holds_when_the_subject_is_absent():
    rows = [["ПІБ", "Статус"]] + [
        [f"Особа Номер {'Перша Друга Третя Четверта Пята Шоста Сьома Восьма Девята Десята'.split()[i]}",
         "Чинна" if i % 2 else "Недіюча"] for i in range(10)]
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": ""}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c1"]}],
        subject=None,
    ), profiles, CAT, CFG, frame)
    assert any(d.verdict == "rejected" and "key distinct" in d.reason
               for d in v.decisions), v.decisions


def test_the_distinct_floor_reaches_a_row_entity_specialised_past_the_subject():
    """Apply the same key test through compatible schema spellings."""
    rows = [["Назва", "Статус"]] + [
        [f"ТОВ Ромашка {i}", "Чинна" if i % 2 else "Недіюча"] for i in range(10)]
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c0", "prop": "Company:name", "entity": "company", "why": ""}],
        entities=[{"key": "company", "schema": "Company", "keys": ["c1"]}],
        subject="Organization",
    ), profiles, CAT, CFG, frame)
    assert any(d.verdict == "rejected" and "key distinct" in d.reason
               for d in v.decisions), v.decisions


def test_a_replaced_subject_leaves_a_line_in_decisions():
    import dataclasses
    frame, profiles = _setup([["ПІБ"], ["Коваленко Іван"]])
    p = dataclasses.replace(
        _plan([{"column": "c0", "prop": "Person:name", "entity": "person",
                "why": ""}]),
        subject_replaced={"declared": "Audio", "used": "Person"})
    v = validate(p, profiles, CAT, CFG, frame)
    assert any("Audio" in (d.reason or "") and "Person" in (d.reason or "")
               for d in v.decisions), v.decisions


def test_a_thing_with_nothing_of_its_own_on_a_bloc_does_not_attach_there():
    frame, profiles = _setup([["назва", "тип", "програма", "джерело"],
                              ["Коваленко Іван", "Person", "UA-1", "ofac"],
                              ["Корабель Мрія", "Vessel", None, "ofac"],
                              ["Кравець Олег", "Person", "UA-2", "ofac"]])
    v = validate(_filtered(
        [{"key": "p", "schema": "Person", "keys": ["c0"],
          "filter": {"column": "c1", "value": "Person"}},
         {"key": "v", "schema": "Vessel", "keys": ["c0"],
          "filter": {"column": "c1", "value": "Vessel"}},
         {"key": "sanction", "schema": "Sanction", "keys": []}],
        [{"column": "c0", "prop": "Person:name", "entity": "p", "why": "x"},
         {"column": "c0", "prop": "Vessel:name", "entity": "v", "why": "x"},
         {"column": "c2", "prop": "Sanction:programId", "entity": "sanction", "why": "x"},
         {"column": "c3", "prop": "Sanction:publisher", "entity": "sanction", "why": "x"}],
    ), profiles, CAT, CFG, frame)
    got = sorted(a["target"] for a in v.attachments if a["entity"] == "sanction")
    assert got == ["p"], v.attachments
    d = [d for d in v.decisions if d.entity == "sanction"
         and d.reason.startswith("not attached to v")]
    assert d, [d.reason for d in v.decisions if d.entity == "sanction"]
    assert ("c2 — everything sanction binds of its own — is empty on the rows "
            "where c1 is 'Vessel'") in d[0].reason


def test_an_identifier_that_varies_within_its_key_is_not_that_entity_s():
    """An identifier that varies within a group may belong to another participant."""
    frame, profiles = _setup([["node_id", "name", "service_provider"],
                              ["NK-1041", "ТОВ Ромашка", "Mossack Fonseca"],
                              ["NK-2077", "ПрАТ Мрія", "Mossack Fonseca"],
                              ["NK-3309", "КП Дніпро", "Mossack Fonseca"],
                              ["NK-4812", "ТОВ Зоря", "Appleby"],
                              ["NK-5150", "ТОВ Світанок", "Appleby"],
                              ["NK-6666", "ПП Крок", "Appleby"]])
    v = validate(_plan(
        [{"column": "c1", "prop": "Company:name", "entity": "company", "why": "x"},
         {"column": "c2", "prop": "LegalEntity:name", "entity": "provider", "why": "x"},
         {"column": "c0", "prop": "LegalEntity:idNumber", "entity": "provider", "why": "x"}],
        entities=[{"key": "company", "schema": "Company", "keys": ["c1"]},
                  {"key": "provider", "schema": "LegalEntity", "keys": ["c2"]}],
        subject="Company",
    ), profiles, CAT, CFG, frame)
    assert [b["entity"] for b in v.bindings if b["column"] == "c0"] == ["company"]
    d = [d for d in v.decisions if d.column == "c0" and d.verdict == "rejected"
         and d.entity == "provider" and "re-homed" in d.reason]
    assert d

    v = validate(_plan(
        [{"column": "c1", "prop": "Company:name", "entity": "company", "why": "x"},
         {"column": "c0", "prop": "Company:idNumber", "entity": "company", "why": "x"}],
        entities=[{"key": "company", "schema": "Company", "keys": ["c1"]}],
        subject="Company",
    ), profiles, CAT, CFG, frame)
    assert any(b["column"] == "c0" and b["entity"] == "company" for b in v.bindings)


def test_a_declared_key_one_to_one_with_the_bound_name_is_reinstated():
    """A repeated code can still identify exactly one group."""
    # Use a neutral header to avoid a second role cue.
    rows = [["org_code", "org_name", "full_name"]]
    parties = [("226", "Слуга Народу"), ("227", "ОПЗЖ"),
               ("228", "Європейська Солідарність"), ("229", "Голос")]
    names = ["Коваленко Іван", "Шевченко Ольга", "Бондаренко Петро",
             "Мельник Андрій", "Ткаченко Марія", "Кравець Олег",
             "Бойко Сергій", "Лисенко Юрій", "Іваненко Дарія",
             "Петренко Олена", "Гнатюк Василь", "Романюк Ігор"]
    for i, name in enumerate(names):
        pid, pname = parties[i % 4]
        rows.append([pid, pname, name])
    # Four IDs across twelve rows fall below the default distinctness threshold.
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c1", "prop": "Organization:name", "entity": "party", "why": "x"},
         {"column": "c2", "prop": "Person:name", "entity": "mp", "why": "x"}],
        entities=[{"key": "mp", "schema": "Person", "keys": ["c2"]},
                  {"key": "party", "schema": "Organization", "keys": ["c0"]}],
        subject="Organization",
    ), profiles, CAT, CFG, frame)
    party = [e for e in v.entities if e["key"] == "party"][0]
    assert party["keys"] == ["c0"], party
    d = [d for d in v.decisions if d.entity == "party" and d.column == "c0"
         and "one-to-one with c1" in d.reason]
    assert d and d[0].verdict == "accepted"


def test_under_an_interval_subject_the_row_s_entity_is_the_one_most_bound():
    """A relationship can describe the row while a participant supplies its identity."""
    frame, profiles = _setup([["familyName", "name", "partyName", "factionName"],
                              ["Коваленко", "Іван", "Слуга Народу", "Фракція Слуга Народу"],
                              ["Шевченко", "Ольга", "За майбутнє", "Фракція За майбутнє"],
                              ["Бондаренко", "Петро", "Слуга Народу", "Фракція Слуга Народу"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:lastName", "entity": "deputy", "why": "x"},
         {"column": "c1", "prop": "Person:firstName", "entity": "deputy", "why": "x"},
         {"column": "c2", "prop": "Organization:name", "entity": "party", "why": "x"},
         {"column": "c3", "prop": "Organization:name", "entity": "faction", "why": "x"}],
        entities=[{"key": "deputy", "schema": "Person", "keys": ["c0", "c1"]},
                  {"key": "party", "schema": "Organization", "keys": ["c2"]},
                  {"key": "faction", "schema": "Organization", "keys": ["c3"]}],
        subject="Occupancy",
    ), profiles, CAT, CFG, frame)
    assert sorted((e["schema"], e["source"], e["target"]) for e in v.edges) == [
        ("Membership", "deputy", "faction"), ("Membership", "deputy", "party")]


def test_the_post_beside_a_derived_membership_is_the_membership_s_role():
    frame, profiles = _setup([["familyName", "factionName", "factionPost"],
                              ["Коваленко", "Фракція Слуга Народу", "член фракції"],
                              ["Шевченко", "Фракція За майбутнє", "голова"],
                              ["Бондаренко", "Фракція Слуга Народу", "член фракції"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:lastName", "entity": "deputy", "why": "x"},
         {"column": "c1", "prop": "Organization:name", "entity": "faction", "why": "x"}],
        entities=[{"key": "deputy", "schema": "Person", "keys": ["c0"]},
                  {"key": "faction", "schema": "Organization", "keys": ["c1"]}],
        subject="Person",
    ), profiles, CAT, CFG, frame)
    assert [(e["schema"], e["source"], e["target"]) for e in v.edges] == [
        ("Membership", "deputy", "faction")]
    role = [b for b in v.bindings if b["column"] == "c2"]
    # The derived edge is keyed by the party column's entity: the faction.
    assert role and role[0]["prop"] == "Membership:role" \
        and role[0]["entity"] == "faction_membership"


def test_two_role_worded_name_columns_folded_into_one_party_are_split():
    # Use nonconsecutive identifiers to avoid matching the row-number rule.
    rows = [["id", "full_name", "party_text", "party_id", "party_name"]]
    data = [("21253", "Коваленко Іван", "Слуга Народу", "50", "Безпартійний"),
            ("21039", "Шевченко Ольга", "Слуга Народу", "226", "Слуга Народу"),
            ("20877", "Бондаренко Петро", "Слуга Народу", "50", "Безпартійний"),
            ("21402", "Мельник Андрій", "Голос", "229", "Голос"),
            ("20051", "Ткаченко Марія", "Слуга Народу", "50", "Безпартійний"),
            ("21188", "Кравець Олег", "Слуга Народу", "50", "Безпартійний"),
            ("20690", "Бойко Сергій", "Батьківщина", "17", "Батьківщина"),
            ("21331", "Лисенко Юрій", "Слуга Народу", "50", "Безпартійний")]
    rows += [list(r) for r in data]
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c1", "prop": "Person:name", "entity": "mp", "why": "x"},
         {"column": "c2", "prop": "Organization:name", "entity": "party", "why": "x"},
         {"column": "c4", "prop": "Organization:name", "entity": "party", "why": "x"}],
        entities=[{"key": "mp", "schema": "Person", "keys": ["c0"]},
                  {"key": "party", "schema": "Organization", "keys": ["c3"]}],
        subject="Person",
    ), profiles, CAT, CFG, frame)
    keys = {e["key"]: e for e in v.entities}
    assert "c2" in keys and keys["c2"]["schema"] == "Organization" and keys["c2"]["keys"] == ["c2"]
    got = {(b["column"], b["entity"]) for b in v.bindings if b["prop"] == "Organization:name"}
    assert got == {("c2", "c2"), ("c4", "party")}
    assert sorted((e["schema"], e["source"], e["target"]) for e in v.edges) == [
        ("Membership", "mp", "c2"), ("Membership", "mp", "party")]


def test_an_unbound_phone_column_binds_to_the_party_whose_header_it_shares():
    frame, profiles = _setup([["DEBTOR_NAME", "ORG_NAME", "ORG_PHONE_NUM"],
                              ["Коваленко Іван", "Відділ ДВС у м. Рівному", "+380362620830"],
                              ["ТОВ «Денкар»", "Відділ ДВС у м. Луцьку", "+380332721515"],
                              ["Шевченко Ольга", "Відділ ДВС у м. Рівному", "0362620830"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "debtor", "why": "x"},
         {"column": "c1", "prop": "PublicBody:name", "entity": "office", "why": "x"}],
        entities=[{"key": "debtor", "schema": "Person", "keys": ["c0"]},
                  {"key": "office", "schema": "PublicBody", "keys": ["c1"]}],
        subject="Person",
    ), profiles, CAT, CFG, frame)
    phone = [b for b in v.bindings if b["column"] == "c2"]
    assert phone and phone[0]["prop"] == "PublicBody:phone" and phone[0]["entity"] == "office"


def test_an_institution_column_is_not_a_person_s_name():
    frame, profiles = _setup([
        ["ПІБ", "college", "Орган"],
        ["Коваленко Іван Петрович", "Київський національний університет", "ДПІ Сумська"],
        ["Шевченко Ольга Іванівна", "Львівський політехнічний інститут", "ДПІ Львівська"],
        ["Бондаренко Петро Сидорович", "Харківська державна академія", "ДПІ Сумська"],
        ["Мельник Андрій Васильович", "Одеський медичний університет", "ДПІ Львівська"],
    ])
    assert profiles[2].detectors.get("proper_name", 0) >= 0.8   # the trap
    v = validate(_plan([
        {"column": "c0", "prop": "Person:name", "entity": "person", "why": "names"},
        {"column": "c1", "prop": "Person:name", "entity": "person", "why": "college"},
        {"column": "c2", "prop": "PublicBody:name", "entity": "body", "why": "body"},
    ], entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                 {"key": "body", "schema": "PublicBody", "keys": ["c2"]}]),
        profiles, CAT, CFG, frame)
    assert {b["column"] for b in v.bindings} == {"c0", "c2"}
    reasons = {d.column: d.reason for d in v.decisions if d.verdict == "rejected"}
    assert "organisation" in reasons["c1"] and "Person" in reasons["c1"]


def test_the_effective_subject_is_the_bound_thing_whose_key_identifies_rows():
    from ftmap.plan.validate import _effective_subject
    rows = [["DEBTOR_NAME", "DEBTOR_BIRTHDATE", "ORG_NAME", "ORG_PHONE_NUM", "EMAIL_ADDR"]]
    for i in range(20):
        rows.append([f"Особа {i}", "01.01.1980", f"Відділ {i % 2}", f"(04142) 3-08-3{i % 2}",
                     f"vdvs{i % 2}@just.gov.ua"])
    frame, profiles = _setup(rows)
    entities = [{"key": "debtor", "schema": "Person", "keys": ["c0"]},
                {"key": "office", "schema": "PublicBody", "keys": ["c2"]}]
    bindings = [{"column": "c0", "prop": "Person:name", "entity": "debtor"},
                {"column": "c1", "prop": "Person:birthDate", "entity": "debtor"},
                {"column": "c2", "prop": "PublicBody:name", "entity": "office"},
                {"column": "c3", "prop": "PublicBody:phone", "entity": "office"},
                {"column": "c4", "prop": "PublicBody:email", "entity": "office"}]
    assert _effective_subject("Debt", entities, bindings, CAT, profiles) == "Person"
    # Without profiles, use the binding count.
    assert _effective_subject("Debt", entities, bindings, CAT) == "PublicBody"


def test_key_identification_reads_the_same_from_profiles_and_from_the_frame():
    """Validation and reporting must identify the same row entity."""
    from ftmap.plan.keys import key_identification
    rows = [["name", "code"]] + [[f"Особа {i}", "12345678" if i % 10 == 0 else ""]
                                 for i in range(40)]
    frame, profiles = _setup(rows)
    for keys in (["c0"], ["c1"], ["c0", "c1"], []):
        e = {"key": "x", "schema": "Person", "keys": keys}
        assert abs(key_identification(e, profiles) - key_identification(e, frame=frame)) < 1e-9
    assert key_identification({"keys": ["c0"]}, profiles) > key_identification({"keys": ["c1"]}, profiles)


def test_an_empty_declared_thing_is_revived_only_by_two_spelled_fields():
    frame, profiles = _setup([
        ["Опис", "Процедура", "Назва закупівлі", "Учасник"],
        ["Лот 1", "відкриті торги", "Папір офісний", "ТОВ «Ромашка»"],
        ["Лот 2", "переговорна", "Тонер", "ТОВ «Бузок»"],
        ["Лот 3", "відкриті торги", "Стільці", "ПП «Дуб»"],
    ])
    v = validate(_plan([
        {"column": "c3", "prop": "LegalEntity:name", "entity": "supplier", "why": "x"},
    ], entities=[{"key": "contract", "schema": "Contract", "keys": ["c0"]},
                 {"key": "supplier", "schema": "LegalEntity", "keys": ["c3"]}],
        subject="Contract"), profiles, CAT, CFG, frame)
    assert {e["key"] for e in v.entities} == {"contract", "supplier"}
    assert {(b["column"], b["prop"]) for b in v.bindings if b["entity"] == "contract"} == {
        ("c1", "Contract:procedure"), ("c2", "Contract:name")}
    frame, profiles = _setup([
        ["VIN", "Назва", "MODEL"],
        ["Y6DA69700A0000199", "ЗАЗ", "SENS"],
        ["XW8ZZZ61ZDG000123", "SKODA", "OCTAVIA"],
    ])
    v = validate(_plan([
        {"column": "c2", "prop": "Vehicle:model", "entity": "vehicle", "why": "x"},
    ], entities=[{"key": "vehicle", "schema": "Vehicle", "keys": ["c0"]},
                 {"key": "org", "schema": "Organization", "keys": ["c0"]}],
        subject="Vehicle"), profiles, CAT, CFG, frame)
    assert {e["key"] for e in v.entities} == {"vehicle"}


def test_an_organisation_keyed_on_a_column_of_words_survives_with_that_column_as_its_name():
    frame, profiles = _setup([["ФИО", "Подразделение"],
                              ["Коваленко Іван", "1 відділ"],
                              ["Шевченко Ольга", "2 відділ"],
                              ["Бондаренко Ігор", "1 відділ"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "unmapped", "entity": "none", "why": "no candidate"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "branch", "schema": "Organization", "keys": ["c1"]}],
        edges=[{"key": "e", "schema": "Employment", "source": "person",
                "target": "branch"}],
    ), profiles, CAT, CFG, frame)
    assert {e["key"] for e in v.entities} == {"person", "branch"}
    named = [b for b in v.bindings if b["column"] == "c1"]
    assert named and named[0]["prop"] == "Organization:name" \
        and named[0]["entity"] == "branch"
    assert [e["key"] for e in v.edges] == ["e"]
    d = [d for d in v.decisions if d.column == "c1" and d.verdict == "accepted"][0]
    assert d.decided_by == "rule" and "named from its key" in d.reason


def test_a_person_s_name_bound_to_the_relation_s_names_mentioned_is_the_person_s_name():
    frame, profiles = _setup([["ПІБ", "Посада"],
                              ["Коваленко Іван", "стрілець"],
                              ["Шевченко Ольга", "директор"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Occupancy:namesMentioned", "entity": "held", "why": "x"},
         {"column": "c1", "prop": "Position:name", "entity": "post", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "post", "schema": "Position", "keys": ["c1"]}],
        edges=[{"key": "held", "schema": "Occupancy", "source": "person", "target": "post"}],
    ), profiles, CAT, CFG, frame)
    by = {(b["column"], b["entity"]): b["prop"] for b in v.bindings}
    assert by[("c0", "person")] == "Person:name"
    assert ("c0", "held") not in by
    assert [e["key"] for e in v.edges] == ["held"]
    assert any(d.verdict == "rejected" and "never to the link" in d.reason
               and d.prop == "Occupancy:namesMentioned" for d in v.decisions)


def test_a_thing_a_late_override_empties_is_dropped_with_what_pointed_at_it():
    """An override can remove the last property from a previously valid object."""
    rows = [["Имя", "Абоненты"]]
    for i in range(10):
        rows.append([f"Особа {i}", f"Mobile-: +38050123456{i}"])
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "Note:phoneMentioned", "entity": "note", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "note", "schema": "Note", "keys": ["c0", "c1"]}],
    ), profiles, CAT, CFG, frame)
    assert [e["key"] for e in v.entities] == ["person"]
    assert {(b["column"], b["entity"], b["prop"]) for b in v.bindings} == {
        ("c0", "person", "Person:name"), ("c1", "person", "Person:phone")}
    assert sum(1 for d in v.decisions if d.entity == "note"
               and "no column is bound" in d.reason) == 1


def test_a_birth_date_bound_to_the_occupancy_is_the_person_s():
    frame, profiles = _setup([["ПІБ", "Дата народження", "Посада"],
                              ["Коваленко Іван", "17.09.1980", "стрілець"],
                              ["Шевченко Ольга", "01.02.1990", "директор"]])
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "Occupancy:date", "entity": "held", "why": "x"},
         {"column": "c2", "prop": "Position:name", "entity": "post", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "post", "schema": "Position", "keys": ["c2"]}],
        edges=[{"key": "held", "schema": "Occupancy", "source": "person", "target": "post"}],
    ), profiles, CAT, CFG, frame)
    by = {(b["column"], b["entity"]): b["prop"] for b in v.bindings}
    assert by[("c1", "person")] == "Person:birthDate" and ("c1", "held") not in by
    assert [e["key"] for e in v.edges] == ["held"]


def test_a_row_entity_whose_key_is_too_sparse_is_keyed_on_the_name_that_fills_the_rows():
    rows = [["ФИО", "Личный номер"]]
    for i in range(10):
        rows.append([f"Особа {i}", f"АБ-12345{i}" if i < 7 else None])
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "Person:idNumber", "entity": "person", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c1"]}],
    ), profiles, CAT, CFG, frame)
    assert [e["keys"] for e in v.entities] == [["c0"]]
    d = [d for d in v.decisions if d.column == "c0" and d.verdict == "accepted"
         and "too sparse" in d.reason]
    assert d


def test_a_redaction_constant_in_the_key_column_is_no_key():
    from ftmap.plan.validate import _values_under_modal_key
    rows = [["Код", "Назва"]] + [["**********", f"ТОВ Фірма {i}"] for i in range(8)] \
        + [["12345678", "ТОВ Альфа"], ["12345678", "ТОВ Альфа"]]
    frame, _profiles = _setup(rows)
    entity = {"key": "org", "schema": "LegalEntity", "keys": ["c0"]}
    assert _values_under_modal_key(frame, "c1", entity) == 1.0


def test_a_thing_the_sheet_holds_one_of_is_not_each_row_s():
    """An object shared by the whole table need not belong to every row’s contact."""
    rows = [["Name", "Account", "Service"]]
    for i in range(6):
        rows.append([f"Особа {i}", "1234567890", "Telegram"])
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c2", "prop": "UserAccount:service", "entity": "acct", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c0"]},
                  {"key": "acct", "schema": "UserAccount", "keys": ["c1"]}],
    ), profiles, CAT, CFG, frame)
    assert not any(a["prop"] == "UserAccount:owner" for a in v.attachments)
    assert any("one thing is not each row's" in d.reason for d in v.decisions)


def test_the_key_floor_counts_records_not_the_section_rows_a_layout_keeps():
    """Compute key coverage over actual records only."""
    from ftmap.plan.validate import _record_fill
    rows = [["№", "ПІБ", "Посада", "Телефон"]]
    for section in ("1 офіс", "2 офіс"):
        rows.append([section, None, None, None])           # a section row: sparse
        for i in range(5):
            rows.append([str(i + 1), f"Особа {section[0]}{i}", "фахівець", f"+38050123456{i}"])
    frame, profiles = _setup(rows)
    name = [p for p in profiles if p.id == "c1"][0]
    from ftmap.io.frame import column_values
    assert name.fill_rate < 0.9
    assert _record_fill(frame, column_values(frame, "c1"), name) == 1.0
    v = validate(_plan(
        [{"column": "c1", "prop": "Person:name", "entity": "person", "why": "x"}],
        entities=[{"key": "person", "schema": "Person", "keys": ["c1"]}],
    ), profiles, CAT, CFG, frame)
    assert v.entities[0]["keys"] == ["c1"]


def test_the_sheet_s_machinery_and_a_header_written_twice_are_refused():
    rows = [["Ф.И.О.", "Посада в офісі", "впр ключ", "посада в офісі"]]
    for i in range(6):
        rows.append([f"Особа {i}", "інженер" if i % 2 else "директор", f"Особа {i}",
                     "інженер" if i % 2 else "директор"])
    frame, profiles = _setup(rows)
    v = validate(_plan(
        [{"column": "c0", "prop": "Person:name", "entity": "person", "why": "x"},
         {"column": "c1", "prop": "Person:position", "entity": "person", "why": "x"},
         {"column": "c2", "prop": "Person:alias", "entity": "person", "why": "x"},
         {"column": "c3", "prop": "Person:summary", "entity": "person", "why": "x"}],
    ), profiles, CAT, CFG, frame)
    assert {b["column"] for b in v.bindings} == {"c0", "c1"}
    assert any(d.column == "c2" and d.verdict == "rejected" and "machinery" in d.reason
               for d in v.decisions)
    assert any(d.column == "c3" and d.verdict == "rejected" and "working copy" in d.reason
               for d in v.decisions)
