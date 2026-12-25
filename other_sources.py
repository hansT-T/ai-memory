"""Read Antigravity's local conversation metadata and visible messages."""

import hashlib
import json
import math
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from urllib.parse import unquote, urlsplit


def _string(value):
    if not isinstance(value, str):
        return ""
    # JSON accepts lone UTF-16 surrogates, but SQLite cannot store them.
    return value.encode("utf-8", "replace").decode("utf-8").strip()


def _workspace(value):
    """Prefer the first local directory listed in workspace_uris."""
    raw = _string(value)
    if raw.startswith("["):
        try:
            candidates = json.loads(raw)
        except (ValueError, RecursionError):
            return ""
    else:
        candidates = [raw]
    for item in candidates:
        path = _string(item)
        if path.startswith("file:"):
            try:
                uri = urlsplit(path)
            except ValueError:
                continue
            if uri.netloc not in ("", "localhost"):
                continue
            path = unquote(uri.path)
        if "\0" not in path and Path(path).is_absolute():
            return str(Path(path))
    return ""


def _summaries(db):
    if not db.is_file():
        return {}
    # Avoid creating SQLite sidecars for a closed database. A running writer
    # may have uncheckpointed updates, in which case use its existing WAL.
    options = "?mode=ro"
    if not all(db.with_name(db.name + ext).exists() for ext in ("-wal", "-shm")):
        options += "&immutable=1"
    try:
        with closing(sqlite3.connect(db.absolute().as_uri() + options,
                                     uri=True, timeout=0.5)) as conn:
            columns = {r[1] for r in conn.execute("PRAGMA table_info(conversation_summaries)")}
            workspace = "workspace_uris" if "workspace_uris" in columns else "''"
            rows = conn.execute(
                f"SELECT conversation_id, title, {workspace} FROM conversation_summaries"
            )
            return {sid: (_string(title), _workspace(uris)) for sid, title, uris in rows}
    except (sqlite3.Error, OSError, ValueError):
        return {}


def _timestamp(value, fallback):
    try:
        if isinstance(value, str):
            # Python 3.9 only accepts 3 or 6 fractional digits and needs +00:00.
            raw = re.sub(r"(\d\d:\d\d:\d\d)\.(\d+)",
                         lambda m: m[1] + "." + m[2][:6].ljust(6, "0"), value.strip())
            dt = datetime.fromisoformat(raw.removesuffix("Z") + ("+00:00" if raw.endswith("Z") else ""))
            return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).timestamp()
        if type(value) in (int, float) and math.isfinite(value):
            ts = value / 1000 if value > 1e11 else float(value)
            if 0 <= ts < 253402300800:
                return ts
    except (ValueError, OverflowError, OSError):
        pass
    return fallback


_HIDDEN = re.compile(r"<(thinking|think|analysis|redacted_thinking)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.I | re.S)


def _messages(path, fallback):
    seen = set()
    with path.open("rb") as stream:
        for line in stream:
            try:
                row = json.loads(line)
            except (ValueError, RecursionError):
                continue
            if not isinstance(row, dict):
                continue
            kind = row.get("type")
            if kind == "USER_INPUT" and row.get("source") in (None, "USER_EXPLICIT"):
                role = "user"
                text = _string(row.get("content"))
                text = text.partition("<ADDITIONAL_METADATA>")[0].partition("<USER_SETTINGS_CHANGE>")[0]
                if "<USER_REQUEST>" in text:
                    text = text.partition("<USER_REQUEST>")[2]
                text = text.partition("</USER_REQUEST>")[0].strip()
            elif kind == "PLANNER_RESPONSE" and row.get("source") in (None, "MODEL"):
                role = "assistant"
                # Never deserialize tool payloads, thoughts or checkpoint summaries as chat.
                text = _HIDDEN.sub("", _string(row.get("content"))).strip()
            else:
                continue
            if not text:
                continue
            step = row.get("step_index")
            if isinstance(step, (int, str)) and str(step).isdecimal():
                key = (role, str(step))
                if key in seen:
                    continue
                seen.add(key)
            ts = _timestamp(row.get("created_at") or row.get("timestamp"), fallback)
            yield {"role": role, "text": text, "ts": ts}


def agy_discover(home: Path):
    """Yield one lazy reader per conversation, preferring untruncated text."""
    root = Path(home) / ".gemini" / "antigravity"
    summaries = _summaries(root / "conversation_summaries.db")
    for logs in sorted((root / "brain").glob("*/.system_generated/logs")):
        sid = logs.parents[1].name
        title, project = summaries.get(sid, ("", ""))
        for name in ("transcript_full.jsonl", "transcript.jsonl"):
            path = logs / name
            try:
                stat = path.stat()
                reader = partial(_messages, path, stat.st_mtime)
                with closing(reader()) as messages:
                    first = next(messages, None)
            except OSError:
                continue
            if first is None:
                continue
            title = title or first["text"].splitlines()[0][:100]
            # Include metadata since renames and workspace changes do not touch JSONL.
            signature = (name, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns,
                         stat.st_size, title, project)
            version = hashlib.sha256(json.dumps(signature).encode()).hexdigest()
            yield {"id": sid, "version": version, "title": title,
                   "project": project, "load": reader}
            break
