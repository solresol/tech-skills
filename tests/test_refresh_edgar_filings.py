from datetime import date
from unittest.mock import Mock

from refresh_edgar_filings import INDEX_HEADER, proxy_entries, quarters, select_submissions


def test_proxy_index_filters_by_form_issuer_and_date():
    lines = [
        b"Description: EDGAR master index",
        INDEX_HEADER,
        b"--------",
        b"123|Company|DEF 14A|2026-01-06|edgar/data/123/0000000123-26-000001.txt",
        b"123|Company|DEF 14A|2026-01-02|edgar/data/123/0000000123-26-000002.txt",
        b"123|Company|DEFA14A|2026-01-06|edgar/data/123/0000000123-26-000003.txt",
        b"456|Company|DEF 14A|2026-01-06|edgar/data/456/0000000456-26-000001.txt",
    ]
    assert proxy_entries(iter(lines), date(2026, 1, 6), {123}) == {
        (123, "0000000123-26-000001"): date(2026, 1, 6),
    }


def test_archived_submission_supplies_primary_document():
    accession = "0000000123-25-000001"
    filed = date(2025, 12, 31)
    issuer = {"filings": {
        "recent": {"accessionNumber": []},
        "files": [{
            "name": "CIK0000000123-submissions-001.json",
            "filingFrom": "2025-01-01",
            "filingTo": "2025-12-31",
        }],
    }}
    edgar = Mock()
    edgar.json.return_value = {
        "accessionNumber": [accession],
        "form": ["DEF 14A"],
        "filingDate": [filed.isoformat()],
        "primaryDocument": ["proxy.htm"],
    }
    rows = select_submissions(edgar, issuer, {accession: filed})
    assert rows[accession][-2:] == ["proxy.htm", None]
    assert list(quarters(filed, date(2026, 1, 1))) == [
        (1, date(2026, 1, 1), date(2026, 4, 1)),
        (4, date(2025, 10, 1), date(2026, 1, 1)),
    ]
