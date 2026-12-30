"""Measure memory for a heavily padded sheet and two large public workbooks."""

import os

import pytest

from bench import measure

pytestmark = pytest.mark.slow

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
CORPUS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      "corpus-external")

# This sheet declares 16,384 columns but populates only six.
PADDED_RSS_MB = 150

# The ship register has 1,902,383 grid cells.
SHIP_RSS_MB = 700
SHIP_SECONDS = 20

LICENCES_RSS_MB = 120


def _corpus(*parts) -> str:
    path = os.path.join(CORPUS, *parts)
    if not os.path.exists(path):
        pytest.skip(f"{path} is missing. Restore the study file from the repository.")
    return path


def test_a_padded_workbook_costs_what_its_data_costs(tmp_path):
    """Empty styled cells should cost little even at Excel’s full sheet width."""
    padded = str(tmp_path / "padded.xlsx")
    got = measure(f"""
from tests_padded import build
build({padded!r})
from ftmap.io.tabular import read_source
grids = read_source({padded!r})
result = {{"sheets": len(grids), "rows": len(grids[0].rows),
           "cols": max((len(r) for r in grids[0].rows), default=0)}}
""")
    assert got.result == {"sheets": 1, "rows": 40, "cols": 6}, got.result
    assert got.peak_mb < PADDED_RSS_MB, (
        f"{got} — ceiling {PADDED_RSS_MB} MB, registered when this read "
        "cost 324 MB")


def test_the_largest_legitimate_workbook_stays_under_its_ceiling():
    path = _corpus("shape-stress", "ua_ship_register_2026-07-01.xlsx")
    got = measure(f"""
from ftmap.io.tabular import read_source
grids = read_source({path!r})
result = {{"sheets": len(grids),
           "cells": sum(len(r) for g in grids for r in g.rows),
           "merges": sum(len(g.merges) for g in grids)}}
""")
    assert got.result["cells"] == 1902383, got.result
    # Merged ranges must survive streaming.
    assert got.result["merges"] == 7, got.result
    assert got.peak_mb < SHIP_RSS_MB, (
        f"{got} — ceiling {SHIP_RSS_MB} MB, registered when this read cost "
        "1 781 MB")
    assert got.seconds < SHIP_SECONDS, f"{got} — ceiling {SHIP_SECONDS}s"


def test_the_second_largest_workbook_stays_under_its_ceiling():
    path = _corpus("person-graph", "ua_transport_licences_2024-08-02.xlsx")
    got = measure(f"""
from ftmap.io.tabular import read_source
grids = read_source({path!r})
result = {{"cells": sum(len(r) for g in grids for r in g.rows)}}
""")
    assert got.result["cells"] == 312976, got.result
    assert got.peak_mb < LICENCES_RSS_MB, (
        f"{got} — ceiling {LICENCES_RSS_MB} MB, registered when this read "
        "cost 185 MB")
