#!/usr/bin/env python3
"""A small, evidence-preserving sweep of cached SEC director pay tables."""
import argparse
import json
import warnings
import re
from decimal import Decimal

from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning

VERSION = 1
LOCK = 79401628949
FIELDS = {
    "director": r"^(?:name(?: of director| and principal position)?|(?:non[- ]employee |independent )?directors?)$",
    "cash": r"^(?:total )?fees (?:earned|paid)|^cash (?:fees|compensation|retainers?)",
    "stock": r"^(?:(?:restricted )?stock|equity|rsu|share) awards?",
    "options": r"^(?:stock )?option awards?",
    "total": r"^(?:annual )?total(?: compensation)?$",
}
LABELS = re.compile(r"director(?:s['’]?|s?['’]s)?\s+compensation|compensation\s+of\s+(?:non[- ]employee\s+)?directors", re.I)
TABLE_YEAR = re.compile(r"\b(?:director compensation(?: table)?(?:\s+for)?\s+(20\d{2})|(20\d{2})\s+director compensation(?: table)?)\b", re.I)
FISCAL = re.compile(r"\b(?:fiscal(?:\s+year)?(?:[-\s]+ended)?|year[-\s]+ended)[\s:]+(?:[A-Z][a-z]+\.?\s+\d{1,2},?\s+)?(20\d{2}|19\d{2})\b", re.I)
SERVICE_YEAR = re.compile(r"\b(?:non[- ]+employee directors|members of (?:our |the )?board)\b.{0,55}\b(?:in|during) (20\d{2})\b", re.I)
VEST_PRICE = re.compile(r"\b(?:vesting[- ]date (?:share |stock |market )?price|(?:share|stock|market) price (?:at|on) (?:the )?vest(?:ing)?(?: date)?)\s*(?:was|is|of|:)?\s*\$\s*(\d[\d,]*(?:\.\d+)?)", re.I)
VEST = re.compile(r"\bvest(?:s|ed|ing)?\b|\bfully vested\b", re.I)
STRIKE = re.compile(r"\b(?:exercise|strike)\s+price(?:\s+(?:equal to|of))?\s*(?:was|is|at|:)?\s*\$\s*(\d[\d,]*(?:\.\d+)?)", re.I)
IMMEDIATE = re.compile(r"\b(?:fully vested (?:upon|on|at) (?:the )?(?:grant|issuance)|vest(?:s|ed)? immediately|vest(?:s|ed)? (?:upon|on|at) (?:the )?(?:grant|issuance))\b", re.I)
LATER = re.compile(r"\b(?:vest(?:s|ed|ing)?\b.{0,65}(?:anniversary|\byears?\b|\bmonths?\b|\b20\d{2}\b)|\banniversary\b.{0,65}\bvest(?:s|ed|ing)?\b)", re.I)

DDL = """
CREATE SCHEMA IF NOT EXISTS director_equity;
REVOKE ALL ON SCHEMA director_equity FROM PUBLIC;
CREATE TABLE IF NOT EXISTS director_equity.filings (
    url text NOT NULL,
    parser_version integer NOT NULL,
    cik integer NOT NULL,
    accession text NOT NULL,
    filing_date date NOT NULL,
    status text NOT NULL CHECK (status IN ('parsed', 'review', 'unsupported')),
    payload jsonb NOT NULL,
    processed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (url, parser_version)
);
"""


def clean(node):
    return " ".join(" ".join(node.stripped_strings).replace("\u200b", "").split())


def stripped(cell):
    if cell is None:
        return ""
    parts = [str(s).strip() for s in cell.find_all(string=True)
             if not any(p.name == "sup" for p in s.parents)]
    return re.sub(r"\s+", " ", " ".join(parts).replace("\u200b", "")).strip()


def number(value):
    # Dashes and blanks are unknown unless verified; literal zero stays zero.
    value = re.sub(r"\s*\(\d{1,2}\)\s*$", "", value.strip()) if not value.strip().startswith("(") else value.strip()
    if not re.fullmatch(r"\$?\s*(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?", value):
        return None
    return str(Decimal(value.replace("$", "").replace(",", "").strip()))


def grid(table):
    occupied = {}
    widths = {}
    rows = []
    for ri, tr in enumerate(table.find_all("tr")):
        if tr.find_parent("table") is not table:
            continue
        col = 0
        for cell in tr.find_all(["td", "th"], recursive=False):
            while (ri, col) in occupied:
                col += 1
            try:
                w, h = [min(max(int(cell.get(key, 1)), 1), 150) for key in ("colspan", "rowspan")]
            except ValueError:
                w, h = 1, 1
            for x in range(w):
                for y in range(h):
                    occupied.setdefault((ri + y, col + x), cell)
                    widths[ri + y] = max(widths.get(ri + y, 0), col + x + 1)
            col += w
        width = widths.get(ri, 0)
        rows.append([occupied.get((ri, c)) for c in range(width)])
    return rows


def between(table, name, direction, stop=None):
    # Traverse nearby blocks, not all director biographies or later awards.
    found = []
    iterator = table.previous_elements if direction == "before" else table.next_elements
    for node in iterator:
        if node is stop:
            break
        if getattr(node, "name", None) not in name or table in node.parents:
            continue
        if direction == "before" and node.find_parent("table"):
            continue
        if node.find_parent(["p", "div", "td"]) and any(x is node.find_parent(["p", "div", "td"]) for x in found):
            continue
        value = clean(node)
        if not value or len(value) > 1200 or node.find(["p", "div", "table"]):
            continue
        found.append(node)
        if len(found) >= 16:
            break
    return list(dict.fromkeys(clean(node) for node in found))


def compensation_context(table):
    caption = table.find("caption", recursive=False)
    return ([clean(caption)] if caption else []) + between(table, {"p", "div", "h2", "h3", "h4"}, "before", table.find_previous("table"))


def nearby_footnotes(table):
    """Read contiguous footnote tables, but stop before other data tables."""
    notes = between(table, {"p", "div", "td"}, "after", table.find_next("table"))
    following = table.find_next("table")
    for _ in range(8):
        if following is None:
            break
        rows = following.find_all("tr")
        if not rows or len(rows) > 12 or not all(
            re.match(r"^(?:[(]\d+[)]|\d{1,2}(?=\s))", clean(row))
            and len(clean(row)) < 2000 and len(row.find_all("td", recursive=False)) <= 3
            for row in rows
        ):
            break
        notes.extend(clean(row) for row in rows)
        following = following.find_next("table")
    return list(dict.fromkeys(notes))


def award_terms(paragraphs):
    terms = []
    for line in paragraphs:
        if not (VEST.search(line) or STRIKE.search(line) or VEST_PRICE.search(line)):
            continue
        immediate, later = bool(IMMEDIATE.search(line)), bool(LATER.search(line))
        terms.append({
            "scope": "table_context_unattributed",
            "vesting": ("mixed" if immediate and later else "immediate" if immediate else "later" if later else None),
            "explicit_exercise_prices": [number(s) for s in STRIKE.findall(line)],
            "explicit_vesting_date_prices": [number(s) for s in VEST_PRICE.findall(line)],
            "evidence": line,
        })
    return terms


def parse_filing(html):
    # EDGAR often declares XHTML/XML for proxy documents served as text/html.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        soup = BeautifulSoup(html, "lxml")
    candidates = []
    for ti, table in enumerate(soup.find_all("table")):
        if table.find("table"):
            continue
        rows = grid(table)
        for hi, header in enumerate(rows[:8]):
            cols = {}
            for i, cell in enumerate(header):
                raw = re.sub(r"[\s:]*\(\$\)|[\s:]*\(\d+\)", "", stripped(cell)).strip()
                # For a colspan header, the value may occupy any column under it.
                for field, pattern in FIELDS.items():
                    if re.search(pattern, raw, re.I):
                        cols.setdefault(field, []).append(i)
            if "cash" not in cols or ("total" not in cols and not (
                any("total fees" in stripped(header[i]).lower() for i in cols["cash"]) and
                not ({"stock", "options"} & cols.keys())
            )):
                continue
            context = compensation_context(table)
            title = " ".join(context)
            if not LABELS.search(title):
                continue
            if "director" not in cols:
                end = min(cols["cash"])
                if end < 1 or any(stripped(c) for c in header[:end]):
                    continue
                cols["director"] = list(range(end))
            # A cash-only caption supplies neither a total-pay field nor evidence of zero equity.
            classified_columns = sorted(cols)
            years = {m.group(1) or m.group(2) for m in TABLE_YEAR.finditer(title)}
            if not years:
                for block in context:
                    years = set(FISCAL.findall(block) or SERVICE_YEAR.findall(block))
                    if years:
                        break
            fiscal_year = int(next(iter(years))) if len(years) == 1 else None
            items, unresolved = [], 0
            for row in rows[hi + 1:]:
                groups = {
                    f: list(dict.fromkeys(stripped(row[i]) for i in ix if i < len(row) and stripped(row[i]) not in ("", "$")))
                    for f, ix in cols.items()
                }
                names = groups["director"]
                if len(names) != 1:
                    unresolved += int(any(groups[f] for f in groups.keys() - {"director"}))
                    continue
                name = re.sub(r"\s*\(\d{1,2}\)\s*$", "", names[0]).strip()
                if not name or not re.search(r"[A-Za-z]", name) or re.fullmatch(r"total[s]?|director[s]?", name, re.I):
                    continue
                result = {field: number(groups[field][0]) if len(groups.get(field, ())) == 1 else None
                          for field in ("cash", "stock", "options", "total")}
                if not any(v is not None for v in result.values()):
                    tokens = [value for f, values in groups.items() if f != "director" for value in values]
                    if not tokens or any(not re.fullmatch(r"[-–—−]|N/?A", v, re.I) for v in tokens):
                        unresolved += 1
                        continue
                discrepancies = (result["total"] is not None and
                                 sum(Decimal(result[f] or "0") for f in ("cash", "stock", "options")) >
                                 Decimal(result["total"]) + Decimal("1"))
                if discrepancies:
                    unresolved += 1
                    continue
                cells = [cell for cell in dict.fromkeys(row) if cell]
                items.append({"director_name_as_filed": name, **result,
                              "evidence_cells": [clean(cell) for cell in cells]})
            if items:
                candidates.append({"table_ordinal": ti + 1, "fiscal_year": fiscal_year,
                                   "context": context[:6], "rows": items, "unresolved_rows": unresolved,
                                   "classified_columns": classified_columns,
                                   "terms": award_terms(context[:5] + nearby_footnotes(table))})
                break
    if not candidates:
        return "review", {"reason": "no unambiguous director compensation table"}
    needs_review = len(candidates) != 1 or any(
        t["fiscal_year"] is None or t["unresolved_rows"] or
        not any(row["total"] is not None for row in t["rows"])
        for t in candidates
    )
    return ("review" if needs_review else "parsed"), {"tables": candidates}


def candidate_filings(cur, limit):
    cur.execute("SELECT to_regclass('director_equity.filings')")
    exists = cur.fetchone()[0]
    where = """AND NOT EXISTS (SELECT 1 FROM director_equity.filings AS e
        WHERE e.url = h.url AND e.parser_version = %s)""" if exists else ""
    cur.execute("""
        SELECT f.cikcode, f.accessionnumber, f.filingdate, h.url,
               h.content, h.encoding, h.content_type
        FROM filings f JOIN html_doc_cache h ON f.document_storage_url = h.url
        WHERE f.form = 'DEF 14A' AND h.content IS NOT NULL
        """ + where + """
        ORDER BY f.filingdate DESC, f.cikcode, f.accessionnumber
        LIMIT %s
        """, (VERSION, limit) if exists else (limit,))
    return cur.fetchall()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-config", default="db.conf")
    parser.add_argument("--limit", type=int, choices=range(1, 11), default=10, metavar="1..10")
    parser.add_argument("--dry-run", action="store_true", help="read cached filings without DDL or writes")
    args = parser.parse_args()
    import pgconnect
    from contextlib import closing

    counts = dict(parsed=0, review=0, unsupported=0, rows=0, terms=0)
    with closing(pgconnect.connect(args.database_config)) as conn:
        if args.dry_run:
            conn.set_session(readonly=True)
        with conn, conn.cursor() as cur:
            if not args.dry_run:
                cur.execute("SELECT pg_try_advisory_xact_lock(%s)", (LOCK,))
                if not cur.fetchone()[0]:
                    print("Director equity backfill already running")
                    return
                cur.execute(DDL)
            for cik, accession, filing_date, url, data, enc, mime in candidate_filings(cur, args.limit):
                if not mime or "html" not in mime.lower():
                    status, payload = "unsupported", {"reason": "not cached as HTML"}
                else:
                    try:
                        decoded = bytes(data).decode(enc or "utf-8")
                    except (LookupError, UnicodeError):
                        status, payload = "unsupported", {"reason": "unsupported document encoding"}
                    else:
                        status, payload = parse_filing(decoded)
                counts[status] += 1
                counts["rows"] += sum(len(t["rows"]) for t in payload.get("tables", []))
                counts["terms"] += sum(len(t["terms"]) for t in payload.get("tables", []))
                if not args.dry_run:
                    cur.execute("""
                        INSERT INTO director_equity.filings
                           (url, parser_version, cik, accession, filing_date, status, payload)
                        VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
                        ON CONFLICT (url, parser_version) DO NOTHING
                        """, (url, VERSION, cik, accession, filing_date, status, json.dumps(payload)))
    print("Director equity " + ("dry run: " if args.dry_run else "backfill: ") +
          ", ".join(f"{key}={value}" for key, value in counts.items()))


if __name__ == "__main__":
    main()
