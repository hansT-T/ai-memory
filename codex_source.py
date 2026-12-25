"""Read user-visible Codex conversations without modifying the Codex stores."""

import hashlib
import json
import math
import re
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime, timezone
from functools import partial
from pathlib import Path


_UUID = r"[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}"
_ROLLOUT = re.compile(r"(" + _UUID + r")(?:_(" + _UUID + r"))?\.jsonl$")
_INJECTED = re.compile(
    r"^<(environment_context|permissions\b[^>]*|collaboration_mode|turn_aborted|"
    r"subagent_notification|user_instructions|instructions|system-reminder|"
    r"app-context|ide_opened_file|ide_selection|runtime_context|developer_instructions)"
    r"\b[^>]*>.*?(?:</\1\s*>|\Z)", re.I | re.S)
_REQUEST = re.compile(r"(?im)^#{1,3}[ \t]*My request(?: for Codex)?[ \t]*:[ \t]*")
_HIDE = re.compile(r"<(thinking|think|analysis|redacted_thinking)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.I | re.S)


def _text(value):
    if not isinstance(value, str):
        return ""
    return value.encode("utf-8", "replace").decode("utf-8").strip()


def _user(value):
    text = _text(value)
    if text.startswith("# AGENTS.md instructions for "):
        return ""
    while text.startswith("<"):
        cleaned = _INJECTED.sub("", text, count=1).strip()
        if cleaned == text:
            break
        text = cleaned
    match = _REQUEST.search(text)
    if match and (match.start() == 0 or text.startswith(("#", "<"))):
        text = text[match.end():].strip()
    if text.startswith(("# Context from my IDE setup:", "# Files mentioned by the user:")):
        return ""
    for tag in ("user_query", "user_request", "USER_REQUEST"):
        if text.startswith("<" + tag + ">"):
            return text.partition(">")[2].partition("</" + tag + ">")[0].strip()
    return text


def _json(raw):
    try:
        obj = json.loads(raw)
        return obj if isinstance(obj, dict) else {}
    except (ValueError, TypeError, RecursionError):
        return {}


def _lines(path):
    try:
        with path.open("rb") as stream:
            for line in stream:
                obj = _json(line)
                if obj:
                    yield obj
    except OSError:
        return


def _ts(raw, default=0.0):
    try:
        if isinstance(raw, str) and not raw.isdecimal():
            iso = re.sub(r"(\d\d:\d\d:\d\d)\.(\d+)",
                         lambda m: m[1] + "." + m[2][:6].ljust(6, "0"), raw)
            dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
            raw = (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
        val = float(raw)
        if val > 1e11:
            val /= 1000
        if math.isfinite(val) and 0 <= val < 253402300800:
            return val
    except (TypeError, ValueError, OverflowError, OSError):
        pass
    return default


def _read(db, query, params=()):
    if not db.is_file():
        return []
    # Preserve live WAL updates. For a closed DB avoid even creating -shm/-wal.
    flags = "?mode=ro"
    if not db.with_name(db.name + "-wal").exists():
        flags += "&immutable=1"
    try:
        with closing(sqlite3.connect(db.absolute().as_uri() + flags, uri=True, timeout=1)) as conn:
            conn.row_factory = sqlite3.Row
            conn.text_factory = lambda b: b.decode("utf-8", "replace")
            return [dict(row) for row in conn.execute(query, params)]
    except (sqlite3.Error, OSError, ValueError):
        return []


def _main(meta):
    kind = str(meta.get("source", "")).lower().replace("_", "")
    origin = str(meta.get("thread_source") or "").lower()
    return (not any(flag in kind for flag in ("subagent", "guardian", "review"))
            and origin in ("", "user", "user_created")
            and not meta.get("attached_thread_parent_id")
            and not meta.get("agent_role")
            and meta.get("agent_path") in (None, "", "/root"))


def _message(role, body, ts, phase=None):
    if role not in ("user", "assistant"):
        return None
    if role == "assistant" and phase not in (None, "", "final_answer", "final", "finalAnswer"):
        return None
    if isinstance(body, list):
        body = "\n".join(_text(c.get("text")) for c in body if isinstance(c, dict)
                         and c.get("type") in ("text", "input_text", "output_text", "inputText", "outputText"))
    text = _user(body) if role == "user" else _HIDE.sub("", _text(body)).strip()
    return {"role": role, "text": text, "ts": ts} if text else None


def _history(db, key, limit, fallback):
    rows = _read(db, """SELECT * FROM thread_items WHERE thread_id=?
                     AND item_type IN ('userMessage', 'agentMessage')
                     AND rollout_ordinal < ? ORDER BY rollout_ordinal""", (key, limit))
    finals = None
    for row in rows:
        item = _json(row.get("item_json"))
        role = "user" if row["item_type"] == "userMessage" else "assistant"
        if item.get("type", row["item_type"]) != row["item_type"]:
            continue
        if role == "assistant" and not item.get("phase"):
            if finals is None:
                finals = {x["turn_id"]: x["final_agent_item_id"] for x in _read(
                    db, "SELECT turn_id,final_agent_item_id FROM thread_turns WHERE thread_id=?", (key,))}
            if row.get("turn_id") in finals and finals[row["turn_id"]] != row.get("item_id"):
                continue
        ms = row.get("created_at_ms")
        ts = _ts(ms / 1000 if type(ms) in (int, float) else None, fallback)
        msg = _message(role, item.get("content") if role == "user" else item.get("text"), ts, item.get("phase"))
        if msg:
            yield msg


def _rollout(path, fallback):
    # Older logs record each prompt twice (event_msg and response_item).
    # Prefer response_item; consume only matched copies, not repeated prompts.
    messages, events = [], []
    for row in _lines(path):
        item = row.get("payload")
        if not isinstance(item, dict):
            continue
        ts = _ts(row.get("timestamp"), fallback)
        kind = item.get("type")
        if row.get("type") == "response_item" and kind == "message":
            msg = _message(item.get("role"), item.get("content"), ts, item.get("phase"))
            if msg:
                messages.append(msg)
        elif row.get("type") == "event_msg" and kind in ("user_message", "agent_message", "task_complete"):
            role = "user" if kind == "user_message" else "assistant"
            if kind == "agent_message" and not item.get("phase"):
                continue
            msg = _message(role, item.get("last_agent_message") if kind == "task_complete" else item.get("message"),
                           ts, item.get("phase"))
            if msg:
                events.append(msg)
    return _merge(messages, events)


def _merge(primary, extra):
    seen = Counter((row["role"], row["text"]) for row in primary)
    for row in extra:
        key = row["role"], row["text"]
        if seen[key]:
            seen[key] -= 1
        else:
            primary.append(row)
    return primary


def _load(db, parts, first, created):
    result = []
    for key, limit, path, projected in parts:
        rows = list(_history(db, key, limit, created))
        if path and (not rows or not projected):
            _merge(rows, _rollout(path, created))
        result.extend(rows)
    if not result and first:
        result.append({"role": "user", "text": first, "ts": created})
    # Desktop retries can emit the same question under different turn ids
    # within milliseconds. Never collapse messages with unknown timestamps.
    visible = []
    for row in sorted(result, key=lambda msg: msg["ts"]):
        if (visible and row["role"] == visible[-1]["role"] == "user"
                and row["text"] == visible[-1]["text"]
                and visible[-1]["ts"] not in (0, created)
                and row["ts"] - visible[-1]["ts"] < 0.2):
            continue
        visible.append(row)
    return visible


def _stamp(path):
    try:
        s = path.stat()
        return s.st_ino, s.st_mtime_ns, s.st_ctime_ns, s.st_size
    except OSError:
        return ()


def _header(path):
    with closing(_lines(path)) as rows:
        for n, row in enumerate(rows):
            if row.get("type") == "session_meta" and isinstance(row.get("payload"), dict):
                return row["payload"]
            if n >= 2:
                break
    return {}


def discover(home: Path):
    """Yield lazy readers keyed by original thread id, including archived threads."""
    home = Path(home)
    root = home if home.name == ".codex" else home / ".codex"
    state = root / "state_5.sqlite"
    db = root / "thread_history_1.sqlite"
    excluded = {_text(x.get("child_thread_id")) for x in _read(state, "SELECT child_thread_id FROM thread_spawn_edges")}
    sessions, segments = {}, {}
    for meta in _read(state, "SELECT * FROM threads"):
        sid = _text(meta.get("id"))
        if not sid or not _main(meta):
            excluded.add(sid)
            continue
        sessions[sid] = meta
        segments[sid] = {sid: None}
        # A resumed rollout can be named ...-<public id>_<history id>.jsonl.
        # The history DB stores the continuation under the second UUID.
        match = _ROLLOUT.search(_text(meta.get("rollout_path")))
        if match and match[1] == sid and match[2]:
            segments[sid][match[2]] = None

    cutoffs = {}
    for folder in ("sessions", "archived_sessions"):
        for path in sorted((root / folder).rglob("*.jsonl")):
            if path.is_symlink() or not path.is_file():
                continue
            match = _ROLLOUT.search(path.name)
            if match and match[1] in excluded:
                continue
            meta = _header(path)
            sid = _text(meta.get("id") or meta.get("session_id")) or (match[1] if match else "")
            if not sid or sid in excluded or not _main(meta):
                continue
            sessions.setdefault(sid, meta)
            parts = segments.setdefault(sid, {sid: None})
            key = match[2] if match and match[1] == sid and match[2] else sid
            base = meta.get("history_base")
            if isinstance(base, dict):
                parent = _text(base.get("thread_id"))
                end = base.get("end_ordinal_exclusive")
                if parent and parent != key and parent not in excluded and (parent == sid or parent not in sessions):
                    parts.setdefault(parent, None)
                    if type(end) is int and end > 0:
                        cutoffs[sid, parent] = end
            parts[key] = path

    names = {_text(row.get("id")): _text(row.get("thread_name")) for row in _lines(root / "session_index.jsonl")}
    projection = {r["thread_id"]: r for r in _read(db, "SELECT * FROM thread_history_projection_state")
                  if "thread_id" in r}
    db_stamp = _stamp(db), _stamp(db.with_name(db.name + "-wal"))
    for sid, meta in sessions.items():
        if sid in excluded:
            continue
        project = _text(meta.get("cwd"))
        if "\0" in project or not Path(project).is_absolute():
            project = ""
        first = _user(meta.get("first_user_message"))
        title = _user(meta.get("name")) or _user(names.get(sid)) or _user(meta.get("title")) or first[:100]
        created = _ts(meta.get("created_at") or meta.get("timestamp"))
        version = ["codex-2", sid, title, project, created, first]
        parts = []
        for key, path in segments[sid].items():
            rev = projection.get(key, {})
            stamp = _stamp(path) if path else ()
            projected = bool(stamp and rev.get("next_rollout_byte_offset") == stamp[-1])
            limit = cutoffs.get((sid, key), 2**63 - 1)
            parts.append((key, limit, path, projected))
            version.append((key, limit, stamp, rev or db_stamp))
        reader = partial(_load, db, parts, first, created)
        if not title or not first:
            rows = reader()
            if not rows:
                continue
            title = title or rows[0]["text"].splitlines()[0][:100]
        yield {"id": sid, "project": project, "title": title, "load": reader,
               "version": hashlib.sha256(json.dumps(version, sort_keys=True, default=str).encode()).hexdigest()}
