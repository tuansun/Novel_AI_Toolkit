"""Budget-aware AI worldbuilding, scene planning, streaming scene writer, and block editor."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import AsyncIterator
from typing import Any

from backend.database import parse_json_safe, utc_now
from backend.llm_client import LLMClient, extract_json_object
from backend.memory_engine import (
    get_ending_anchor,
    get_world_state,
    search_memory,
    sync_scene_fts,
    tail_words,
)
from backend.models import LLMConfig
from backend.quality_checker import analyze_text
from backend.rules_loader import get_compact_craft_rules, read_rule
from backend.token_budget import (
    CompiledContext,
    ContextCompiler,
    format_world_state,
    truncate_to_tokens,
)


def compile_scene_context(
    conn: sqlite3.Connection,
    project_id: int,
    chapter_id: int,
    scene_id: int,
    llm_config: LLMConfig,
    *,
    extra_instruction: str = "",
    target_words: int = 550,
) -> tuple[CompiledContext, str, str]:
    """Compile budget-safe prompt context for a scene and also return comparison texts for loop guard."""
    project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    chapter = conn.execute(
        "SELECT * FROM chapters WHERE id = ? AND project_id = ?",
        (chapter_id, project_id),
    ).fetchone()
    scene = conn.execute(
        "SELECT * FROM scenes WHERE id = ? AND chapter_id = ?",
        (scene_id, chapter_id),
    ).fetchone()
    if not project or not chapter or not scene:
        raise ValueError("Không tìm thấy dự án, chương hoặc cảnh.")

    world_state = get_world_state(conn, project_id)
    characters = [dict(r) for r in conn.execute(
        "SELECT * FROM characters WHERE project_id = ? ORDER BY id ASC", (project_id,)
    ).fetchall()]
    world_rules = [dict(r) for r in conn.execute(
        "SELECT * FROM world_rules WHERE project_id = ? ORDER BY priority ASC, id ASC", (project_id,)
    ).fetchall()]

    present_names = parse_json_safe(scene["characters_present"], [])
    if not isinstance(present_names, list):
        present_names = []

    ending_anchor, earlier_summaries, prev_scene_text, prev_chapter_text = get_ending_anchor(
        conn,
        project_id,
        chapter_id,
        chapter["chapter_number"],
        scene["scene_number"],
        max_words=300,
    )

    recent_chapters = [dict(r) for r in conn.execute(
        """
        SELECT chapter_number, title, summary
        FROM chapters
        WHERE project_id = ? AND chapter_number < ? AND TRIM(summary) != ''
        ORDER BY chapter_number DESC
        LIMIT 2
        """,
        (project_id, chapter["chapter_number"]),
    ).fetchall()]
    recent_chapters.reverse()

    # Build FTS5 recall query from current scene goal, location, and characters
    recall_query = " ".join([
        scene["title"] or "",
        scene["location"] or "",
        scene["pov_character"] or "",
        " ".join(str(x) for x in present_names),
        scene["goal"] or "",
        scene["conflict_cost"] or "",
    ])
    recalled = search_memory(
        conn,
        project_id,
        recall_query,
        limit=5,
        exclude_chapter=chapter["chapter_number"],
    )

    compiler = ContextCompiler()
    compiled = compiler.compile_scene_prompt(
        context_window=llm_config.context_window,
        max_output_tokens=llm_config.max_output_tokens,
        project=dict(project),
        chapter=dict(chapter),
        scene=dict(scene),
        present_names=[str(x) for x in present_names],
        world_state=world_state,
        all_characters=characters,
        world_rules=world_rules,
        ending_anchor=ending_anchor,
        earlier_scene_summaries=earlier_summaries,
        recent_chapter_summaries=recent_chapters,
        recalled_memories=recalled,
        extra_instruction=extra_instruction,
        target_words=target_words,
    )
    return compiled, prev_scene_text, prev_chapter_text


def rebuild_chapter_from_scenes(conn: sqlite3.Connection, chapter_id: int) -> str:
    rows = conn.execute(
        "SELECT content FROM scenes WHERE chapter_id = ? ORDER BY scene_number ASC",
        (chapter_id,),
    ).fetchall()
    merged = "\n\n".join(r["content"].strip() for r in rows if (r["content"] or "").strip())
    anchor = tail_words(merged, 300)
    conn.execute(
        "UPDATE chapters SET content = ?, ending_anchor = ?, updated_at = ? WHERE id = ?",
        (merged, anchor, utc_now(), chapter_id),
    )
    return merged


async def generate_worldbuilding_step(
    conn: sqlite3.Connection,
    project_id: int,
    step: str,
    llm_config: LLMConfig,
    *,
    extra_instruction: str = "",
    chapter_count: int = 12,
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    client = llm_client or LLMClient()
    project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    if not project:
        raise ValueError("Không tìm thấy dự án.")

    lang = project["lang_main"] or "Tiếng Việt"
    author = project["reference_author"] or "Brandon Sanderson"
    sys_prompt = (
        f"Bạn là kiến trúc sư tiểu thuyết lấy cảm hứng từ {author}, viết hoàn toàn bằng {lang}. "
        "Hãy ngắn gọn, mạch lạc, bám sát ràng buộc nhân quả và Định luật Sanderson."
    )
    extra_note = f"\nYêu cầu bổ sung của tác giả: {extra_instruction.strip()}" if extra_instruction.strip() else ""

    if step == "plot":
        user_prompt = (
            f"Tên truyện: {project['title']}\n"
            f"Thể loại: {project['genre']}\n"
            f"Ý tưởng cốt lõi: {project['core_idea']}{extra_note}\n\n"
            "Hãy viết phác thảo Cốt truyện chính theo cấu trúc 3 hồi (Promise → Progress → Payoff), "
            "rõ xung đột trung tâm, bước ngoặt giữa (Midpoint), khủng hoảng All is Lost và cao trào kết."
        )
        text = await client.complete(llm_config, [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ], temperature=0.7, max_tokens=min(950, llm_config.max_output_tokens))
        conn.execute(
            "UPDATE projects SET main_plot = ?, updated_at = ? WHERE id = ?",
            (text.strip(), utc_now(), project_id),
        )
        return {"step": "plot", "main_plot": text.strip()}

    if step == "characters":
        plot = truncate_to_tokens(project["main_plot"] or project["core_idea"] or "", 900)
        user_prompt = (
            f"[CỐT TRUYỆN]:\n{plot}{extra_note}\n\n"
            "Tạo 3 nhân vật chính gắn chặt với cốt truyện trên. "
            "Trả về DUY NHẤT JSON array hợp lệ theo mẫu:\n"
            "[\n"
            '  {\n'
            '    "name": "Tên nhân vật",\n'
            '    "role": "vai trò trong truyện",\n'
            '    "motivation": "động lực cốt lõi",\n'
            '    "conflict": "xung đột nội tâm",\n'
            '    "abilities_cost": "năng lực và cái giá phải trả",\n'
            '    "speech_traits": "đặc điểm giọng thoại/hành vi",\n'
            '    "prompt_card": "tóm tắt siêu gọn dưới 40 từ để chèn vào prompt"\n'
            '  }\n'
            "]"
        )
        raw = await client.complete(llm_config, [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ], temperature=0.65, max_tokens=min(950, llm_config.max_output_tokens))
        items = extract_json_object(raw)
        if not isinstance(items, list):
            raise ValueError("LLM không trả về danh sách JSON nhân vật.")

        created: list[dict[str, Any]] = []
        for item in items:
            if not isinstance(item, dict) or not str(item.get("name") or "").strip():
                continue
            cur = conn.execute(
                """
                INSERT INTO characters (project_id, name, role, motivation, conflict, abilities_cost, speech_traits, prompt_card, is_active)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    project_id,
                    str(item["name"]).strip(),
                    str(item.get("role") or "").strip(),
                    str(item.get("motivation") or "").strip(),
                    str(item.get("conflict") or "").strip(),
                    str(item.get("abilities_cost") or "").strip(),
                    str(item.get("speech_traits") or "").strip(),
                    str(item.get("prompt_card") or "").strip(),
                ),
            )
            created.append({"id": cur.lastrowid, "name": str(item["name"]).strip()})
        return {"step": "characters", "created_count": len(created), "characters": created}

    if step == "world_rules":
        plot = truncate_to_tokens(project["main_plot"] or project["core_idea"] or "", 650)
        chars = conn.execute("SELECT name, role, abilities_cost FROM characters WHERE project_id = ?", (project_id,)).fetchall()
        char_brief = "\n".join(f"- {c['name']} ({c['role']}): {c['abilities_cost']}" for c in chars)
        user_prompt = (
            f"[CỐT TRUYỆN]:\n{plot}\n[NHÂN VẬT]:\n{char_brief or '(Chưa có)'}{extra_note}\n\n"
            "Thiết kế 4 quy tắc thế giới / hệ thống phép thuật (tuân thủ Sanderson: nhấn mạnh GIỚI HẠN và CÁI GIÁ PHẢI TRẢ). "
            "Trả về DUY NHẤT JSON array:\n"
            "[\n"
            '  {\n'
            '    "category": "Hệ thống sức mạnh / Xã hội / Địa lý / Kinh tế",\n'
            '    "title": "Tên quy tắc",\n'
            '    "description": "mô tả ngắn gọn",\n'
            '    "limits_and_costs": "những gì KHÔNG thể làm và cái giá phải trả",\n'
            '    "priority": 1\n'
            '  }\n'
            "]"
        )
        raw = await client.complete(llm_config, [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ], temperature=0.6, max_tokens=min(950, llm_config.max_output_tokens))
        items = extract_json_object(raw)
        if not isinstance(items, list):
            raise ValueError("LLM không trả về danh sách JSON quy tắc thế giới.")

        created_rules: list[dict[str, Any]] = []
        for idx, item in enumerate(items):
            if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                continue
            prio = int(item.get("priority") or (1 if idx < 2 else 2))
            prio = max(1, min(5, prio))
            cur = conn.execute(
                """
                INSERT INTO world_rules (project_id, category, title, description, limits_and_costs, priority)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    str(item.get("category") or "Hệ thống sức mạnh").strip(),
                    str(item["title"]).strip(),
                    str(item.get("description") or "").strip(),
                    str(item.get("limits_and_costs") or "").strip(),
                    prio,
                ),
            )
            created_rules.append({"id": cur.lastrowid, "title": str(item["title"]).strip()})
        return {"step": "world_rules", "created_count": len(created_rules), "world_rules": created_rules}

    if step == "outline":
        plot = truncate_to_tokens(project["main_plot"] or project["core_idea"] or "", 650)
        chars = conn.execute("SELECT name, role FROM characters WHERE project_id = ?", (project_id,)).fetchall()
        rules = conn.execute("SELECT title, limits_and_costs FROM world_rules WHERE project_id = ? ORDER BY priority ASC LIMIT 4", (project_id,)).fetchall()
        char_brief = ", ".join(f"{c['name']} ({c['role']})" for c in chars)
        rule_brief = "\n".join(f"- {r['title']}: {r['limits_and_costs']}" for r in rules)

        user_prompt = (
            f"[CỐT TRUYỆN]:\n{plot}\n[NHÂN VẬT]: {char_brief}\n[GIỚI HẠN THẾ GIỚI]:\n{rule_brief}{extra_note}\n\n"
            f"Lập dàn ý {chapter_count} chương liên kết chặt chẽ theo nhân quả (Chương N là hệ quả của Chương N-1, "
            "TUYỆT ĐỐI không lặp lại cùng một xung đột hoặc bối cảnh vô lý). "
            "Trả về DUY NHẤT JSON array:\n"
            "[\n"
            '  {"chapter_number": 1, "title": "Tiêu đề chương", "outline_brief": "2-3 câu sự kiện cụ thể, xung đột và móc nối sang chương sau"}\n'
            "]"
        )
        raw = await client.complete(llm_config, [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ], temperature=0.6, max_tokens=min(1200, max(700, llm_config.max_output_tokens)))
        items = extract_json_object(raw)
        if not isinstance(items, list):
            raise ValueError("LLM không trả về danh sách JSON dàn ý chương.")

        outline_lines: list[str] = []
        created_chapters: list[dict[str, Any]] = []
        for idx, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                continue
            ch_no = int(item.get("chapter_number") or idx)
            title = str(item.get("title") or f"Chương {ch_no}").strip()
            brief = str(item.get("outline_brief") or "").strip()
            outline_lines.append(f"**Chương {ch_no}: {title}** — {brief}")
            conn.execute(
                """
                INSERT INTO chapters (project_id, chapter_number, title, outline_brief, status, updated_at)
                VALUES (?, ?, ?, ?, 'planned', ?)
                ON CONFLICT(project_id, chapter_number)
                DO UPDATE SET title = excluded.title, outline_brief = excluded.outline_brief, updated_at = excluded.updated_at
                """,
                (project_id, ch_no, title, brief, utc_now()),
            )
            created_chapters.append({"chapter_number": ch_no, "title": title})

        conn.execute(
            "UPDATE projects SET global_outline = ?, updated_at = ? WHERE id = ?",
            ("\n\n".join(outline_lines), utc_now(), project_id),
        )
        return {"step": "outline", "created_count": len(created_chapters), "chapters": created_chapters}

    raise ValueError(f"Bước worldbuilding không hợp lệ: {step}")


async def generate_chapter_scenes(
    conn: sqlite3.Connection,
    project_id: int,
    chapter_id: int,
    llm_config: LLMConfig,
    *,
    num_scenes: int = 4,
    extra_instruction: str = "",
    llm_client: LLMClient | None = None,
) -> list[dict[str, Any]]:
    """Break a chapter outline into sequential, non-looping scene cards anchored in WorldState."""
    client = llm_client or LLMClient()
    project = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    chapter = conn.execute(
        "SELECT * FROM chapters WHERE id = ? AND project_id = ?",
        (chapter_id, project_id),
    ).fetchone()
    if not project or not chapter:
        raise ValueError("Không tìm thấy dự án hoặc chương.")

    world_state = get_world_state(conn, project_id)
    prev_ch = conn.execute(
        """
        SELECT chapter_number, title, summary
        FROM chapters
        WHERE project_id = ? AND chapter_number < ?
        ORDER BY chapter_number DESC LIMIT 1
        """,
        (project_id, chapter["chapter_number"]),
    ).fetchone()
    chars = conn.execute("SELECT name, role FROM characters WHERE project_id = ? AND is_active = 1", (project_id,)).fetchall()
    char_names = [c["name"] for c in chars]

    sys_prompt = (
        f"Bạn là biên tập viên lập dàn cảnh (Scene Planner) cho tiểu thuyết bằng {project['lang_main']}. "
        "Mỗi cảnh phải thúc đẩy cốt truyện sang trạng thái MỚI (thay đổi vị trí, thông tin, thương tích hoặc quan hệ). "
        "KHÔNG lặp lại sự kiện đã xảy ra ở chương trước."
    )
    user_prompt = (
        f"[TRẠNG THÁI THẾ GIỚI HIỆN TẠI]:\n{truncate_to_tokens(format_world_state(world_state), 550)}\n\n"
        f"[TÓM TẮT CHƯƠNG TRƯỚC]:\n{prev_ch['summary'] if prev_ch and prev_ch['summary'] else 'Chưa có (Chương mở đầu).'}\n\n"
        f"[DÀN Ý CHƯƠNG {chapter['chapter_number']} - {chapter['title']}]:\n{chapter['outline_brief'] or '(Tự đề xuất hợp lý từ trạng thái hiện tại)'}\n\n"
        f"[DANH SÁCH NHÂN VẬT]: {', '.join(char_names) if char_names else '(Theo dàn ý)'}\n"
        + (f"[CHỈ ĐẠO THÊM]: {extra_instruction.strip()}\n" if extra_instruction.strip() else "")
        + f"\nHãy chia Chương {chapter['chapter_number']} thành đúng {num_scenes} cảnh nối tiếp nhau. "
        "Trả về DUY NHẤT JSON array:\n"
        "[\n"
        '  {\n'
        '    "scene_number": 1,\n'
        '    "title": "Tên ngắn của cảnh",\n'
        '    "location": "địa điểm cụ thể",\n'
        '    "pov_character": "tên nhân vật POV",\n'
        '    "characters_present": ["Tên 1", "Tên 2"],\n'
        '    "goal": "mục tiêu nhân vật trong cảnh này",\n'
        '    "conflict_cost": "vật cản và cái giá phải trả",\n'
        '    "ending_hook": "tình huống kéo sang cảnh tiếp theo"\n'
        "  }\n"
        "]"
    )

    raw = await client.complete(
        llm_config,
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.55,
        max_tokens=min(1000, llm_config.max_output_tokens),
    )
    items = extract_json_object(raw)
    if not isinstance(items, list):
        raise ValueError("LLM không trả về JSON array các thẻ cảnh hợp lệ.")

    conn.execute("DELETE FROM scenes WHERE chapter_id = ?", (chapter_id,))
    created: list[dict[str, Any]] = []
    for idx, item in enumerate(items[:num_scenes], start=1):
        if not isinstance(item, dict):
            continue
        present = item.get("characters_present")
        if not isinstance(present, list):
            present = []
        present_json = json.dumps([str(p).strip() for p in present if str(p).strip()], ensure_ascii=False)
        cur = conn.execute(
            """
            INSERT INTO scenes (chapter_id, scene_number, title, location, pov_character, characters_present, goal, conflict_cost, ending_hook, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'planned')
            """,
            (
                chapter_id,
                idx,
                str(item.get("title") or f"Cảnh {idx}").strip(),
                str(item.get("location") or "").strip(),
                str(item.get("pov_character") or "").strip(),
                present_json,
                str(item.get("goal") or "").strip(),
                str(item.get("conflict_cost") or "").strip(),
                str(item.get("ending_hook") or "").strip(),
            ),
        )
        created.append({
            "id": cur.lastrowid,
            "chapter_id": chapter_id,
            "scene_number": idx,
            "title": str(item.get("title") or f"Cảnh {idx}").strip(),
            "location": str(item.get("location") or "").strip(),
            "pov_character": str(item.get("pov_character") or "").strip(),
            "characters_present": parse_json_safe(present_json, []),
            "goal": str(item.get("goal") or "").strip(),
            "conflict_cost": str(item.get("conflict_cost") or "").strip(),
            "ending_hook": str(item.get("ending_hook") or "").strip(),
            "content": "",
            "summary": "",
            "status": "planned",
        })
    return created


async def stream_write_scene(
    conn: sqlite3.Connection,
    project_id: int,
    chapter_id: int,
    scene_id: int,
    llm_config: LLMConfig,
    *,
    extra_instruction: str = "",
    target_words: int = 550,
    llm_client: LLMClient | None = None,
) -> AsyncIterator[str]:
    """Stream SSE events for writing one scene with strict budget + automatic quality/loop check."""
    client = llm_client or LLMClient()
    compiled, prev_scene_text, prev_chapter_text = compile_scene_context(
        conn,
        project_id,
        chapter_id,
        scene_id,
        llm_config,
        extra_instruction=extra_instruction,
        target_words=target_words,
    )

    yield _sse_event("context", {
        "total_tokens": compiled.total_tokens,
        "budget_tokens": compiled.budget_tokens,
        "utilization_pct": compiled.utilization_pct,
        "warnings": compiled.warnings,
    })

    chunks: list[str] = []
    async for delta in client.stream_chat(llm_config, compiled.messages):
        chunks.append(delta)
        yield _sse_event("token", {"text": delta})

    full_text = "".join(chunks).strip()
    ch_row = conn.execute("SELECT chapter_number FROM chapters WHERE id = ?", (chapter_id,)).fetchone()
    chapter_number = ch_row["chapter_number"] if ch_row else 0

    conn.execute(
        "UPDATE scenes SET content = ?, status = 'drafted' WHERE id = ? AND chapter_id = ?",
        (full_text, scene_id, chapter_id),
    )
    rebuild_chapter_from_scenes(conn, chapter_id)

    # Refresh lightweight scene summary fallback from hook/goal if none exists yet (avoids extra GPU wait)
    existing_sum = conn.execute("SELECT summary, title, goal FROM scenes WHERE id = ?", (scene_id,)).fetchone()
    if existing_sum and not (existing_sum["summary"] or "").strip():
        auto_hint = (existing_sum["goal"] or existing_sum["title"] or "").strip()
        if auto_hint:
            conn.execute("UPDATE scenes SET summary = ? WHERE id = ?", (auto_hint, scene_id))
            sync_scene_fts(conn, project_id, chapter_number, scene_id)
    conn.commit()

    report = analyze_text(
        full_text,
        previous_scene_text=prev_scene_text,
        previous_chapter_text=prev_chapter_text,
        min_expected_words=max(80, int(target_words * 0.3)),
    )
    yield _sse_event("done", {
        "scene_id": scene_id,
        "content": full_text,
        "word_count": len(full_text.split()),
        "quality": report.model_dump(),
    })


def split_into_blocks(text: str, words_per_block: int = 350) -> list[str]:
    """Split text into ~350-word blocks on paragraph boundaries for 6GB VRAM editing."""
    paragraphs = [p for p in (text or "").split("\n\n") if p.strip()]
    blocks: list[str] = []
    current = ""
    for p in paragraphs:
        if current and len(current.split()) + len(p.split()) > words_per_block:
            blocks.append(current.strip())
            current = p + "\n\n"
        else:
            current += p + "\n\n"
    if current.strip():
        blocks.append(current.strip())
    return blocks


async def stream_edit_text(
    text: str,
    *,
    mode: str = "polish",
    prev_context: str = "",
    custom_instruction: str = "",
    llm_config: LLMConfig,
    llm_client: LLMClient | None = None,
) -> AsyncIterator[str]:
    """Stream block-by-block proofreading/polishing using NoiDungCam & CauTrucCam."""
    client = llm_client or LLMClient()
    blocks = split_into_blocks(text, words_per_block=350)
    if not blocks:
        yield _sse_event("error", {"message": "Không có nội dung để biên tập."})
        return

    mode_instructions = {
        "polish": "Gọt giũa câu từ mượt mà, giàu cảm quan ('Show, Don't Tell'), sửa lỗi chính tả và ngữ pháp.",
        "anti_slop": "Loại bỏ triệt để từ ngữ sáo rỗng AI (bỗng nhiên, đột nhiên, thở dài, tim đập nhanh, lạnh sống lưng, một cách + tính từ). Thay bằng hành động cụ thể.",
        "pacing": "Siết nhịp văn, cắt bỏ câu lặp/lê thê, chèn hành động xen kẽ các đoạn thoại dài.",
        "custom": custom_instruction.strip() or "Cải thiện độ rõ ràng và nhịp điệu văn bản.",
    }
    focus_rule = mode_instructions.get(mode, mode_instructions["polish"])
    banned_excerpt = truncate_to_tokens(read_rule("banned_phrases")["content"], 260)

    sys_prompt = (
        "Bạn là Biên tập viên văn học chuyên nghiệp.\n"
        f"TRỌNG TÂM BIÊN TẬP: {focus_rule}\n"
        "QUY TẮC CỨNG:\n"
        "1. TUYỆT ĐỐI KHÔNG đổi cốt truyện, không thêm/bớt sự kiện hay nhân vật.\n"
        "2. Trả về CHỈ đoạn văn đã sửa, KHÔNG giải thích, KHÔNG lời chào.\n"
        f"3. Tránh các cụm từ cấm sau:\n{banned_excerpt}"
    )

    anchor = prev_context[-200:] if prev_context else ""
    total = len(blocks)
    full_parts: list[str] = []

    for idx, block in enumerate(blocks, start=1):
        yield _sse_event("progress", {"block": idx, "total": total})
        user_prompt = (
            (f"[Đoạn liền trước để nối nhịp]: ...{anchor}\n\n" if anchor else "")
            + f"[ĐOẠN CẦN BIÊN TẬP ({idx}/{total})]:\n{block}\n\n"
            "Hãy trả về phiên bản đã biên tập:"
        )
        block_out: list[str] = []
        async for delta in client.stream_chat(
            llm_config,
            [
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.3,
            max_tokens=min(900, max(500, llm_config.max_output_tokens)),
        ):
            block_out.append(delta)
            yield _sse_event("token", {"text": delta})

        edited_block = "".join(block_out).strip()
        full_parts.append(edited_block)
        anchor = edited_block[-200:]
        if idx < total:
            yield _sse_event("token", {"text": "\n\n"})

    edited_full = "\n\n".join(full_parts)
    report = analyze_text(edited_full)
    yield _sse_event("done", {
        "edited_text": edited_full,
        "word_count": len(edited_full.split()),
        "quality": report.model_dump(),
    })


def _sse_event(event_name: str, payload: dict[str, Any]) -> str:
    return f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
