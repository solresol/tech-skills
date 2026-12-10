"""Generate an aggregate, filing-based director pay and share-price explorer."""
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
from statistics import median

MIN_ISSUERS = 10
BANDS = (
    (0, 50_000, "Under $50k"),
    (50_000, 100_000, "$50k–$100k"),
    (100_000, 200_000, "$100k–$200k"),
    (200_000, 400_000, "$200k–$400k"),
    (400_000, float("inf"), "$400k and up"),
)
ALL_SECTOR_BANDS = BANDS[:3] + (
    (200_000, 250_000, "$200k–$250k"),
    (250_000, 300_000, "$250k–$300k"),
    (300_000, 350_000, "$300k–$350k"),
    (350_000, 400_000, "$350k–$400k"),
) + BANDS[4:]
BACKGROUNDS = ("Software background found", "No software background found", "Unclear")
OUTPUT_NAME = "director-pay.html"

# Take the earliest filing per calendar day, then choose the partner filing
# nearest to 365 days *before* considering price or compensation availability.
# Restrict to issuers with one current ticker and tickers with one issuer.
QUERY = r"""
WITH tickers AS (
  SELECT cikcode, min(ticker) AS ticker FROM cik_to_ticker
   GROUP BY cikcode HAVING count(*) = 1
), unique_tickers AS (
  SELECT ticker FROM cik_to_ticker GROUP BY ticker HAVING count(*) = 1
), annual AS MATERIALIZED (
  SELECT DISTINCT ON (cikcode, filingdate) cikcode, accessionnumber, filingdate,
         document_storage_url
    FROM filings
   WHERE form = 'DEF 14A' AND filingdate IS NOT NULL
   ORDER BY cikcode, filingdate, accessionnumber
), starts AS MATERIALIZED (
  SELECT a.*, t.ticker, p0.close_price AS first_close
    FROM annual a
    JOIN tickers t USING (cikcode)
    JOIN unique_tickers ut USING (ticker)
    JOIN stock_prices p0 ON p0.ticker = t.ticker AND p0.price_date = a.filingdate
    JOIN director_compensation dc ON dc.url = a.document_storage_url AND dc.processed
   WHERE p0.close_price > 0 AND p0.close_price < 'Infinity'::numeric
     AND EXISTS (SELECT 1 FROM director_details d WHERE d.url = dc.url AND d.compensation > 0)
), partners AS MATERIALIZED (
  SELECT DISTINCT ON (a.cikcode, a.filingdate) a.*, b.filingdate AS next_filing
    FROM starts a
    JOIN annual b ON b.cikcode = a.cikcode AND b.filingdate - a.filingdate BETWEEN 300 AND 430
   ORDER BY a.cikcode, a.filingdate, abs(b.filingdate - a.filingdate - 365), b.filingdate, b.accessionnumber
), counts AS (
  SELECT a.cikcode, a.accessionnumber, a.filingdate, a.next_filing,
         a.document_storage_url, coalesce(nullif(btrim(s.sector), ''), 'Unknown') AS sector,
         (p1.close_price / a.first_close - 1) * 100 AS change
    FROM partners a
    JOIN stock_prices p1 ON p1.ticker = a.ticker AND p1.price_date = a.next_filing
    LEFT JOIN ticker_sector s ON s.ticker = a.ticker
   WHERE p1.close_price > 0 AND p1.close_price < 'Infinity'::numeric
), public_names AS (
  SELECT m.cikcode, m.accessionnumber,
         upper(regexp_replace(btrim(m.director_name), '[[:space:]]+', ' ', 'g')) AS name_key,
         CASE WHEN bool_and(m.software_background IS TRUE) THEN true
              WHEN bool_and(m.software_background IS FALSE) THEN false END AS software_background
    FROM board_publication.public_mentions m
    JOIN counts c USING (cikcode, accessionnumber)
   GROUP BY m.cikcode, m.accessionnumber, name_key
  HAVING count(DISTINCT m.identity_key) = 1
), pay AS (
  SELECT c.cikcode, c.filingdate, c.next_filing, c.sector, c.change,
         n.software_background, n.name_key, min(d.compensation) AS compensation
    FROM counts c
    JOIN director_compensation dc ON dc.url = c.document_storage_url AND dc.processed
    JOIN director_details d ON d.url = dc.url
    JOIN public_names n ON n.cikcode = c.cikcode AND n.accessionnumber = c.accessionnumber
         AND n.name_key = upper(regexp_replace(btrim(d.name), '[[:space:]]+', ' ', 'g'))
   WHERE d.role ~* '(non[- ]?(employee|executive)|independent|outside)'
     AND d.role !~* '(former|emeritus|ceo|cfo|chief executive|chief financial)'
   GROUP BY c.cikcode, c.filingdate, c.next_filing, c.sector, c.change, n.software_background, n.name_key
  HAVING count(d.compensation) = count(*) AND min(d.compensation) > 0
     AND min(d.compensation) = max(d.compensation)
)
SELECT cikcode, filingdate, next_filing, sector, change, software_background, compensation
  FROM pay ORDER BY cikcode, filingdate
"""


def summarize(rows):
    """Return only coarse aggregates of issuer–filing windows, never microdata."""
    windows = defaultdict(list)
    start_dates, end_dates = [], []
    for issuer, start, end, sector, change, technical, compensation in rows:
        if compensation <= 0:
            continue
        skill = BACKGROUNDS[0] if technical is True else BACKGROUNDS[1] if technical is False else BACKGROUNDS[2]
        for sector_key in ("all", f"sector:{sector}"):
            for skill_key in ("All director backgrounds", skill):
                windows[(sector_key, skill_key, issuer, start, end, float(change))].append(int(compensation))
        start_dates.append(start)
        end_dates.append(end)

    bins = defaultdict(list)
    for (sector, skill, issuer, _start, _end, change), fees in windows.items():
        mid = median(fees)
        for lower, upper, label in ALL_SECTOR_BANDS if sector == "all" else BANDS:
            if lower <= mid < upper:
                bins[(sector, skill, label)].append((issuer, change))
                break

    result = {}
    for (sector, skill, label), values in sorted(bins.items()):
        unique_issuers = {issuer for issuer, change in values}
        if len(unique_issuers) < MIN_ISSUERS:
            continue
        result.setdefault(sector, {}).setdefault(skill, {})[label] = {
            "return": round(median(change for issuer, change in values), 1),
            "issuers": len(unique_issuers),
            "windows": len(values),
        }

    period = None
    if result and start_dates:
        # Broad date context only: never disclose a small cell's exact dates.
        period = [min(start_dates).year, max(end_dates).year]
    return {
        "bands": [label for _, _, label in BANDS],
        "all_sector_bands": [label for _, _, label in ALL_SECTOR_BANDS],
        "backgrounds": ["All director backgrounds", *BACKGROUNDS],
        "data": result,
        "years": period,
        "minimum": MIN_ISSUERS,
    }


HTML = """<!doctype html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Director Pay and Share Prices</title>
<link rel="stylesheet" href="css/style.css">
<style>
main.pay { max-width: 64rem; margin: auto; padding: 1.2rem; color: #142b35; }
.pay .intro { font-size:1.15rem; max-width: 46rem; line-height:1.5; }
.pay .label { font-size:.83rem; letter-spacing:.08em; color:#356070; font-weight:700; text-transform:uppercase; }
.pay fieldset { border:0; padding:0; display:flex; gap:1rem; flex-wrap:wrap; }
.pay select { font:inherit; padding:.4rem; width:100%; }
.pay .controls { color:#142b35; background:#edf5f6; padding:1rem; border-radius:.5rem; }
.pay label { display:block; min-width: min(100%, 14rem); }
.pay figure { margin:1.5rem 0; }
.pay .bars { display:grid; gap:.7rem; margin:.75rem 0; }
.pay .point { display:grid; grid-template-columns: minmax(6rem,1fr) minmax(8rem,3fr) 4rem; align-items:center; gap:.5rem; }
.pay .track {position:relative; background:#e7eef0; height:1.45rem; color:#142b35; }
.pay .track::after {content:""; width:1px; background:#425664; position:absolute; left:50%; top:0; bottom:0;}
.pay .fill {position:absolute; height:100%; background:#147d76; }
.pay .fill.neg { background:#964231; }
.pay .scroll { overflow-x:auto; }
.pay table { width:100%; border-collapse:collapse; }
.pay td,.pay th { text-align:left; padding:.55rem; border-bottom:1px solid #d4e2e5; }
.pay details,.pay aside { line-height:1.5; margin-top:1.5rem; color:#142b35; }
</style></head>
<body><main class="pay">
<p><a href="index.html">Board director directory</a> · <a href="analysis.html">Stock analysis</a></p>
<p class="label">US proxy filings · exploratory research</p>
<h1>Director pay and share prices</h1>
<p class="intro">How did share prices move after companies disclosed different levels of director pay?</p>
<p id="coverage">Filing-to-filing price change · generated __DATE__ UTC</p>
<div class="controls">
<fieldset><legend class="label">Compare groups</legend>
<label>Sector <select id="sector"><option value="all">All sectors</option></select></label>
<label>Director background <select id="background"></select></label>
</fieldset>
<p>Founder background: <strong>Not classified</strong>. The filing data measures evidence of director software experience, not who founded the company.</p>
</div>
<figure>
<figcaption id="chart-title">Median subsequent share-price change by pay band</figcaption>
<p id="message" aria-live="polite"></p>
<div class="bars" id="bars" aria-hidden="true"></div>
<div class="scroll"><table aria-labelledby="chart-title">
<thead><tr><th scope="col">Annual pay (USD)</th><th scope="col">Median price change</th><th scope="col">Issuers</th><th scope="col">Filing windows</th></tr></thead>
<tbody id="results"></tbody></table></div>
</figure>
<noscript><p>Turn on JavaScript to view the aggregated chart and table.</p></noscript>
<details open><summary>How to read this chart</summary>
<p>Pay is the model-extracted total disclosed in the starting annual proxy statement (DEF 14A), not its cash or equity breakdown. We use positive amounts for directors whose extracted roles indicate outside service, and include only unambiguously matched public directory records. Missing or zero pay is excluded because the old extraction cannot always distinguish them.</p>
<p>For each issuer and window, directors in the selected group are represented by their median pay, so a large board does not multiply that issuer’s return. An issuer can still contribute more than one annual window. The price change uses the stored close on the starting filing date and the close on the DEF 14A date nearest one year later (300–430 days). Issuers with ambiguous ticker mappings and windows missing either close are excluded. Tickers and sectors are from the database today, not necessarily as of the filing date.</p>
<p>These are stored closing prices, not dividend-adjusted or market-adjusted total returns. Pay was generally earned before disclosure, and the chart compares pay levels, not pay rises. Results can reflect issuer size, sector, imperfect identity or compensation extraction, and data coverage. They do not imply that a director or their remuneration caused a price move.</p>
<p>Each published cell requires at least 10 distinct issuers. The all-sector view uses narrower bands between $200k and $400k; individual sectors use the wider band to support more comparisons. No company-level or director-level observations are published.</p>
</details>
</main>
<script id="summary" type="application/json">__DATA__</script>
<script>
const summary=JSON.parse(document.getElementById('summary').textContent);
const sector=document.getElementById('sector'), background=document.getElementById('background');
const option=(select,value,label)=>{const o=document.createElement('option');o.value=value;o.textContent=label;select.append(o);};
for(const s of Object.keys(summary.data)) if(s.startsWith('sector:')) option(sector,s,s.substring(7));
for(const b of summary.backgrounds) option(background,b,b);
if(summary.years) document.getElementById('coverage').append(' · Filing years '+summary.years.join('–'));
const maximum=Math.max(5,...Object.values(summary.data).flatMap(a=>Object.values(a)).flatMap(a=>Object.values(a)).map(p=>Math.abs(p.return)));
function render(){
 const points=summary.data[sector.value]?.[background.value]||{};
 const results=document.getElementById('results'),bars=document.getElementById('bars');
 results.replaceChildren(); bars.replaceChildren();
 document.getElementById('message').textContent=Object.keys(points).length?'':'No pay band meets the '+summary.minimum+'-issuer minimum in this group.';
 for(const band of (sector.value==='all'?summary.all_sector_bands:summary.bands)){
 const p=points[band],tr=results.insertRow();
 const heading=document.createElement('th');heading.scope='row';heading.textContent=band;tr.append(heading);
 const change=p?(p.return>0?'+':'')+p.return.toFixed(1)+'%':'Not published';
 for(const value of [change,p?.issuers??'–',p?.windows??'–']) tr.insertCell().textContent=value;
 if(!p) continue;
 const point=document.createElement('div');point.className='point';
 const title=document.createElement('span');title.textContent=band;
 const track=document.createElement('div');track.className='track';
 const fill=document.createElement('div');fill.className='fill'+(p.return<0?' neg':'');
 const size=50*Math.abs(p.return)/maximum;
 fill.style.width=size+'%';fill.style.left=(p.return<0?50-size:50)+'%';track.append(fill);
 const label=document.createElement('strong');label.textContent=change;
 point.append(title,track,label);bars.append(point);
 }
}
sector.addEventListener('change',render);background.addEventListener('change',render);render();
</script></body></html>
"""


def generate_director_pay_page(output_dir, conn):
    with conn.cursor() as cursor:
        cursor.execute(QUERY)
        summary = summarize(cursor)
    # Prevent data from terminating the script element even if a source sector is hostile.
    payload = json.dumps(summary, ensure_ascii=True).replace("<", "\\u003c")
    today = datetime.now(timezone.utc).date().isoformat()
    page = Path(output_dir) / OUTPUT_NAME
    page.write_text(HTML.replace("__DATE__", today).replace("__DATA__", payload), encoding="utf-8")
    return page
