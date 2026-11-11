import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import openai
import openai_key
import pgconnect


def test_compensation_and_skills_for_same_filing_go_to_distinct_tables(monkeypatch):
    url = "https://example.org/filing"
    skills = {"directors": [{"name": "Test Director", "software_background": True}]}
    compensation = {"directors": [{"name": "Test Director", "compensation": 42000}]}

    def batch_output(arguments):
        return SimpleNamespace(text=json.dumps({
            "custom_id": url,
            "response": {
                "status_code": 200,
                "body": {"choices": [{"message": {"tool_calls": [
                    {"function": {"arguments": json.dumps(arguments)}}
                ]}}]},
            },
        }))

    client = MagicMock()
    client.batches.retrieve.return_value = SimpleNamespace(
        status="completed", error_file_id=None, output_file_id="result"
    )
    client.files.content.side_effect = [batch_output(compensation), batch_output(skills)]
    monkeypatch.setattr(openai, "OpenAI", lambda **kwargs: client)
    monkeypatch.setattr(openai_key, "load_openai_api_key", lambda path: "test-key")

    batches, lookup, update = MagicMock(), MagicMock(), MagicMock()
    batches.__iter__.return_value = iter([(10, "compensation"), (11, "skills")])
    lookup.fetchone.side_effect = [(1, "accession"), (False,), (1, "accession"), None]
    update.fetchone.side_effect = [(None,), (42,), (None,)]
    connection = MagicMock()
    connection.cursor.side_effect = [batches, lookup, update]
    monkeypatch.setattr(pgconnect, "connect", lambda config: connection)
    monkeypatch.setattr(sys, "argv", ["batchfetch.py"])

    runpy.run_path(str(Path(__file__).resolve().parents[1] / "batchfetch.py"))

    raw_writes = []
    detail_writes = []
    for call in update.execute.call_args_list:
        sql = call.args[0]
        if "INSERT INTO director_extraction_raw" in sql:
            raw_writes.append(json.loads(call.args[1][2]))
        if "INSERT INTO director_details" in sql:
            detail_writes.append(call.args[1])
    assert raw_writes == [skills]
    assert len(detail_writes) == 1
    assert detail_writes[0][0] == url
    assert detail_writes[0][5] == 42000
