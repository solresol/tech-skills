"""Post a Tech Skills cron report through a channel-specific Slack webhook."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import socket
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


JOB_NAMES = {
    "morningcron": "morning pipeline",
    "hourlycron": "batch retrieval",
    "eveningcron": "evening pipeline",
    "filingscron": "EDGAR filings refresh",
    "opendirector_prices": "OpenDirector price refresh",
    "board_research_ml": "board research ML pipeline",
}
REPORT_LINE = re.compile(
    r"\[[0-9TZ:-]+\] ((?:SUCCESS|FAILURE) [a-z0-9_. -]+ "
    r"\((?:exit \d+, )?took \d+s\))"
    r"|(Prepared \d+ OpenAI batch requests with estimated [\d,]+ prompt tokens "
    r"\(limit [\d,]+\)\.)"
    r"|(Submitted [\w.-]+ batch \d+ using [\w.-]+\.)"
    r"|((?:Prompt tokens: +\d+|Completion tokens: +\d+|Cost \(USD\): +[\d.]+))"
    r"|(ERROR: Retrieved \d+ batch\(es\) with \d+ failed request\(s\); "
    r"released \d+ queued row\(s\) for retry\.)"
    r"|(Retrieved \d+ batch\(es\), stored skills for \d+ filing\(s\) "
    r"and compensation for \d+ filing\(s\)\.)"
    r"|(Processed \d+ URLs successfully|Failed to process \d+ URLs)"
    r"|(Cost excluded \d+ response\(s\) without known pricing\.)"
    r"|(EDGAR index \d{4} Q[1-4]: \d+ missing, \d+ imported\.)"
    r"|(EDGAR refresh: \d+ filings imported, \d+ documents cached, \d+ unresolved\.)"
    r"|(EDGAR latest cached filing: \d{4}-\d{2}-\d{2}\.)"
    r"|(Another (?:OpenDirector price batch|board research ML pipeline) is still running; skipping)"
)
SECTOR_FAILURE = re.compile(r"ERROR:root:Failed to fetch sector for ([A-Z0-9.^=-]+):")


def build_report(job, started_at, exit_code, log_path):
    finished_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    status = "SUCCEEDED" if exit_code == 0 else "FAILED"
    lines = [
        f"Tech Skills {JOB_NAMES[job]} — {status}",
        f"job: tech-skills-{job} | run: {log_path.stem}",
        f"host: {socket.gethostname()} | reported_at: {finished_at}",
        f"elapsed: {max(0, int(time.time()) - started_at)}s | exit_code: {exit_code}",
    ]
    tickers = set()
    with log_path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            line = line.rstrip()
            match = REPORT_LINE.fullmatch(line)
            if match:
                lines.append(match.group(match.lastindex))
            sector_failure = SECTOR_FAILURE.match(line)
            if sector_failure:
                tickers.add(sector_failure[1])
    if tickers:
        examples = ", ".join(sorted(tickers)[:20])
        lines.append(f"Sector lookups failed for {len(tickers)} ticker(s): {examples}")
    lines.append(f"Full log: {log_path}")
    return "\n".join(lines)


def send_report(webhook_file, message):
    webhook = webhook_file.read_text().strip()
    parsed = urlsplit(webhook)
    if (
        parsed.scheme != "https"
        or parsed.netloc != "hooks.slack.com"
        or not parsed.path.startswith("/services/")
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError("Expected a Slack incoming webhook")
    request = Request(
        webhook,
        data=json.dumps({"text": message, "mrkdwn": False}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=8) as response:
        if response.read(100).strip() != b"ok":
            raise ValueError("Slack did not acknowledge the report")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", choices=JOB_NAMES)
    parser.add_argument("started_at", type=int)
    parser.add_argument("exit_code", type=int)
    parser.add_argument("log", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    webhook_file = Path(
        os.environ.get("TECHSKILLS_SLACK_WEBHOOK_FILE", "~/.config/techskills/slack-webhook")
    ).expanduser()
    try:
        message = build_report(args.job, args.started_at, args.exit_code, args.log)
        if args.dry_run:
            print(message)
        else:
            send_report(webhook_file, message)
    except HTTPError as exc:
        print(f"Slack report failed: HTTP {exc.code}", file=sys.stderr)
        return 1
    except (OSError, ValueError):
        print("Slack report failed: check webhook configuration, connectivity, and log", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
