"""Vietnamese-aware token estimator and strict budget compiler for 4K-16K local models."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from backend.models import ContextSection, WorldState
from backend.rules_loader import get_compact_craft_rules


def estimate_tokens(text: str) -> int:
    """Conservative token estimate tuned for Vietnamese diacritics + Latin text."""
    if not text:
        return 0
    clean = text.strip()
    if not clean:
        return 0
    return max(int(len(clean) / 2.8) + 1, int(len(clean.split()) * 1.5))


def truncate_to_tokens(text: str, max_tokens: int, *, from_end: bool = False) -> str:
    """Truncate text cleanly within a token ceiling, preferring paragraph/word boundaries."""
    if not text or max_tokens <= 0:
        return ""
    if estimate_tokens(text) <= max_tokens:
        return text.strip()

    # Start with word-based safe slice
    words = text.split()
    approx_words = max(1, int(max_tokens / 1.5))
    if approx_words >= len(words):
        # Character-dense text fallback
        max_chars = max(1, int(max_tokens * 2.6))
        clipped = text[-max_chars:] if from_end else text[:max_chars]
        return clipped.strip()

    if from_end:
        selected = words[-approx_words:]
        while selected and estimate_tokens(" ".join(selected)) > max_tokens:
            selected = selected[max(1, len(selected) // 10):]
        return " ".join(selected).strip()

    selected = words[:approx_words]
    while selected and estimate_tokens(" ".join(selected)) > max_tokens:
        cut = max(1, len(selected) // 10)
        selected = selected[:-cut]
    return " ".join(selected).strip()


def format_world_state(state: WorldState) -> str:
    parts: list[str] = []
    if state.timeline:
        parts.append(f"- Thời gian hiện tại: {state.timeline}")
    if state.current_location:
        parts.append(f"- Bối cảnh/Vị trí hiện tại: {state.current_location}")

    if state.character_states:
        parts.append("- Trạng thái nhân vật:")
        for cs in state.character_states:
            details = [f"vị trí: {cs.location}" if cs.location else ""]
            if cs.status:
                details.append(f"tình trạng: {cs.status}")
            if cs.inventory:
                details.append(f"vật phẩm: {cs.inventory}")
            if cs.goal:
                details.append(f"mục tiêu: {cs.goal}")
            detail_str = "; ".join(d for d in details if d)
            parts.append(f"  • {cs.name}: {detail_str or 'chưa ghi nhận thay đổi'}")

    open_threads = [t for t in state.active_threads if t.status == "open"]
    if open_threads:
        parts.append("- Tuyến truyện / nút thắt đang mở:")
        for t in open_threads:
            note = f" ({t.notes})" if t.notes else ""
            parts.append(f"  • {t.title}{note}")

    if state.recent_facts:
        parts.append("- Sự thật cốt lõi gần nhất:")
        for fact in state.recent_facts[-6:]:
            parts.append(f"  • {fact}")

    return "\n".join(parts) if parts else "(Chưa có trạng thái thế giới — đây là đoạn mở đầu.)"


def _select_relevant_characters(
    all_characters: list[dict[str, Any]],
    scene: dict[str, Any],
    present_names: list[str],
) -> list[dict[str, Any]]:
    active = [c for c in all_characters if c.get("is_active", 1)]
    if not active:
        return []

    haystack = " ".join(
        [
            scene.get("title", ""),
            scene.get("pov_character", ""),
            scene.get("goal", ""),
            scene.get("conflict_cost", ""),
            " ".join(present_names),
        ]
    ).lower()

    matched: list[dict[str, Any]] = []
    for char in active:
        name = (char.get("name") or "").strip()
        if not name:
            continue
        lower_name = name.lower()
        first_token = lower_name.split()[-1] if lower_name.split() else lower_name
        if (
            lower_name in haystack
            or (len(first_token) >= 3 and first_token in haystack)
            or any(lower_name == p.lower() for p in present_names)
        ):
            matched.append(char)

    # Fallback: include first 2 active characters if scene doesn't specify names yet
    return matched if matched else active[:2]


def _format_character_card(char: dict[str, Any]) -> str:
    prompt_card = (char.get("prompt_card") or "").strip()
    if prompt_card:
        return f"• {char['name']} ({char.get('role', '')}): {prompt_card}"
    bits = []
    if char.get("role"):
        bits.append(f"vai trò: {char['role']}")
    if char.get("motivation"):
        bits.append(f"động lực: {char['motivation']}")
    if char.get("conflict"):
        bits.append(f"xung đột: {char['conflict']}")
    if char.get("abilities_cost"):
        bits.append(f"năng lực/cái giá: {char['abilities_cost']}")
    if char.get("speech_traits"):
        bits.append(f"giọng thoại: {char['speech_traits']}")
    return f"• {char['name']}: " + "; ".join(bits)


@dataclass
class CompiledContext:
    messages: list[dict[str, str]]
    breakdown: list[ContextSection]
    total_tokens: int
    budget_tokens: int
    context_window: int
    max_output_tokens: int
    utilization_pct: float
    warnings: list[str]
    recalled_memories: list[dict[str, Any]]
    system_prompt: str
    user_prompt: str


class ContextCompiler:
    """Packs 4-tier memory strictly within the local model's VRAM context budget."""

    # Priority shares summing to 1.0
    RATIOS = {
        "system": 0.12,
        "scene_card": 0.15,
        "world_state": 0.22,
        "anchor": 0.25,
        "bible": 0.14,
        "long_term": 0.12,
    }

    def compile_scene_prompt(
        self,
        *,
        context_window: int,
        max_output_tokens: int,
        project: dict[str, Any],
        chapter: dict[str, Any],
        scene: dict[str, Any],
        present_names: list[str],
        world_state: WorldState,
        all_characters: list[dict[str, Any]],
        world_rules: list[dict[str, Any]],
        ending_anchor: str,
        earlier_scene_summaries: list[dict[str, Any]],
        recent_chapter_summaries: list[dict[str, Any]],
        recalled_memories: list[dict[str, Any]],
        extra_instruction: str = "",
        target_words: int = 550,
    ) -> CompiledContext:
        warnings: list[str] = []
        input_budget = max(1024, context_window - max_output_tokens - 256)

        budgets = {
            key: max(80, int(input_budget * ratio))
            for key, ratio in self.RATIOS.items()
        }

        # 1. System Prompt & Compact Craft Rules
        sys_raw = get_compact_craft_rules(
            reference_author=project.get("reference_author") or "Brandon Sanderson",
            lang_main=project.get("lang_main") or "Tiếng Việt",
        )
        lang_sub = (project.get("lang_sub") or "").strip()
        if lang_sub:
            sys_raw += f"\n(Ngôn ngữ phụ cho thuật ngữ nếu cần: {lang_sub})"
        system_text = truncate_to_tokens(sys_raw, budgets["system"])

        # 2. World State Ledger (Tier 2 - Anti-drift)
        ws_raw = format_world_state(world_state)
        world_state_text = truncate_to_tokens(ws_raw, budgets["world_state"])
        if estimate_tokens(ws_raw) > budgets["world_state"]:
            warnings.append("World State dài hơn định mức, đã rút gọn phần cuối.")

        # 3. Filtered Story Bible Slice (Tier 1 - Only relevant chars & high-priority rules)
        relevant_chars = _select_relevant_characters(all_characters, scene, present_names)
        char_lines = [_format_character_card(c) for c in relevant_chars]
        sorted_rules = sorted(world_rules, key=lambda r: int(r.get("priority") or 1))
        rule_lines = []
        for r in sorted_rules[:5]:
            cost_part = f" | Giới hạn & Cái giá: {r['limits_and_costs']}" if r.get("limits_and_costs") else ""
            desc_part = f" {r['description']}" if r.get("description") else ""
            rule_lines.append(f"• [{r.get('category', 'Quy tắc')}] {r['title']}:{desc_part}{cost_part}")
        bible_raw_parts = []
        if char_lines:
            bible_raw_parts.append("NHÂN VẬT CÓ MẶT:\n" + "\n".join(char_lines))
        if rule_lines:
            bible_raw_parts.append("LUẬT THẾ GIỚI & GIỚI HẠN:\n" + "\n".join(rule_lines))
        bible_raw = "\n\n".join(bible_raw_parts) or "(Chưa có hồ sơ nhân vật / luật thế giới.)"
        bible_text = truncate_to_tokens(bible_raw, budgets["bible"])

        # 4. Long-Term Memory (Tier 3 Rolling Arc + Recent Chapter Summaries + Tier 4 FTS5 Hits)
        lt_parts: list[str] = []
        rolling_arc = (project.get("rolling_arc_summary") or "").strip()
        if rolling_arc:
            lt_parts.append(f"Diễn biến tổng quát (Arc Digest): {rolling_arc}")
        if recent_chapter_summaries:
            lt_parts.append("Tóm tắt chương gần nhất:")
            for ch in recent_chapter_summaries[-2:]:
                lt_parts.append(f"- Chương {ch['chapter_number']} ({ch.get('title', '')}): {ch['summary']}")
        if recalled_memories:
            lt_parts.append("Ký ức liên quan được truy hồi (FTS5):")
            for mem in recalled_memories[:5]:
                src = mem.get("source_type", "fact")
                ch_no = mem.get("chapter_number", 0)
                lt_parts.append(f"- [C{ch_no}/{src}] {mem['content']}")
        lt_raw = "\n".join(lt_parts) if lt_parts else "(Chưa có ký ức dài hạn.)"
        long_term_text = truncate_to_tokens(lt_raw, budgets["long_term"])

        # 5. Immediate Continuity Anchor (Tier 2b - Exact previous tail + earlier scenes in chapter)
        anchor_parts: list[str] = []
        if earlier_scene_summaries:
            anchor_parts.append("Các cảnh đã viết trong chương này (KHÔNG VIẾT LẠI):")
            for sc in earlier_scene_summaries:
                s_txt = sc.get("summary") or sc.get("goal") or "(đã diễn ra)"
                anchor_parts.append(f"- Cảnh {sc['scene_number']}: {s_txt}")
        if ending_anchor.strip():
            # Reserve most of anchor budget for exact ending prose tail
            reserved_for_list = estimate_tokens("\n".join(anchor_parts))
            tail_budget = max(80, budgets["anchor"] - reserved_for_list - 20)
            tail = truncate_to_tokens(ending_anchor.strip(), tail_budget, from_end=True)
            anchor_parts.append(f"ĐOẠN VĂN NGAY TRƯỚC ĐÓ (viết nối tiếp trực tiếp, KHÔNG lặp lại):\n...{tail}")
        else:
            anchor_parts.append("(Đây là cảnh mở đầu tiên của truyện.)")
        anchor_text = truncate_to_tokens("\n\n".join(anchor_parts), budgets["anchor"])

        # 6. Current Chapter & Scene Beat Card
        scene_parts = [
            f"Chương {chapter.get('chapter_number')}: {chapter.get('title') or 'Chưa đặt tên'}",
        ]
        if chapter.get("outline_brief"):
            scene_parts.append(f"Tóm tắt chương: {chapter['outline_brief']}")
        scene_parts.extend([
            f"Cảnh {scene.get('scene_number')}: {scene.get('title') or 'Cảnh hiện tại'}",
            f"- Địa điểm: {scene.get('location') or world_state.current_location or 'Theo ngữ cảnh trước đó'}",
            f"- Góc nhìn (POV): {scene.get('pov_character') or 'Nhân vật chính'}",
            f"- Nhân vật có mặt: {', '.join(present_names) if present_names else 'Theo cảnh'}",
            f"- Mục tiêu cảnh: {scene.get('goal') or 'Thúc đẩy cốt truyện tiến lên một bước rõ rệt.'}",
            f"- Xung đột & Cái giá (Sanderson): {scene.get('conflict_cost') or 'Gặp trở ngại thật sự, không giải quyết dễ dàng.'}",
            f"- Móc kết thúc cảnh (Hook): {scene.get('ending_hook') or 'Mở ra câu hỏi hoặc nguy cơ dẫn sang cảnh tiếp theo.'}",
            f"- Độ dài mục tiêu: khoảng {target_words} từ.",
        ])
        if extra_instruction.strip():
            scene_parts.append(f"- Chỉ đạo thêm của tác giả: {extra_instruction.strip()}")
        scene_text = truncate_to_tokens("\n".join(scene_parts), budgets["scene_card"])

        # Assemble final messages
        user_prompt = (
            f"=== [TRẠNG THÁI THẾ GIỚI HIỆN TẠI] ===\n{world_state_text}\n\n"
            f"=== [HỒ SƠ NHÂN VẬT & LUẬT LIÊN QUAN] ===\n{bible_text}\n\n"
            f"=== [KÝ ỨC DÀI HẠN] ===\n{long_term_text}\n\n"
            f"=== [MỎ NEO NỐI TIẾP LIỀN MẠCH] ===\n{anchor_text}\n\n"
            f"=== [NHIỆM VỤ CẢNH HIỆN TẠI] ===\n{scene_text}\n\n"
            "Hãy viết trực tiếp nội dung cảnh trên. Không tiêu đề, không lời dẫn, không tóm tắt lại đoạn cũ."
        )

        # Final strict safety trim if overhead pushed slightly over input_budget
        while (
            estimate_tokens(system_text) + estimate_tokens(user_prompt) > input_budget
            and len(long_term_text) > 100
        ):
            long_term_text = truncate_to_tokens(long_term_text, int(estimate_tokens(long_term_text) * 0.7))
            user_prompt = (
                f"=== [TRẠNG THÁI THẾ GIỚI HIỆN TẠI] ===\n{world_state_text}\n\n"
                f"=== [HỒ SƠ NHÂN VẬT & LUẬT LIÊN QUAN] ===\n{bible_text}\n\n"
                f"=== [KÝ ỨC DÀI HẠN] ===\n{long_term_text}\n\n"
                f"=== [MỎ NEO NỐI TIẾP LIỀN MẠCH] ===\n{anchor_text}\n\n"
                f"=== [NHIỆM VỤ CẢNH HIỆN TẠI] ===\n{scene_text}\n\n"
                "Hãy viết trực tiếp nội dung cảnh trên. Không tiêu đề, không lời dẫn, không tóm tắt lại đoạn cũ."
            )
            if "Đã tự động nén Ký ức dài hạn để vừa VRAM." not in warnings:
                warnings.append("Đã tự động nén Ký ức dài hạn để vừa VRAM.")

        while (
            estimate_tokens(system_text) + estimate_tokens(user_prompt) > input_budget
            and len(anchor_text) > 150
        ):
            anchor_text = truncate_to_tokens(anchor_text, int(estimate_tokens(anchor_text) * 0.75), from_end=True)
            user_prompt = (
                f"=== [TRẠNG THÁI THẾ GIỚI HIỆN TẠI] ===\n{world_state_text}\n\n"
                f"=== [HỒ SƠ NHÂN VẬT & LUẬT LIÊN QUAN] ===\n{bible_text}\n\n"
                f"=== [KÝ ỨC DÀI HẠN] ===\n{long_term_text}\n\n"
                f"=== [MỎ NEO NỐI TIẾP LIỀN MẠCH] ===\n{anchor_text}\n\n"
                f"=== [NHIỆM VỤ CẢNH HIỆN TẠI] ===\n{scene_text}\n\n"
                "Hãy viết trực tiếp nội dung cảnh trên. Không tiêu đề, không lời dẫn, không tóm tắt lại đoạn cũ."
            )
            if "Đã tự động rút ngắn Mỏ neo nối tiếp để không tràn Context." not in warnings:
                warnings.append("Đã tự động rút ngắn Mỏ neo nối tiếp để không tràn Context.")

        breakdown = [
            ContextSection(
                key="system",
                label="Quy tắc & Phong cách",
                tokens=estimate_tokens(system_text),
                budget=budgets["system"],
                preview=system_text,
            ),
            ContextSection(
                key="scene_card",
                label="Thẻ cảnh hiện tại",
                tokens=estimate_tokens(scene_text),
                budget=budgets["scene_card"],
                preview=scene_text,
            ),
            ContextSection(
                key="world_state",
                label="Trạng thái thế giới (Tầng 2)",
                tokens=estimate_tokens(world_state_text),
                budget=budgets["world_state"],
                preview=world_state_text,
            ),
            ContextSection(
                key="anchor",
                label="Mỏ neo nối tiếp (Tầng 2b)",
                tokens=estimate_tokens(anchor_text),
                budget=budgets["anchor"],
                preview=anchor_text,
            ),
            ContextSection(
                key="bible",
                label="Nhân vật & Luật liên quan (Tầng 1)",
                tokens=estimate_tokens(bible_text),
                budget=budgets["bible"],
                preview=bible_text,
            ),
            ContextSection(
                key="long_term",
                label="Ký ức dài hạn & FTS5 (Tầng 3-4)",
                tokens=estimate_tokens(long_term_text),
                budget=budgets["long_term"],
                preview=long_term_text,
            ),
        ]

        total_tokens = estimate_tokens(system_text) + estimate_tokens(user_prompt)
        utilization_pct = round(min(100.0, (total_tokens / max(1, input_budget)) * 100.0), 1)
        if utilization_pct >= 92.0:
            warnings.append(
                f"Ngữ cảnh đang dùng {utilization_pct}% giới hạn ({total_tokens}/{input_budget} token). "
                "Nên giữ gọn World State hoặc tăng Context lên 8K."
            )

        messages = [
            {"role": "system", "content": system_text},
            {"role": "user", "content": user_prompt},
        ]
        return CompiledContext(
            messages=messages,
            breakdown=breakdown,
            total_tokens=total_tokens,
            budget_tokens=input_budget,
            context_window=context_window,
            max_output_tokens=max_output_tokens,
            utilization_pct=utilization_pct,
            warnings=warnings,
            recalled_memories=recalled_memories[:5],
            system_prompt=system_text,
            user_prompt=user_prompt,
        )
