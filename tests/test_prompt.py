from ftmap.config import Config
from ftmap.io.layout import build_frame
from ftmap.io.tabular import Grid
from ftmap.plan.prompt import (BINDING_MARKER, BINDING_SYSTEM, EDGE_MARKER,
                               kind_columns, split_prompt, SPLIT_MARKER,
                               REPAIR_MARKER, STRUCTURE_MARKER, STRUCTURE_SYSTEM,
                               binding_prompt, edge_prompt, repair_prompt,
                               structure_prompt)
from ftmap.profile.columns import profile_frame
from ftmap.vocab.catalogue import Catalogue

CFG = Config.load(None)
CAT = Catalogue.load()

ROWS = [["ПІБ", "Дата народження", "Фракція"],
        ["Коваленко Іван Петрович", "17.09.1980", "Слуга народу"]]


def _fp():
    f = build_frame(Grid(rows=ROWS, sheet="s", merges=[]), "/x.csv", "0" * 64, "sid/s", CFG)
    return f, profile_frame(f, CFG)


def test_instructions_are_english_and_forbid_translation():
    assert "translate" in STRUCTURE_SYSTEM.lower()
    assert "translate" in BINDING_SYSTEM.lower()
    for word in ("Ukrainian", "Russian"):
        assert word in BINDING_SYSTEM


def test_structure_prompt_carries_headers_verbatim():
    frame, profiles = _fp()
    text = structure_prompt(frame, profiles)
    assert "Дата народження" in text
    assert "c1" in text
    assert "rows: 1" in text


def test_binding_prompt_shows_samples_and_candidates():
    """Each option must identify the participant that owns the property."""
    frame, profiles = _fp()
    declared = {"person": "Person", "party": "Organization"}
    pairs = {"c0": ["person|Person:name"], "c1": ["person|Person:birthDate"],
            "c2": ["party|Organization:name"]}
    entities = [{"key": "person", "schema": "Person", "keys": ["c0"]},
                {"key": "party", "schema": "Organization", "keys": []}]
    text = binding_prompt(profiles, pairs, "Person", declared, CAT,
                          entities=entities)
    assert "Коваленко Іван Петрович" in text
    assert "person (Person), identified by c0 (ПІБ)" in text
    assert "person (Person)" in text
    assert "Person:birthDate (Birth date)" in text
    assert "party (Organization)" in text
    assert "Organization:name" in text


def test_repair_prompt_names_the_rejected_values():
    text = repair_prompt([
        {"column": "c1", "prop": "Person:birthDate", "reason": "date validator",
         "rejected": ["не вказано", "-"]},
    ])
    assert "c1" in text and "не вказано" in text and "Person:birthDate" in text


def test_each_prompt_carries_its_own_marker_and_no_others():
    """Scripted clients use the marker to distinguish stages."""
    frame, profiles = _fp()
    structure = {"subject": "Person",
                 "entities": [{"key": "person", "schema": "Person", "keys": ["c0"]}],
                 "edges": []}
    declared = {"person": "Person"}
    pairs = {"c0": ["person|Person:name"], "c1": ["person|Person:birthDate"]}
    kind_frame = _kind_frame()
    kind_profiles = [p for p in profile_frame(kind_frame, CFG) if p.filled > 0]

    by_marker = {
        STRUCTURE_MARKER: structure_prompt(frame, profiles),
        SPLIT_MARKER: split_prompt(
            [{"key": "person", "schema": "Person", "keys": ["c0"]},
             {"key": "org", "schema": "Organization", "keys": ["c0"]}],
            kind_profiles, kind_columns(kind_frame, kind_profiles, CFG)),
        EDGE_MARKER: edge_prompt(structure["entities"], profiles),
        BINDING_MARKER: binding_prompt(profiles, pairs, "Person", declared, CAT,
                                       entities=structure["entities"]),
        REPAIR_MARKER: repair_prompt([
            {"column": "c0", "prop": "Person:name", "reason": "x", "rejected": ["a"]},
        ]),
    }
    for marker, text in by_marker.items():
        assert marker in text
        for other in by_marker:
            if other != marker:
                assert other not in text, (marker, other)


def test_the_structure_call_is_shown_the_values_it_decides_from():
    """The structure prompt needs evidence about what a row represents."""
    from ftmap.io.layout import build_frame
    from ftmap.io.tabular import Grid
    from ftmap.plan.prompt import structure_prompt
    from ftmap.profile.columns import profile_frame

    frame = build_frame(Grid(rows=[["name", "countries"],
                                   ["Коваленко Іван Петрович", "Ukraine"],
                                   ["Шевченко Ольга Миколаївна", "Cyprus"]],
                             sheet="s", merges=[]),
                        "/x.csv", "0" * 64, "sid/s", CFG)
    text = structure_prompt(frame, profile_frame(frame, CFG))
    assert "Коваленко Іван Петрович" in text, "a name is what makes this a Person"
    assert "values:" in text
    # Include the header alongside the examples.
    assert "c0: name" in text and "filled" in text


def test_the_binding_prompt_says_what_the_properties_mean():
    """Include descriptions that distinguish otherwise similar properties."""
    from ftmap.plan.prompt import binding_prompt
    from ftmap.plan.response_schema import valid_pairs
    from ftmap.vocab.catalogue import Catalogue
    from ftmap.io.layout import build_frame
    from ftmap.io.tabular import Grid
    from ftmap.profile.columns import profile_frame

    cat = Catalogue.load()
    frame = build_frame(Grid(rows=[["id"], ["7"]], sheet="s", merges=[]),
                        "/x.csv", "0" * 64, "sid/s", CFG)
    profs = profile_frame(frame, CFG)
    declared = {"p": "Person", "o": "Organization"}
    pairs = {profs[0].id: valid_pairs(["Person:idNumber", "Organization:name"],
                                      declared, cat)}
    text = binding_prompt(profs, pairs, "Person", declared, cat,
                          entities=[{"key": "p", "schema": "Person",
                                     "keys": [profs[0].id]},
                                    {"key": "o", "schema": "Organization",
                                     "keys": []}])
    assert "what these properties mean" in text
    assert "national ID cards" in text
    # Deduplicated: one line per qname however many candidates offer it.
    assert text.count("Person:idNumber:") == 1


def test_a_property_whose_description_repeats_its_label_is_not_listed():
    from ftmap.plan.prompt import binding_prompt
    from ftmap.vocab.catalogue import Catalogue
    from ftmap.io.layout import build_frame
    from ftmap.io.tabular import Grid
    from ftmap.profile.columns import profile_frame

    cat = Catalogue.load()
    frame = build_frame(Grid(rows=[["x"], ["1"]], sheet="s", merges=[]),
                        "/x.csv", "0" * 64, "sid/s", CFG)
    profs = profile_frame(frame, CFG)
    # Vehicle:registrationNumber carries no description at all.
    assert not (cat.prop("Vehicle:registrationNumber").description or "").strip()
    pairs = {profs[0].id: ["v|Vehicle:registrationNumber"]}
    text = binding_prompt(profs, pairs, "Vehicle", {"v": "Vehicle"}, cat,
                          entities=[{"key": "v", "schema": "Vehicle",
                                     "keys": [profs[0].id]}])
    assert "Vehicle:registrationNumber:" not in text


def test_the_structure_system_prompt_says_what_generalising_costs():
    """Distinguish a specific schema from a defensible general one."""
    from ftmap.plan.prompt import STRUCTURE_SYSTEM
    from ftmap.vocab.catalogue import Catalogue

    cat = Catalogue.load()
    assert cat.is_descendant("Company", "Asset")
    assert not cat.is_descendant("Organization", "Asset")
    assert "most specific schema" in STRUCTURE_SYSTEM
    assert "LegalEntity" in STRUCTURE_SYSTEM


def test_structure_system_asks_for_things_as_well_as_parties():
    from ftmap.plan.prompt import STRUCTURE_SYSTEM

    assert "NOT EVERYTHING A ROW DESCRIBES IS A PARTY" in STRUCTURE_SYSTEM
    for word in ("contract", "licence", "certificate", "court", "debt"):
        assert word in STRUCTURE_SYSTEM.lower(), word


def test_edge_system_does_not_discourage_answering():
    from ftmap.plan.prompt import EDGE_SYSTEM

    for phrase in ("only where", "valid answer", "rather than leave it out"):
        assert phrase not in EDGE_SYSTEM, phrase


def test_the_edge_menu_does_not_annotate_the_roles():
    """Giving the roles away in the menu would predetermine the direction."""
    frame, profiles = _fp()
    entities = [{"key": "person", "schema": "Person", "keys": ["c0"]},
                {"key": "party", "schema": "Organization", "keys": ["c2"]}]
    text = edge_prompt(entities, profiles, ["Membership|person|party"])
    assert "Membership|person|party" in text
    assert " is the " not in text


ROW_KIND = [["name", "schema", "note"],
            ["Коваленко Іван Петрович", "Person", "a"],
            ["ТОВ Ромашка", "Organization", "b"],
            ["Шевченко Ольга Іванівна", "Person", "c"],
            ["1CF46Rfbp97absrs7zb7dFfZS6qBXUm9EP", "CryptoWallet", "d"]]


def _kind_frame():
    return build_frame(Grid(rows=ROW_KIND, sheet="s", merges=[]),
                       "/x.csv", "0" * 64, "sid/s", CFG)


def test_the_split_prompt_names_the_columns_that_say_what_a_row_is():
    frame = _kind_frame()
    profiles = [p for p in profile_frame(frame, CFG) if p.filled > 0]
    entities = [{"key": "person", "schema": "Person", "keys": ["c0"]},
                {"key": "org", "schema": "Organization", "keys": ["c0"]}]
    text = split_prompt(entities, profiles, kind_columns(frame, profiles, CFG))
    assert "c1 (schema)" in text
    assert "Person (2)" in text and "CryptoWallet (1)" in text
    # The unique column is not a kind column: it selects one row per value.
    assert "c0 (name)" not in text.split("what KIND")[1]
    assert "what KIND" not in structure_prompt(frame, profiles)


def test_a_column_with_a_value_per_row_is_not_offered_as_a_kind():
    frame = _kind_frame()
    profiles = [p for p in profile_frame(frame, CFG) if p.filled > 0]
    assert [c.column for c in kind_columns(frame, profiles, CFG)] == ["c1"]


def test_the_binding_roster_says_which_column_identifies_each_entity():
    """The roster distinguishes participants that share a schema."""
    frame, profiles = _fp()
    declared = {"person": "Person", "party": "Organization"}
    entities = [{"key": "person", "schema": "Person", "keys": ["c0"]},
                {"key": "party", "schema": "Organization", "keys": ["c2"]}]
    pairs = {"c0": ["person|Person:name"], "c1": ["person|Person:birthDate"],
             "c2": ["party|Organization:name"]}
    text = binding_prompt(profiles, pairs, "Person", declared, CAT,
                          entities=entities)
    assert "person (Person), identified by c0 (ПІБ)" in text
    assert "party (Organization), identified by c2" in text


def test_a_keyless_entity_is_named_by_the_column_it_came_from():
    """Describe a keyless participant through its columns."""
    frame, profiles = _fp()
    declared = {"c1": "Person"}
    entities = [{"key": "c1", "schema": "Person", "keys": []}]
    text = binding_prompt(profiles, {"c0": ["c1|Person:name"]}, "Person",
                          declared, CAT, entities=entities)
    assert "no key column; named after c1 (Дата народження)" in text


def test_the_roster_sees_key_columns_outside_the_chunk():
    """A binding batch can omit key columns needed to identify the participant."""
    frame, profiles = _fp()
    chunk = [p for p in profiles if p.id != "c0"]
    entities = [{"key": "person", "schema": "Person", "keys": ["c0"]}]
    text = binding_prompt(chunk, {"c1": ["person|Person:birthDate"]}, "Person",
                          {"person": "Person"}, CAT, entities=entities,
                          all_profiles=profiles)
    assert "person (Person), identified by c0 (ПІБ)" in text
    assert "no key column" not in text


def test_the_structure_call_is_told_what_the_schemata_mean():
    """Explain the concrete schemas available under the grammar."""
    from ftmap.vocab.catalogue import Catalogue

    cat = Catalogue.load()
    frame = build_frame(Grid(rows=[["ПІБ"], ["Коваленко Іван"]], sheet="s",
                             merges=[]), "/x.csv", "0" * 64, "sid/s", CFG)
    profiles = profile_frame(frame, CFG)
    text = structure_prompt(frame, profiles, cat)
    assert "what these schemata mean, in the ontology's own words:" in text
    assert "  Company: Company — A corporation, usually for profit." in text
    assert "  TaxRoll: Tax roll" in text
    for name in cat.concrete_schemata():
        assert f"  {name}: " in text, name
    assert text.rstrip().endswith("asked for separately.")
    assert "what these schemata mean" not in structure_prompt(frame, profiles)


def test_the_organisation_name_detector_is_not_shown_to_the_model():
    from dataclasses import replace
    frame, profiles = _fp()
    p = replace(profiles[0], detectors={"org_name": 0.9, "legal_name": 0.4})
    text = binding_prompt([p, *profiles[1:]], {"c0": ["person|Person:name"]}, "Person",
                          {"person": "Person"}, CAT,
                          entities=[{"key": "person", "schema": "Person", "keys": ["c0"]}])
    assert "org_name" not in text and "legal_name 40%" in text
