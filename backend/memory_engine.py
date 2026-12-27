"""4-Tier Hierarchical Memory & Continuity Engine backed by SQLite + FTS5."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from backend.config import DEFAULT_WORLD_STATE
from backend.database import (
    build_fts_query,
    delete_fts_entry,
    parse_json_safe,
    upsert_fts_entry,
    utc_now,
)
from backend.llm_client import LLMClient, extract_json_object
from backend.models import (
    CharacterStateEntry,
    LLMConfig,
    MemoryExtractionProposal,
    PlotThreadEntry,
    WorldState,
)
from backend.token_budget import estimate_tokens, format_world_state, truncate_to_tokens


def get_world_state(conn: sqlite3.Connection, project_id: int) -> WorldState:
    row = conn.execute(
        "SELECT world_state_json FROM projects WHERE id = ?",
        (project_id,),
    ).fetchone()
    if not row:
        return WorldState(**DEFAULT_WORLD_STATE)
    data = parse_json_safe(row["world_state_json"], DEFAULT_WORLD_STATE)
    if not isinstance(data, dict):
        data = DEFAULT_WORLD_STATE
    try:
        return WorldState.model_validate(data)
    except Exception:
        return WorldState(**DEFAULT_WORLD_STATE)


def save_world_state(conn: sqlite3.Connection, project_id: int, state: WorldState) -> WorldState:
    conn.execute(
        "UPDATE projects SET world_state_json = ?, updated_at = ? WHERE id = ?",
        (state.model_dump_json(), utc_now(), project_id),
    )
    return state


def sync_chapter_fts(conn: sqlite3.Connection, project_id: int, chapter_id: int) -> None:
    row = conn.execute(
        "SELECT id, chapter_number, title, summary FROM chapters WHERE id = ? AND project_id = ?",
        (chapter_id, project_id),
    ).fetchone()
    if not row:
        return
    summary = (row["summary"] or "").strip()
    if summary:
        upsert_fts_entry(
            conn,
            project_id=project_id,
            source_type="chapter_summary",
            source_id=row["id"],
            chapter_number=row["chapter_number"],
            tags=f"chương {row['chapter_number']} {row['title'] or ''}",
            content=summary,
        )
    else:
        delete_fts_entry(conn, project_id=project_id, source_type="chapter_summary", source_id=row["id"])


def sync_scene_fts(conn: sqlite3.Connection, project_id: int, chapter_number: int, scene_id: int) -> None:
    row = conn.execute(
        "SELECT id, scene_number, title, location, pov_character, characters_present, summary FROM scenes WHERE id = ?",
        (scene_id,),
    ).fetchone()
    if not row:
        return
    summary = (row["summary"] or "").strip()
    present = parse_json_safe(row["characters_present"], [])
    tags = f"{row['title'] or ''} {row['location'] or ''} {row['pov_character'] or ''} {' '.join(present)}"
    if summary:
        upsert_fts_entry(
            conn,
            project_id=project_id,
            source_type="scene_summary",
            source_id=row["id"],
            chapter_number=chapter_number,
            tags=tags,
            content=summary,
        )
    else:
        delete_fts_entry(conn, project_id=project_id, source_type="scene_summary", source_id=row["id"])


def sync_fact_fts(conn: sqlite3.Connection, project_id: int, fact_id: int) -> None:
    row = conn.execute(
        "SELECT id, chapter_number, fact_type, entity_tags, content, is_active FROM memory_facts WHERE id = ? AND project_id = ?",
        (fact_id, project_id),
    ).fetchone()
    if not row:
        return
    if row["is_active"] and (row["content"] or "").strip():
        upsert_fts_entry(
            conn,
            project_id=project_id,
            source_type="fact",
            source_id=row["id"],
            chapter_number=row["chapter_number"],
            tags=f"{row['fact_type'] or ''} {row['entity_tags'] or ''}",
            content=row["content"],
        )
    else:
        delete_fts_entry(conn, project_id=project_id, source_type="fact", source_id=row["id"])


def sync_fts_for_project(conn: sqlite3.Connection, project_id: int) -> None:
    conn.execute("DELETE FROM memory_fts WHERE project_id = ?", (str(project_id),))
    for ch in conn.execute("SELECT id FROM chapters WHERE project_id = ?", (project_id,)).fetchall():
        sync_chapter_fts(conn, project_id, ch["id"])
    for sc in conn.execute(
        """
        SELECT s.id, c.chapter_number
        FROM scenes s JOIN chapters c ON c.id = s.chapter_id
        WHERE c.project_id = ?
        """,
        (project_id,),
    ).fetchall():
        sync_scene_fts(conn, project_id, sc["chapter_number"], sc["id"])
    for f in conn.execute("SELECT id FROM memory_facts WHERE project_id = ?", (project_id,)).fetchall():
        sync_fact_fts(conn, project_id, f["id"])


def search_memory(
    conn: sqlite3.Connection,
    project_id: int,
    query: str,
    *,
    limit: int = 5,
    exclude_chapter: int | None = None,
) -> list[dict[str, Any]]:
    """Retrieve top-K relevant facts/summaries via SQLite FTS5 BM25 ranking."""
    fts_query = build_fts_query(query)
    if not fts_query:
        return []

    sql = """
        SELECT source_type, source_id, chapter_number, tags, content, bm25(memory_fts) AS rank
        FROM memory_fts
        WHERE memory_fts MATCH ? AND project_id = ?
    """
    params: list[Any] = [fts_query, str(project_id)]
    if exclude_chapter is not None:
        sql += " AND CAST(chapter_number AS INTEGER) != ?"
        params.append(int(exclude_chapter))
    sql += " ORDER BY rank ASC LIMIT ?"
    params.append(int(limit))

    try:
        rows = conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError:
        return []

    results: list[dict[str, Any]] = []
    for row in rows:
        results.append({
            "source_type": row["source_type"],
            "source_id": int(row["source_id"]),
            "chapter_number": int(row["chapter_number"]),
            "tags": row["tags"],
            "content": row["content"],
            "rank": round(float(row["rank"]), 4),
        })
    return results


def tail_words(text: str, max_words: int = 300) -> str:
    clean = (text or "").strip()
    if not clean:
        return ""
    words = clean.split()
    if len(words) <= max_words:
        return clean
    return " ".join(words[-max_words:])


def get_ending_anchor(
    conn: sqlite3.Connection,
    project_id: int,
    chapter_id: int,
    chapter_number: int,
    scene_number: int,
    max_words: int = 300,
) -> tuple[str, list[dict[str, Any]], str, str]:
    """
    Return:
      (ending_anchor_text, earlier_scene_summaries, previous_scene_text, previous_chapter_text)
    """
    earlier_scenes = conn.execute(
        """
        SELECT scene_number, title, goal, summary, content
        FROM scenes
        WHERE chapter_id = ? AND scene_number < ?
        ORDER BY scene_number ASC
        """,
        (chapter_id, scene_number),
    ).fetchall()

    earlier_summaries = [
        {
            "scene_number": r["scene_number"],
            "title": r["title"],
            "goal": r["goal"],
            "summary": r["summary"],
        }
        for r in earlier_scenes
    ]

    prev_scene_text = ""
    for r in reversed(earlier_scenes):
        if (r["content"] or "").strip():
            prev_scene_text = r["content"].strip()
            break

    prev_ch_row = conn.execute(
        """
        SELECT content, edited_content, ending_anchor
        FROM chapters
        WHERE project_id = ? AND chapter_number < ?
        ORDER BY chapter_number DESC
        LIMIT 1
        """,
        (project_id, chapter_number),
    ).fetchone()

    prev_chapter_text = ""
    prev_chapter_anchor = ""
    if prev_ch_row:
        prev_chapter_text = (prev_ch_row["edited_content"] or prev_ch_row["content"] or "").strip()
        raw_anchor = (prev_ch_row["ending_anchor"] or "").strip() or prev_chapter_text
        prev_chapter_anchor = tail_words(raw_anchor, max_words)

    if prev_scene_text:
        anchor = tail_words(prev_scene_text, max_words)
    else:
        anchor = prev_chapter_anchor

    return anchor, earlier_summaries, prev_scene_text, prev_chapter_text


def _get_chapter_effective_text(conn: sqlite3.Connection, chapter_row: sqlite3.Row) -> str:
    edited = (chapter_row["edited_content"] or "").strip()
    if edited:
        return edited
    content = (chapter_row["content"] or "").strip()
    if content:
        return content
    scene_rows = conn.execute(
        "SELECT content FROM scenes WHERE chapter_id = ? ORDER BY scene_number ASC",
        (chapter_row["id"],),
    ).fetchall()
    return "\n\n".join(r["content"].strip() for r in scene_rows if (r["content"] or "").strip())


def _chunk_text_for_budget(text: str, max_tokens_per_chunk: int) -> list[str]:
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    if not paragraphs:
        return [text] if text.strip() else []
    chunks: list[str] = []
    current: list[str] = []
    current_tokens = 0
    for p in paragraphs:
        p_tok = estimate_tokens(p)
        if current and current_tokens + p_tok > max_tokens_per_chunk:
            chunks.append("\n\n".join(current))
            current = [p]
            current_tokens = p_tok
        else:
            current.append(p)
            current_tokens += p_tok
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def _merge_world_state(prev: WorldState, proposed: dict[str, Any]) -> WorldState:
    if not isinstance(proposed, dict):
        return prev

    timeline = str(proposed.get("timeline") or prev.timeline or "").strip()
    current_location = str(proposed.get("current_location") or prev.current_location or "").strip()

    char_map: dict[str, CharacterStateEntry] = {
        c.name.strip().lower(): c for c in prev.character_states if c.name.strip()
    }
    raw_chars = proposed.get("character_states")
    if isinstance(raw_chars, list):
        for item in raw_chars:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                continue
            name = str(item["name"]).strip()
            key = name.lower()
            existing = char_map.get(key)
            char_map[key] = CharacterStateEntry(
                name=name,
                location=str(item.get("location") or (existing.location if existing else "")).strip(),
                status=str(item.get("status") or (existing.status if existing else "")).strip(),
                inventory=str(item.get("inventory") or (existing.inventory if existing else "")).strip(),
                goal=str(item.get("goal") or (existing.goal if existing else "")).strip(),
            )

    thread_map: dict[str, PlotThreadEntry] = {
        t.title.strip().lower(): t for t in prev.active_threads if t.title.strip()
    }
    raw_threads = proposed.get("active_threads")
    if isinstance(raw_threads, list):
        for item in raw_threads:
            if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                continue
            title = str(item["title"]).strip()
            status_raw = str(item.get("status") or "open").strip().lower()
            status = "resolved" if status_raw == "resolved" else "open"
            thread_map[title.lower()] = PlotThreadEntry(
                title=title,
                status=status,
                notes=str(item.get("notes") or "").strip(),
            )

    recent_facts = list(prev.recent_facts)
    raw_recent = proposed.get("recent_facts")
    if isinstance(raw_recent, list):
        for f in raw_recent:
            s = str(f).strip()
            if s and s not in recent_facts:
                recent_facts.append(s)

    return WorldState(
        timeline=timeline,
        current_location=current_location,
        character_states=list(char_map.values()),
        active_threads=list(thread_map.values()),
        recent_facts=recent_facts[-10:],
    )


async def extract_chapter_memory(
    conn: sqlite3.Connection,
    project_id: int,
    chapter_id: int,
    llm_config: LLMConfig,
    llm_client: LLMClient | None = None,
) -> MemoryExtractionProposal:
    """Ask the local LLM (temp 0.2) to extract structured memory updates for human review."""
    client = llm_client or LLMClient()
    project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    chapter = conn.execute(
        "SELECT * FROM chapters WHERE id = ? AND project_id = ?",
        (chapter_id, project_id),
    ).fetchone()
    if not project or not chapter:
        raise ValueError("Không tìm thấy dự án hoặc chương.")

    chapter_text = _get_chapter_effective_text(conn, chapter)
    if not chapter_text:
        raise ValueError("Chương chưa có nội dung để trích xuất ký ức.")

    prev_state = get_world_state(conn, project_id)
    prev_state_str = truncate_to_tokens(format_world_state(prev_state), 600)

    input_budget = max(1200, llm_config.context_window - 900 - 300)
    chapter_budget = max(700, input_budget - estimate_tokens(prev_state_str) - 450)

    digest_text = chapter_text
    warnings: list[str] = []
    if estimate_tokens(chapter_text) > chapter_budget:
        # Chunked pre-compression so 4K-8K VRAM models never lose the ending of long chapters
        chunks = _chunk_text_for_budget(chapter_text, max(600, int(input_budget * 0.65)))
        chunk_summaries: list[str] = []
        for idx, chunk in enumerate(chunks, start=1):
            c_sum = await client.complete(
                llm_config,
                [
                    {
                        "role": "system",
                        "content": "Bạn là thư ký biên tập chính xác. Tóm tắt sự kiện thực tế theo gạch đầu dòng, giữ nguyên tên nhân vật, địa điểm, vật phẩm, thương tích, lời hứa và kết cục.",
                    },
                    {
                        "role": "user",
                        "content": f"Phần {idx}/{len(chunks)} của Chương {chapter['chapter_number']}:\n{chunk}",
                    },
                ],
                temperature=0.15,
                max_tokens=320,
            )
            chunk_summaries.append(f"[Phần {idx}] {c_sum.strip()}")
        digest_text = "\n".join(chunk_summaries)
        warnings.append(f"Chương dài hơn định mức VRAM, đã nén an toàn qua {len(chunks)} phần trước khi trích xuất.")

    sys_prompt = (
        "Bạn là bộ máy trích xuất KÝ ỨC TIỂU THUYẾT chính xác tuyệt đối. "
        "CHỈ dựa vào sự kiện CÓ THẬT trong chương. KHÔNG bịa thêm. "
        "Trả về DUY NHẤT một JSON object hợp lệ theo schema sau (bằng Tiếng Việt):\n"
        "{\n"
        '  "chapter_summary": "3-5 câu ngắn nêu sự kiện chính, biến chuyển nhân vật, và trạng thái kết thúc chương",\n'
        '  "updated_world_state": {\n'
        '    "timeline": "mốc thời gian mới (VD: Ngày 3, buổi tối)",\n'
        '    "current_location": "vị trí kết thúc chương",\n'
        '    "character_states": [\n'
        '      {"name": "Tên", "location": "nơi đang ở", "status": "tình trạng/thương tích/tâm lý", "inventory": "vật phẩm quan trọng", "goal": "mục tiêu trước mắt"}\n'
        "    ],\n"
        '    "active_threads": [\n'
        '      {"title": "tên nút thắt/bí ẩn", "status": "open hoặc resolved", "notes": "ghi chú ngắn"}\n'
        "    ],\n"
        '    "recent_facts": ["sự thật ngắn 1", "sự thật ngắn 2"]\n'
        "  },\n"
        '  "new_facts": [\n'
        '    {"fact_type": "canon", "entity_tags": "tên nhân vật/địa điểm", "content": "một sự thật cụ thể cần nhớ lâu dài"}\n'
        "  ],\n"
        '  "updated_rolling_arc": "tóm tắt mạch truyện tổng thể từ đầu tới hết chương này (3-5 câu)"\n'
        "}"
    )

    prev_arc = (project["rolling_arc_summary"] or "").strip()
    user_prompt = (
        f"[TRẠNG THÁI TRƯỚC ĐÓ]:\n{prev_state_str}\n\n"
        f"[ARC DIGEST CŨ]:\n{prev_arc or '(Chưa có)'}\n\n"
        f"[NỘI DUNG CHƯƠNG {chapter['chapter_number']} - {chapter['title'] or ''}]:\n"
        f"{truncate_to_tokens(digest_text, chapter_budget)}\n\n"
        "Hãy xuất JSON cập nhật ký ức sau chương này:"
    )

    raw_response = await client.complete(
        llm_config,
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.2,
        max_tokens=min(900, max(500, llm_config.max_output_tokens)),
    )

    try:
        parsed = extract_json_object(raw_response)
    except ValueError:
        warnings.append("LLM trả về JSON chưa đúng định dạng; đã dùng bản tóm tắt thô để bạn chỉnh sửa thủ công.")
        return MemoryExtractionProposal(
            chapter_number=chapter["chapter_number"],
            chapter_summary=raw_response.strip()[:800],
            updated_world_state=prev_state,
            new_facts=[],
            updated_rolling_arc=prev_arc,
            warnings=warnings,
        )

    chapter_summary = str(parsed.get("chapter_summary") or "").strip()
    merged_ws = _merge_world_state(prev_state, parsed.get("updated_world_state") or {})
    new_facts_clean: list[dict[str, Any]] = []
    raw_facts = parsed.get("new_facts")
    if isinstance(raw_facts, list):
        for f in raw_facts:
            if isinstance(f, dict) and str(f.get("content") or "").strip():
                new_facts_clean.append({
                    "fact_type": str(f.get("fact_type") or "canon").strip(),
                    "entity_tags": str(f.get("entity_tags") or "").strip(),
                    "content": str(f["content"]).strip(),
                })
            elif isinstance(f, str) and f.strip():
                new_facts_clean.append({
                    "fact_type": "canon",
                    "entity_tags": "",
                    "content": f.strip(),
                })

    updated_arc = str(parsed.get("updated_rolling_arc") or prev_arc or chapter_summary).strip()

    return MemoryExtractionProposal(
        chapter_number=chapter["chapter_number"],
        chapter_summary=chapter_summary,
        updated_world_state=merged_ws,
        new_facts=new_facts_clean[:8],
        updated_rolling_arc=updated_arc,
        warnings=warnings,
    )


def commit_chapter_memory(
    conn: sqlite3.Connection,
    project_id: int,
    chapter_id: int,
    proposal: MemoryExtractionProposal,
) -> dict[str, Any]:
    """Commit human-reviewed memory proposal into SQLite tables and FTS5 index."""
    chapter = conn.execute(
        "SELECT * FROM chapters WHERE id = ? AND project_id = ?",
        (chapter_id, project_id),
    ).fetchone()
    if not chapter:
        raise ValueError("Không tìm thấy chương.")

    effective_text = _get_chapter_effective_text(conn, chapter)
    anchor = tail_words(effective_text, 300)

    conn.execute(
        """
        UPDATE chapters
        SET summary = ?, ending_anchor = ?, memory_synced = 1, status = CASE WHEN status = 'draft' THEN 'synced' ELSE status END, updated_at = ?
        WHERE id = ? AND project_id = ?
        """,
        (proposal.chapter_summary.strip(), anchor, utc_now(), chapter_id, project_id),
    )

    save_world_state(conn, project_id, proposal.updated_world_state)

    if proposal.updated_rolling_arc.strip():
        conn.execute(
            "UPDATE projects SET rolling_arc_summary = ?, updated_at = ? WHERE id = ?",
            (proposal.updated_rolling_arc.strip(), utc_now(), project_id),
        )

    inserted_facts = 0
    for item in proposal.new_facts:
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        cur = conn.execute(
            """
            INSERT INTO memory_facts (project_id, chapter_number, fact_type, entity_tags, content, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (
                project_id,
                chapter["chapter_number"],
                str(item.get("fact_type") or "canon").strip(),
                str(item.get("entity_tags") or "").strip(),
                content,
                utc_now(),
            ),
        )
        sync_fact_fts(conn, project_id, cur.lastrowid)
        inserted_facts += 1

    sync_chapter_fts(conn, project_id, chapter_id)

    return {
        "ok": True,
        "chapter_id": chapter_id,
        "chapter_number": chapter["chapter_number"],
        "ending_anchor_words": len(anchor.split()),
        "inserted_facts": inserted_facts,
    }
