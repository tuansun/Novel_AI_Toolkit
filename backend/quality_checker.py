"""Deterministic anti-slop (NoiDungCam), anti-loop (5-gram), and structural quality guard."""

from __future__ import annotations

import re
from collections import Counter

from backend.models import LoopHit, QualityReport, SlopHit, StructureWarning
from backend.rules_loader import parse_banned_phrases


def _normalize_words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", (text or "").lower(), flags=re.UNICODE)


def _build_shingles(words: list[str], n: int = 5) -> set[tuple[str, ...]]:
    if len(words) < n:
        return set()
    return {tuple(words[i:i + n]) for i in range(len(words) - n + 1)}


def _is_dialogue_line(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    return s.startswith(('"', "“", "-", "—", "–"))


def analyze_text(
    text: str,
    *,
    banned_phrases: list[dict[str, str]] | None = None,
    previous_scene_text: str = "",
    previous_chapter_text: str = "",
    min_expected_words: int = 80,
) -> QualityReport:
    content = (text or "").strip()
    words = content.split()
    word_count = len(words)

    if word_count == 0:
        return QualityReport(
            word_count=0,
            score=0,
            status="needs_revision",
            structure_warnings=[
                StructureWarning(
                    code="empty",
                    message="Chưa có nội dung để kiểm tra.",
                    severity="warning",
                )
            ],
            summary_text="Chưa có văn bản.",
        )

    phrases = banned_phrases if banned_phrases is not None else parse_banned_phrases()
    lower_text = content.lower()

    slop_hits: list[SlopHit] = []
    loop_hits: list[LoopHit] = []
    structure_warnings: list[StructureWarning] = []
    penalty = 0

    # 1. Anti-Slop check against NoiDungCam.md
    for entry in phrases:
        phrase = entry["phrase"]
        category = entry.get("category", "")
        kind = entry.get("kind", "literal")
        count = 0

        if kind == "template" and " ... " in phrase:
            parts = [re.escape(p) for p in phrase.split(" ... ") if p]
            pattern = r"\b" + r"(?:\s+\S+){0,4}\s+".join(parts) + r"\b"
            count = len(re.findall(pattern, lower_text, flags=re.UNICODE))
        else:
            # Boundary-aware Vietnamese phrase search
            pattern = r"(?<!\w)" + re.escape(phrase) + r"(?!\w)"
            count = len(re.findall(pattern, lower_text, flags=re.UNICODE))

        if count > 0:
            severity = "critical" if count >= 3 else "warning"
            slop_hits.append(
                SlopHit(
                    phrase=phrase,
                    count=count,
                    category=category,
                    severity=severity,
                )
            )
            penalty += 10 if count >= 3 else (2 * count)

    slop_hits.sort(key=lambda h: (-h.count, h.phrase))

    # 2. Anti-Loop check: repeated sentences inside text
    raw_sentences = [
        s.strip()
        for s in re.split(r"[.!?\n]+", content)
        if len(_normalize_words(s)) >= 8
    ]
    norm_sentences = [" ".join(_normalize_words(s)) for s in raw_sentences]
    sent_counts = Counter(norm_sentences)
    for norm_s, cnt in sent_counts.items():
        if cnt >= 2:
            loop_hits.append(
                LoopHit(
                    kind="repeated_sentence",
                    excerpt=norm_s[:120],
                    detail=f"Câu văn bị lặp lại {cnt} lần trong cùng đoạn/chương.",
                    ratio=1.0,
                )
            )
            penalty += 15

    # 3. Anti-Loop check: internal paragraph-to-paragraph 5-gram repetition
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", content) if len(_normalize_words(p)) >= 15]
    para_shingles = [_build_shingles(_normalize_words(p), 5) for p in paragraphs]
    internal_pairs_flagged = 0
    for i in range(len(para_shingles)):
        if not para_shingles[i]:
            continue
        for j in range(i + 1, len(para_shingles)):
            if not para_shingles[j]:
                continue
            inter = para_shingles[i] & para_shingles[j]
            denom = min(len(para_shingles[i]), len(para_shingles[j]))
            ratio = len(inter) / denom if denom else 0.0
            if ratio >= 0.25 and len(inter) >= 4:
                sample = " ".join(next(iter(inter)))
                loop_hits.append(
                    LoopHit(
                        kind="internal_repeat",
                        excerpt=sample,
                        detail=f"Đoạn {i + 1} và đoạn {j + 1} trùng lặp {ratio * 100:.0f}% cụm 5 từ (nguy cơ AI lặp ý).",
                        ratio=round(ratio, 3),
                    )
                )
                penalty += 18
                internal_pairs_flagged += 1
                if internal_pairs_flagged >= 3:
                    break
        if internal_pairs_flagged >= 3:
            break

    # 4. Anti-Loop check: cross-scene & cross-chapter overlap
    curr_shingles = _build_shingles(_normalize_words(content), 5)
    for label, kind, ref_text in (
        ("cảnh trước", "cross_scene_overlap", previous_scene_text),
        ("chương trước", "cross_chapter_overlap", previous_chapter_text),
    ):
        if not ref_text or not curr_shingles:
            continue
        ref_shingles = _build_shingles(_normalize_words(ref_text), 5)
        if not ref_shingles:
            continue
        inter = curr_shingles & ref_shingles
        ratio = len(inter) / len(curr_shingles)
        if ratio >= 0.12 and len(inter) >= 5:
            sample = " ".join(next(iter(inter)))
            loop_hits.append(
                LoopHit(
                    kind=kind,
                    excerpt=sample,
                    detail=f"Trùng lặp {ratio * 100:.1f}% cụm 5 từ với {label} (dấu hiệu lặp cốt truyện).",
                    ratio=round(ratio, 3),
                )
            )
            penalty += 22 if ratio >= 0.2 else 14

    # 5. Structural checks from CauTrucCam.md
    if word_count < min_expected_words:
        structure_warnings.append(
            StructureWarning(
                code="too_short",
                message=f"Nội dung hơi ngắn ({word_count} từ). Kiểm tra xem LLM có dừng sớm hay mất kết nối không.",
                severity="warning",
            )
        )
        penalty += 8

    opening = " ".join(words[:60]).lower()
    if any(k in opening for k in ("chuông báo thức", "báo thức reo", "ngồi dậy nhìn ra cửa sổ")):
        structure_warnings.append(
            StructureWarning(
                code="cliche_opening",
                message="Phát hiện mở đầu sáo rỗng kiểu thức dậy/chuông báo thức (CauTrucCam #6).",
                severity="warning",
            )
        )
        penalty += 10

    lines = [ln.strip() for ln in content.splitlines() if ln.strip()]
    max_dialogue_run = 0
    current_run = 0
    for ln in lines:
        if _is_dialogue_line(ln):
            current_run += 1
            if current_run > max_dialogue_run:
                max_dialogue_run = current_run
        else:
            current_run = 0
    if max_dialogue_run > 4:
        structure_warnings.append(
            StructureWarning(
                code="dialogue_wall",
                message=f"Có {max_dialogue_run} dòng thoại liên tiếp không kèm hành động/miêu tả (CauTrucCam #1).",
                severity="warning",
            )
        )
        penalty += 8

    critical_slop = [h for h in slop_hits if h.severity == "critical"]
    if critical_slop:
        names = ", ".join(f"'{h.phrase}' ({h.count}x)" for h in critical_slop[:3])
        structure_warnings.append(
            StructureWarning(
                code="slop_threshold",
                message=f"Vượt ngưỡng lặp từ cấm (>=3 lần/chương): {names}.",
                severity="critical",
            )
        )

    score = max(0, min(100, 100 - penalty))
    if score >= 80 and not loop_hits and not critical_slop:
        status = "good"
    elif score >= 55:
        status = "warning"
    else:
        status = "needs_revision"

    parts = [f"Điểm chất lượng: {score}/100 ({word_count} từ)."]
    if slop_hits:
        parts.append(f"Phát hiện {sum(h.count for h in slop_hits)} lần dùng từ sáo rỗng.")
    if loop_hits:
        parts.append(f"Cảnh báo {len(loop_hits)} dấu hiệu lặp nội dung.")
    if not slop_hits and not loop_hits and not structure_warnings:
        parts.append("Văn bản sạch, không phát hiện vòng lặp.")

    return QualityReport(
        word_count=word_count,
        score=score,
        status=status,
        slop_hits=slop_hits[:15],
        loop_hits=loop_hits[:10],
        structure_warnings=structure_warnings,
        summary_text=" ".join(parts),
    )
