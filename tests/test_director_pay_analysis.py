from datetime import date
import json
from unittest.mock import MagicMock

from director_pay_analysis import generate_director_pay_page, summarize

START = date(2023, 4, 5)
END = date(2024, 4, 7)


def row(issuer, *, sector="Industrials", change=5, background=True, pay=150_000,
        start=START, end=END):
    return issuer, start, end, sector, change, background, pay


def test_uses_median_pay_per_issuer_window_and_nondoubled_returns():
    rows = [row(i, change=10 + i) for i in range(1, 10)]
    # Issuer ten contributes one 100% window to the group, not 101 observations.
    rows += [row(10, change=100, pay=150_000)] * 101
    rows += [row(10, change=100, pay=25)]
    result = summarize(rows)["data"]["sector:Industrials"]["Software background found"]
    assert result == {"$100k–$200k": {"return": 15.5, "issuers": 10, "windows": 10}}


def test_suppresses_many_windows_from_too_few_issuers_and_does_not_export_rows():
    rows = []
    for year in range(2001, 2024):
        rows.append(row(29389117, start=date(year, 4, 1), end=date(year + 1, 4, 1)))
    assert summarize(rows)["data"] == {}
    assert "29389117" not in json.dumps(summarize(rows))


def test_known_no_and_unclear_are_distinct_and_nonpositive_not_counted():
    rows = [row(i, background=False, change=-1, pay=550_000) for i in range(10)]
    rows += [row(i, background=None, change=-2, pay=70_000) for i in range(10)]
    rows += [row(i, background=True, change=500, pay=0) for i in range(10, 20)]
    result = summarize(rows)["data"]["all"]
    assert result["No software background found"]["$400k and up"]["return"] == -1
    assert result["Unclear"]["$50k–$100k"]["return"] == -2
    assert "Software background found" not in result


def test_render_uses_safe_json_and_no_microdata(tmp_path):
    conn = MagicMock()
    cursor = conn.cursor.return_value.__enter__.return_value
    cursor.__iter__.return_value = iter(
        row(i, sector="</script><script> hostile", change=2.4) for i in range(31988031, 31988041)
    )
    html = generate_director_pay_page(tmp_path, conn).read_text(encoding="utf-8")
    assert "31988031" not in html
    assert "</script><script> hostile" not in html
    assert "\\u003c/script>" in html
    assert "Founder background" in html
    assert "Not classified" in html
    assert "Filing windows" in html
    cursor.execute.assert_called_once()
