"""Exercise cron notification routing without contacting APIs or the database."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[1] / "hourlycron.sh"
SUCCESS = "Hourly batch check fetched completed batches successfully"


class HourlyCronTests(unittest.TestCase):
    def run_cron(self, batchcheck_status=0, batchfetch_status=0, slack_status=0):
        with tempfile.TemporaryDirectory(prefix="tech-skills-hourlycron-") as directory:
            root = Path(directory)
            script = root / "hourlycron.sh"
            shutil.copy2(SCRIPT, script)
            shutil.copy2(SCRIPT.with_name("cron_reporting.sh"), root)
            home = root / "home"
            bin_dir = home / ".local" / "bin"
            bin_dir.mkdir(parents=True)
            calls = root / "uv-calls.txt"
            uv = bin_dir / "uv"
            uv.write_text(
                "#!/bin/bash\n"
                'printf "%s\\n" "$*" >> "$MOCK_UV_CALLS"\n'
                'echo "mock uv stdout: $*"\n'
                'echo "mock uv stderr: $*" >&2\n'
                'case "$*" in\n'
                '  "run batchcheck.py") exit "$MOCK_BATCHCHECK_STATUS" ;;\n'
                '  "run batchfetch.py --show-costs") exit "$MOCK_BATCHFETCH_STATUS" ;;\n'
                '  *) exit 99 ;;\n'
                "esac\n"
            )
            uv.chmod(0o755)
            git = bin_dir / "git"
            git.write_text(
                "#!/bin/bash\n"
                '[ "$*" = "rev-parse HEAD" ] || exit 99\n'
                "echo mock-head\n"
            )
            git.chmod(0o755)
            python = bin_dir / "python3"
            python.write_text(
                "#!/bin/bash\n"
                'echo "mock Slack report: $2 exit=$4"\n'
                'exit "$MOCK_SLACK_STATUS"\n'
            )
            python.chmod(0o755)
            env = dict(
                os.environ,
                HOME=str(home),
                PATH="/usr/bin:/bin",
                MOCK_UV_CALLS=str(calls),
                MOCK_BATCHCHECK_STATUS=str(batchcheck_status),
                MOCK_BATCHFETCH_STATUS=str(batchfetch_status),
                MOCK_SLACK_STATUS=str(slack_status),
            )
            result = subprocess.run(
                ["bash", str(script)],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=10,
            )
            log = (root / "logs" / "hourlycron_latest.log").read_text()
            return result, calls.read_text().splitlines(), log

    def test_completed_batches_are_reported_to_slack_without_email_output(self):
        result, calls, log = self.run_cron()
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
        self.assertEqual(calls, ["run batchcheck.py", "run batchfetch.py --show-costs"])
        self.assertIn(SUCCESS, log)
        self.assertIn("mock Slack report: hourlycron exit=0", log)
        self.assertIn("mock uv stdout: run batchcheck.py", log)
        self.assertIn("mock uv stderr: run batchfetch.py --show-costs", log)

    def test_pending_batches_exit_quietly_without_fetching(self):
        result, calls, log = self.run_cron(batchcheck_status=3)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr, "")
        self.assertEqual(calls, ["run batchcheck.py"])
        self.assertIn("Hourly batch check found no completed batches; exiting quietly", log)
        self.assertNotIn("mock Slack report", log)
        self.assertNotIn(SUCCESS, log)

    def test_batchcheck_failure_preserves_exit_status_and_alert(self):
        result, calls, log = self.run_cron(batchcheck_status=7)
        self.assertEqual(result.returncode, 7)
        self.assertEqual(calls, ["run batchcheck.py"])
        self.assertEqual(result.stderr, "")
        self.assertIn("mock Slack report: hourlycron exit=7", log)
        self.assertIn("FAILURE uv run batchcheck.py (exit 7,", log)
        self.assertNotIn(SUCCESS, log)

    def test_batchfetch_failure_preserves_exit_status_and_alert(self):
        result, calls, log = self.run_cron(batchfetch_status=11)
        self.assertEqual(result.returncode, 11)
        self.assertEqual(calls, ["run batchcheck.py", "run batchfetch.py --show-costs"])
        self.assertEqual(result.stderr, "")
        self.assertIn("mock Slack report: hourlycron exit=11", log)
        self.assertIn("FAILURE uv run batchfetch.py (exit 11,", log)
        self.assertNotIn(SUCCESS, log)

    def test_slack_failure_emails_only_the_log_pointer(self):
        result, _, log = self.run_cron(batchfetch_status=11, slack_status=1)
        self.assertEqual(result.returncode, 11)
        self.assertEqual(result.stdout, "")
        self.assertRegex(
            result.stderr,
            r"^Tech Skills hourlycron exited 11\. Slack delivery failed\. See .*\.log on .*\.\n$",
        )
        self.assertIn("mock Slack report: hourlycron exit=11", log)


if __name__ == "__main__":
    unittest.main()
