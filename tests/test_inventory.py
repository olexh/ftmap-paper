"""Identify sources by content and sheet, with collision checks for directory names."""

import openpyxl
import pytest

from ftmap.inventory import SourceRef, _path_prefix, inventory


def test_two_copies_of_one_file_share_a_source_id_and_only_one_is_kept(tmp_path):
    d = tmp_path / "corpus"
    d.mkdir()
    content = "ПІБ,Дата\nКоваленко Іван,17.09.1980\n"
    (d / "a.csv").write_text(content, encoding="utf-8")
    (d / "b_copy.csv").write_text(content, encoding="utf-8")

    refs = inventory(str(d))
    assert len(refs) == 2
    assert len({r.source_id for r in refs}) == 1

    kept = [r for r in refs if r.duplicate_of is None]
    dup = [r for r in refs if r.duplicate_of is not None]
    assert len(kept) == 1 and len(dup) == 1
    # "a.csv" sorts before "b_copy.csv", so the first path in sorted order is kept.
    assert kept[0].path.endswith("a.csv")
    assert dup[0].path.endswith("b_copy.csv")
    assert dup[0].duplicate_of == kept[0].path


def test_distinct_content_is_never_marked_duplicate(tmp_path):
    d = tmp_path / "corpus"
    d.mkdir()
    (d / "a.csv").write_text("ПІБ\nКоваленко Іван\n", encoding="utf-8")
    (d / "b.csv").write_text("ПІБ\nШевченко Ольга\n", encoding="utf-8")

    refs = inventory(str(d))
    assert all(r.duplicate_of is None for r in refs)


def test_a_workbook_with_two_sheets_is_two_sources_not_a_duplicate(tmp_path):
    """Worksheets share the workbook digest but represent distinct inputs."""
    import openpyxl

    d = tmp_path / "corpus"
    d.mkdir()
    wb = openpyxl.Workbook()
    wb.active.title = "перший"
    wb.active.append(["ПІБ"])
    wb.create_sheet("другий").append(["Назва"])
    wb.save(d / "book.xlsx")

    refs = inventory(str(d))
    assert len(refs) == 2
    assert all(r.duplicate_of is None for r in refs)
    assert len({r.source_id for r in refs}) == 2


def _workbook(path, sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name in sheets:
        ws = wb.create_sheet(title=name)
        ws.append(["ПІБ"])
        ws.append(["Коваленко Іван"])
    wb.save(path)


def test_sheet_names_that_sanitize_alike_still_get_different_paths(tmp_path):
    """Distinct sheet names can collapse to the same filesystem prefix."""
    path = str(tmp_path / "w.xlsx")
    _workbook(path, ["a b", "a_b"])
    refs = [r for r in inventory(path) if r.duplicate_of is None]
    assert len({r.source_id for r in refs}) == 2
    assert len({r.safe_id for r in refs}) == 2, [r.safe_id for r in refs]


def test_a_hostile_sheet_name_becomes_a_readable_path(tmp_path):
    """Paths also have to survive FollowTheMoney’s mapping parser."""
    hostile = "Звіт #1 $HOME? a/b\tc:d"
    prefix = _path_prefix(f"abc123def456/{hostile}")
    assert not (set(prefix) & set("#?$/\\:\t\r\n")), prefix
    assert "Звіт" in prefix

    # Excel restricts the characters that can occur in actual sheet names.
    path = str(tmp_path / "w.xlsx")
    _workbook(path, ["Звіт #1 $HOME"])
    ref = inventory(path)[0]
    assert not (set(ref.safe_id) & set("#?$/\\:\t\r\n"))
    assert "Звіт" in ref.safe_id


def test_a_long_sheet_name_is_cut_without_losing_identity(tmp_path):
    """Limit UTF-8 bytes per path component and retain the digest suffix."""
    long_a = "Ф" * 200 + "A"
    long_b = "Ф" * 200 + "B"
    ids = {SourceRef(path="/x.xlsx", sheet_index=i, sheet=name, sha256="0" * 64,
                     size=1, ext=".xlsx", source_id=f"abc123def456/{name}").safe_id
           for i, name in enumerate((long_a, long_b))}
    assert len(ids) == 2
    assert all(len(i.encode("utf-8")) < 255 for i in ids)


def test_the_inventory_refuses_to_run_if_two_sources_share_a_path(
        tmp_path, monkeypatch):
    """Force a collision to test the final uniqueness check."""
    import ftmap.inventory as inv

    path = str(tmp_path / "w.xlsx")
    _workbook(path, ["звіт a", "звіт_a"])
    monkeypatch.setattr(inv, "_path_suffix", lambda source_id: "deadbeef")
    with pytest.raises(inv.SourcePathCollision) as excinfo:
        inventory(path)
    assert "звіт a" in str(excinfo.value)
