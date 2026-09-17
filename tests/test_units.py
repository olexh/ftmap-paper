"""Reject property choices that conflict with a unit in the header."""

from __future__ import annotations

import pytest

from ftmap.plan.units import contradicts, declared_unit

REFUSED = [
    ("Ширина, м", "Vessel:amount"),
    ("Висота, м", "Vessel:amountUsd"),
    ("Кількість головних механізмів, од", "Vessel:amount"),
    ("Кількість палуб, од", "Vessel:tonnage"),
    ("Площа, кв.м", "RealEstate:amount"),
]

ALLOWED = [
    # Deadweight is a mass.
    ("Вантажопідйомність, т", "Vessel:deadweightTonnage"),
    # Gross and net registered tonnage are volume-based measures.
    ("Валова місткість, од", "Vessel:grossRegisteredTonnage"),
    ("Чиста місткість, од", "Vessel:tonnage"),
    ("Валова місткість, од", "Vessel:tonnage"),
    # Without an explicit unit, the rule has no evidence of a conflict.
    ("Сума, грн.", "Contract:amount"),
    ("zn_all", "Debt:amount"),
    ("Пропозиція", "ContractAward:amount"),
    ("ecMaxContribution", "Project:amount"),
    # A unit that rules out money says nothing about a date or a name.
    ("Максимальна злітна маса, кг", "Airplane:buildDate"),
    ("Ширина, м", "Vessel:name"),
]


@pytest.mark.parametrize("header,qname", REFUSED)
def test_a_declared_unit_refuses_a_property_it_contradicts(header, qname):
    reason = contradicts(header, qname)
    assert reason, f"{header} -> {qname} should have been refused"
    # The reason may quote the unit from the header but must omit cell values.
    assert declared_unit(header) in reason


@pytest.mark.parametrize("header,qname", ALLOWED)
def test_an_agreeing_or_unlabelled_header_is_left_alone(header, qname):
    assert contradicts(header, qname) is None


def test_a_header_that_counts_something_is_never_a_tonnage_or_money():
    """A count of decks or engines rules out both money and tonnage."""
    assert contradicts("Кількість палуб, од", "Vessel:tonnage")
    assert contradicts("Кількість палуб", "Vessel:tonnage")
    assert contradicts("Кількість головних механізмів, од", "Vessel:amount")
    assert contradicts("Number of decks", "Vessel:grossRegisteredTonnage")
    assert contradicts("Количество", "Vessel:amount")
    assert contradicts("Кількість палуб, од", "Vessel:name") is None
    assert contradicts("Кількість палуб, од", "Vessel:buildDate") is None


def test_a_unit_word_loose_in_a_header_declares_nothing():
    """Match a unit only in a suffix such as ", m" or "(m)"."""
    assert declared_unit("Модель судна") is None
    assert declared_unit("Найменування") is None
    assert declared_unit("Місцезнаходження") is None
    assert declared_unit("Ширина, м") == "м"
    assert declared_unit("Draught (m)") == "m"


def test_an_unheaded_column_is_not_second_guessed():
    assert declared_unit(None) is None
    assert contradicts(None, "Vessel:amount") is None
