"""Synthetic Codex stores only. No access to the developer's real history."""

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from codex_source import discover


ROOT = "00000000-0000-0000-0000-000000000001"
MID = "00000000-0000-0000-0000-000000000002"
TAIL = "00000000-0000-0000-0000-000000000003"


class CodexSourceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.root = self.home / ".codex"
        self.logs = self.root / "sessions" / "2026" / "12" / "03"
        self.logs.mkdir(parents=True)
        self.state = sqlite3.connect(self.root / "state_5.sqlite")
        self.history = sqlite3.connect(self.root / "thread_history_1.sqlite")
        for con in (self.state, self.history):
            self.addCleanup(con.close)
        self.state.executescript("""
        CREATE TABLE threads (id TEXT, source TEXT, thread_source TEXT, name TEXT, title TEXT,
            first_user_message TEXT, cwd TEXT, created_at INTEGER, rollout_path TEXT);
        CREATE TABLE thread_spawn_edges (parent_thread_id TEXT, child_thread_id TEXT);
        """)
        self.history.executescript("""
        CREATE TABLE thread_items (thread_id TEXT, turn_id TEXT, item_id TEXT,
             rollout_ordinal INTEGER, item_type TEXT, item_json TEXT, created_at_ms INTEGER);
        CREATE TABLE thread_turns (thread_id TEXT, turn_id TEXT, final_agent_item_id TEXT);
        CREATE TABLE thread_history_projection_state (thread_id TEXT, items_revision TEXT,
             next_rollout_byte_offset INTEGER);
        """)

    def thread(self, sid, name="", source="vscode", origin="user", first="", filename=""):
        self.state.execute("INSERT INTO threads VALUES (?,?,?,?,?,?,?,?,?)",
                           (sid, source, origin, name, "Proposed title", first,
                            "/tmp/project one", 1700000000, filename))
        self.state.commit()

    def item(self, sid, n, kind, **data):
        item = json.dumps({"type": kind, **data}) if data else "{"
        self.history.execute("INSERT INTO thread_items VALUES (?,?,?,?,?,?,?)",
                             (sid, "turn", str(n), n, kind, item, 1700000000000 + n))
        self.history.commit()

    def write_log(self, path, header, *records):
        path.parent.mkdir(exist_ok=True, parents=True)
        rows = [{"type": "session_meta", "payload": header}, *records]
        path.write_text("\n".join(map(json.dumps, rows)) + "\n{partial", encoding="utf-8")

    def test_visible_messages_only_and_read_only(self):
        self.thread(ROOT, "Actual title")
        self.thread("guardian", origin="guardian_review")
        self.thread("child", source='{"subagent":{"thread_spawn":{}}}')
        self.thread("spawned", source="cli")
        self.state.execute("INSERT INTO thread_spawn_edges VALUES (?,?)", (ROOT, "spawned"))
        self.state.commit()
        for sid in ("child", "guardian", "spawned", "orphan"):
            self.item(sid, 1, "userMessage", content=[{"type": "text", "text": "internal"}])
        self.item(ROOT, 1, "userMessage", content=[{"type": "text", "text": "<environment_context>auto</environment_context>"}])
        self.item(ROOT, 2, "userMessage", content=[
            {"type": "image", "url": "ignore"}, {"type": "text", "text": "# Files mentioned by the user:\n## file\n## My request:\n你好"}])
        self.item(ROOT, 3, "agentMessage", phase="commentary", text="not final")
        self.item(ROOT, 4, "userMessage")
        self.item(ROOT, 5, "reasoning", text="private")
        self.item(ROOT, 6, "commandExecution", text="result")
        self.item(ROOT, 7, "agentMessage", phase="final_answer", text="<think>private</think>Hi")
        self.item(ROOT, 8, "agentMessage", text="unnamed commentary")
        self.item(ROOT, 9, "agentMessage", text="Final")
        self.history.execute("INSERT INTO thread_turns VALUES (?,?,?)", (ROOT, "turn", "9"))
        self.history.commit()
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        [session] = discover(self.home)
        self.assertEqual((session["id"], session["project"], session["title"]),
                         (ROOT, "/tmp/project one", "Actual title"))
        self.assertEqual(session["load"](), [
            {"role": "user", "text": "你好", "ts": 1700000000.002},
            {"role": "assistant", "text": "Hi", "ts": 1700000000.007},
            {"role": "assistant", "text": "Final", "ts": 1700000000.009},
        ])
        self.assertEqual(before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()})

    def test_resumed_segments_and_stale_projection(self):
        filename = "rollout-2026-12-03T00-00-00-" + ROOT + "_" + TAIL + ".jsonl"
        self.thread(ROOT, filename=str(self.logs / filename))
        self.item(ROOT, 1, "userMessage", content=[{"type": "text", "text": "Start"}])
        self.item(MID, 2, "agentMessage", phase="final_answer", text="Middle")
        self.item(MID, 3, "agentMessage", phase="final_answer", text="Dropped branch")
        self.item(TAIL, 4, "userMessage", content=[{"type": "text", "text": "Again"}])
        self.write_log(self.logs / filename,
                       {"source": "vscode", "id": ROOT, "history_base": {"thread_id": MID, "end_ordinal_exclusive": 3}},
                       {"type": "response_item", "timestamp": "2026-12-03T00:00:00Z",
                        "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Again"}]}},
                       {"type": "response_item", "timestamp": "2026-12-03T00:00:01Z",
                        "payload": {"type": "message", "role": "assistant", "phase": "final_answer",
                                    "content": [{"type": "output_text", "text": "End"}]}})
        [session] = discover(self.root)
        self.assertEqual([r["text"] for r in session["load"]()], ["Start", "Middle", "Again", "End"])
        self.assertEqual(session["version"], next(discover(self.root))["version"])
        self.history.execute("INSERT INTO thread_history_projection_state VALUES (?,?,?)", (MID, "new", 0))
        self.history.commit()
        self.assertNotEqual(session["version"], next(discover(self.root))["version"])

    def test_jsonl_only_including_archive_and_repeated_prompts(self):
        archive = self.root / "archived_sessions"
        entry = {"type": "response_item", "timestamp": "2026-01-01T00:00:00.7Z",
                 "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "Repeat"}]}}
        event = {"type": "event_msg", "payload": {"type": "user_message", "message": "Repeat"}}
        self.write_log(archive / "old.jsonl", {"id": ROOT, "cwd": "/old", "source": "cli"},
                       event, entry, event, dict(entry, timestamp="2026-01-01T00:00:02Z"),
                       {"type": "response_item", "payload": {"type": "message", "role": "developer", "content": "ignore"}},
                       {"type": "response_item", "payload": {"type": "message", "role": "assistant", "phase": "commentary", "content": "ignore"}},
                       {"type": "event_msg", "timestamp": "2026-01-01T00:01:00Z",
                        "payload": {"type": "task_complete", "last_agent_message": "done"}})
        self.write_log(self.logs / "agent.jsonl", {"id": "child", "source": {"subagent": {}}}, event)
        self.write_log(self.logs / "empty.jsonl", {"id": "empty", "source": "cli"})
        (self.root / "session_index.jsonl").write_text('null\n' + json.dumps({"id": ROOT, "thread_name": "Renamed"}))
        [session] = discover(self.home)
        self.assertEqual((session["title"], session["project"]), ("Renamed", "/old"))
        items = session["load"]()
        self.assertEqual([r["text"] for r in items], ["Repeat", "Repeat", "done"])
        self.assertEqual(items[0]["ts"], 1767225600.7)

    def test_adjacent_retries_only(self):
        self.thread(ROOT)
        for n in (1, 2, 1000, 1001):
            self.item(ROOT, n, "userMessage", content=[{"type": "text", "text": "Retry"}])
        self.item(ROOT, 1002, "agentMessage", phase="final_answer", text="Done")
        self.item(ROOT, 1003, "userMessage", content=[{"type": "text", "text": "Retry"}])
        [session] = discover(self.home)
        self.assertEqual([m["text"] for m in session["load"]()], ["Retry", "Retry", "Done", "Retry"])

    def test_state_only_and_invalid_metadata(self):
        self.thread(ROOT, first="# Context from my IDE setup:\n## My request for Codex:\nQuestion")
        self.thread("empty")
        self.thread("bad")
        self.item("bad", 1, "userMessage", content=[None, False, {"type": "text", "text": 2}])
        self.state.execute("UPDATE threads SET cwd='relative' WHERE id=?", (ROOT,))
        self.state.commit()
        [session] = discover(self.home)
        self.assertEqual(session["project"], "")
        self.assertEqual(session["load"](), [{"role": "user", "text": "Question", "ts": 1700000000.0}])

    def test_incremental_live_wal_and_title_change(self):
        self.history.execute("PRAGMA journal_mode=WAL")
        self.thread(ROOT, name="old", first="same")
        self.item(ROOT, 1, "userMessage", content=[{"type": "text", "text": "same"}])
        old = next(discover(self.home))
        self.item(ROOT, 2, "agentMessage", phase="final_answer", text="New")
        new = next(discover(self.home))
        self.assertNotEqual(old["version"], new["version"])
        self.assertEqual(new["load"]()[-1]["text"], "New")
        self.state.execute("UPDATE threads SET name='changed'")
        self.state.commit()
        self.assertNotEqual(new["version"], next(discover(self.home))["version"])


if __name__ == "__main__":
    unittest.main()
