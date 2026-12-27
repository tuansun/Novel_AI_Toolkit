"""SQLite + FTS5 storage layer for Novel AI Toolkit."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from backend.config import DB_PATH, DEFAULT_LLM_CONFIG, DEFAULT_WORLD_STATE

_FTS_STOPWORDS = {
    "và", "là", "của", "cho", "với", "những", "các", "một", "trong", "khi",
    "này", "kia", "đó", "từ", "đến", "để", "như", "không", "có", "được",
    "đã", "đang", "sẽ", "vẫn", "nhưng", "hoặc", "nếu", "thì", "mà", "vì",
    "rồi", "cùng", "cũng", "lại", "nơi", "lúc", "sau", "trước", "trên", "dưới",
    "and", "or", "not", "near", "the", "this", "that", "with", "from", "into",
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    genre TEXT DEFAULT '',
    lang_main TEXT DEFAULT 'Tiếng Việt',
    lang_sub TEXT DEFAULT '',
    reference_author TEXT DEFAULT 'Brandon Sanderson',
    core_idea TEXT DEFAULT '',
    main_plot TEXT DEFAULT '',
    global_outline TEXT DEFAULT '',
    rolling_arc_summary TEXT DEFAULT '',
    world_state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS characters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    role TEXT DEFAULT '',
    motivation TEXT DEFAULT '',
    conflict TEXT DEFAULT '',
    abilities_cost TEXT DEFAULT '',
    speech_traits TEXT DEFAULT '',
    prompt_card TEXT DEFAULT '',
    is_active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS world_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    category TEXT DEFAULT 'Hệ thống sức mạnh',
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    limits_and_costs TEXT DEFAULT '',
    priority INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS chapters (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    chapter_number INTEGER NOT NULL,
    title TEXT DEFAULT '',
    outline_brief TEXT DEFAULT '',
    content TEXT DEFAULT '',
    edited_content TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    ending_anchor TEXT DEFAULT '',
    status TEXT DEFAULT 'draft',
    memory_synced INTEGER DEFAULT 0,
    updated_at TEXT NOT NULL,
    UNIQUE(project_id, chapter_number)
);

CREATE TABLE IF NOT EXISTS scenes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    chapter_id INTEGER NOT NULL REFERENCES chapters(id) ON DELETE CASCADE,
    scene_number INTEGER NOT NULL,
    title TEXT DEFAULT '',
    location TEXT DEFAULT '',
    pov_character TEXT DEFAULT '',
    characters_present TEXT DEFAULT '[]',
    goal TEXT DEFAULT '',
    conflict_cost TEXT DEFAULT '',
    ending_hook TEXT DEFAULT '',
    content TEXT DEFAULT '',
    summary TEXT DEFAULT '',
    status TEXT DEFAULT 'planned',
    UNIQUE(chapter_id, scene_number)
);

CREATE TABLE IF NOT EXISTS memory_facts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    chapter_number INTEGER DEFAULT 0,
    fact_type TEXT DEFAULT 'canon',
    entity_tags TEXT DEFAULT '',
    content TEXT NOT NULL,
    is_active INTEGER DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
    project_id UNINDEXED,
    source_type UNINDEXED,
    source_id UNINDEXED,
    chapter_number UNINDEXED,
    tags,
    content,
    tokenize='unicode61'
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db_path() -> Path:
    return DB_PATH


def set_db_path(path: Path) -> None:
    global DB_PATH
    DB_PATH = path


def connect_db(db_path: Path | None = None) -> sqlite3.Connection:
    target = Path(db_path or get_db_path())
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def get_conn(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect_db(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    with get_conn(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        row = conn.execute("SELECT value FROM app_settings WHERE key = 'llm_config'").fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?)",
                ("llm_config", json.dumps(DEFAULT_LLM_CONFIG, ensure_ascii=False)),
            )


def get_llm_config_dict(conn: sqlite3.Connection) -> dict[str, Any]:
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'llm_config'").fetchone()
    merged = dict(DEFAULT_LLM_CONFIG)
    if row:
        try:
            saved = json.loads(row["value"])
            if isinstance(saved, dict):
                merged.update(saved)
        except json.JSONDecodeError:
            pass
    return merged


def save_llm_config_dict(conn: sqlite3.Connection, config: dict[str, Any]) -> dict[str, Any]:
    conn.execute(
        """
        INSERT INTO app_settings (key, value) VALUES ('llm_config', ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value
        """,
        (json.dumps(config, ensure_ascii=False),),
    )
    return config


def build_fts_query(text: str, max_terms: int = 12) -> str:
    """Convert arbitrary Vietnamese/English text into a safe FTS5 OR query."""
    if not text:
        return ""
    tokens = re.findall(r"[^\W_]+", text.lower(), flags=re.UNICODE)
    unique: list[str] = []
    seen: set[str] = set()
    for tok in tokens:
        if len(tok) < 2 or tok in _FTS_STOPWORDS or tok in seen:
            continue
        seen.add(tok)
        unique.append(tok)
        if len(unique) >= max_terms:
            break
    if not unique:
        return ""
    # Double-quote every token to prevent FTS5 operators (AND/OR/NOT/NEAR) or syntax errors.
    return " OR ".join(f'"{tok}"' for tok in unique)


def upsert_fts_entry(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    source_type: str,
    source_id: int,
    chapter_number: int,
    tags: str,
    content: str,
) -> None:
    conn.execute(
        "DELETE FROM memory_fts WHERE project_id = ? AND source_type = ? AND source_id = ?",
        (str(project_id), source_type, str(source_id)),
    )
    clean_content = (content or "").strip()
    if not clean_content:
        return
    conn.execute(
        """
        INSERT INTO memory_fts (project_id, source_type, source_id, chapter_number, tags, content)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (str(project_id), source_type, str(source_id), str(chapter_number), tags or "", clean_content),
    )


def delete_fts_entry(
    conn: sqlite3.Connection,
    *,
    project_id: int,
    source_type: str,
    source_id: int,
) -> None:
    conn.execute(
        "DELETE FROM memory_fts WHERE project_id = ? AND source_type = ? AND source_id = ?",
        (str(project_id), source_type, str(source_id)),
    )


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


def parse_json_safe(raw: str | None, fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return fallback


def default_world_state_json() -> str:
    return json.dumps(DEFAULT_WORLD_STATE, ensure_ascii=False)
