import openpyxl
from openpyxl.styles import PatternFill
import pytest

from ftmap.io.detect import sniff_delimiter, sniff_encoding
from ftmap.io.tabular import _cell, read_source, sha256_file


def test_cp1251_csv_is_read_without_mojibake(tmp_path):
    p = tmp_path / "a.csv"
    p.write_bytes("ПІБ,Посада\nКоваленко,депутат\n".encode("cp1251"))
    assert sniff_encoding(str(p)) == "cp1251"
    grids = read_source(str(p))
    assert grids[0].rows[0] == ["ПІБ", "Посада"]


def test_semicolon_csv_with_commas_inside_values(tmp_path):
    p = tmp_path / "b.csv"
    p.write_text(
        "Посада;ПІБ;Час\nГолова ради;Стецюк Володимир;1-й четвер, 10:00\n",
        encoding="utf-8",
    )
    assert sniff_delimiter(p.read_text(encoding="utf-8")) == ";"
    grids = read_source(str(p))
    assert grids[0].rows[1][2] == "1-й четвер, 10:00"


def test_excel_sheets_become_separate_grids_and_merges_are_reported(tmp_path):
    p = tmp_path / "c.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "перший"
    ws["A1"] = "СТРУКТУРА"
    ws.merge_cells("A1:C1")
    ws.append([])
    ws.append(["№ з/п", "Назва", "Бюджет"])
    wb.create_sheet("другий").append(["x"])
    wb.save(p)
    grids = read_source(str(p))
    assert [g.sheet for g in grids] == ["перший", "другий"]
    assert grids[0].merges == [(0, 0, 0, 2)]
    assert grids[0].rows[2] == ["№ з/п", "Назва", "Бюджет"]


def test_an_integral_float_cell_is_read_as_the_integer_it_is():
    """xlrd returns floats even for whole numbers such as years."""
    assert _cell(2006.0) == "2006"
    assert _cell(-3.0) == "-3"
    assert _cell(3.5) == "3.5"
    assert _cell(2006) == "2006"
    assert _cell(True) == "True"
    assert _cell(float("nan")) == "nan"


def test_sha256_is_stable(tmp_path):
    p = tmp_path / "d.csv"
    p.write_text("a,b\n1,2\n", encoding="utf-8")
    assert sha256_file(str(p)) == sha256_file(str(p))
    assert len(sha256_file(str(p))) == 64


def test_xls_named_file_that_is_really_xlsx_falls_back(tmp_path):
    # The file extension can disagree with the workbook format.
    p = tmp_path / "e.xls"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "аркуш"
    ws.append(["Прізвище", "Посада"])
    ws.append(["Коваленко", "депутат"])
    wb.save(p)
    grids = read_source(str(p))
    assert grids[0].sheet == "аркуш"
    assert grids[0].rows[1] == ["Коваленко", "депутат"]


def test_blank_row_is_not_dropped(tmp_path):
    # Dropping an empty row would shift every later provenance reference.
    p = tmp_path / "f.csv"
    p.write_text("a,b\n1,2\n\n3,4\n", encoding="utf-8")
    grids = read_source(str(p))
    assert len(grids[0].rows) == 4
    assert grids[0].rows[2] == []
    assert grids[0].rows[3] == ["3", "4"]


def test_formatting_only_columns_past_the_data_are_not_read_as_columns(tmp_path):
    """Formatting alone can extend a worksheet to Excel’s full width."""
    p = tmp_path / "padded.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["ПІБ", "Посада"])
    ws.append(["Коваленко Іван Петрович", "депутат"])
    ws.cell(row=1, column=300).fill = PatternFill(
        start_color="FFFF00", end_color="FFFF00", fill_type="solid")
    wb.save(p)
    assert openpyxl.load_workbook(p).worksheets[0].max_column == 300
    grid = read_source(str(p))[0]
    assert [len(r) for r in grid.rows] == [2, 2]


def test_an_empty_column_between_two_populated_ones_is_kept(tmp_path):
    """Keep gaps between columns so later IDs retain their positions."""
    p = tmp_path / "gap.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["ПІБ", None, "Посада"])
    ws.append(["Коваленко Іван Петрович", None, "депутат"])
    wb.save(p)
    grid = read_source(str(p))[0]
    assert [len(r) for r in grid.rows] == [3, 3]
    assert grid.rows[0] == ["ПІБ", None, "Посада"]


def test_a_trailing_column_that_holds_only_a_header_is_kept(tmp_path):
    """A header alone is enough to declare a column."""
    p = tmp_path / "header-only.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["ПІБ", "Посада", "Примітка"])
    ws.append(["Коваленко Іван Петрович", "депутат", None])
    wb.save(p)
    grid = read_source(str(p))[0]
    assert [len(r) for r in grid.rows] == [3, 3]
    assert grid.rows[0][2] == "Примітка"


def test_a_merge_reaching_past_the_trimmed_width_is_clamped(tmp_path):
    """Clamp merged title cells to the retained grid."""
    p = tmp_path / "wide-merge.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A1"] = "СТРУКТУРА"
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=200)
    ws.append(["№ з/п", "Назва"])
    wb.save(p)
    grid = read_source(str(p))[0]
    width = len(grid.rows[0])
    assert width == 2
    assert all(c1 < width for _, _, _, c1 in grid.merges)


def test_a_utf8_file_cut_mid_character_by_the_sampler_is_still_utf8(tmp_path):
    """The byte limit can split a multibyte character in an otherwise valid file."""
    p = tmp_path / "big.csv"
    row = "Коваленко Іван Петрович,Сумська область\n"
    # Force the sample boundary into the middle of a character.
    for pad in range(4):
        text = "ім'я,область" + "x" * pad + "\n" + row * 12_000
        raw = text.encode("utf-8")[:200_000]
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            break
    else:
        raise AssertionError("no padding put a character across the 200 000th byte")
    p.write_text(text, encoding="utf-8")
    encoding = sniff_encoding(str(p))
    assert encoding in ("utf-8", "utf-8-sig")
    assert p.read_text(encoding=encoding).startswith("ім'я")


def test_a_small_file_cut_mid_character_is_readable_with_its_answer(tmp_path):
    """A truncated character at the actual end of a file differs from a sample cutoff."""
    p = tmp_path / "cut.csv"
    p.write_bytes("ПІБ\nКоваленко Іван".encode("utf-8")[:-1])
    enc = sniff_encoding(str(p))
    with open(str(p), encoding=enc, newline="") as fh:
        fh.read()  # must not raise: the sniff answer must be one that decodes


def test_a_header_delimited_unlike_its_body_is_split_on_its_own_delimiter(tmp_path):
    """The header can use semicolons even when the data rows use commas."""
    from ftmap.io.tabular import read_source
    p = tmp_path / "erb.csv"
    p.write_text('DEBTOR_NAME;DEBTOR_CODE;VD_CAT\r\n'
                 '"ТОВ ""Денкар""","32841550","стягнення коштів"\r\n'
                 '"Коваленко Іван","","аліменти, борг"\r\n', encoding="cp1251")
    g = read_source(str(p))[0]
    assert g.rows[0] == ["DEBTOR_NAME", "DEBTOR_CODE", "VD_CAT"]
    assert g.rows[2] == ["Коваленко Іван", None, "аліменти, борг"]
    assert g.repairs and "delimited by ';'" in g.repairs[0]


def test_a_one_cell_title_row_over_a_wide_body_is_not_split(tmp_path):
    from ftmap.io.tabular import read_source
    p = tmp_path / "t.csv"
    p.write_text("Реєстр суден; станом на 1 липня\nномер,назва,власник\n1,Аврора,Коваленко\n",
                 encoding="utf-8")
    g = read_source(str(p))[0]
    assert g.rows[0][0].startswith("Реєстр") and len([c for c in g.rows[0] if c]) == 1
    assert g.repairs == []
