"""Loader and parser for root-level craft and anti-slop Markdown files."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from backend.config import BASE_DIR, RULES_FILES


def get_rule_path(slug: str) -> Path:
    meta = RULES_FILES.get(slug)
    if not meta:
        raise KeyError(f"Không tìm thấy nhóm quy tắc: {slug}")
    return BASE_DIR / meta["filename"]


def read_rule(slug: str) -> dict[str, Any]:
    meta = RULES_FILES.get(slug)
    if not meta:
        raise KeyError(f"Không tìm thấy nhóm quy tắc: {slug}")
    path = BASE_DIR / meta["filename"]
    content = path.read_text(encoding="utf-8") if path.exists() else ""
    return {
        "slug": slug,
        "filename": meta["filename"],
        "title": meta["title"],
        "description": meta["description"],
        "content": content,
    }


def list_rules() -> list[dict[str, Any]]:
    return [read_rule(slug) for slug in RULES_FILES]


def save_rule(slug: str, content: str) -> dict[str, Any]:
    path = get_rule_path(slug)
    path.write_text(content, encoding="utf-8")
    return read_rule(slug)


def parse_banned_phrases(markdown_text: str | None = None) -> list[dict[str, str]]:
    """Extract concrete banned phrases from NoiDungCam.md for deterministic scanning."""
    if markdown_text is None:
        path = get_rule_path("banned_phrases")
        if not path.exists():
            return []
        markdown_text = path.read_text(encoding="utf-8")

    phrases: list[dict[str, str]] = []
    seen: set[str] = set()
    current_category = "Chung"

    for raw_line in markdown_text.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            heading = line[3:].strip()
            if heading.lower().startswith("cách xử lý"):
                break
            current_category = heading
            continue
        if not line.startswith("- "):
            continue

        item = line[2:].strip()
        # Drop parenthetical guidance notes and examples after em-dash/vd
        item = re.sub(r"\([^)]*\)", "", item)
        item = re.split(r"\s+[–-]\s+vd\s*:", item, maxsplit=1, flags=re.IGNORECASE)[0]
        # Skip template placeholders that aren't literal phrases
        item = re.sub(r"\[[^\]]+\]", "...", item)

        # Split comma-separated and slash-separated entries carefully
        parts = re.split(r",|/", item)
        for part in parts:
            cleaned = part.strip(" .;:\"'`")
            cleaned = re.sub(r"\s+", " ", cleaned)
            # If entry has wildcard template placeholder like "một làn sóng ... dâng lên", keep regex-friendly stem
            if "..." in cleaned:
                segments = [s.strip() for s in cleaned.split("...") if len(s.strip()) >= 3]
                if len(segments) >= 2:
                    key = " ... ".join(segments).lower()
                    if key not in seen:
                        seen.add(key)
                        phrases.append({
                            "phrase": key,
                            "category": current_category,
                            "kind": "template",
                        })
                elif segments:
                    seg = segments[0].lower()
                    if len(seg) >= 4 and seg not in seen and not seg.startswith(("một cách", "trong khi")):
                        seen.add(seg)
                        phrases.append({
                            "phrase": seg,
                            "category": current_category,
                            "kind": "literal",
                        })
                continue

            # Ignore pure connector starters that produce noisy false positives
            lower = cleaned.lower()
            if lower in {"", "+", "vd"} or len(lower) < 4:
                continue
            if lower.startswith("một cách +"):
                phrases.append({
                    "phrase": "một cách",
                    "category": current_category,
                    "kind": "literal",
                })
                seen.add("một cách")
                continue
            if lower not in seen:
                seen.add(lower)
                phrases.append({
                    "phrase": lower,
                    "category": current_category,
                    "kind": "literal",
                })

    return phrases


def get_compact_craft_rules(reference_author: str = "Brandon Sanderson", lang_main: str = "Tiếng Việt") -> str:
    """Return a tight ~160-token craft prompt suited for 4K-8K local LLM contexts."""
    return (
        f"Bạn là tiểu thuyết gia viết bằng {lang_main}, lấy cảm hứng nhịp kể và kỷ luật xây dựng thế giới từ {reference_author}.\n"
        "QUY TẮC CỐT LÕI:\n"
        "1. Sanderson: Năng lực càng mạnh thì giới hạn và cái giá phải trả càng rõ; không Deus Ex Machina.\n"
        "2. Show, Don't Tell: Miêu tả qua hành động, cảm quan, phản ứng cơ thể thay vì kể cảm xúc trừu tượng.\n"
        "3. Kỷ luật liên kết: Bám chặt Trạng thái hiện tại và Đoạn kết trước đó. Tuyệt đối KHÔNG lặp lại sự kiện đã xảy ra.\n"
        "4. Chống văn phong AI sáo rỗng: Hạn chế 'bỗng nhiên', 'đột nhiên', 'chợt', 'tim đập nhanh', 'thở dài', 'gật đầu', 'lạnh sống lưng', 'một làn sóng ... dâng lên', 'một cách + tính từ'.\n"
        "5. Chèn hành động/cử chỉ sau mỗi 3-4 câu thoại. Không mào đầu, không giải thích ngoài truyện."
    )
