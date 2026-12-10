#!/usr/bin/env python

import os
import argparse
import urllib.parse
import json
import hashlib
from datetime import datetime, timedelta
from math import ceil
import jinja2
import shutil
import pgconnect
import network_pages
import board_stock_analysis
import director_pay_analysis


def create_output_directory(output_dir):
    """Create output directory structure."""
    if os.path.exists(output_dir):
        # Don't delete existing directory, just make sure subdirectories exist
        os.makedirs(os.path.join(output_dir, "directors"), exist_ok=True)
        os.makedirs(os.path.join(output_dir, "css"), exist_ok=True)
        os.makedirs(os.path.join(output_dir, "js"), exist_ok=True)
    else:
        os.makedirs(output_dir)
        os.makedirs(os.path.join(output_dir, "directors"))
        os.makedirs(os.path.join(output_dir, "css"))
        os.makedirs(os.path.join(output_dir, "js"))


def encode_director_name(name):
    """Convert director name to URL-safe string."""
    # To-do. The real solution here is to collect all pairs of names
    # that have a high trigram overlap, together with everything we know
    # about them, and see if gpt-5.4-mini thinks they are the same person
    # At the moment, we have the problem that if one person has two spellings
    # we only write a file out for one of them (and it's random which).

    # Handle None value
    if name is None:
        return "unknown-director"
        
    # We don't handle Christopher O'Neill properly, because one spelling
    # uses ' and the other uses a non-ASCII symbol
    name = name.replace('"', '')
    name = name.replace("'", '')
    name = name.replace(',', '')
    name = name.replace('(', '')
    name = name.replace(')', '')
    # Make sure Claire Babineaux-Fontenot and Claire Baineaux- Fotenot are the same
    name = name.replace('- ', '-')
    # Make sure A. F. Sloan and A.F. Sloan are the same person
    name = name.replace('.', '. ')
    name = name.replace('.', '. ')
    old_name = None
    while old_name != name:
        old_name = name
        name = name.replace('  ', ' ')
    return urllib.parse.quote_plus(name.lower())


def director_sort_key(name):
    return "" if name is None else str(name)


def build_director_url_map(director_names):
    """Return stable unique URL slugs for director profile pages."""
    names_by_slug = {}
    for name in sorted(director_names, key=director_sort_key):
        names_by_slug.setdefault(encode_director_name(name), []).append(name)

    url_map = {}
    for slug, names in names_by_slug.items():
        if len(names) == 1:
            url_map[names[0]] = slug
            continue

        for name in names:
            hash_source = "" if name is None else str(name)
            digest = hashlib.sha1(hash_source.encode("utf-8")).hexdigest()[:8]
            url_map[name] = f"{slug}-{digest}"
    return url_map


def cleanup_stale_director_pages(output_dir, expected_filenames):
    """Remove generated director profile pages not expected in this run."""
    directors_dir = os.path.join(output_dir, "directors")
    if not os.path.isdir(directors_dir):
        return

    for filename in os.listdir(directors_dir):
        if not filename.endswith(".html"):
            continue
        if filename not in expected_filenames:
            os.remove(os.path.join(directors_dir, filename))


def create_css(output_dir):
    """Create CSS file for styling."""
    css_content = """
    :root {
        --primary-color: #2c3e50;
        --secondary-color: #3498db;
        --accent-color: #e74c3c;
        --background-color: #f9f9f9;
        --text-color: #333;
        --light-gray: #ecf0f1;
        --dark-gray: #7f8c8d;
        --tech-low: #cccccc;      /* Gray for non-tech */
        --tech-mid: #3498db;      /* Blue for medium tech */
        --tech-high: #2ecc71;     /* Green for high tech */
    }
    
    * {
        box-sizing: border-box;
        margin: 0;
        padding: 0;
    }
    
    body {
        font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
        line-height: 1.6;
        color: var(--text-color);
        background-color: var(--background-color);
        max-width: 1200px;
        margin: 0 auto;
        padding: 20px;
    }

    nav {
        margin-top: 15px;
    }

    .nav-links {
        display: flex;
        flex-wrap: wrap;
        gap: 12px;
        margin-top: 10px;
    }

    .nav-links a {
        display: inline-block;
        background-color: var(--secondary-color);
        color: white;
        padding: 8px 14px;
        border-radius: 5px;
        font-weight: 600;
    }

    .nav-links a:hover {
        text-decoration: none;
        background-color: var(--accent-color);
        color: white;
    }

    /* Tech score color classes */
    .tech-score-0 { color: var(--tech-low); }
    .tech-score-10 { color: rgb(204, 204, 220); }
    .tech-score-20 { color: rgb(178, 190, 230); }
    .tech-score-30 { color: rgb(152, 175, 240); }
    .tech-score-40 { color: rgb(126, 161, 245); }
    .tech-score-50 { color: rgb(100, 146, 237); }
    .tech-score-60 { color: rgb(89, 156, 225); }
    .tech-score-70 { color: rgb(78, 166, 213); }
    .tech-score-80 { color: rgb(67, 177, 201); }
    .tech-score-90 { color: rgb(56, 187, 189); }
    .tech-score-100 { color: var(--tech-high); }
    
    .tech-score-badge {
        display: inline-block;
        padding: 3px 8px;
        border-radius: 12px;
        background-color: var(--light-gray);
        color: var(--text-color);
        font-size: 0.8em;
        margin-left: 8px;
    }
    
    .tech-evidence {
        margin-top: 20px;
        background-color: rgba(46, 204, 113, 0.1);
        border-left: 3px solid var(--tech-high);
        padding: 15px;
        border-radius: 4px;
    }
    
    header {
        background-color: var(--primary-color);
        color: white;
        padding: 20px;
        margin-bottom: 20px;
        border-radius: 5px;
    }
    
    header h1 {
        margin: 0;
    }
    
    header p {
        margin-top: 10px;
        color: var(--light-gray);
    }
    
    a {
        color: var(--secondary-color);
        text-decoration: none;
    }
    
    a:hover {
        text-decoration: underline;
        color: var(--accent-color);
    }
    
    .container {
        background-color: white;
        border-radius: 5px;
        box-shadow: 0 2px 5px rgba(0, 0, 0, 0.1);
        padding: 20px;
        margin-bottom: 20px;
    }

    .intro-section h2,
    .info-card h2 {
        color: var(--primary-color);
        margin-bottom: 12px;
    }

    .intro-section p + p,
    .info-card p + p,
    .container p + p {
        margin-top: 12px;
    }

    .info-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
        gap: 20px;
        margin-bottom: 20px;
    }

    .info-card {
        height: 100%;
    }

    .metrics-grid {
        display: grid;
        grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
        gap: 20px;
        margin-top: 20px;
    }

    .metric-card {
        background-color: var(--light-gray);
        border-radius: 8px;
        padding: 20px;
        box-shadow: 0 1px 3px rgba(0, 0, 0, 0.1);
    }

    .metric-card h3 {
        margin-bottom: 10px;
        font-size: 1.1em;
        color: var(--primary-color);
    }

    .metric-card p {
        font-size: 1.4em;
        font-weight: bold;
    }

    .metric-card span {
        display: block;
        margin-top: 6px;
        font-size: 0.9em;
        color: var(--dark-gray);
    }

    .chart-container {
        margin-top: 20px;
    }

    .chart-container canvas {
        width: 100%;
        max-height: 420px;
    }

    .projection-note {
        margin-top: 15px;
        color: var(--dark-gray);
    }

    .link-list {
        margin-top: 12px;
        border-top: 1px solid var(--light-gray);
    }

    .feature-link-row {
        display: block;
        padding: 12px 0;
        border-bottom: 1px solid var(--light-gray);
        color: var(--text-color);
    }

    .feature-link-row:hover {
        text-decoration: none;
    }

    .feature-link-row strong {
        display: block;
        color: var(--secondary-color);
        margin-bottom: 3px;
    }

    .feature-link-row span {
        color: var(--dark-gray);
    }
    
    table {
        width: 100%;
        border-collapse: collapse;
        margin: 20px 0;
    }
    
    th, td {
        padding: 12px 15px;
        text-align: left;
        border-bottom: 1px solid var(--light-gray);
    }
    
    th {
        background-color: var(--light-gray);
        font-weight: bold;
    }
    
    tr:hover {
        background-color: rgba(236, 240, 241, 0.5);
    }
    
    .director-list {
        display: grid;
        grid-template-columns: repeat(auto-fill, minmax(250px, 1fr));
        gap: 15px;
        margin-top: 20px;
    }
    
    .director-card {
        background-color: white;
        border-radius: 5px;
        padding: 15px;
        box-shadow: 0 2px 5px rgba(0, 0, 0, 0.1);
        transition: transform 0.3s ease;
    }
    
    .director-card:hover {
        transform: translateY(-5px);
        box-shadow: 0 5px 15px rgba(0, 0, 0, 0.1);
    }
    
    .company-section {
        margin-top: 30px;
        margin-bottom: 20px;
    }
    
    .company-section h2 {
        color: var(--primary-color);
        border-bottom: 2px solid var(--light-gray);
        padding-bottom: 10px;
        margin-bottom: 20px;
    }
    
    .footnote {
        margin-top: 30px;
        padding-top: 20px;
        border-top: 1px solid var(--light-gray);
        color: var(--dark-gray);
        font-size: 0.9em;
    }
    
    .search-container {
        margin-bottom: 20px;
    }
    
    #directorSearch {
        width: 100%;
        padding: 10px;
        border: 1px solid var(--light-gray);
        border-radius: 5px;
        font-size: 16px;
    }
    
    .back-link {
        display: inline-block;
        margin-bottom: 20px;
    }
    
    .pagination {
        display: flex;
        justify-content: center;
        margin-top: 20px;
    }
    
    .pagination button {
        background-color: var(--light-gray);
        border: none;
        padding: 8px 16px;
        margin: 0 5px;
        cursor: pointer;
        border-radius: 5px;
    }
    
    .pagination button:hover {
        background-color: var(--secondary-color);
        color: white;
    }
    
    .pagination button.active {
        background-color: var(--primary-color);
        color: white;
    }
    """
    
    with open(os.path.join(output_dir, "css", "style.css"), "w") as f:
        f.write(css_content)


def create_js(output_dir):
    """Create JavaScript file for interactivity."""
    js_content = """
    document.addEventListener('DOMContentLoaded', function() {
        // Search functionality for directors
        const searchInput = document.getElementById('directorSearch');
        if (searchInput) {
            searchInput.addEventListener('input', function() {
                const searchTerm = this.value.toLowerCase();
                const directorCards = document.querySelectorAll('.director-card');
                
                directorCards.forEach(card => {
                    const directorName = card.textContent.toLowerCase();
                    if (directorName.includes(searchTerm)) {
                        card.style.display = '';
                    } else {
                        card.style.display = 'none';
                    }
                });
            });
        }
        
        // Sort tables by date if they exist
        const tables = document.querySelectorAll('table');
        tables.forEach(table => {
            // Sort table rows by first column (date) in descending order
            const rows = Array.from(table.querySelectorAll('tbody tr'));
            
            rows.sort((a, b) => {
                const dateA = new Date(a.cells[0].textContent);
                const dateB = new Date(b.cells[0].textContent);
                return dateB - dateA; // Descending order (newest first)
            });
            
            // Re-append the sorted rows
            const tbody = table.querySelector('tbody');
            rows.forEach(row => tbody.appendChild(row));
        });
    });
    """
    
    with open(os.path.join(output_dir, "js", "script.js"), "w") as f:
        f.write(js_content)


def setup_jinja_environment():
    """Setup Jinja2 templates."""
    # Create Jinja2 templates
    index_template = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Database of Software Skills in Corporate Board Directors</title>
    <link rel="stylesheet" href="css/style.css">
</head>
<body>
    <header>
        <h1>Database of Software Skills in Corporate Board Directors</h1>
        <p>A filing-based directory of directors at U.S. listed companies and the software experience described in their proxy statements.</p>
        <p>{{percent_complete|round(2)}}% of {{ '{:,}'.format(doc_cache_size) }} cached filings analysed</p>
        <p><strong>{{software_skills_percentage|round(1)}}%</strong> of directors in processed filings show software-background evidence</p>
        <nav>
            <div class="nav-links">
                <a href="progress.html">Processing Progress</a>
                <a href="network.html">Board Network</a>
                <a href="analysis.html">Stock Analysis</a>
            </div>
        </nav>
    </header>

    <div class="container intro-section">
        <h2>What this project is</h2>
        <p>This project tries to measure how often public-company directors are described as having meaningful software or technology experience.</p>
        <p>For each processed filing, the site extracts director biographies from SEC proxy statements and records whether the filing itself presents that director as having a software background. The Tech Score shown for each person is the share of processed mentions that were classified as software-background mentions.</p>
        <p>This website is not a hand-curated ranking or certification. It is a filing-based index of what companies say about their directors in public disclosures.</p>
        <p>If you think you have been misrepresented by this website, please contact <a href="mailto:gregb@industrial-linguistics.com">gregb@industrial-linguistics.com</a> so that we can figure out what went wrong.</p>
    </div>

    <div class="info-grid">
        <div class="container info-card">
            <h2>Where the data comes from</h2>
            <p>Company identities and filing metadata come from the SEC submissions bulk data. The evidence shown on director pages comes from DEF 14A proxy filings retrieved from EDGAR.</p>
            <p>Those filings are cleaned into text and turned into structured director records, so the site reflects public filing language rather than a commercial profile database.</p>
        </div>

        <div class="container info-card">
            <h2>Why the site is only partially complete</h2>
            <p>The backlog is large, and each filing has to be downloaded, cleaned, and processed through the extraction pipeline before it appears here.</p>
            <p>Right now the directory is based on {{ '{:,}'.format(accessions_processed) }} processed filings out of {{ '{:,}'.format(doc_cache_size) }} cached filings. If a director or company seems to be missing, that usually means its filings have not been analysed yet rather than that it was intentionally excluded. The <a href="progress.html">progress page</a> tracks that backlog.</p>
        </div>
    </div>

    <div class="container intro-section">
        <h2>Board network views</h2>
        <p>The network pages show companies connected by shared directors, with several reductions for dense clusters and the giant component.</p>
        <div class="link-list">
            <a class="feature-link-row" href="network.html">
                <strong>All Network Views</strong>
                <span>Start from the network index and choose a reduction.</span>
            </a>
            {% for link in network_page_links %}
            <a class="feature-link-row" href="{{ link.href }}">
                <strong>{{ link.title }}</strong>
                <span>{{ link.description }}</span>
            </a>
            {% endfor %}
        </div>
    </div>

    <div class="container intro-section">
        <h2>Share price analysis</h2>
        <p>The stock analysis page compares software-background board evidence with filing-to-filing share price movement using the prices currently loaded in the database.</p>
        <div class="link-list">
            <a class="feature-link-row" href="analysis.html">
                <strong>Software Skills vs Stock Growth</strong>
                <span>Distribution, regression, and sector-level exploratory results.</span>
            </a>
            <a class="feature-link-row" href="director-pay.html">
                <strong>Director Pay and Share Prices</strong>
                <span>Compare disclosed remuneration and subsequent price moves by sector and director background.</span>
            </a>
        </div>
    </div>
    
    <div class="container">
        <div class="search-container">
            <input type="text" id="directorSearch" placeholder="Search for a director...">
        </div>
        
        <div class="director-list">
            {% for director in directors %}
            <div class="director-card">
                {% set tech_score = director.tech_score|int %}
                {% set tech_class = "tech-score-" ~ (tech_score // 10 * 10) %}
                <a href="directors/{{ director.url }}.html" class="{{ tech_class }}">
                    {{ director.name }}
                    <span class="tech-score-badge">{{ tech_score }}</span>
                </a>
            </div>
            {% endfor %}
        </div>
    </div>
    
    <div class="container">
        <h2>About Tech Score</h2>
        <p>The Tech Score (0-100) reflects how often a director is described in processed filings as having software or technology expertise. Higher scores mean stronger and more repeated evidence in the filings we have already analysed.</p>
        <p>Color intensity reflects the score: gray (0) to blue (50) to green (100).</p>
    </div>
    
    <div class="footnote">
        <p>Source material: SEC submissions metadata and DEF 14A proxy filings from EDGAR. Last updated: {{ last_updated }}</p>
    </div>
    
    <script src="js/script.js"></script>
</body>
</html>"""

    director_template = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{ director_name }} - Corporate Board Profile</title>
    <link rel="stylesheet" href="../css/style.css">
</head>
<body>
    <header>
        <h1>{{ director_name }}</h1>
        <p>Corporate Board Profile</p>
        <p>Tech Score: <span class="tech-score-{{ tech_score_class }}">{{ tech_score }}</span>/100</p>
    </header>
    
    <a href="../index.html" class="back-link">← Back to All Directors</a>
    
    {% if tech_mentions and tech_mentions|length > 0 %}
    <div class="container company-section tech-evidence">
        <h2>Software Technology Evidence</h2>
        <p>{{ tech_mentions|length }} mention(s) identify {{ director_name }} as having software/technology expertise.</p>
        <table>
            <thead>
                <tr>
                    <th>Company</th>
                    <th>Filing Date</th>
                    <th>Evidence</th>
                    <th>Reason</th>
                </tr>
            </thead>
            <tbody>
                {% for mention in tech_mentions %}
                <tr>
                    <td>{{ mention.company_name }}</td>
                    <td><a href="{{ mention.document_storage_url }}" target="_blank">{{ mention.filingdate }}</a></td>
                    <td>{{ mention.source_excerpt }}</td>
                    <td>{{ mention.reason }}</td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
    {% endif %}
    
    {% for company_name, mentions in companies.items() if company_name != 'tech_mentions' %}
    <div class="container company-section">
        <h2>{{ company_name }}</h2>
        <table>
            <thead>
                <tr>
                    <th>Filing Date</th>
                    <th>Source Excerpt</th>
                </tr>
            </thead>
            <tbody>
                {% for mention in mentions %}
                <tr>
                    <td><a href="{{ mention.document_storage_url }}" target="_blank">{{ mention.filingdate }}</a></td>
                    <td>{{ mention.source_excerpt }}</td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
    {% endfor %}
    
    <div class="footnote">
        <p>Source material: SEC submissions metadata and DEF 14A proxy filings from EDGAR. Last updated: {{ last_updated }}</p>
    </div>
    
    <script src="../js/script.js"></script>
</body>
</html>"""

    progress_template = """<!DOCTYPE html>
<html lang=\"en\">
<head>
    <meta charset=\"UTF-8\">
    <meta name=\"viewport\" content=\"width=device-width, initial-scale=1.0\">
    <title>Processing Progress</title>
    <link rel=\"stylesheet\" href=\"css/style.css\">
    <script src=\"https://cdn.jsdelivr.net/npm/chart.js\"></script>
</head>
<body>
    <header>
        <h1>Processing Progress</h1>
        <p>Tracking extraction throughput and projection</p>
        <nav>
            <div class=\"nav-links\">
                <a href=\"index.html\">← Back to Directory</a>
                <a href=\"network.html\">Board Network</a>
                <a href=\"analysis.html\">Stock Analysis</a>
            </div>
        </nav>
    </header>

    <div class=\"container\">
        <h2>Summary</h2>
        <div class=\"metrics-grid\">
            <div class=\"metric-card\">
                <h3>Filings Processed</h3>
                <p>{{ '{:,}'.format(accessions_processed) }}</p>
                <span>of {{ '{:,}'.format(doc_cache_size) }} total</span>
            </div>
            <div class=\"metric-card\">
                <h3>Remaining Filings</h3>
                <p>{{ '{:,}'.format(remaining_filings) }}</p>
                <span>left to review</span>
            </div>
            <div class=\"metric-card\">
                <h3>Completion</h3>
                <p>{{ percent_complete|round(2) }}%</p>
                <span>last updated {{ last_updated }}</span>
            </div>
            <div class=\"metric-card\">
                <h3>7-Day Average</h3>
                {% if average_daily_rate is not none %}
                <p>{{ average_daily_rate|round(1) }}</p>
                <span>filings per day</span>
                {% else %}
                <p>—</p>
                <span>Not enough data yet</span>
                {% endif %}
            </div>
        </div>

        <div class=\"projection-note\">
            {% if projected_completion_date %}
            <p>
                At the recent pace (~{{ average_daily_rate|round(1) }} filings/day), projected completion is
                <strong>{{ projected_completion_date }}</strong>
                (about {{ remaining_days }} day{% if remaining_days != 1 %}s{% endif %} remaining).
            </p>
            {% else %}
            <p>Not enough recent data to project a completion date.</p>
            {% endif %}
        </div>

        {% if daily_labels %}
        <div class=\"chart-container\">
            <canvas id=\"dailyChart\"></canvas>
        </div>
        {% else %}
        <p class=\"projection-note\">No batch activity recorded yet.</p>
        {% endif %}
    </div>

    <div class=\"container\">
        <h2>Daily Filings Completed</h2>
        {% if daily_progress_table %}
        <table>
            <thead>
                <tr>
                    <th>Date</th>
                    <th>Filings Completed</th>
                </tr>
            </thead>
            <tbody>
                {% for row in daily_progress_table %}
                <tr>
                    <td>{{ row.day }}</td>
                    <td>{{ '{:,}'.format(row.filings_completed) }}</td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
        {% else %}
        <p>No daily completion data available.</p>
        {% endif %}
    </div>

    <div class=\"footnote\">
        <p>Source material: SEC submissions metadata and DEF 14A proxy filings from EDGAR. Last updated: {{ last_updated }}</p>
    </div>

    <script>
    document.addEventListener('DOMContentLoaded', function() {
        const labels = {{ daily_labels_json | safe }};
        const dataPoints = {{ daily_counts_json | safe }};
        if (labels.length > 0 && dataPoints.length > 0) {
            const canvas = document.getElementById('dailyChart');
            if (canvas) {
                const ctx = canvas.getContext('2d');
                new Chart(ctx, {
                    type: 'line',
                    data: {
                        labels: labels,
                        datasets: [{
                            label: 'Filings completed per day',
                            data: dataPoints,
                            fill: false,
                            borderColor: '#3498db',
                            backgroundColor: 'rgba(52, 152, 219, 0.2)',
                            tension: 0.2,
                            pointRadius: 3
                        }]
                    },
                    options: {
                        responsive: true,
                        maintainAspectRatio: false,
                        scales: {
                            y: {
                                beginAtZero: true,
                                ticks: {
                                    precision: 0
                                }
                            }
                        }
                    }
                });
            }
        } else {
            const chartElement = document.getElementById('dailyChart');
            if (chartElement && chartElement.parentElement) {
                chartElement.parentElement.style.display = 'none';
            }
        }
    });
    </script>
    <script src=\"js/script.js\"></script>
</body>
</html>"""

    # Setup Jinja2 environment
    templates = {
        'index': jinja2.Template(index_template),
        'director': jinja2.Template(director_template),
        'progress': jinja2.Template(progress_template)
    }

    return templates


def fetch_data(conn):
    """Fetch all required data from database."""
    cursor = conn.cursor()

    cursor.execute("select count(*) from html_doc_cache")
    row = cursor.fetchone()
    doc_cache_size = row[0]

    cursor.execute("select count(distinct accessionNumber) from director_extraction_raw")
    row = cursor.fetchone()
    accessions_processed = row[0]
    percent_complete = 100.0 * accessions_processed / doc_cache_size
    if percent_complete > 100:
        # There are some duplicate accessionNumbers
        percent_complete = 100.0
    
    # Query to get percentage of directors with software background
    cursor.execute("select avg(cast(software_background as int))*100.0 from board_publication.public_mentions")
    row = cursor.fetchone()
    software_skills_percentage = row[0]
    
    # Main query to get all director mentions with company info and tech background
    query = """
    SELECT 
        identity_key, display_name, profile_slug,
        company_name, 
        filingdate, 
        source_excerpt, 
        document_storage_url,
        software_background,
        reason
    FROM 
        board_publication.public_mentions
        JOIN filings USING (cikcode, accessionnumber) 
        JOIN cik2name USING (cikcode) 
    ORDER BY 
        display_name, identity_key, company_name, filingdate
    """
    cursor.execute(query)
    all_data = cursor.fetchall()
    
    # Query to get distinct directors with their tech scores for index page
    tech_score_query = """
    SELECT 
        identity_key,
        ROUND(100.0 * SUM(CASE WHEN software_background THEN 1 ELSE 0 END) / COUNT(*)) AS tech_score
    FROM 
        board_publication.public_mentions
    GROUP BY
        identity_key
    ORDER BY
        identity_key
    """
    cursor.execute(tech_score_query)
    directors = cursor.fetchall()

    daily_progress_query = """
    WITH snapshots AS (
        SELECT
            batch_id,
            when_checked::date AS day,
            MAX(number_completed) AS completed
        FROM batchprogress
        GROUP BY batch_id, day
    ),
    daily AS (
        SELECT
            batch_id,
            day,
            completed - LAG(completed, 1, 0) OVER (
                PARTITION BY batch_id
                ORDER BY day
            ) AS processed
        FROM snapshots
    )
    SELECT
        day,
        SUM(GREATEST(processed, 0)) AS filings_completed
    FROM daily
    GROUP BY day
    ORDER BY day
    """
    cursor.execute(daily_progress_query)
    daily_progress = cursor.fetchall()

    cursor.close()

    return (
        doc_cache_size,
        percent_complete,
        all_data,
        directors,
        software_skills_percentage,
        accessions_processed,
        daily_progress,
    )


def process_data(all_data):
    """Group publication observations by stable identity, never display name."""
    profiles = {}
    for key, name, slug, company, date, excerpt, url, has_tech, reason in all_data:
        profile = profiles.setdefault(key, {"name": name, "slug": slug,
                                            "companies": {"tech_mentions": []}})
        companies = profile["companies"]
        companies.setdefault(company, []).append({
            "filingdate": date, "source_excerpt": excerpt,
            "document_storage_url": url, "software_background": has_tech,
            "reason": reason,
        })
        if has_tech:
            companies["tech_mentions"].append({
                "company_name": company, "filingdate": date, "source_excerpt": excerpt,
                "document_storage_url": url, "reason": reason,
            })
    return profiles


def publication_url_map(profiles):
    """Use reviewed canonical slugs and preserve established legacy URLs."""
    legacy = [p["name"] for p in profiles.values() if not p["slug"]]
    legacy_slugs = build_director_url_map(legacy)
    urls = {key: p["slug"] or legacy_slugs[p["name"]] for key, p in profiles.items()}
    if len(set(urls.values())) != len(urls):
        raise ValueError("Reviewed director URL collides with another public profile")
    return urls


def generate_network_visualization(output_dir, conn):
    """Generate all network pages.

    Kept as a compatibility wrapper for callers that still invoke the old
    single-page function name.
    """
    network_pages.generate_network_pages(output_dir, conn)



def generate_website(output_dir, conn):
    """Generate the website."""
    # Fetch data
    (
        doc_cache_size,
        percent_complete,
        all_data,
        directors,
        software_skills_percentage,
        accessions_processed,
        daily_progress,
    ) = fetch_data(conn)

    # Process data
    director_profiles = process_data(all_data)

    # Create a dictionary to map director names to tech scores
    tech_scores = {director[0]: director[1] for director in directors}
    director_url_map = publication_url_map(director_profiles)

    # Prepare progress metrics
    daily_progress_records = [
        {
            'day': record[0],
            'filings_completed': record[1] if record[1] is not None else 0,
        }
        for record in daily_progress
        if record[0] is not None
    ]

    daily_progress_records.sort(key=lambda entry: entry['day'])

    daily_labels = [entry['day'].strftime("%Y-%m-%d") for entry in daily_progress_records]
    daily_counts = [int(entry['filings_completed']) for entry in daily_progress_records]

    recent_records = [entry for entry in daily_progress_records if entry['filings_completed'] is not None]
    recent_window = recent_records[-7:]
    average_daily_rate = None
    if recent_window:
        average_daily_rate = sum(entry['filings_completed'] for entry in recent_window) / len(recent_window)

    remaining_filings = max(doc_cache_size - accessions_processed, 0)
    projected_completion_date = None
    remaining_days = None
    if average_daily_rate and average_daily_rate > 0:
        remaining_days = ceil(remaining_filings / average_daily_rate) if remaining_filings > 0 else 0
        projected_completion_date = (datetime.now().date() + timedelta(days=remaining_days)).isoformat()

    daily_progress_table = [
        {
            'day': entry['day'].strftime("%Y-%m-%d"),
            'filings_completed': int(entry['filings_completed']),
        }
        for entry in sorted(daily_progress_records, key=lambda item: item['day'], reverse=True)
    ]

    # Setup Jinja2 templates
    templates = setup_jinja_environment()

    # Current date for "last updated"
    last_updated = datetime.now().strftime("%Y-%m-%d")
    
    # Generate index page with tech scores
    director_list = [
        {
            'name': director_profiles[key]['name'],
            'url': director_url_map[key],
            'tech_score': tech_scores.get(key, 0),
        } 
        for key in sorted(director_profiles, key=lambda k: (director_profiles[k]['name'], k))
    ]
    
    with open(os.path.join(output_dir, "index.html"), "w") as f:
        f.write(templates['index'].render(
            directors=director_list,
            last_updated=last_updated,
            percent_complete=percent_complete,
            doc_cache_size=doc_cache_size,
            software_skills_percentage=software_skills_percentage,
            accessions_processed=accessions_processed,
            network_page_links=network_pages.LANDING_NETWORK_PAGE_LINKS,
        ))

    with open(os.path.join(output_dir, "progress.html"), "w") as f:
        f.write(templates['progress'].render(
            accessions_processed=accessions_processed,
            doc_cache_size=doc_cache_size,
            remaining_filings=remaining_filings,
            percent_complete=percent_complete,
            last_updated=last_updated,
            average_daily_rate=average_daily_rate,
            projected_completion_date=projected_completion_date,
            remaining_days=remaining_days,
            daily_progress_table=daily_progress_table,
            daily_labels=daily_labels,
            daily_labels_json=json.dumps(daily_labels),
            daily_counts_json=json.dumps(daily_counts),
        ))

    # Generate director pages with tech evidence
    expected_director_filenames = {
        f"{url_safe_name}.html" for url_safe_name in director_url_map.values()
    }
    cleanup_stale_director_pages(output_dir, expected_director_filenames)

    for key in director_profiles:
        director_name = director_profiles[key]['name']
        companies = director_profiles[key]['companies']
        url_safe_name = director_url_map[key]
        tech_score = tech_scores.get(key, 0)
        tech_score_class = (tech_score // 10) * 10  # Round down to nearest 10
        
        # Get tech mentions for this director
        tech_mentions = companies.get('tech_mentions', [])
        
        with open(os.path.join(output_dir, "directors", f"{url_safe_name}.html"), "w") as f:
            f.write(templates['director'].render(
                director_name=director_name,
                companies=companies,
                tech_score=tech_score,
                tech_score_class=tech_score_class,
                tech_mentions=tech_mentions,
                last_updated=last_updated
            ))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Generate a website for US corporate board directors")
    parser.add_argument("--database-config", default="db.conf", help="Parameters to connect to the database")
    parser.add_argument("--output-directory", default="./boards-website", help="Directory to output the generated website")
    args = parser.parse_args()
    
    # Connect to database
    conn = pgconnect.connect(args.database_config)
    
    # Setup directory structure
    create_output_directory(args.output_directory)
    
    # Create CSS and JS files
    create_css(args.output_directory)
    create_js(args.output_directory)

    # Generate website
    generate_website(args.output_directory, conn)
    network_pages.generate_network_pages(args.output_directory, conn)
    board_stock_analysis.generate_stock_analysis(
        args.database_config,
        os.path.join(args.output_directory, "analysis.html"),
        public_only=True,
    )
    
    director_pay_analysis.generate_director_pay_page(args.output_directory, conn)

    # Close database connection
    conn.close()
