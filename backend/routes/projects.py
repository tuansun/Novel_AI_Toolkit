"""Projects, characters, world rules, worldbuilding generation, and export routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.database import (
    default_world_state_json,
    get_conn,
    get_llm_config_dict,
    parse_json_safe,
    row_to_dict,
    utc_now,
)
from backend.exporter import export_project
from backend.models import (
    CharacterCreate,
    CharacterUpdate,
    ExportRequest,
    LLMConfig,
    ProjectCreate,
    ProjectUpdate,
    WorldRuleCreate,
    WorldRuleUpdate,
    WorldState,
)
from backend.writing_engine import generate_worldbuilding_step

router = APIRouter(prefix="/api/projects", tags=["projects"])


def _serialize_project(row) -> dict:
    d = row_to_dict(row) or {}
    ws = parse_json_safe(d.pop("world_state_json", None), {})
    d["world_state"] = ws
    return d


@router.get("")
def list_projects() -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT p.*,
                (SELECT COUNT(*) FROM chapters c WHERE c.project_id = p.id) AS chapter_count,
                (SELECT COUNT(*) FROM characters ch WHERE ch.project_id = p.id) AS character_count
            FROM projects p
            ORDER BY p.updated_at DESC, p.id DESC
            """
        ).fetchall()
        return [_serialize_project(r) for r in rows]


@router.post("", status_code=201)
def create_project(payload: ProjectCreate) -> dict:
    now = utc_now()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO projects (title, genre, lang_main, lang_sub, reference_author, core_idea, world_state_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.title.strip(),
                payload.genre.strip(),
                payload.lang_main.strip() or "Tiếng Việt",
                payload.lang_sub.strip(),
                payload.reference_author.strip() or "Brandon Sanderson",
                payload.core_idea.strip(),
                default_world_state_json(),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (cur.lastrowid,)).fetchone()
        return _serialize_project(row)


@router.get("/{project_id}")
def get_project(project_id: int) -> dict:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        return _serialize_project(row)


@router.put("/{project_id}")
def update_project(project_id: int, payload: ProjectUpdate) -> dict:
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        updates = payload.model_dump(exclude_unset=True)
        fields = []
        values = []
        for col in ("title", "genre", "lang_main", "lang_sub", "reference_author", "core_idea", "main_plot", "global_outline", "rolling_arc_summary"):
            if col in updates and updates[col] is not None:
                fields.append(f"{col} = ?")
                values.append(updates[col])
        if "world_state" in updates and updates["world_state"] is not None:
            ws_obj = WorldState.model_validate(updates["world_state"])
            fields.append("world_state_json = ?")
            values.append(ws_obj.model_dump_json())
        fields.append("updated_at = ?")
        values.append(utc_now())
        values.append(project_id)
        conn.execute(f"UPDATE projects SET {', '.join(fields)} WHERE id = ?", values)
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return _serialize_project(row)


@router.delete("/{project_id}")
def delete_project(project_id: int) -> dict:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM projects WHERE id = ?", (project_id,))
        conn.execute("DELETE FROM memory_fts WHERE project_id = ?", (str(project_id),))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        return {"ok": True}


# ---- Characters ----
@router.get("/{project_id}/characters")
def list_characters(project_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM characters WHERE project_id = ? ORDER BY id ASC", (project_id,)
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["is_active"] = bool(d["is_active"])
            out.append(d)
        return out


@router.post("/{project_id}/characters", status_code=201)
def create_character(project_id: int, payload: CharacterCreate) -> dict:
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        cur = conn.execute(
            """
            INSERT INTO characters (project_id, name, role, motivation, conflict, abilities_cost, speech_traits, prompt_card, is_active)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                payload.name.strip(),
                payload.role.strip(),
                payload.motivation.strip(),
                payload.conflict.strip(),
                payload.abilities_cost.strip(),
                payload.speech_traits.strip(),
                payload.prompt_card.strip(),
                1 if payload.is_active else 0,
            ),
        )
        row = dict(conn.execute("SELECT * FROM characters WHERE id = ?", (cur.lastrowid,)).fetchone())
        row["is_active"] = bool(row["is_active"])
        return row


@router.put("/{project_id}/characters/{char_id}")
def update_character(project_id: int, char_id: int, payload: CharacterUpdate) -> dict:
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM characters WHERE id = ? AND project_id = ?", (char_id, project_id)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhân vật.")
        updates = payload.model_dump(exclude_unset=True)
        fields, values = [], []
        for col in ("name", "role", "motivation", "conflict", "abilities_cost", "speech_traits", "prompt_card"):
            if col in updates and updates[col] is not None:
                fields.append(f"{col} = ?")
                values.append(updates[col].strip())
        if "is_active" in updates and updates["is_active"] is not None:
            fields.append("is_active = ?")
            values.append(1 if updates["is_active"] else 0)
        if fields:
            values.extend([char_id, project_id])
            conn.execute(f"UPDATE characters SET {', '.join(fields)} WHERE id = ? AND project_id = ?", values)
        row = dict(conn.execute("SELECT * FROM characters WHERE id = ?", (char_id,)).fetchone())
        row["is_active"] = bool(row["is_active"])
        return row


@router.delete("/{project_id}/characters/{char_id}")
def delete_character(project_id: int, char_id: int) -> dict:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM characters WHERE id = ? AND project_id = ?", (char_id, project_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Không tìm thấy nhân vật.")
        return {"ok": True}


# ---- World Rules ----
@router.get("/{project_id}/world-rules")
def list_world_rules(project_id: int) -> list[dict]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM world_rules WHERE project_id = ? ORDER BY priority ASC, id ASC", (project_id,)
        ).fetchall()
        return [dict(r) for r in rows]


@router.post("/{project_id}/world-rules", status_code=201)
def create_world_rule(project_id: int, payload: WorldRuleCreate) -> dict:
    with get_conn() as conn:
        if not conn.execute("SELECT id FROM projects WHERE id = ?", (project_id,)).fetchone():
            raise HTTPException(status_code=404, detail="Không tìm thấy dự án.")
        cur = conn.execute(
            """
            INSERT INTO world_rules (project_id, category, title, description, limits_and_costs, priority)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                payload.category.strip(),
                payload.title.strip(),
                payload.description.strip(),
                payload.limits_and_costs.strip(),
                payload.priority,
            ),
        )
        return dict(conn.execute("SELECT * FROM world_rules WHERE id = ?", (cur.lastrowid,)).fetchone())


@router.put("/{project_id}/world-rules/{rule_id}")
def update_world_rule(project_id: int, rule_id: int, payload: WorldRuleUpdate) -> dict:
    with get_conn() as conn:
        existing = conn.execute(
            "SELECT * FROM world_rules WHERE id = ? AND project_id = ?", (rule_id, project_id)
        ).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Không tìm thấy quy tắc.")
        updates = payload.model_dump(exclude_unset=True)
        fields, values = [], []
        for col in ("category", "title", "description", "limits_and_costs"):
            if col in updates and updates[col] is not None:
                fields.append(f"{col} = ?")
                values.append(updates[col].strip())
        if "priority" in updates and updates["priority"] is not None:
            fields.append("priority = ?")
            values.append(updates["priority"])
        if fields:
            values.extend([rule_id, project_id])
            conn.execute(f"UPDATE world_rules SET {', '.join(fields)} WHERE id = ? AND project_id = ?", values)
        return dict(conn.execute("SELECT * FROM world_rules WHERE id = ?", (rule_id,)).fetchone())


@router.delete("/{project_id}/world-rules/{rule_id}")
def delete_world_rule(project_id: int, rule_id: int) -> dict:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM world_rules WHERE id = ? AND project_id = ?", (rule_id, project_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Không tìm thấy quy tắc.")
        return {"ok": True}


# ---- AI Worldbuilding Step & Export ----
@router.post("/{project_id}/generate-worldbuilding")
async def generate_worldbuilding(project_id: int, payload: dict) -> dict:
    from backend.models import WorldbuildingGenRequest

    req = WorldbuildingGenRequest.model_validate(payload)
    with get_conn() as conn:
        cfg = LLMConfig.model_validate(get_llm_config_dict(conn))
        try:
            return await generate_worldbuilding_step(
                conn,
                project_id,
                req.step,
                cfg,
                extra_instruction=req.extra_instruction,
                chapter_count=req.chapter_count,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc


@router.post("/{project_id}/export")
def export_manuscript(project_id: int, payload: ExportRequest) -> dict:
    with get_conn() as conn:
        try:
            return export_project(
                conn,
                project_id,
                mode=payload.mode,
                chapter_id=payload.chapter_id,
                use_edited=payload.use_edited,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
