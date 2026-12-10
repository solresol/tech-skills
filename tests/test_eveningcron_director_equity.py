"""Test the backfill's place in the cron without running production jobs."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DirectorEquityCronTests(unittest.TestCase):
    def simulate(self, *, fail_equity=False, fail_site=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ("eveningcron.sh", "cron_reporting.sh"):
                shutil.copy2(ROOT / name, root)
            home = root / "home"
            bindir = home / ".local/bin"
            bindir.mkdir(parents=True)
            commands = {
                "uv": """case "$*" in
                  "run extract_director_equity.py --limit 10") exit "$EQUITY_STATUS";;
                  "run boards_website_generator.py") exit "$SITE_STATUS";;
                  *) exit 0;;
                esac""",
                "rsync": "exit 0",
                "python3": "exit 0",
                "git": "echo mock-head",
                "date": 'if [[ "$1" == +%u ]]; then echo 4; else exec /bin/date "$@"; fi',
            }
            calls = root / "calls"
            for name, body in commands.items():
                exe = bindir / name
                exe.write_text(f'#!/bin/bash\n'
                               f'printf "%s\\n" "{name} $*" >> "$MOCK_CALLS"\n'
                               f'{body}\n')
                exe.chmod(0o755)
            result = subprocess.run(
                ["bash", str(root / "eveningcron.sh")],
                env=dict(os.environ, HOME=str(home), MOCK_CALLS=str(calls),
                         EQUITY_STATUS=str(int(fail_equity)), SITE_STATUS=str(int(fail_site))),
                capture_output=True, text=True, timeout=10,
            )
            self.assertEqual((result.stdout, result.stderr), ("", ""))
            return result.returncode, calls.read_text().splitlines()

    def test_backfill_has_cap_and_failure_cannot_cancel_publication(self):
        exit_code, calls = self.simulate(fail_equity=True)
        self.assertEqual(exit_code, 1)
        publish, = (line for line in calls if line.startswith("rsync -a boards-website"))
        backfill = "uv run extract_director_equity.py --limit 10"
        self.assertEqual(calls.count(backfill), 1)
        self.assertLess(calls.index(publish), calls.index(backfill))

    def test_backfill_still_runs_when_generator_fails_without_publishing(self):
        exit_code, calls = self.simulate(fail_site=True)
        self.assertEqual(exit_code, 1)
        self.assertIn("uv run extract_director_equity.py --limit 10", calls)
        self.assertFalse(any(line.startswith("rsync ") for line in calls))
