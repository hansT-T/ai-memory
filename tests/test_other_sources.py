import json
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from other_sources import agy_discover


class AntigravityTests(unittest.TestCase):
    def setUp(self):
        home = TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        self.root = self.home / ".gemini" / "antigravity"
        self.db = self.root / "conversation_summaries.db"

    def write_log(self, sid, *rows, full=False):
        logs = self.root / "brain" / sid / ".system_generated" / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        path = logs / ("transcript_full.jsonl" if full else "transcript.jsonl")
        with path.open("wb") as handle:
            for row in rows:
                data = row if isinstance(row, bytes) else json.dumps(row).encode()
                handle.write(data + b"\n")
        return path

    def test_only_visible_complete_text_and_explicit_input(self):
        self.write_log("one", {"type": "USER_INPUT", "content": "truncated"})
        question = {
            "type": "USER_INPUT", "source": "USER_EXPLICIT", "step_index": 0,
            "created_at": "2025-01-01T00:00:00.123456789Z",
            "content": "<USER_REQUEST>提问</USER_REQUEST><ADDITIONAL_METADATA>context",
        }
        self.write_log(
            "one", question, question,
            {"type": "SYSTEM_MESSAGE", "content": "hidden"},
            {"type": "USER_INPUT", "source": "SYSTEM", "content": "hidden"},
            {"type": "GENERIC", "content": "tool result"},
            {"type": "CHECKPOINT", "content": "summary"},
            {"type": "PLANNER_RESPONSE", "thinking": "hidden", "tool_calls": [{}]},
            {"type": "PLANNER_RESPONSE", "source": "MODEL", "step_index": 4,
             "created_at": "2025-01-01T08:00:01+08:00", "thinking": "hidden",
             "content": "<thinking>hidden</thinking>\n回答", "tool_calls": [{}]},
            full=True,
        )
        item, = agy_discover(self.home)
        self.assertEqual((item["id"], item["title"], item["project"]), ("one", "提问", ""))
        self.assertEqual(list(item["load"]()), [
            {"role": "user", "ts": 1735689600.123456, "text": "提问"},
            {"role": "assistant", "ts": 1735689601.0, "text": "回答"},
        ])

    def test_metadata_and_incremental_version(self):
        path = self.write_log("one", {"type": "USER_INPUT", "content": "first"})
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("CREATE TABLE conversation_summaries(conversation_id, title, workspace_uris)")
            conn.execute("INSERT INTO conversation_summaries VALUES (?, ?, ?)", (
                "one", "title", json.dumps(["ssh://remote/work", "file:///tmp/example%20project"]),
            ))
            conn.commit()
            original, = agy_discover(self.home)
            self.assertEqual(original["project"], "/tmp/example project")
            self.assertEqual(original["title"], "title")
            unchanged, = agy_discover(self.home)
            self.assertEqual(original["version"], unchanged["version"])
            conn.execute("UPDATE conversation_summaries SET title='renamed'")
            conn.commit()
            updated, = agy_discover(self.home)
            self.assertNotEqual(updated["version"], original["version"])
        with path.open("a") as stream:
            stream.write('{"type": "PLANNER_RESPONSE", "content": "next"}\n')
        changed, = agy_discover(self.home)
        self.assertNotEqual(changed["version"], updated["version"])
        self.assertEqual(len(list(changed["load"]())), 2)

    def test_missing_sources_corrupt_data_empty_sessions_and_independent_loaders(self):
        self.assertEqual(list(agy_discover(self.home)), [])
        self.assertFalse(self.root.exists())
        self.write_log("bad", {"type": "USER_INPUT", "content": " "}, b"not JSON")
        self.write_log("a", b"\xff", full=True)
        self.write_log(
            "a", [], None, {"type": "USER_INPUT", "content": ["bad"]},
            {"type": "USER_INPUT", "content": "a<USER_SETTINGS_CHANGE>metadata",
             "step_index": [], "created_at": "bad"},
            b"{truncated",
            {"type": "PLANNER_RESPONSE", "content": "answer", "timestamp": 1735689600000},
        )
        self.write_log("b", {"type": "USER_INPUT", "content": "b"})
        self.db.write_bytes(b"broken")
        a, b = agy_discover(self.home)
        self.assertEqual((a["id"], b["id"]), ("a", "b"))
        self.assertEqual([m["text"] for m in b["load"]()], ["b"])
        messages = list(a["load"]())
        self.assertEqual([m["text"] for m in messages], ["a", "answer"])
        self.assertEqual(messages[0]["ts"], 0)
        self.assertEqual(messages[1]["ts"], 1735689600.0)
        self.assertEqual(self.db.read_bytes(), b"broken")


if __name__ == "__main__":
    unittest.main()
