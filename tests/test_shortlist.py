from ftmap.config import Config
from ftmap.profile.columns import ColumnProfile
from ftmap.vocab.catalogue import Catalogue
from ftmap.vocab.shortlist import load_lexicon, shortlist

CFG = Config.load(None)
CAT = Catalogue.load()


def _p(header, detectors=None, shapes=None, samples=None, label=None):
    return ColumnProfile(
        id="c0", index=0, header=header, label=label, count=10, filled=10,
        fill_rate=1.0, distinct=10, distinct_ratio=1.0, min_len=3, max_len=30,
        shapes=shapes or [], detectors=detectors or {}, samples=samples or [],
    )


def test_lexicon_entries_all_resolve_in_the_ontology():
    """Invalid vocabulary entries silently remove otherwise valid candidates."""
    for qname in load_lexicon():
        if qname.startswith("_"):
            continue  # vocabulary metadata
        assert CAT.prop(qname) is not None, qname


def test_lexicon_keys_are_all_properties_a_column_could_satisfy():
    for qname in load_lexicon():
        if qname.startswith("_"):
            continue
        assert not CAT.is_entity_reference(qname), qname
    lex = load_lexicon()
    assert "фракція" in lex["Organization:name"]
    assert "займана посада" in lex["Position:name"]


def test_retrieval_never_offers_a_property_only_a_reference_can_satisfy():
    """Only literal properties can accept a cell value."""
    got = shortlist(_p("Адреса"), CAT, CFG, schemas=["Person", "Organization"])
    assert got, "the column retrieved nothing at all"
    assert [q for q in got if CAT.prop(q).type_name == "entity"] == []
    # An inherited property occupies one position across schema spellings.
    assert [q for q in got if q.split(":", 1)[1] == "address"]


def test_ukrainian_header_retrieves_the_right_property():
    got = shortlist(_p("Дата народження", {"date": 1.0}), CAT, CFG, subject="Person")
    assert "Person:birthDate" in got


def test_detector_evidence_pulls_in_type_compatible_candidates():
    got = shortlist(_p("Дані", {"phone_ua": 0.95}), CAT, CFG, subject="Person")
    assert any(CAT.prop(q).type_name == "phone" for q in got)


def test_neighbours_are_derived_from_the_ontology_not_hand_listed():
    from ftmap.vocab.shortlist import neighbours

    person = neighbours(CAT, "Person")
    for expected in ("Person", "Membership", "Organization", "Address", "Occupancy"):
        assert expected in person, expected
    # It narrows: a Person row is not about a vessel.
    assert "Vessel" not in person
    assert len(person) < len(CAT.concrete_schemata())
    assert "Vessel" in neighbours(CAT, "Vessel")
    assert len(neighbours(CAT, "Vessel")) < len(person)


def test_a_person_subject_can_still_reach_another_entity_s_properties():
    """A person row can also describe a political party."""
    from ftmap.vocab.shortlist import _scope

    assert "Organization:name" in set(_scope(CAT, "Person"))

    got = shortlist(_p("фракція", samples=["Слуга народу", "Голос"]),
                    CAT, CFG, subject="Person")
    assert any(q.split(":", 1)[1] == "name"
               and CAT.is_descendant(q.split(":", 1)[0], "Organization")
               for q in got), got


def test_shortlist_is_bounded_and_deterministic():
    a = shortlist(_p("ПІБ"), CAT, CFG, subject="Person")
    b = shortlist(_p("ПІБ"), CAT, CFG, subject="Person")
    assert a == b
    assert len(a) <= CFG.shortlist_size


def test_schemas_param_scopes_to_exactly_those_schemas_not_the_neighbourhood():
    """Scope retrieval to the declared schemas when supplied."""
    from ftmap.vocab.shortlist import _scope

    assert "Organization:name" in set(_scope(CAT, "Person"))
    assert "Organization:name" not in set(_scope(CAT, None, schemas=["Person"]))
    assert "Person:name" in set(_scope(CAT, None, schemas=["Person"]))


def test_schemas_param_retrieves_candidates_for_a_declared_schema():
    got = shortlist(_p("Дата народження", {"date": 1.0}), CAT, CFG, schemas=["Person"])
    assert "Person:birthDate" in got


def test_schemas_param_covers_every_schema_it_is_given():
    got = shortlist(_p("фракція", samples=["Слуга народу", "Голос"]),
                    CAT, CFG, schemas=["Person", "Organization"])
    assert any(q.split(":", 1)[1] == "name"
               and CAT.is_descendant(q.split(":", 1)[0], "Organization")
               for q in got), got


def test_schemas_param_still_unions_with_the_unrestricted_ranking():
    """Keep candidates supported by the fallback policy."""
    got = shortlist(_p("Телефон", {"phone_ua": 0.95}), CAT, CFG, schemas=["Vessel"])
    assert any(CAT.prop(q).type_name == "phone" for q in got)


def test_schemas_param_is_bounded_and_deterministic():
    a = shortlist(_p("ПІБ"), CAT, CFG, schemas=["Person"])
    b = shortlist(_p("ПІБ"), CAT, CFG, schemas=["Person"])
    assert a == b
    assert len(a) <= CFG.shortlist_size


def test_one_property_does_not_take_twelve_of_the_twenty_four_slots():
    """Multiple inherited spellings must share one shortlist position."""
    profile = _p(header="email", detectors={"email": 1.0},
                 samples=["ivan@example.com", "olha@example.com"])
    out = shortlist(profile, CAT, CFG, subject="Person")
    names = [q.split(":", 1)[1] for q in out]
    assert len(names) == len(set(names)), f"a name is repeated: {out}"


def test_a_schema_declared_twice_does_not_halve_the_candidate_list():
    """Two participants of the same schema share a property list."""
    p = _p("Модель судна")
    once = shortlist(p, CAT, CFG, schemas=["Vessel", "Person", "LegalEntity"])
    thrice = shortlist(p, CAT, CFG,
                       schemas=["Vessel", "Person", "LegalEntity",
                                "Person", "Person"])
    assert once == thrice


def test_retrieval_reads_the_spellings_the_label_catalogue_already_carries():
    """Check that retrieval uses the packaged lexical resources."""
    lex = load_lexicon()
    assert "вулиця" in lex.get("Address:street", [])
    assert "тривалість дзвінка" in lex.get("Call:duration", [])
    assert lex.get("LegalEntity:country")

    got = shortlist(_p("вулиця"), CAT, CFG, schemas=["Address"])
    assert "Address:street" in got


def test_an_inherited_spelling_reaches_the_schema_that_carries_the_property():
    """An inherited spelling should reach a compatible descendant."""
    from ftmap.vocab.shortlist import shortlist_scored

    scoped = shortlist_scored(_p("назва закупівлі"), CAT, CFG, schemas=["Contract"])
    assert scoped and scoped[0][0] == "Contract:name", scoped[:3]
    assert scoped[0][1] >= 1.0


def test_a_spelling_under_one_root_does_not_reach_an_unrelated_root():
    """Identical property names can have different meanings on unrelated schemas."""
    from ftmap.vocab.shortlist import resolved_spellings

    lex = {"Person:title": ["звання"], "Thing:publisher": ["джерело"],
           "Interval:publisher": ["джерело"]}
    assert resolved_spellings(lex, CAT, "Document:title") == []
    assert resolved_spellings(lex, CAT, "Person:title") == ["звання"]
    assert resolved_spellings(lex, CAT, "Company:publisher") == ["джерело"]
    assert resolved_spellings(lex, CAT, "Sanction:publisher") == ["джерело"]


def test_a_character_level_near_miss_is_not_a_candidate():
    """A weak spelling match must not earn a lexical bonus."""
    got = shortlist(_p("Опис"), CAT, CFG, schemas=["LegalEntity"])
    assert "LegalEntity:taxNumber" not in got
    # The real match is untouched: the header IS a spelling of description.
    assert any(q.endswith(":description") for q in got), got


def test_the_prime_and_the_modifier_letter_fold_to_an_apostrophe():
    from ftmap.vocab.shortlist import _fold

    assert _fold("Прізвище Ім′я По-батькові") == _fold("прізвище ім'я по-батькові")
    assert _fold("Імʼя") == _fold("Ім'я")


def test_snake_case_is_a_word_separator():
    from ftmap.vocab.shortlist import _fold

    assert _fold("country_codes") == "country codes"
    assert _fold("valid_until") == _fold("Valid Until")
    got = shortlist(_p("country_codes", {"country": 1.0}), CAT, CFG,
                    schemas=["Address"])
    assert got and got[0] == "Address:country", got


def test_an_organisation_column_with_a_mute_header_still_reaches_name():
    """Organisation names can provide evidence when the header gives none."""
    from ftmap.profile.columns import profile_frame
    from ftmap.io.layout import build_frame
    from ftmap.io.tabular import Grid

    rows = [["З ким укладено договір"], ['ТОВ "РОМАШКА"'], ["ПрАТ «Київстар»"],
            ['ДП "УКРВОДШЛЯХ"'], ["Wind Rose LLC"]]
    frame = build_frame(Grid(rows=rows, sheet="s", merges=[]), "/x.csv",
                        "0" * 64, "sid/s", CFG)
    profile = profile_frame(frame, CFG)[0]
    assert profile.detectors.get("legal_name", 0) >= 0.5
    got = shortlist(profile, CAT, CFG, schemas=["LegalEntity"])
    assert any(q.split(":", 1)[1] == "name" for q in got), got


def test_camel_case_is_a_word_boundary_on_the_header_side_only():
    from ftmap.vocab.shortlist import _fold, _fold_header
    assert _fold_header("employmentCity") == "employment city"
    assert _fold_header("qualCertIssueDate") == "qual cert issue date"
    assert _fold_header("КодЄДРПОУ") == "кодєдрпоу"
    assert _fold_header("sourceID") == "sourceid" and _fold_header("ibcRUC") == "ibcruc"
    assert _fold_header("IMO") == "imo" and _fold_header("ПІБ") == "піб"
    assert _fold_header("node_id") == "node id"
    assert _fold("retrievedAt") == "retrievedat"
