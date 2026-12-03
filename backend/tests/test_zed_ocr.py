from app.core.zed_ocr import extract_rows
from app.core.zed_ocr_engine import Word


def make_line(y, *cells):
    words = []
    for x, value, score in cells:
        for token in value.split():
            words.append(Word(token, x, y, 20, score))
            x += len(token) * 10 + 7
    return words


def test_table_keeps_dates_locations_and_confidence_with_the_correct_id():
    words = (
        make_line(10, (10, "ZED ID", 98), (200, "Location", 99), (410, "Surveillance Date", 98), (645, "Status", 98))
        + make_line(40, (10, "ZED-01234", 59), (200, "New Delhi", 92), (410, "24/1 1/2026", 60), (645, "Full", 97))
        + make_line(70, (10, "77655", 97), (410, "31/02/2026", 97), (645, "NC", 94))
        + make_line(100, (10, "Screen generated on 26/11/2026", 97))
    )
    first, second = extract_rows(words)
    assert first["zed_id"] == "ZED-01234"
    assert first["date"] == "2026-11-24"
    assert first["location"] == "New Delhi"
    assert first["outcome"] == "full"
    assert first["confidence"]["zed_id"] == 59
    assert first["confidence"]["date"] == 60
    assert second["zed_id"] == "77655"
    assert second["outcome"] == "nc"
    assert "location" not in second and "date" not in second


def test_labelled_ids_on_one_line_and_detail_date_on_next_line():
    words = (
        make_line(12, (10, "ZED ID: ZED-101 Location: Nashik Status: NC | ZED-102 Location: Surat Status: Full", 91))
        + make_line(42, (10, "ZED ID: 90824", 88))
        + make_line(72, (10, "Surveillance Date: 25 Nov 2026", 96))
    )
    first, second, third = extract_rows(words)
    assert (first["zed_id"], first["location"], first["outcome"]) == ("ZED-101", "Nashik", "nc")
    assert (second["zed_id"], second["location"], second["outcome"]) == ("ZED-102", "Surat", "full")
    assert third["zed_id"] == "90824"
    assert third["date"] == "2026-11-25"
    assert "company" not in third and "outcome" not in third


def test_unrelated_dates_and_text_are_not_copied_to_review():
    rows = extract_rows(make_line(5, (10, "ZED-00654 Report exported on 25-11-2026", 92)))
    assert rows == [{"zed_id": "ZED-00654", "confidence": {"zed_id": 92}}]
