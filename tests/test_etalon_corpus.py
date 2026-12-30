"""Check the references against the included registers with pytest -m corpus."""

from __future__ import annotations

import hashlib
import glob
import os

import pytest

from ftmap.config import Config
from ftmap.etalon import load
from ftmap.io.frame import column_values
from ftmap.io.layout import build_frame
from ftmap.io.tabular import read_source
from ftmap.vocab.catalogue import Catalogue

pytestmark = pytest.mark.corpus

CFG = Config.load(None)
CAT = Catalogue.load()
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ETALONS = sorted(glob.glob(os.path.join(ROOT, "docs", "measurements", "etalon",
                                        "*.etalon.yaml")))


def _doc(path):
    doc = load(path, CAT)
    source = os.path.join(ROOT, doc.path)
    if not os.path.exists(source):
        pytest.skip(f"{doc.path} is not on this machine")
    return doc, source


def _frame(doc, source):
    grids = read_source(source)
    grid = next((g for g in grids if (g.sheet or "") == (doc.sheet or "")), None)
    assert grid is not None, f"{doc.path} has no sheet {doc.sheet!r}"
    return build_frame(grid, source, doc.sha256, "etalon/", CFG)


def _instances(frame, entity) -> int:
    """Count distinct complete keys on the rows selected for this entity."""
    picked = range(len(frame.rows))
    if entity.rows:
        selector = column_values(frame, entity.rows[0])
        picked = [i for i in picked if selector[i] == entity.rows[1]]
    columns = [column_values(frame, c) for c in entity.keys]
    seen = {tuple(col[i] or "" for col in columns) for i in picked}
    # FollowTheMoney cannot form an ID from a partial composite key.
    return len({s for s in seen if all(s)})


def test_the_corpus_is_present():
    present = [p for p in ETALONS
               if os.path.exists(os.path.join(ROOT, load(p, CAT).path))]
    assert present, "Missing study inputs. Restore corpus-external/ from the repository."


@pytest.mark.parametrize("path", ETALONS, ids=os.path.basename)
def test_the_source_is_the_bytes_the_etalon_was_written_from(path):
    """A publisher can replace a file without changing its name."""
    doc, source = _doc(path)
    digest = hashlib.sha256()
    with open(source, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    assert digest.hexdigest() == doc.sha256, f"{doc.path} is not the file this etalon describes"


@pytest.mark.parametrize("path", ETALONS, ids=os.path.basename)
def test_every_declared_column_is_the_column_the_file_has(path):
    """Column IDs are positional, so a shift would change the meaning of every answer."""
    doc, source = _doc(path)
    frame = _frame(doc, source)
    # Either header row can supply the label in a reference.
    headers = {c.id: [h for h in (c.header, c.label) if h] for c in frame.columns}
    for column in doc.columns:
        assert column.id in headers, f"{column.id} is not a column of {doc.path}"
        if column.header is None:
            continue
        if not headers[column.id]:
            # The position is known even when the reader found no label.
            continue
        # An ellipsis in the reference preserves both ends of a long header.
        if "…" in column.header:
            head, _, tail = column.header.partition("…")
            matched = any(a.startswith(head.rstrip()) and a.endswith(tail.lstrip())
                          for a in headers[column.id])
        else:
            matched = column.header in headers[column.id]
        assert matched, (
            f"{column.id}: the etalon says {column.header!r}, the file says "
            f"{headers[column.id]}")


@pytest.mark.parametrize("path", ETALONS, ids=os.path.basename)
def test_every_instance_count_is_what_the_source_holds(path):
    doc, source = _doc(path)
    counted = [e for e in doc.entities if e.instances is not None]
    if not counted:
        pytest.skip(f"{os.path.basename(path)} states no instance count")
    frame = _frame(doc, source)
    for entity in counted:
        assert _instances(frame, entity) == entity.instances, (
            f"{entity.key}: the etalon says {entity.instances} instances, the "
            f"file holds {_instances(frame, entity)}")


@pytest.mark.parametrize("path", ETALONS, ids=os.path.basename)
def test_a_row_selector_selects_some_rows_and_not_all_of_them(path):
    doc, source = _doc(path)
    selected = [e for e in doc.entities if e.rows]
    if not selected:
        pytest.skip(f"{os.path.basename(path)} declares no row selector")
    frame = _frame(doc, source)
    rows = len(frame.rows)
    for entity in selected:
        values = column_values(frame, entity.rows[0])
        hits = sum(1 for v in values if v == entity.rows[1])
        assert 0 < hits < rows, (
            f"{entity.key}: rows {entity.rows[0]}={entity.rows[1]!r} selects "
            f"{hits} of {rows}")
