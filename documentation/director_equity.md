# Director equity backfill pilot

Run `uv run extract_director_equity.py --limit 10` once per night with the
existing production database config, after the separate EDGAR ingest has
cached proxy documents. The job never contacts EDGAR or uses an API/model.
Start with `--dry-run` to count parses, review candidates and unsupported
documents without database writes. The cap is 10 cached DEF 14A filings
per invocation, newest first. It skips URLs already attempted by this
parser version and uses a PostgreSQL transaction lock against overlapping
invocations. Increment the parser version for an intentional reprocessing
pass after material improvements. Filings with partial or ambiguous data
are marked for review, not retried endlessly.

The owner-only schema `director_equity` stores the filing accession, URL,
parser version, filing date, table ordinal, fiscal year only when supported
in the text, and raw header-aligned cells for audit. It is not a public
export or a chart data source. Preserve the schema exclusion from public
database dumps. Dollar amounts are strings to preserve the exact decimal
value. A literal 0 stays zero; blank, dash or a missing column stays
null. Stock and option amounts are the as-reported award values, ordinarily
aggregate grant-date fair value in this table, not proceeds or the share
price on vesting. No cash-only table is promoted to a total-pay observation.

Nearby footnotes and compensation context are extracted separately, with
evidence. Immediate vesting, later vesting, option exercise/strike prices,
and any explicitly stated vesting-date prices are distinct fields. Some
terms apply to plans or tiers rather than specific directors; these
signals are deliberately not assigned to individual rows. Never infer a
vest date, vesting-date price, or option strike from the award value.
Before analysing those terms, manually check a labelled sample and agree a
grant-level schema and coverage threshold; add targeted fallback extraction
only if the pilot demonstrates a useful need.
