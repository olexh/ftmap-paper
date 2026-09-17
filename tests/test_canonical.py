from ftmap.normalize.canonical import (acceptance, canonicalize, is_sentinel,
                                       column_evidence)


def test_ukrainian_and_russian_written_dates():
    assert canonicalize("17.09.1980", "date").value == "1980-09-17"
    assert canonicalize("1980-09-17", "date").value == "1980-09-17"
    assert canonicalize("17/09/1980", "date").value == "1980-09-17"
    # An isolated year needs supporting column evidence.
    assert canonicalize("1980", "date", column_evidence(["1980"])).value == "1980"
    r = canonicalize("не вказано", "date")
    assert r.ok is False and "date" in r.reason


def test_two_digit_years_use_a_stated_century_rule():
    assert canonicalize("17.09.80", "date").value == "1980-09-17"
    assert canonicalize("17.09.05", "date").value == "2005-09-17"


def test_the_century_pivot_never_touches_a_four_digit_year():
    """Use the number of written digits so 0000 cannot become 2000."""
    r = canonicalize("0000-01-01", "date")
    assert r.ok is False
    # Apply the century pivot only to two digits.
    assert canonicalize("0099-01-01", "date").value == "0099-01-01"


def test_iso_8601_datetimes_canonicalize_and_keep_their_clock():
    assert canonicalize("2026-08-19T05:41:01", "date").value == "2026-08-19T05:41:01"
    assert canonicalize("2026-08-19T05:41:01Z", "date").value == "2026-08-19T05:41:01"
    assert canonicalize("2026-08-19T05:41:01+02:00", "date").value == "2026-08-19T03:41:01"
    # Optional pieces the same exporters vary on.
    assert canonicalize("2026-08-19T05:41", "date").value == "2026-08-19T05:41:00"
    assert canonicalize("2026-08-19T05:41:01.123456Z", "date").value == "2026-08-19T05:41:01"
    # An invalid time must fail validation.
    assert canonicalize("2026-08-19T25:41:01", "date").ok is False
    # ISO datetimes have a fixed month and day order.
    assert canonicalize("2026-19-08T05:41:01", "date").ok is False
    from ftmap.profile.detectors import is_date
    assert is_date("2026-08-19T05:41:01Z") is True


def test_excel_serial_dates_survive():
    """Numeric Excel dates require evidence from the column."""
    serials = ["29481", "29482", "30000", "44927"]
    got = canonicalize("29481", "date", column_evidence(serials))
    assert got.value == "1980-09-17"
    assert acceptance(serials, "date")[0] == 1.0
    # Without column evidence this is a five-digit number.
    assert canonicalize("29481", "date").ok is False


def test_a_bare_number_is_a_date_only_where_the_column_corroborates_it():
    """A five-digit measurement can also be a valid Excel date serial."""
    displacement = ["1956", "2993", "1598", "1248", "1968", "2000", "1390",
                    "3471", "11946", "998"]
    weight = ["1922", "2575", "1505", "1945", "990", "3500", "2100", "1240"]
    years = ["1949", "1956", "2015", "2013", "2026", "1980", "2001"]

    for column in (displacement, weight):
        share, _ = acceptance(column, "date")
        assert share == 0.0, column
        for v in column:
            assert canonicalize(v, "date", column_evidence(column)).ok is False

    assert acceptance(years, "date")[0] == 1.0
    assert canonicalize("1956", "date", column_evidence(years)).value == "1956"


def test_a_column_says_nothing_about_the_written_date_forms():
    """A written date is self-contained even in a mixed column."""
    junk = ["не вказано", "-", "0", "17.09.1980"]
    assert canonicalize("17.09.1980", "date", column_evidence(junk)).value == "1980-09-17"
    assert canonicalize("2026-08-19T05:41:01", "date",
                        column_evidence(junk)).value == "2026-08-19T05:41:01"
    assert canonicalize("17.09.80", "date", column_evidence(junk)).value == "1980-09-17"
    years = ["1949", "2015", "2026"]
    assert canonicalize("2026-19-08T05:41:01", "date", column_evidence(years)).ok is False
    assert canonicalize("0000-01-01", "date", column_evidence(years)).ok is False


def test_the_refusal_of_a_bare_number_says_it_was_the_column():
    r = canonicalize("1956", "date")
    assert r.ok is False and r.canonicalizer == "date"
    assert "column" in r.reason
    assert "column" not in canonicalize("не вказано", "date").reason


def test_column_evidence_scores_every_bare_number_against_one_denominator():
    mixed = ["11946", "12000", "1598", "2993", "998", "450", "1248"]
    assert column_evidence(mixed).numeric_dates is False
    assert canonicalize("11946", "date", column_evidence(mixed)).ok is False
    # A column that really is serials has no such minority to hide.
    assert column_evidence(["11946", "12000", "29481"]).numeric_dates is True


def test_a_column_with_no_bare_numbers_admits_none():
    assert column_evidence([]).numeric_dates is False
    assert column_evidence(["17.09.1980", None, "  "]).numeric_dates is False


def test_a_year_recorded_beside_full_dates_still_canonicalizes():
    """A register may record only a year when the full date is unknown."""
    column = ["17.09.1980", "1975", "01.02.1990", "1982", "1949"]
    share, rejected = acceptance(column, "date")
    assert share == 1.0 and rejected == []


def test_phones_of_both_countries_reach_e164():
    assert canonicalize("0501234567", "phone").value == "+380501234567"
    assert canonicalize("(050) 123-45-67", "phone").value == "+380501234567"
    assert canonicalize("+380501234567", "phone").value == "+380501234567"
    assert canonicalize("79253902086", "phone").value == "+79253902086"
    assert canonicalize("8 925 390 20 86", "phone").value == "+79253902086"
    assert canonicalize("не має", "phone").ok is False


def test_gender_codes_of_this_corpus():
    assert canonicalize("ч", "gender").value == "male"
    assert canonicalize("2", "gender").value == "female"
    assert canonicalize("Іван", "gender").ok is False


def test_names_are_tidied_but_never_transliterated_or_reordered():
    r = canonicalize("  Коваленко   Іван  Петрович ", "name")
    assert r.value == "Коваленко Іван Петрович"


def test_identifiers_lose_separators_and_keep_leading_zeroes():
    assert canonicalize("05480654", "identifier").value == "05480654"
    assert canonicalize("591-903-748.10", "identifier").value == "59190374810"


def test_a_document_number_containing_a_slash_stays_one_value():
    """A slash can be part of a document number."""
    got = canonicalize("12345/67", "identifier")
    assert got.ok is True
    assert got.value == "1234567"


def test_an_identifier_gate_that_accepts_prose_is_not_a_gate():
    """An identifier rule that accepts ordinary prose cannot filter a name column."""
    for prose in ("Громадянин України, народився 25.05.1970",
                  "Баличев", "вул. Центральна",
                  "Одеська регіональна організація"):
        assert canonicalize(prose, "identifier").ok is False, prose
    assert canonicalize("22819278", "identifier").ok is True


def test_a_url_cell_is_split_without_cutting_the_scheme():
    """Preserve URL path separators when splitting a list."""
    got = canonicalize("https://a.example/page, https://b.example/page", "url")
    assert got.ok is True
    assert got.value == "https://a.example/page;https://b.example/page"


def test_country_names_the_registers_print():
    assert canonicalize("Україна", "country").value == "ua"
    assert canonicalize("Росія", "country").value == "ru"
    assert canonicalize("Республіка Білорусь", "country").value == "by"
    assert canonicalize("UA", "country").value == "ua"


def test_the_long_official_form_is_rejected_with_a_reason_not_guessed():
    r = canonicalize("Сполучене Королівство Великої Британії та Північної Ірландії",
                     "country")
    assert r.ok is False
    assert "territory" in r.reason


def test_email_and_url_use_ftm_itself():
    # FollowTheMoney lowercases the domain of an email address.
    assert canonicalize("Ivan@Example.COM", "email").value == "Ivan@example.com"
    assert canonicalize("не пошта", "email").ok is False


def test_acceptance_asks_a_declared_format_of_the_canonical_value():
    """A property can constrain its values more narrowly than the base type."""
    os_ids = ["NK-228jBYSTdUSvbZvsKsiHh6", "NK-23p2d4vMT5sJtQ845GyzJt",
              "NK-24ZomtS59XsEEB94Qcqy7S", "NK-26WkuEefVYLmYk8aTHMC9E"]
    assert acceptance(os_ids, "identifier") == (1.0, [])
    share, rejected = acceptance(os_ids, "identifier", "wikidata")
    assert share == 0.0
    assert rejected == os_ids
    assert acceptance(["Q6319", "Q42", "q7259"], "identifier", "wikidata") == (1.0, [])


def test_a_packed_cell_must_clear_the_format_in_every_part():
    """Apply the format check to each value in a packed cell."""
    assert acceptance(["Q42;Q6319"], "identifier", "wikidata") == (1.0, [])
    share, rejected = acceptance(["Q42;NK228jBYSTdUSvbZvsKsiHh6"],
                                 "identifier", "wikidata")
    assert share == 0.0
    assert rejected == ["Q42;NK228jBYSTdUSvbZvsKsiHh6"]


def test_a_format_followthemoney_does_not_know_refuses_nothing():
    assert acceptance(["12345", "АА-77"], "identifier", "no-such-format") == (1.0, [])


def test_acceptance_reports_the_share_and_the_rejects():
    share, rejected = acceptance(["17.09.1980", "01.02.1990", "12 січня", "-"],
                                 "date")
    assert share == 2 / 3
    assert set(rejected) == {"12 січня"}


def test_a_placeholder_is_not_a_value_that_failed():
    """Exclude known placeholders when measuring the acceptance rate."""
    share, rejected = acceptance(["17.09.1980", "-", "не вказано"], "date")
    assert share == 1.0 and rejected == []


def test_one_cell_holding_two_phone_numbers():
    for raw in ("380486852018, 380486864319", "380486852018 380486864319",
                "380486852018;380486864319"):
        got = canonicalize(raw, "phone")
        assert got.ok is True, raw
        assert got.value == "+380486852018;+380486864319"
        assert got.canonicalizer == "phonex2"


def test_splitting_is_refused_when_a_part_is_not_a_value_of_that_type():
    """The guard that makes splitting on a bare space safe."""
    got = canonicalize("Коваленко Іван", "phone")
    assert got.ok is False
    assert canonicalize("0501234567 не телефон", "phone").ok is False


def test_free_text_is_never_split():
    """Splitting a note on a comma would be vandalism."""
    got = canonicalize("Має вищу освіту, працює у раді", "text")
    assert got.ok is True
    assert got.value == "Має вищу освіту, працює у раді"


def test_a_middle_component_over_twelve_cannot_be_a_month():
    """The middle field cannot be a month if it exceeds twelve."""
    assert canonicalize("1978-28-07", "date").value == "1978-07-28"
    assert canonicalize("1988-30-12", "date").value == "1988-12-30"
    # Genuinely ambiguous: nothing in one value can settle it, so Y-M-D stands.
    assert canonicalize("1960-07-09", "date").value == "1960-07-09"


def test_multivalue_splitting_also_reaches_ftm_backed_types():
    got = canonicalize("Ivan@Example.com, Petro@Example.com", "email")
    assert got.ok is True
    assert got.value == "Ivan@example.com;Petro@example.com"
    assert got.canonicalizer == "emailx2"
    assert canonicalize("Ivan@Example.com не має", "email").ok is False


def test_a_jurisdiction_is_added_as_data_not_as_a_branch():
    """New jurisdictions can supply locale-specific rules."""
    from ftmap.normalize import canonical

    assert canonicalize("+491701234567", "phone").ok is False
    original = canonical.PHONE_RULES
    canonical.PHONE_RULES = original + (
        {"name": "de", "cc": "49", "nsn": 10, "trunk": "0", "nsn_prefixes": ()},
    )
    try:
        assert canonicalize("+491701234567", "phone").value == "+491701234567"
    finally:
        canonical.PHONE_RULES = original


def test_a_caller_can_register_its_own_canonicalizer():
    from ftmap.normalize.canonical import CanonResult, canonicalize, register

    original = dict(__import__("ftmap.normalize.canonical", fromlist=["x"]).CANONICALIZERS)
    register("checksum", lambda v: CanonResult(True, v.upper(), None, "shouty"))
    try:
        got = canonicalize("abc", "checksum")
        assert got.value == "ABC" and got.canonicalizer == "shouty"
    finally:
        import ftmap.normalize.canonical as c
        c.CANONICALIZERS.clear()
        c.CANONICALIZERS.update(original)


def test_types_with_no_information_accept_everything():
    assert canonicalize("anything at all", "string").ok is True
    assert acceptance(["x", "y"], "text")[0] == 1.0


def test_a_registered_canonicalizer_reaches_the_gate_too():
    """A registered normalizer must also be used during validation."""
    import ftmap.normalize.canonical as c
    from ftmap.normalize.canonical import CanonResult

    original = dict(c.CANONICALIZERS)
    c.register("checksum", lambda v: CanonResult(False, None, "bad", "strict"))
    try:
        assert canonicalize("ANY", "checksum").ok is False
        share, rejected = acceptance(["ANY", "OTHER"], "checksum")
        assert share == 0.0
        assert rejected == ["ANY", "OTHER"]
    finally:
        c.CANONICALIZERS.clear()
        c.CANONICALIZERS.update(original)


def test_an_empty_column_cannot_contradict_a_binding():
    """Empty input supplies no evidence against the proposed type."""
    assert acceptance([], "date") == (1.0, [])
    assert acceptance(["", None, "   "], "date") == (1.0, [])


def test_packed_aliases_split_into_one_value_each_in_both_scripts():
    got = canonicalize("ІВАХА Денис Володимирович;ИВАХА Денис Владимирович", "name")
    assert got.ok is True
    assert got.canonicalizer == "namex2"
    assert got.value.split(";") == ["ІВАХА Денис Володимирович",
                                    "ИВАХА Денис Владимирович"]

    got = canonicalize("Ceram Sea;Gold Sun;Nurkez", "name")
    assert got.ok is True
    assert got.canonicalizer == "namex3"
    assert got.value.split(";") == ["Ceram Sea", "Gold Sun", "Nurkez"]


def test_a_name_is_never_split_on_a_comma_or_a_slash():
    """A comma can separate parts of a single name."""
    for one in ("SUN SCIENCE INTERNATIONAL CO., LIMITED",
                "Vostok Trade Invest JSC c/o PJSC Sakhalin Shipping Company",
                "ABDULLIN Rinat Kamilievich / KingR"):
        got = canonicalize(one, "name")
        assert got.ok is True, one
        assert got.value == one
        assert got.canonicalizer == "whitespace", one


def test_an_address_splits_on_a_semicolon_but_never_on_its_own_commas():
    """An address may contain commas inside one item."""
    packed = ("105318, Moscow, Tkatskaya Street, 19, floor 4, room 400;"
              "105318, Moscow, st. Tkatskaya, 19, room 4/400")
    got = canonicalize(packed, "address")
    assert got.ok is True
    assert got.canonicalizer == "addressx2"
    assert got.value.split(";") == [
        "105318, Moscow, Tkatskaya Street, 19, floor 4, room 400",
        "105318, Moscow, st. Tkatskaya, 19, room 4/400",
    ]
    one = "390000, Ryazan region, Ryazan, Seminarskaya Street, 32"
    assert canonicalize(one, "address").value == one


def test_a_packed_country_cell_validates_per_code_not_as_a_string():
    got = canonicalize("lr;pa;sg;st", "country")
    assert got.ok is True
    assert got.canonicalizer == "countryx4"
    assert got.value == "lr;pa;sg;st"
    assert canonicalize("ru;ua", "country").value == "ru;ua"
    # The gate is what actually consumed the packed string.
    share, _ = acceptance(["ru", "ru;ua", "lr;pa;sg;st", "gm;gr;pa"], "country")
    assert share == 1.0


def test_a_country_is_not_split_on_the_spaces_inside_its_own_name():
    """Preserve the spaces in a multiword country name."""
    assert canonicalize("Республіка Білорусь", "country").value == "by"
    assert canonicalize("United Arab Emirates", "country").value == "ae"
    # Do not silently truncate a country name at the first invalid token.
    assert canonicalize("Росія та інші", "country").ok is False


def test_packed_identifiers_still_split_and_a_slash_is_still_internal():
    got = canonicalize("1025400524313;5401103595", "identifier")
    assert got.ok is True
    assert got.canonicalizer == "identifierx2"
    assert got.value == "1025400524313;5401103595"
    assert canonicalize("76403757;IMO6495856", "identifier").value == \
        "76403757;IMO6495856"
    assert canonicalize("12345/67", "identifier").value == "1234567"


def test_two_packed_dates_in_one_cell():
    got = canonicalize("1952-08-20;2002-05-07", "date")
    assert got.ok is True
    assert got.canonicalizer == "datex2"
    assert got.value == "1952-08-20;2002-05-07"
    assert canonicalize("17/09/1980", "date").value == "1980-09-17"


def test_a_free_type_split_still_has_to_produce_values_not_debris():
    """A text fragment still needs meaningful content."""
    assert canonicalize("Ivan; ; Petro", "name").ok is True
    assert canonicalize("Ivan; ; Petro", "name").value == "Ivan;Petro"
    got = canonicalize("Ivan; - ; Petro", "name")
    assert got.ok is True
    assert got.value == "Ivan;Petro"
    assert got.canonicalizer == "namex2of3"
    assert [part for part, _ in got.refused] == ["-"]


def test_membership_and_separators_cannot_drift_apart():
    """Keep the allowed separators and the set of multi-value types in sync."""
    from ftmap.normalize.canonical import MULTIVALUE_POLICY, MULTIVALUE_TYPES

    assert MULTIVALUE_TYPES == frozenset(MULTIVALUE_POLICY)
    assert {"name", "country", "address", "identifier"} <= MULTIVALUE_TYPES
    # A free-text note is in neither, and splitting one would be vandalism.
    assert "text" not in MULTIVALUE_TYPES and "string" not in MULTIVALUE_TYPES


def test_a_new_multivalued_type_is_a_row_in_the_table_not_a_branch():
    import ftmap.normalize.canonical as c

    assert canonicalize("role.pep;sanction", "topic").canonicalizer != "topicx2"
    original = dict(c.MULTIVALUE_POLICY)
    c.MULTIVALUE_POLICY["topic"] = (c.re.compile(r"\s*;\s*"), c.EVERY_PART)
    try:
        got = canonicalize("role.pep;sanction", "topic")
        assert got.ok is True and got.canonicalizer == "topicx2"
        # The public set of types must reflect runtime policy changes.
        assert "topic" in c.MULTIVALUE_TYPES
    finally:
        c.MULTIVALUE_POLICY.clear()
        c.MULTIVALUE_POLICY.update(original)


ONE_VALUE = {
    "name": "Коваленко Іван Петрович",
    "address": "вул. Шевченка, 1, Київ",
    "identifier": "1025400524313",
    "country": "ua",
    "date": "17.09.1980",
    "phone": "0501234567",
    "email": "Ivan@Example.com",
    "url": "https://a.example/page",
}


def test_a_stray_separator_does_not_survive_into_the_canonical_value():
    from ftmap.normalize.canonical import MULTIVALUE_POLICY

    assert set(ONE_VALUE) == set(MULTIVALUE_POLICY)
    for type_name, clean in ONE_VALUE.items():
        want = canonicalize(clean, type_name)
        assert want.ok is True, type_name
        for text in (f"{clean};", f";{clean}", f"{clean}; ", f" ;{clean}",
                     f"{clean};;", f";;{clean};;", f" ; {clean} ; "):
            got = canonicalize(text, type_name)
            assert got.ok is True, (type_name, text)
            assert got.value == want.value, (type_name, text)


def test_no_canonical_value_ever_splits_into_an_empty_part():
    """The engine splits the normalized value again when emitting statements."""
    from ftmap.normalize.canonical import MULTIVALUE_JOIN, MULTIVALUE_POLICY

    for type_name, clean in ONE_VALUE.items():
        assert type_name in MULTIVALUE_POLICY
        for text in (clean, f"{clean};", f";{clean}", f"{clean};;",
                     f" ; {clean} ; ", f"{clean};{clean}",
                     f";{clean};;{clean};"):
            got = canonicalize(text, type_name)
            if not got.ok:
                continue
            parts = (got.value or "").split(MULTIVALUE_JOIN)
            assert all(p.strip() for p in parts), (type_name, text, parts)


def test_debris_around_a_real_pack_costs_none_of_its_values():
    """Stripping the empty parts must not cost a part that held something."""
    assert canonicalize(";Іван;;Петро;", "name").value == "Іван;Петро"
    assert canonicalize(";Іван;;Петро;", "name").canonicalizer == "namex2"
    assert canonicalize(" ; ua ; pl ; ", "country").value == "ua;pl"
    assert canonicalize("1952-08-20;;2002-05-07;", "date").value == \
        "1952-08-20;2002-05-07"


def test_a_cell_holding_nothing_but_separators_is_refused_not_emptied():
    """Reject separator-only input explicitly so the original value is accounted for."""
    from ftmap.normalize.canonical import MULTIVALUE_POLICY

    for type_name in MULTIVALUE_POLICY:
        for text in (";", ";;", " ; ", " ;; "):
            got = canonicalize(text, type_name)
            assert got.ok is False, (type_name, text)
            assert got.value is None
            assert got.canonicalizer == f"{type_name}x0"
            assert "separator" in got.reason
            assert text.strip() not in got.reason


UNCANONICAL_PART = {
    "name": "-",
    "address": "-",
    "identifier": "ab",
    "country": "zzzz",
    "date": "abc",
    "phone": "abc",
    "email": "abc",
    "url": "abc",
}


def test_a_bad_value_inside_a_real_pack_costs_only_itself():
    """A known list separator allows independent decisions on each part."""
    got = canonicalize("12;ab", "identifier")
    assert got.ok is True
    assert got.value == "12"
    assert got.canonicalizer == "identifierx1of2"
    assert [part for part, _ in got.refused] == ["ab"]
    # The part's own verdict, not a new opinion invented for the pack.
    assert got.refused[0][1] == canonicalize("ab", "identifier").reason
    assert canonicalize("https://a.example/x;abc", "url").value == \
        "https://a.example/x"
    assert canonicalize("Коваленко Іван; - ", "name").value == "Коваленко Іван"
    assert canonicalize("12;34", "identifier").canonicalizer == "identifierx2"
    assert canonicalize("12345/67", "identifier").value == "1234567"


def test_a_pack_no_part_of_which_is_a_value_is_refused_whole():
    got = canonicalize("-;+", "name")
    assert got.ok is False
    assert got.refused == ()
    assert "separator" in got.reason
    assert canonicalize("ab;cd", "identifier").ok is False
    assert canonicalize("ab;cd", "identifier").refused == ()


def test_the_reason_a_refused_part_gives_is_value_free():
    """Rejection reasons can enter public totals and must omit raw values."""
    got = canonicalize("1025400524313;Коваленко", "identifier")
    assert got.ok is True
    (part, reason), = got.refused
    assert part == "Коваленко"
    for value_word in ("1025400524313", "Коваленко"):
        assert value_word not in reason
    (_, debris_reason), = canonicalize("Іван; - ; Петро", "name").refused
    assert "Іван" not in debris_reason and "-" not in debris_reason


def test_a_canonical_value_never_splits_into_a_part_that_is_not_a_value():
    """Every accepted part must survive the engine’s second split."""
    from ftmap.normalize.canonical import (EVERY_PART, MULTIVALUE_JOIN,
                                           MULTIVALUE_POLICY)

    assert set(UNCANONICAL_PART) == set(MULTIVALUE_POLICY)
    for type_name, junk in UNCANONICAL_PART.items():
        _, guard = MULTIVALUE_POLICY[type_name]
        # The junk really is junk, by whichever standard the row's rule uses.
        if guard == EVERY_PART:
            assert canonicalize(junk, type_name).ok is False, type_name
        else:
            assert not any(c.isalnum() for c in junk), type_name
        clean = ONE_VALUE[type_name]
        for text in (clean, f"{clean}{MULTIVALUE_JOIN}{clean}",
                     f"{clean};{junk}", f"{junk};{clean}",
                     f"{clean};{junk};{clean}", f";{clean};{junk};",
                     f"{clean};{clean};{junk}"):
            got = canonicalize(text, type_name)
            if not got.ok:
                continue
            for part in (got.value or "").split(MULTIVALUE_JOIN):
                assert part.strip(), (type_name, text, got.value)
                if guard == EVERY_PART:
                    assert canonicalize(part, type_name).ok, \
                        (type_name, text, part)
                else:
                    assert any(c.isalnum() for c in part), \
                        (type_name, text, part)
            # Account for every part, including those the normalizer rejected.
            kept = len([p for p in (got.value or "").split(MULTIVALUE_JOIN)
                        if p])
            assert kept + len(got.refused) == len(
                [p for p in MULTIVALUE_POLICY[type_name][0].split(text)
                 if p and p.strip()]), (type_name, text, got)


def test_a_separator_we_only_guessed_at_stays_all_or_nothing():
    """An ambiguous separator can belong to a single value."""
    # A space can separate the series and number of one document.
    whole = canonicalize("АА 123456", "identifier")
    assert whole.ok and whole.value == "АА123456" and whole.refused == ()
    for text, code in (("Korea, Democratic People's Republic of", "kp"),
                       ("Congo, The Democratic Republic of the", "cd"),
                       ("Virgin Islands, British", "vg"),
                       ("Korea, Republic of", "kr")):
        got = canonicalize(text, "country")
        assert got.value == code, text
        assert got.refused == ()
    # A cell that mixes the two is judged by the weaker of its separators.
    assert canonicalize("12345;ab cd", "identifier").ok is False
    assert canonicalize("380486852018 380486864319", "phone").canonicalizer \
        == "phonex2"
    assert canonicalize("380486852018, 380486864319", "phone").canonicalizer \
        == "phonex2"


def test_only_a_measured_packer_licenses_partial_acceptance():
    """Only known list delimiters justify accepting some parts and rejecting others."""
    from ftmap.normalize.canonical import (MULTIVALUE_PACKS, MULTIVALUE_POLICY,
                                           PURE_PACKERS)

    assert PURE_PACKERS == ";|"
    for type_name, junk in UNCANONICAL_PART.items():
        splitter, _ = MULTIVALUE_POLICY[type_name]
        clean = ONE_VALUE[type_name]
        own = MULTIVALUE_PACKS.get(type_name)
        for sep in (",", "/", " ", ";", "|"):
            text = f"{clean}{sep}{junk}"
            if len([p for p in splitter.split(text) if p and p.strip()]) < 2:
                continue  # this row does not split on this character
            got = canonicalize(text, type_name)
            measured = sep in PURE_PACKERS or (
                own is not None and len(own[0].split(text)) > 1 and sep.strip())
            if measured:
                assert got.refused, (type_name, sep, got)
            else:
                assert got.refused == (), (type_name, sep, got)


def test_a_space_separated_timestamp_is_a_date():
    """SQL exports often separate the date and time with a space."""
    assert canonicalize("2025-12-31 00:00:00+02", "date").value == "2025-12-30T22:00:00"
    assert canonicalize("2026-08-19T05:41:01", "date").value == "2026-08-19T05:41:01"


def test_an_offset_may_be_hours_only():
    """Some exports omit minutes in whole-hour time zone offsets."""
    assert canonicalize("2025-12-31 00:00:00+02", "date").ok
    assert canonicalize("2025-12-31 00:00:00-05:30", "date").value == "2025-12-31T05:30:00"
    assert canonicalize("2025-12-31 00:00:00Z", "date").value == "2025-12-31T00:00:00"


def test_an_alphabetic_month_is_a_date():
    assert canonicalize("12-MAR-2015", "date").value == "2015-03-12"
    assert canonicalize("1-jan-1999", "date").value == "1999-01-01"
    assert canonicalize("07-September-2020", "date").value == "2020-09-07"


def test_a_month_that_is_not_a_month_is_refused_not_guessed():
    for bad in ("12-XXX-2015", "12-FOO-2015", "12-M-2015"):
        assert not canonicalize(bad, "date").ok, bad


def test_the_new_patterns_do_not_swallow_a_plain_number():
    for bad in ("2006.0", "1956", "12345"):
        assert not canonicalize(bad, "date").ok, bad


def test_a_city_is_not_a_country_even_when_rigour_resolves_it():
    """A subdivision code cannot serve as a country code."""
    assert canonicalize("Київ", "country").ok is False
    assert "subdivision" in canonicalize("Київ", "country").reason
    whole = canonicalize("Україна, Київ", "country")
    assert not whole.ok
    assert whole.reason and "Київ" not in whole.reason


def test_a_real_country_still_resolves():
    for v, code in (("Україна", "ua"), ("США", "us"), ("Польща", "pl")):
        r = canonicalize(v, "country")
        assert r.ok and r.value == code, v


def test_a_latin_code_without_a_digit_is_an_identifier():
    """A structured code can contain separators without digits."""
    for value in ("UR-ALUR", "UA-WS-MILIND", "NK-ABKNEMMRUsrpnXYqoiYiyb"):
        assert canonicalize(value, "identifier").ok, value


def test_a_word_without_a_digit_is_still_not_an_identifier():
    for value in ("ЩЕРБАК", "Коваленко", "Слуга народу", "Хрещатик"):
        assert not canonicalize(value, "identifier").ok, value


def test_a_series_and_number_written_with_a_space_is_one_identifier():
    """A series and number separated by a space can form a single identifier."""
    result = canonicalize("АК 00075", "identifier")
    assert result.ok and result.value == "АК00075"


def test_a_sentence_is_not_an_identifier_however_many_digits_it_has():
    assert not canonicalize("Постанова від 12 січня 2024 року", "identifier").ok


def test_a_sentinel_does_not_count_against_a_column_s_acceptance():
    """Exclude recognized placeholders before measuring acceptance."""
    rate, _ = acceptance(["Ukraine", "Cyprus", "XXX", "Undetermined"], "country")
    assert rate == 1.0


def test_an_all_zero_date_is_a_null_placeholder():
    assert is_sentinel("0000-00-00")
    assert is_sentinel("0000-00-00 00:00:00")
    assert is_sentinel("00.00.0000")
    assert is_sentinel("0000")
    assert not is_sentinel("2000-01-01")
    assert not is_sentinel("0")
    rate, rejected = acceptance(["0000-00-00", "2019-01-02", "07.12.2007"], "date")
    assert rate == 1.0 and rejected == []


def test_an_all_sentinel_column_cannot_buy_acceptance():
    """A column of placeholders offers no positive evidence."""
    share, rejected = acceptance(["-", "--", "XXX", "не визначено"], "name")
    assert share == 0.0
    assert rejected
    # A genuinely empty column is still not a contradiction.
    assert acceptance([], "identifier") == (1.0, [])
    assert acceptance([None, ""], "identifier") == (1.0, [])


def test_a_two_token_identifier_is_a_series_and_a_number_not_a_phrase():
    assert canonicalize("АК 00075", "identifier").value == "АК00075"
    for phrase in ["кв. 12", "справа 456/2024", "Suite 100"]:
        assert canonicalize(phrase, "identifier").ok is False, phrase


def test_a_digitless_code_is_a_code_in_any_alphabet_and_a_name_in_none():
    for code in ["UR-ALUR", "UA-WS-MILIND", "АБ-ВГ"]:
        assert canonicalize(code, "identifier").ok is True, code
    for name in ["Mary-Jane", "Аль-Каїда"]:
        assert canonicalize(name, "identifier").ok is False, name


def test_a_placeholder_written_on_two_lines_is_still_a_placeholder():
    assert is_sentinel("Не відноситься\nNot applicable")
    assert is_sentinel("  -  \n  n/a ")
    assert not is_sentinel("Не відноситься\nТОВ Ромашка")
    assert not is_sentinel("Not applicable to vessels")


def test_no_party_is_a_placeholder_not_a_party():
    from ftmap.normalize.canonical import is_sentinel
    assert is_sentinel("Безпартійний") and is_sentinel("безпартійна")
    assert not is_sentinel("Політична партія «Слуга Народу»")


def test_a_run_of_asterisks_is_a_redaction_and_a_null():
    from ftmap.normalize.canonical import is_sentinel
    assert is_sentinel("**********") and is_sentinel("***")
    assert not is_sentinel("**") and not is_sentinel("*1234*")


def test_an_office_phone_list_is_split_on_its_commas_not_its_spaces():
    """A phone list can include punctuation within each number."""
    got = canonicalize("(04142) 3-08-30, 3-00-07", "phone")
    assert got.ok and got.value == "+380414230830;+380414230007"
    assert got.canonicalizer == "phonex2"
    got = canonicalize("(044) 123-45-67; 123-45-68\n(044) 123-45-69", "phone")
    assert got.value == "+380441234567;+380441234568;+380441234569"
    # A local fragment needs enough context to reconstruct a number.
    assert canonicalize("123-45-67, 123-45-68", "phone").ok is False
    # A part that is not a number at all is refused beside the real one.
    got = canonicalize("(04142) 3-08-30, дзвонити після 18", "phone")
    assert got.ok and got.value == "+380414230830" and len(got.refused) == 1
    assert canonicalize("380486852018 380486864319", "phone").canonicalizer == "phonex2"


def test_a_label_before_the_number_is_the_publisher_s_and_is_stripped():
    """A leading label can describe the phone number that follows."""
    got = canonicalize("Mobile-: +380501234567", "phone")
    assert got.ok is True and got.value == "+380501234567"
    got = canonicalize("Mobile-: +380501234567\nHome-Fax: 0442345678", "phone")
    assert got.ok is True
    assert got.value == "+380501234567;+380442345678"
    assert got.canonicalizer == "phonex2"
    assert canonicalize("0501234567 не телефон", "phone").ok is False
    assert canonicalize("Коваленко Іван: 0501234567", "phone").ok is True
