"""Markdown exporter for full manuscripts, single chapters, and Story Bible backups."""

from __future__ import annotations

import re
import sqlite3
from pathlib import Path
from typing import Any

from backend.config import EXPORTS_DIR
from backend.memory_engine import get_world_state
from backend.token_budget import format_world_state


def _slugify(value: str) -> str:
    clean = re.sub(r"[^\w\s-]", "", (value or "novel").strip(), flags=re.UNICODE)
    clean = re.sub(r"[\s_-]+", "_", clean).strip("_")
    return clean[:60] or "novel"


def export_project(
    conn: sqlite3.Connection,
    project_id: int,
    *,
    mode: str = "full",
    chapter_id: int | None = None,
    use_edited: bool = True,
) -> dict[str, Any]:
    project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not project:
        raise ValueError("Không tìm thấy dự án.")

    out_dir: Path = EXPORTS_DIR / _slugify(project["title"])
    out_dir.mkdir(parents=True, exist_ok=True)

    if mode == "chapter" and chapter_id is not None:
        ch = conn.execute(
            "SELECT * FROM chapters WHERE id = ? AND project_id = ?",
            (chapter_id, project_id),
        ).fetchone()
        if not ch:
            raise ValueError("Không tìm thấy chương.")
        body = (ch["edited_content"] if use_edited and (ch["edited_content"] or "").strip() else ch["content"]) or ""
        md = f"# Chương {ch['chapter_number']}: {ch['title'] or ''}\n\n{body.strip()}\n"
        path = out_dir / f"Chuong_{ch['chapter_number']:02d}.md"
        path.write_text(md, encoding="utf-8")
        return {"filename": path.name, "path": str(path), "markdown": md}

    if mode == "bible":
        chars = conn.execute("SELECT * FROM characters WHERE project_id = ? ORDER BY id ASC", (project_id,)).fetchall()
        rules = conn.execute("SELECT * FROM world_rules WHERE project_id = ? ORDER BY priority ASC, id ASC", (project_id,)).fetchall()
        facts = conn.execute("SELECT * FROM memory_facts WHERE project_id = ? AND is_active = 1 ORDER BY chapter_number ASC, id ASC", (project_id,)).fetchall()
        ws = get_world_state(conn, project_id)
        parts = [
            f"# Story Bible: {project['title']}",
            f"- **Thể loại:** {project['genre']}\n- **Tác giả tham khảo:** {project['reference_author']}\n- **Ngôn ngữ:** {project['lang_main']}",
            f"## Ý tưởng cốt lõi\n\n{project['core_idea'] or '(Chưa có)'}",
            f"## Cốt truyện chính\n\n{project['main_plot'] or '(Chưa có)'}",
            "## Nhân vật",
        ]
        for c in chars:
            parts.append(
                f"### {c['name']} ({c['role']})\n"
                f"- Động lực: {c['motivation']}\n"
                f"- Xung đột: {c['conflict']}\n"
                f"- Năng lực & Cái giá: {c['abilities_cost']}\n"
                f"- Giọng thoại: {c['speech_traits']}"
            )
        parts.append("## Quy tắc thế giới & Hệ thống sức mạnh")
        for r in rules:
            parts.append(
                f"### [{r['category']}] {r['title']}\n"
                f"{r['description']}\n\n**Giới hạn & Cái giá:** {r['limits_and_costs']}"
            )
        parts.append("## Trạng thái thế giới hiện tại\n\n" + format_world_state(ws))
        if facts:
            parts.append("## Sự thật Canon (FTS5 Memory)")
            for f in facts:
                parts.append(f"- [C{f['chapter_number']}/{f['fact_type']}] {f['content']}")
        md = "\n\n".join(parts) + "\n"
        path = out_dir / "Story_Bible.md"
        path.write_text(md, encoding="utf-8")
        return {"filename": path.name, "path": str(path), "markdown": md}

    # Full manuscript export
    chapters = conn.execute(
        "SELECT * FROM chapters WHERE project_id = ? ORDER BY chapter_number ASC",
        (project_id,),
    ).fetchall()
    parts = [f"# {project['title']}\n"]
    for ch in chapters:
        body = (ch["edited_content"] if use_edited and (ch["edited_content"] or "").strip() else ch["content"]) or ""
        if not body.strip():
            continue
        parts.append(f"## Chương {ch['chapter_number']}: {ch['title'] or ''}\n\n{body.strip()}")
    md = "\n\n---\n\n".join(parts) + "\n"
    path = out_dir / "Full_Manuscript.md"
    path.write_text(md, encoding="utf-8")
    return {"filename": path.name, "path": str(path), "markdown": md}
