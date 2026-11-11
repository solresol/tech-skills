#!/usr/bin/env python3
"""Discover and cache definitive proxy filings for listed issuers."""

import argparse
from collections import defaultdict
import configparser
from datetime import date, datetime, timedelta
from pathlib import Path
import re
import time
from zoneinfo import ZoneInfo

from psycopg2.extras import Json
import requests

import pgconnect


ARCHIVES = "https://www.sec.gov/Archives/edgar/full-index"
SUBMISSIONS = "https://data.sec.gov/submissions"
TICKERS = "https://www.sec.gov/files/company_tickers.json"
FORM = "DEF 14A"
INDEX_HEADER = b"CIK|Company Name|Form Type|Date Filed|Filename"
ACCESSION = re.compile(r"\d{10}-\d{2}-\d{6}")
FILING_FIELDS = (
    "accessionNumber", "filingDate", "reportDate", "acceptanceDateTime", "act",
    "form", "fileNumber", "filmNumber", "items", "size", "isXBRL",
    "isInlineXBRL", "primaryDocument", "primaryDocDescription",
)


class Edgar:
    def __init__(self, session):
        self.session = session
        self.next_request = 0

    def get(self, url, **kwargs):
        time.sleep(max(0, self.next_request - time.monotonic()))
        self.next_request = time.monotonic() + 1
        return self.session.get(url, timeout=(10, 60), **kwargs)

    def json(self, url):
        with self.get(url) as response:
            response.raise_for_status()
            return response.json()


def quarters(since, today):
    first = since.year * 4 + (since.month - 1) // 3
    last = today.year * 4 + (today.month - 1) // 3
    for index in range(last, first - 1, -1):
        year, quarter = divmod(index, 4)
        start = date(year, quarter * 3 + 1, 1)
        next_year, next_quarter = divmod(index + 1, 4)
        end = date(next_year, next_quarter * 3 + 1, 1)
        yield quarter + 1, start, end


def proxy_entries(lines, since, issuer_ciks):
    entries = {}
    for line in lines:
        if line.strip() == INDEX_HEADER:
            break
    else:
        raise ValueError("EDGAR master index header missing")
    for line in lines:
        if b"|DEF 14A|" not in line:
            continue
        cik, _, form, filed, filename = line.decode("latin-1").split("|")
        cik = int(cik)
        if form != FORM or cik not in issuer_ciks:
            continue
        filed = date.fromisoformat(filed)
        accession = Path(filename).stem
        if not ACCESSION.fullmatch(accession):
            raise ValueError(f"Unexpected EDGAR accession for CIK {cik}: {accession}")
        if filed >= since:
            entries[cik, accession] = filed
    return entries


def select_submissions(edgar, issuer, targets):
    filings = issuer["filings"]
    sources = [filings["recent"]]
    for archive in filings["files"]:
        start = date.fromisoformat(archive["filingFrom"])
        end = date.fromisoformat(archive["filingTo"])
        if any(start <= filed <= end for filed in targets.values()):
            sources.append(edgar.json(f"{SUBMISSIONS}/{archive['name']}"))
    rows = {}
    for source in sources:
        for index, accession in enumerate(source["accessionNumber"]):
            if accession not in targets or source["form"][index] != FORM:
                continue
            values = [source.get(field, []) for field in FILING_FIELDS]
            row = [column[index] if index < len(column) else None for column in values]
            document = row[FILING_FIELDS.index("primaryDocument")]
            if document and not any(char in document for char in "/\\?#"):
                rows[accession] = row
    return rows


def discover_filings(conn, edgar, since, today, limit, state_dir):
    with conn, conn.cursor() as cursor:
        cursor.execute("SELECT cikcode FROM cik2name WHERE cikcode IS NOT NULL")
        known = {cik for (cik,) in cursor}
    current = {int(entry["cik_str"]) for entry in edgar.json(TICKERS).values()}
    attempted = added = missing_metadata = 0

    for quarter, start, end in quarters(since, today):
        closed = end <= today - timedelta(days=7)
        marker = state_dir / f"{since}-{start.year}-q{quarter}.complete"
        if closed and marker.exists():
            continue
        url = f"{ARCHIVES}/{start.year}/QTR{quarter}/master.idx"
        with edgar.get(url, stream=True) as response:
            if response.status_code == 404 and today < start + timedelta(days=7):
                print(f"EDGAR index {start.year} Q{quarter} is awaiting publication.", flush=True)
                continue
            response.raise_for_status()
            entries = proxy_entries(response.iter_lines(), since, known | current)
        with conn, conn.cursor() as cursor:
            cursor.execute(
                """SELECT cikcode, accessionnumber FROM filings
                WHERE form = %s AND extract(year from filingdate) = %s
                  AND filingdate >= %s AND filingdate < %s AND primarydocument IS NOT NULL""",
                [FORM, start.year, max(since, start), end],
            )
            existing = set(cursor)
        new = entries.keys() - existing
        selected = sorted(new, key=lambda key: (entries[key], key), reverse=True)
        by_issuer = defaultdict(dict)
        for cik, accession in selected[:limit - attempted]:
            by_issuer[cik][accession] = entries[cik, accession]

        quarter_added = 0
        for cik, targets in by_issuer.items():
            issuer = edgar.json(f"{SUBMISSIONS}/CIK{cik:010d}.json")
            rows = select_submissions(edgar, issuer, targets)
            for accession in targets.keys() - rows.keys():
                print(f"EDGAR metadata missing for CIK {cik} accession {accession}.", flush=True)
            missing_metadata += len(targets) - len(rows)
            attempted += len(targets)
            with conn, conn.cursor() as cursor:
                if rows and cik not in known:
                    cursor.execute(
                        "INSERT INTO submissions_raw (submission) VALUES (%s) ON CONFLICT DO NOTHING",
                        [Json(issuer)],
                    )
                    cursor.executemany(
                        "INSERT INTO cik_to_ticker (cikcode, ticker) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                        [(cik, ticker) for ticker in issuer["tickers"]],
                    )
                for row in rows.values():
                    cursor.execute(
                        """INSERT INTO filings
                        (cikcode, accessionnumber, filingdate, reportdate, acceptancedatetime,
                         act, form, filenumber, filmnumber, items, size, isxbrl, isinlinexbrl,
                         primarydocument, primarydocdescription)
                        VALUES (%s, %s, %s, nullif(%s, '')::date,
                                nullif(%s, '')::timestamptz AT TIME ZONE 'UTC',
                                %s, %s, %s, %s, %s, %s, %s::boolean, %s::boolean, %s, %s)
                        ON CONFLICT (cikcode, accessionnumber) DO UPDATE
                        SET primarydocument = excluded.primarydocument
                        WHERE filings.primarydocument IS NULL""",
                        [cik, *row],
                    )
                    quarter_added += cursor.rowcount
            if rows:
                known.add(cik)
        print(
            f"EDGAR index {start.year} Q{quarter}: {len(new)} missing, {quarter_added} imported.",
            flush=True,
        )
        added += quarter_added
        if closed and quarter_added == len(new):
            marker.touch()
        if attempted >= limit:
            break
    return added, missing_metadata


def cache_documents(conn, edgar, since, limit):
    with conn, conn.cursor() as cursor:
        cursor.execute(
            """SELECT f.document_storage_url FROM filings f
            WHERE f.form = %s AND f.filingdate >= %s AND f.primarydocument IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM html_doc_cache WHERE url = f.document_storage_url)
              AND NOT EXISTS (
                  SELECT 1 FROM html_fetch_failures WHERE url = f.document_storage_url
                    AND date_attempted > current_timestamp - interval '7 days'
              )
            ORDER BY f.filingdate DESC, f.cikcode, f.accessionnumber
            LIMIT %s""",
            [FORM, since, limit],
        )
        urls = [url for (url,) in cursor]
    cached = failures = 0
    for url in urls:
        with edgar.get(url) as response:
            if response.status_code != 404:
                response.raise_for_status()
            media_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            supported = media_type in {"text/html", "text/plain"}
            with conn, conn.cursor() as cursor:
                if response.status_code == 404 or not supported:
                    status = 404 if response.status_code == 404 else 415
                    print(f"EDGAR document unavailable ({status}): {url}", flush=True)
                    cursor.execute(
                        """INSERT INTO html_fetch_failures (url, status_code) VALUES (%s, %s)
                        ON CONFLICT (url) DO UPDATE SET status_code = excluded.status_code,
                            date_attempted = current_timestamp""",
                        [url, status],
                    )
                    failures += 1
                    continue
                cursor.execute(
                    """INSERT INTO html_doc_cache (url, content, encoding, content_type)
                    VALUES (%s, %s, %s, %s) ON CONFLICT (url) DO NOTHING""",
                    [url, response.content, response.encoding or "utf-8", media_type],
                )
                cached += cursor.rowcount
                cursor.execute("DELETE FROM html_fetch_failures WHERE url = %s", [url])
    return cached, failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-config", default="db.conf")
    parser.add_argument("--since", required=True, type=date.fromisoformat)
    parser.add_argument("--limit", type=int, default=250, help="Maximum filings per stage per run")
    args = parser.parse_args()
    today = datetime.now(ZoneInfo("America/New_York")).date()
    if args.limit < 1 or args.since > today:
        parser.error("use a positive limit and a start date on or before today")

    config = configparser.ConfigParser()
    config.read(args.database_config)
    state_dir = Path.home() / ".local/state/techskills/edgar"
    state_dir.mkdir(parents=True, exist_ok=True)
    conn = pgconnect.connect(args.database_config)
    try:
        with conn, conn.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(hashtext('techskills-edgar-refresh'))")
            if not cursor.fetchone()[0]:
                print("EDGAR refresh already running.")
                return 0
        with requests.Session() as session:
            session.headers["User-Agent"] = config["edgar"]["useragent"]
            edgar = Edgar(session)
            added, missing = discover_filings(conn, edgar, args.since, today, args.limit, state_dir)
            cached, failures = cache_documents(conn, edgar, args.since, args.limit)
        print(f"EDGAR refresh: {added} filings imported, {cached} documents cached, {missing + failures} unresolved.")
        with conn, conn.cursor() as cursor:
            cursor.execute(
                """SELECT max(f.filingdate) FROM filings f
                JOIN html_doc_cache c ON c.url = f.document_storage_url
                WHERE f.form = %s AND f.filingdate >= %s""",
                [FORM, args.since],
            )
            latest = cursor.fetchone()[0]
        if latest is not None:
            print(f"EDGAR latest cached filing: {latest}.")
        return int(bool(missing or failures))
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
