"""Chapters, scene cards, SSE streaming writer/editor, and quality check routes."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from backend.database import get_conn, get_llm_config_dict, parse_json_safe, utc_now
from backend.memory_engine import (
    get_ending_anchor,
    sync_chapter_fts,
    sync_scene_fts,
    tail_words,
)
from backend.models import (
    ChapterCreate,
    ChapterUpdate,
    EditChapterRequest,
    LLMConfig,
    PlanScenesRequest,
    QualityCheckRequest,
    SceneCreate,
    SceneUpdate,
    WriteSceneRequest,
)
from backend.quality_checker import analyze_text
from backend.writing_engine import (
    generate_chapter_scenes,
    rebuild_chapter_from_scenes,
    stream_edit_text,
    stream_write_scene,
)

router = APIRouter(prefix="/api", tags=["chapters"])


def _serialize_scene(row) -> dict:
    d = dict(row)
    d["characters_present"] = parse_json_safe(d.get("characters_present"), [])
    return d


def _serialize_chapter(row) -> dict:
    d = dict(row)
    d["memory_synced"] = bool(d.get("memory_synced"))
    eff = (d.get("edited_content") or "").strip() or (d.get("content") or "").strip()
    d["word_count"] = len(eff.split()) if eff else 0
    return d


@router.get("/projects/{project_id}/chapters")
def list_chapters(project_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT c.*, (SELECT COUNT(*) FROM scenes s WHERE s.chapter_id = c.id) AS scene_count
            FROM chapters c
            WHERE c.project_id = ?
            ORDER BY c.chapter_number ASC
            """,
            (project_id,),
        ).fetchall()
        return [_serialize_chapter(r) for r in rows]


@router.post("/projects/{project_id}/chapters", status_code=201)
def create_chapter(project_id: int, payload: ChapterCreate) -> dict:
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        ch_no = payload.chapter_number
        if ch_no is None:
            mx = conn.execute(
                "SELECT COALESCE(MAX(chapter_number), 0) AS m FROM chapters WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            ch_no = int(mx["m"]) + 1
        eff = (payload.edited_content or payload.content or "").strip()
        anchor = tail_words(eff, 300)
        try:
            cur = conn.execute(
                """
                INSERT INTO chapters (project_id, chapter_number, title, outline_brief, content, edited_content, summary, ending_anchor, status, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    ch_no,
                    payload.title.strip() or f"Chương {ch_no}",
                    payload.outline_brief.strip(),
                    payload.content,
                    payload.edited_content,
                    payload.summary.strip(),
                    anchor,
                    payload.status,
                    utc_now(),
                ),
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Chương {ch_no} đã tồn tại hoặc dữ liệu không hợp lệ.") from exc
        ch_id = cur.lastrowid
        if payload.summary.strip():
            sync_chapter_fts(conn, project_id, ch_id)
        row = conn.execute("SELECT * FROM chapters WHERE id = ?", (ch_id,)).fetchone()
        return _serialize_chapter(row)


@router.get("/chapters/{chapter_id}")
def get_chapter(chapter_id: int) -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        data = _serialize_chapter(row)
        scenes = conn.execute(
            "SELECT * FROM scenes WHERE chapter_id = ? ORDER BY scene_number ASC",
            (chapter_id,),
        ).fetchall()
        data["scenes"] = [_serialize_scene(s) for s in scenes]
        return data


@router.put("/chapters/{chapter_id}")
def update_chapter(chapter_id: int, payload: ChapterUpdate) -> dict:
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        updates = payload.model_dump(exclude_unset=True)
        fields, values = [], []
        for col in ("chapter_number", "title", "outline_brief", "content", "edited_content", "summary", "ending_anchor", "status"):
            if col in updates and updates[col] is not None:
                fields.append(f"{col} = ?")
                values.append(updates[col])
        if ("content" in updates or "edited_content" in updates) and "ending_anchor" not in updates:
            new_edited = updates.get("edited_content", existing["edited_content"]) or ""
            new_content = updates.get("content", existing["content"]) or ""
            eff = new_edited.strip() or new_content.strip()
            fields.append("ending_anchor = ?")
            values.append(tail_words(eff, 300))
        fields.append("updated_at = ?")
        values.append(utc_now())
        values.append(chapter_id)
        conn.execute(f"UPDATE chapters SET {', '.join(fields)} WHERE id = ?", values)
        if "summary" in updates:
            sync_chapter_fts(conn, existing["project_id"], chapter_id)
        row = conn.execute("SELECT * FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        return _serialize_chapter(row)


@router.delete("/chapters/{chapter_id}")
def delete_chapter(chapter_id: int) -> dict:
    with get_conn() as conn:
        existing = conn.execute("SELECT project_id FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        conn.execute(
            "DELETE FROM memory_fts WHERE project_id = ? AND source_type = 'chapter_summary' AND source_id = ?",
            (str(existing["project_id"]), str(chapter_id)),
        )
        conn.execute("DELETE FROM chapters WHERE id = ?", (chapter_id,))
        return {"ok": True}


# ---- Scenes ----
@router.get("/chapters/{chapter_id}/scenes")
def list_scenes(chapter_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM scenes WHERE chapter_id = ? ORDER BY scene_number ASC",
            (chapter_id,),
        ).fetchall()
        return [_serialize_scene(r) for r in rows]


@router.post("/chapters/{chapter_id}/scenes", status_code=201)
def create_scene(chapter_id: int, payload: SceneCreate) -> dict:
    with get_conn() as conn:
        ch = conn.execute("SELECT id, project_id, chapter_number FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not ch:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        sc_no = payload.scene_number
        if sc_no is None:
            mx = conn.execute(
                "SELECT COALESCE(MAX(scene_number), 0) AS m FROM scenes WHERE chapter_id = ?",
                (chapter_id,),
            ).fetchone()
            sc_no = int(mx["m"]) + 1
        cur = conn.execute(
            """
            INSERT INTO scenes (chapter_id, scene_number, title, location, pov_character, characters_present, goal, conflict_cost, ending_hook, content, summary, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chapter_id,
                sc_no,
                payload.title.strip() or f"Cảnh {sc_no}",
                payload.location.strip(),
                payload.pov_character.strip(),
                json.dumps(payload.characters_present, ensure_ascii=False),
                payload.goal.strip(),
                payload.conflict_cost.strip(),
                payload.ending_hook.strip(),
                payload.content,
                payload.summary.strip(),
                payload.status,
            ),
        )
        if payload.summary.strip():
            sync_scene_fts(conn, ch["project_id"], ch["chapter_number"], cur.lastrowid)
        row = conn.execute("SELECT * FROM scenes WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _serialize_scene(row)


@router.put("/chapters/{chapter_id}/scenes/{scene_id}")
def update_scene(chapter_id: int, scene_id: int, payload: SceneUpdate) -> dict:
    with get_conn() as conn:
        ch = conn.execute("SELECT project_id, chapter_number FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        existing = conn.execute(
            "SELECT * FROM scenes WHERE id = ? AND chapter_id = ?", (scene_id, chapter_id)
        ).fetchone()
        if not ch or not existing:
            raise HTTPException(status_code=404, detail="Không tìm thấy cảnh.")
        updates = payload.model_dump(exclude_unset=True)
        fields, values = [], []
        for col in ("scene_number", "title", "location", "pov_character", "goal", "conflict_cost", "ending_hook", "content", "summary", "status"):
            if col in updates and updates[col] is not None:
                fields.append(f"{col} = ?")
                values.append(updates[col])
        if "characters_present" in updates and updates["characters_present"] is not None:
            fields.append("characters_present = ?")
            values.append(json.dumps(updates["characters_present"], ensure_ascii=False))
        if fields:
            values.extend([scene_id, chapter_id])
            conn.execute(f"UPDATE scenes SET {', '.join(fields)} WHERE id = ? AND chapter_id = ?", values)
        if "summary" in updates:
            sync_scene_fts(conn, ch["project_id"], ch["chapter_number"], scene_id)
        row = conn.execute("SELECT * FROM scenes WHERE id = ?", (scene_id,)).fetchone()
        return _serialize_scene(row)


@router.delete("/chapters/{chapter_id}/scenes/{scene_id}")
def delete_scene(chapter_id: int, scene_id: int) -> dict:
    with get_conn() as conn:
        ch = conn.execute("SELECT project_id FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not ch:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        conn.execute(
            "DELETE FROM memory_fts WHERE project_id = ? AND source_type = 'scene_summary' AND source_id = ?",
            (str(ch["project_id"]), str(scene_id)),
        )
        cur = conn.execute("DELETE FROM scenes WHERE id = ? AND chapter_id = ?", (scene_id, chapter_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Không tìm thấy cảnh.")
        return {"ok": True}


@router.post("/chapters/{chapter_id}/compile-from-scenes")
def compile_chapter(chapter_id: int) -> dict:
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM chapters WHERE id = ?", (chapter_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        merged = rebuild_chapter_from_scenes(conn, chapter_id)
        return {"ok": True, "content": merged, "word_count": len(merged.split())}


@router.post("/chapters/{chapter_id}/plan-scenes")
async def plan_scenes(chapter_id: int, payload: PlanScenesRequest) -> list[dict]:
    with get_conn() as conn:
        ch = conn.execute("SELECT project_id FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not ch:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        cfg = LLMConfig.model_validate(get_llm_config_dict(conn))
        try:
            return await generate_chapter_scenes(
                conn,
                ch["project_id"],
                chapter_id,
                cfg,
                num_scenes=payload.num_scenes,
                extra_instruction=payload.extra_instruction,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/chapters/{chapter_id}/scenes/{scene_id}/write")
async def write_scene_sse(chapter_id: int, scene_id: int, payload: WriteSceneRequest) -> StreamingResponse:
    with get_conn() as conn:
        ch = conn.execute("SELECT project_id FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        sc = conn.execute("SELECT id FROM scenes WHERE id = ? AND chapter_id = ?", (scene_id, chapter_id)).fetchone()
        if not ch or not sc:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương hoặc cảnh.")
        project_id = ch["project_id"]
        cfg = LLMConfig.model_validate(get_llm_config_dict(conn))

    async def event_gen() -> AsyncIterator[str]:
        with get_conn() as stream_conn:
            try:
                async for ev in stream_write_scene(
                    stream_conn,
                    project_id,
                    chapter_id,
                    scene_id,
                    cfg,
                    extra_instruction=payload.extra_instruction,
                    target_words=payload.target_words,
                ):
                    yield ev
            except Exception as exc:
                yield f"event: error\ndata: {json.dumps({'message': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/chapters/{chapter_id}/edit")
async def edit_chapter_sse(chapter_id: int, payload: EditChapterRequest) -> StreamingResponse:
    with get_conn() as conn:
        ch = conn.execute("SELECT content, edited_content FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not ch:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        target_text = payload.text if payload.text is not None else ((ch["edited_content"] or "").strip() or (ch["content"] or "").strip())
        cfg = LLMConfig.model_validate(get_llm_config_dict(conn))

    if not target_text.strip():
        raise HTTPException(status_code=400, detail="Không có nội dung để biên tập.")

    async def event_gen() -> AsyncIterator[str]:
        try:
            async for ev in stream_edit_text(
                target_text,
                mode=payload.mode,
                prev_context=payload.prev_context,
                custom_instruction=payload.custom_instruction,
                llm_config=cfg,
            ):
                yield ev
        except Exception as exc:
            yield f"event: error\ndata: {json.dumps({'message': str(exc)}, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/chapters/{chapter_id}/quality-check")
def quality_check(chapter_id: int, payload: QualityCheckRequest) -> dict:
    with get_conn() as conn:
        ch = conn.execute("SELECT * FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not ch:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")

        prev_scene_text = ""
        prev_chapter_text = ""
        text = payload.text

        if payload.scene_id is not None:
            sc = conn.execute(
                "SELECT scene_number, content FROM scenes WHERE id = ? AND chapter_id = ?",
                (payload.scene_id, chapter_id),
            ).fetchone()
            if not sc:
                raise HTTPException(status_code=404, detail="Không tìm thấy cảnh.")
            if text is None:
                text = sc["content"] or ""
            _, _, prev_scene_text, prev_chapter_text = get_ending_anchor(
                conn,
                ch["project_id"],
                chapter_id,
                ch["chapter_number"],
                sc["scene_number"],
            )
        else:
            if text is None:
                text = (ch["edited_content"] or "").strip() or (ch["content"] or "").strip()
            prev_ch = conn.execute(
                """
                SELECT content, edited_content FROM chapters
                WHERE project_id = ? AND chapter_number < ?
                ORDER BY chapter_number DESC LIMIT 1
                """,
                (ch["project_id"], ch["chapter_number"]),
            ).fetchone()
            if prev_ch:
                prev_chapter_text = (prev_ch["edited_content"] or prev_ch["content"] or "").strip()

        report = analyze_text(
            text or "",
            previous_scene_text=prev_scene_text,
            previous_chapter_text=prev_chapter_text,
        )
        return report.model_dump()
