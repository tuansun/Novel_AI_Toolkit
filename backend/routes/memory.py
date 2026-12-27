"""4-Tier Memory routes: World State Ledger, FTS5 Facts & Search, Context Preview, Extract & Commit."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from backend.database import get_conn, get_llm_config_dict, utc_now
from backend.memory_engine import (
    commit_chapter_memory,
    extract_chapter_memory,
    get_world_state,
    save_world_state,
    search_memory,
    sync_fact_fts,
)
from backend.models import (
    ContextPreviewResponse,
    FactCreate,
    FactUpdate,
    LLMConfig,
    MemoryExtractionProposal,
    WorldState,
    WriteSceneRequest,
)
from backend.writing_engine import compile_scene_context

router = APIRouter(prefix="/api", tags=["memory"])


@router.get("/projects/{project_id}/world-state")
def read_world_state(project_id: int) -> dict:
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        return get_world_state(conn, project_id).model_dump()


@router.put("/projects/{project_id}/world-state")
def write_world_state(project_id: int, payload: WorldState) -> dict:
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        return save_world_state(conn, project_id, payload).model_dump()


@router.get("/projects/{project_id}/facts")
def list_facts(project_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM memory_facts WHERE project_id = ? ORDER BY chapter_number DESC, id DESC",
            (project_id,),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_active"] = bool(d["is_active"])
            out.append(d)
        return out


@router.post("/projects/{project_id}/facts", status_code=201)
def create_fact(project_id: int, payload: FactCreate) -> dict:
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        cur = conn.execute(
            """
            INSERT INTO memory_facts (project_id, chapter_number, fact_type, entity_tags, content, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                payload.chapter_number,
                payload.fact_type.strip(),
                payload.entity_tags.strip(),
                payload.content.strip(),
                1 if payload.is_active else 0,
                utc_now(),
            ),
        )
        sync_fact_fts(conn, project_id, cur.lastrowid)
        row = dict(conn.execute("SELECT * FROM memory_facts WHERE id = ?", (cur.lastrowid,)).fetchone())
        row["is_active"] = bool(row["is_active"])
        return row


@router.put("/projects/{project_id}/facts/{fact_id}")
def update_fact(project_id: int, fact_id: int, payload: FactUpdate) -> dict:
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM memory_facts WHERE id = ? AND project_id = ?", (fact_id, project_id)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Không tìm thấy sự thật ký ức.")
        updates = payload.model_dump(exclude_unset=True)
        fields, values = [], []
        for col in ("chapter_number", "fact_type", "entity_tags", "content"):
            if col in updates and updates[col] is not None:
                fields.append(f"{col} = ?")
                values.append(updates[col].strip() if isinstance(updates[col], str) else updates[col])
        if "is_active" in updates and updates["is_active"] is not None:
            fields.append("is_active = ?")
            values.append(1 if updates["is_active"] else 0)
        if fields:
            values.extend([fact_id, project_id])
            conn.execute(f"UPDATE memory_facts SET {', '.join(fields)} WHERE id = ? AND project_id = ?", values)
        sync_fact_fts(conn, project_id, fact_id)
        row = dict(conn.execute("SELECT * FROM memory_facts WHERE id = ?", (fact_id,)).fetchone())
        row["is_active"] = bool(row["is_active"])
        return row


@router.delete("/projects/{project_id}/facts/{fact_id}")
def delete_fact(project_id: int, fact_id: int) -> dict:
    with get_conn() as conn:
        conn.execute(
            "DELETE FROM memory_fts WHERE project_id = ? AND source_type = 'fact' AND source_id = ?",
            (str(project_id), str(fact_id)),
        )
        cur = conn.execute("DELETE FROM memory_facts WHERE id = ? AND project_id = ?", (fact_id, project_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Không tìm thấy sự thật ký ức.")
        return {"ok": True}


@router.get("/projects/{project_id}/memory/search")
def search_project_memory(
    project_id: int,
    q: str = Query(..., min_length=1),
    limit: int = Query(default=8, ge=1, le=20),
) -> list[dict]:
    with get_conn() as conn:
        return search_memory(conn, project_id, q, limit=limit)


@router.post("/chapters/{chapter_id}/scenes/{scene_id}/context-preview", response_model=ContextPreviewResponse)
def preview_scene_context(chapter_id: int, scene_id: int, payload: WriteSceneRequest | None = None) -> dict:
    req = payload or WriteSceneRequest()
    with get_conn() as conn:
        ch = conn.execute("SELECT project_id FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not ch:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        cfg = LLMConfig.model_validate(get_llm_config_dict(conn))
        try:
            compiled, _, _ = compile_scene_context(
                conn,
                ch["project_id"],
                chapter_id,
                scene_id,
                cfg,
                extra_instruction=req.extra_instruction,
                target_words=req.target_words,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        return ContextPreviewResponse(
            context_window=compiled.context_window,
            max_output_tokens=compiled.max_output_tokens,
            budget_tokens=compiled.budget_tokens,
            total_tokens=compiled.total_tokens,
            utilization_pct=compiled.utilization_pct,
            breakdown=compiled.breakdown,
            warnings=compiled.warnings,
            recalled_memories=compiled.recalled_memories,
            system_prompt=compiled.system_prompt,
            user_prompt=compiled.user_prompt,
        ).model_dump()


@router.post("/chapters/{chapter_id}/memory/extract")
async def extract_memory_route(chapter_id: int) -> dict:
    with get_conn() as conn:
        ch = conn.execute("SELECT project_id FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not ch:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        cfg = LLMConfig.model_validate(get_llm_config_dict(conn))
        try:
            proposal = await extract_chapter_memory(conn, ch["project_id"], chapter_id, cfg)
            return proposal.model_dump()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/chapters/{chapter_id}/memory/commit")
def commit_memory_route(chapter_id: int, proposal: MemoryExtractionProposal) -> dict:
    with get_conn() as conn:
        ch = conn.execute("SELECT project_id FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
        if not ch:
            raise HTTPException(status_code=404, detail="Không tìm thấy chương.")
        try:
            return commit_chapter_memory(conn, ch["project_id"], chapter_id, proposal)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
