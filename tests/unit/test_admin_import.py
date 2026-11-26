"""Reading an import CSV (Lec07 p.10): the header, the row limit and the type checks that run before any database.

Value rules (a price above 0, the storey band, area and lease bounds, resale types) are deliberately not checked here:
they belong to the database, so a bad value reaches it and is rolled back to that row's savepoint.
"""

from decimal import Decimal

from app.services.admin import FIELDS, IMPORT_MAX_BYTES, IMPORT_MAX_ROWS, read_import_csv

HEADER = ",".join(FIELDS)
GOOD = "123,ANG MO KIO AVE 3,2025-01,4 ROOM,New Generation,4,6,92.0,700,500000.00"


def csv_bytes(*rows: str, header: str = HEADER) -> bytes:
    return ("\n".join([header, *rows]) + "\n").encode()


def test_a_good_row_is_parsed_with_its_types():
    lines, rejected, error = read_import_csv(csv_bytes(GOOD))
    assert error is None and rejected == []
    (line,) = lines
    assert (line.row, line.block, line.street) == (1, "123", "ANG MO KIO AVE 3")
    assert line.sale.resale_price == Decimal("500000.00") and line.sale.storey_min == 4


def test_values_the_database_refuses_still_get_through():
    rows = [
        GOOD.replace("500000.00", "0"),  # price domain
        GOOD.replace("4,6,", "6,4,"),  # storey band
        GOOD.replace("92.0", "-5"),  # floor area CHECK
        GOOD.replace(",700,", ",1189,"),  # remaining lease CHECK
        GOOD.replace("4 ROOM", "STUDIO APARTMENT"),  # trigger (a)
    ]
    lines, rejected, error = read_import_csv(csv_bytes(*rows))
    assert error is None and rejected == [] and [line.row for line in lines] == [1, 2, 3, 4, 5]


def test_rows_that_cannot_be_typed_are_rejected_with_a_reason_and_the_rest_kept():
    rows = [GOOD, GOOD.replace("2025-01", "Jan 2025"), "1,2,3", GOOD.replace("500000.00", "lots"), GOOD]
    lines, rejected, error = read_import_csv(csv_bytes(*rows))
    assert error is None
    assert [line.row for line in lines] == [1, 5]
    assert [r.row for r in rejected] == [2, 3, 4]
    assert rejected[1].reason == f"the row has 3 fields, not {len(FIELDS)}"
    assert rejected[2].reason == "Resale price must be a number such as 550000.50."


def test_whole_file_errors():
    assert read_import_csv(csv_bytes(GOOD, header="a,b,c"))[2].startswith("The first line must be the header")
    assert read_import_csv(csv_bytes())[2] == "The file has no rows after the header."
    too_many = csv_bytes(*([GOOD] * (IMPORT_MAX_ROWS + 1)))
    expected = f"The file has {IMPORT_MAX_ROWS + 1} rows; at most {IMPORT_MAX_ROWS} can be imported at once."
    assert read_import_csv(too_many)[2] == expected
    too_big = read_import_csv(b"x" * (IMPORT_MAX_BYTES + 1))[2]
    assert too_big == f"The file is larger than {IMPORT_MAX_BYTES // 1024} KB."
    assert read_import_csv(b"\xff\xfe" + HEADER.encode())[2] == "The file must be UTF-8 text (CSV)."
    assert read_import_csv(b"")[2].startswith("The first line must be the header")


def test_a_byte_order_mark_and_blank_lines_are_ignored():
    lines, _, error = read_import_csv(b"\xef\xbb\xbf" + csv_bytes(GOOD, "", GOOD))
    assert error is None and [line.row for line in lines] == [1, 2]
