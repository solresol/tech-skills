from extract_director_equity import award_terms, number, parse_filing


def filing(title="Director Compensation for Fiscal Year 2025", cash="12,000", equity="20,000", total="32,000"):
    return f"""
    <h2>{title}</h2>
    <table><tr><th>Name</th><th colspan="2">Fees Earned or Paid in Cash ($)</th>
    <th colspan="2">Stock Awards ($)<sup>(2)</sup></th><th>Option Awards ($)</th><th>Total ($)</th></tr>
    <tr><td>Example Director<sup>(1)</sup></td><td>$</td><td>{cash}</td><td>$</td>
       <td>{equity}</td><td>0</td><td>{total}</td></tr>
    <tr><td>Second Director</td><td></td><td>20,000</td><td></td><td>—</td>
       <td>—</td><td>20,000</td></tr></table>
    <p>(2) Awards vest on the first anniversary of the grant date.
       The exercise price was $17.20 per share.</p>
    """


def test_cols_footnotes_and_explicit_zero():
    status, result = parse_filing(filing())
    assert status == "parsed"
    table, = result["tables"]
    assert table["fiscal_year"] == 2025
    first, second = table["rows"]
    assert first["director_name_as_filed"] == "Example Director"
    assert first["cash"] == "12000"
    assert first["stock"] == "20000"
    assert first["options"] == "0"
    assert first["total"] == "32000"
    assert "(1)" in first["evidence_cells"][0]
    assert second["stock"] is None
    assert second["options"] is None
    term, = table["terms"]
    assert term["vesting"] == "later"
    assert term["scope"] == "table_context_unattributed"
    assert term["explicit_exercise_prices"] == ["17.20"]


def test_rejects_non_director_tables_and_misalignment():
    assert parse_filing(filing(title="Executive Pay in Fiscal Year 2025"))[1].get("tables") is None
    status, result = parse_filing(filing(total="15,000"))
    assert status == "review"
    table, = result["tables"]
    assert len(table["rows"]) == 1
    assert table["unresolved_rows"] == 1


def test_fiscal_year_never_inferred_from_filing_date():
    status, result = parse_filing(filing(title="Director Compensation"))
    assert status == "review"
    assert result["tables"][0]["fiscal_year"] is None


def test_use_only_explicit_exercise_price_and_timing():
    assert number("—") is None
    assert number("") is None
    assert number("0") == "0"
    assert number("23,000(2)") == "23000"
    assert number("not available") is None
    a, b, c = award_terms([
        "Units vest immediately; fair value was $15.",
        "The options were vested and had a strike price of $8.50.",
        "Units vest over 2 years.",
    ])
    assert a["vesting"] == "immediate" and a["explicit_exercise_prices"] == []
    assert b["vesting"] is None and b["explicit_exercise_prices"] == ["8.50"]
    assert c["vesting"] == "later" and c["explicit_exercise_prices"] == []


def test_unlabelled_name_column_and_numbered_sec_footnote_table():
    html = filing(title="2025 Director Compensation Table").replace("<th>Name</th>", "<th>\u200b</th>")
    html = html[:html.index("<p>(2)")] + """
    <table><tr><td>(2)</td><td>RSUs vest immediately. The vesting-date share price was $11.50.</td></tr></table>
    """
    status, result = parse_filing(html)
    assert status == "parsed"
    table, = result["tables"]
    term, = table["terms"]
    assert table["fiscal_year"] == 2025
    assert table["rows"][0]["director_name_as_filed"] == "Example Director"
    assert term["explicit_vesting_date_prices"] == ["11.50"]
    assert term["explicit_exercise_prices"] == []


def test_cash_only_table_never_infers_equity_or_total():
    status, result = parse_filing("""
    <h3>Director Compensation for 2025</h3>
    <table><tr><th>Name</th><th>Total Fees Earned or Paid in Cash ($)</th></tr>
    <tr><td>Example Director</td><td>15,500</td></tr></table>
    """)
    assert status == "review"
    row, = result["tables"][0]["rows"]
    assert row["cash"] == "15500"
    assert row["stock"] is row["options"] is row["total"] is None
