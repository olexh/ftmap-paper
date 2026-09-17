from ftmap.normalize.canonical import canonicalize, column_evidence
from ftmap.profile.detectors import (DETECTORS, detect, is_email, is_inn_ru,
                                     is_numeric, is_url, is_proper_name,
                                     is_legal_name)


def test_ukrainian_written_dates():
    d = DETECTORS["date"]
    assert d("17.09.1980") is True
    assert d("1980-09-17") is True
    assert d("17/09/1980") is True
    assert d("не вказано") is False


def test_excel_serial_dates_detect_as_date_not_only_as_numeric():
    """The detector and date normalizer must agree on Excel serial dates."""
    serials = ["44927", "44928", "29481"]
    assert detect(serials)["date"] == 1.0
    ev = column_evidence(serials)
    for serial in serials:
        assert DETECTORS["date"](serial, ev) is True
        assert canonicalize(serial, "date", ev).ok is True


def test_a_measurement_column_does_not_detect_as_dates():
    """Five-digit measurements can resemble Excel dates."""
    displacement = ["1956", "2993", "1598", "1248", "1968", "2000", "998"]
    weight = ["1922", "2575", "1505", "1945", "990", "3500", "1240"]
    years = ["1949", "1956", "2015", "2013", "2026", "1980", "2001"]

    assert "date" not in detect(displacement)
    assert "date" not in detect(weight)
    assert detect(displacement)["numeric"] == 1.0
    assert detect(years)["date"] == 1.0
    assert detect(years)["numeric"] == 1.0


def test_the_date_detector_and_the_gate_read_one_column_the_same_way():
    """Check the same values at detection and validation."""
    from ftmap.normalize.canonical import acceptance

    for column in (["1956", "2993", "1598", "998"],
                   ["1949", "2015", "2026"],
                   ["44927", "44928"],
                   ["17.09.1980", "1975", "01.02.1990"]):
        assert detect(column).get("date", 0.0) == acceptance(column, "date")[0]


def test_phones_of_both_countries():
    assert DETECTORS["phone_ua"]("+380501234567") is True
    assert DETECTORS["phone_ua"]("(050) 123-45-67") is True
    assert DETECTORS["phone_ru"]("79253902086") is True
    assert DETECTORS["phone_ru"]("+380501234567") is False


def test_phone_detectors_never_accept_what_canonicalization_rejects():
    """A detected phone number must pass canonicalization."""
    assert DETECTORS["phone_ru"]("+89253902086") is False
    assert canonicalize("+89253902086", "phone").ok is False
    for value in ("89253902086", "+380501234567", "+77012345678",
                  "+89253902086", "не телефон", "123"):
        for detector_key in ("phone_ua", "phone_ru"):
            if DETECTORS[detector_key](value):
                assert canonicalize(value, "phone").ok, value


def test_ukrainian_identifiers_use_their_checksums():
    # Three real codes from the corpus, spanning both weight ranges.
    for code in ("22819278", "34549336", "05480654"):
        assert DETECTORS["edrpou"](code) is True, code
    assert DETECTORS["edrpou"]("2281927") is False
    # A 10-digit string with a wrong check digit is not an RNOKPP.
    assert DETECTORS["rnokpp"]("1234567890") is False


def test_row_ordinals_padded_to_eight_digits_are_not_edrpou():
    """Reject inputs with invalid check digits."""
    for ordinal in ("00000001", "00000012", "00000123"):
        assert DETECTORS["edrpou"](ordinal) is False, ordinal


def test_country_accepts_names_and_explicit_codes_only():
    c = DETECTORS["country"]
    for name in ("Україна", "Росія", "Польща", "Республіка Білорусь", "UA", "GBR"):
        assert c(name) is True, name
    # Some short country codes also occur as ordinary words.
    for token in ("no", "is", "to", "na", "id", "kg", "cm", "ua", "Іван"):
        assert c(token) is False, token


def test_russian_snils_checksum():
    assert DETECTORS["snils_ru"]("591903748103") is False  # 12 digits, not SNILS
    assert DETECTORS["snils_ru"]("11223344595") is True
    assert DETECTORS["snils_ru"]("11223344596") is False


def test_gender_codes_seen_in_this_corpus():
    g = DETECTORS["gender_code"]
    for v in ("ч", "ж", "м", "1", "2", "чол.", "жін."):
        assert g(v) is True
    assert g("Іван") is False


def test_bare_ascii_gender_letters_detect_too():
    g = DETECTORS["gender_code"]
    assert g("m") is True and canonicalize("m", "gender").ok is True
    assert g("f") is True and canonicalize("f", "gender").ok is True


def test_detect_returns_shares_and_drops_zeroes():
    got = detect(["17.09.1980", "01.02.1990", None, ""])
    assert got["date"] == 1.0
    assert "email" not in got


def test_is_email():
    assert is_email("ivan@example.com") is True
    assert is_email(" ivan@example.com ") is True  # surrounding whitespace stripped
    assert is_email("не email") is False
    assert is_email("ivan@example") is False  # no dot after the @


def test_is_url():
    assert is_url("https://example.com/page") is True
    assert is_url("http://example.com") is True
    assert is_url("example.com") is False  # no scheme
    assert is_url("не url") is False


def test_is_numeric():
    assert is_numeric("123") is True
    assert is_numeric("-123") is True
    assert is_numeric("123.45") is True
    assert is_numeric("123,45") is True
    assert is_numeric("не число") is False
    assert is_numeric("12.34.56") is False  # a date-shaped string, not a number


def test_is_inn_ru():
    # Use the published stdnum examples and change a check digit for each negative case.
    assert is_inn_ru("123456789047") is True
    assert is_inn_ru("1234567894") is True
    assert is_inn_ru("123456789037") is False
    assert is_inn_ru("1234567895") is False
    assert is_inn_ru("не число") is False


def test_a_column_of_people_detects_as_a_name():
    assert is_proper_name("ЩЕРБАК АНДРІЙ ІВАНОВИЧ")
    assert is_proper_name("Антипенко Ірина Вікторівна")
    assert is_proper_name("Коваленко Іван")
    assert is_proper_name("Petro Poroshenko")
    assert is_proper_name("Мельник-Ткаченко Ольга Петрівна")


def test_what_is_not_a_name_is_not_detected_as_one():
    for value in ("12345678",                    # ЄДРПОУ
                  "31.12.2024",                  # a date
                  'ТОВ "РОМАШКА"',               # quotes: a legal form, not a person
                  "вул. Хрещатик, 1",            # an address
                  "Чинна",                       # a one-word status
                  "ivan@example.com",
                  "Товари",                      # a one-word category
                  "UA-WS-MILIND",                # an identifier
                  "Постанова Кабінету Міністрів України від 12 січня"):  # prose
        assert not is_proper_name(value), value


def test_a_column_of_organisations_detects_as_a_legal_name():
    for value in ('ТОВ "РОМАШКА"', "ПрАТ «Київстар»", 'ДП "УКРВОДШЛЯХ"',
                  "ФОП Коваленко Іван Петрович",
                  'ДЕРЖАВНЕ ПІДПРИЄМСТВО "АНТОНОВ"',
                  "RS AVIA LIMITED LIABILITY COMPANY", "Wind Rose LLC",
                  'КОМУНАЛЬНЕ ПІДПРИЄМСТВО „ВОДОКАНАЛ“'):
        assert is_legal_name(value), value


def test_what_is_not_an_organisation_is_not_a_legal_name():
    for value in ("Коваленко Іван Петрович", "Rotax", "12345678", "ТОВ",
                  "м. Київ, вул. Хрещатик, 1", "Дійсне\nValid", "",
                  'Наказ від 26.04.2023 № 315 "Про затвердження"'):
        assert not is_legal_name(value), value


def test_a_null_placeholder_is_not_a_value_a_detector_failed():
    """A placeholder can dominate a column even when every cell is filled."""
    got = detect(["Не відноситься\nNot applicable", "Не відноситься\nNot applicable",
                  'ТОВ "РС АВІА"'])
    assert got["legal_name"] == 1.0
    assert detect(["-", "XXX", "не визначено"]) == {}


def test_an_organisation_s_name_is_read_by_the_words_it_is_made_of():
    from ftmap.profile.detectors import is_org_name
    assert is_org_name("Головне управління Національної поліції в Житомирській області")
    assert is_org_name('Політична партія "Слуга Народу"')
    assert is_org_name("Постійна депутатська комісія з питань бюджету, член комісії")
    assert is_org_name("Коростенський міськрайонний відділ державної виконавчої служби")
    assert is_org_name('ТОВ "Ромашка"')  # a legal form counts as evidence
    assert not is_org_name("Коваленко Іван Петрович")
    assert not is_org_name("Виборчий округ № 11, Вінницька область")  # digits
    assert not is_org_name("Освіта вища. Постійна депутатська комісія з питань регламенту та депутатської діяльності, член комісії, з 2020 року")
    assert not is_org_name("майстер лісу")


def test_the_phone_detector_reads_one_number_per_cell_and_the_canonicalizer_reads_packs():
    """Score the shape of one phone number separately from a list of numbers."""
    from ftmap.normalize.canonical import canonicalize
    assert DETECTORS["phone_ua"]("(04142) 3-08-30, 3-00-07") is False
    assert canonicalize("(04142) 3-08-30, 3-00-07", "phone").ok is True
    assert DETECTORS["phone_ua"]("123-45-67, 123-45-68") is False
    assert DETECTORS["phone_ua"]("Коваленко Іван") is False
