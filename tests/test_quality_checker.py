"""Unit tests for NoiDungCam parser, anti-slop detection, 5-gram loop guard, and think-tag filter."""

from __future__ import annotations

from backend.llm_client import ThinkTagFilter, extract_json_object, strip_think_blocks
from backend.quality_checker import analyze_text
from backend.rules_loader import parse_banned_phrases


def test_parse_banned_phrases_from_repo_markdown() -> None:
    phrases = parse_banned_phrases()
    assert len(phrases) >= 15
    names = {p["phrase"] for p in phrases}
    assert "bỗng nhiên" in names
    assert "thở dài" in names
    assert "lạnh sống lưng" in names


def test_quality_checker_detects_slop_and_loops() -> None:
    repeated_sent = "Hắn chậm rãi bước qua cánh cửa sắt rỉ sét và nhìn vào bóng tối đặc quánh."
    sample = (
        f"Chuông báo thức reo vang bên cạnh giường. Minh ngồi dậy nhìn ra cửa sổ.\n\n"
        f"Bỗng nhiên hắn nghe tiếng động. Bỗng nhiên tim đập nhanh hơn. Bỗng nhiên hắn thở dài.\n\n"
        f"{repeated_sent} {repeated_sent}\n\n"
        '"Anh có nghe thấy không?"\n'
        '"Không, chắc là gió."\n'
        '"Tôi thấy có người."\n'
        '"Đi thôi."\n'
        '"Nhanh lên trước khi trời sáng."\n'
    )
    report = analyze_text(sample, previous_scene_text=repeated_sent)
    assert report.score < 70
    assert report.status in ("warning", "needs_revision")
    assert any(h.phrase == "bỗng nhiên" and h.count >= 3 for h in report.slop_hits)
    assert any(l.kind == "repeated_sentence" for l in report.loop_hits)
    codes = {w.code for w in report.structure_warnings}
    assert "cliche_opening" in codes
    assert "dialogue_wall" in codes
    assert "slop_threshold" in codes


def test_quality_checker_detects_cross_scene_overlap() -> None:
    prev = (
        "Mưa tro phủ kín con hẻm nhỏ phía sau xưởng rèn cũ kỹ. "
        "Minh kéo chặt chiếc áo choàng bạc màu che lấy vết bỏng trên cánh tay trái. "
        "Tiếng bước chân lính tuần tra vang đều trên nền đá xanh ướt sũng."
    )
    curr = (
        "Mưa tro phủ kín con hẻm nhỏ phía sau xưởng rèn cũ kỹ. "
        "Minh kéo chặt chiếc áo choàng bạc màu che lấy vết bỏng trên cánh tay trái. "
        "Sau đó họ đi sang con đường khác yên tĩnh hơn."
    )
    report = analyze_text(curr, previous_scene_text=prev, min_expected_words=20)
    assert any(l.kind == "cross_scene_overlap" for l in report.loop_hits)


def test_think_tag_stripping_and_json_extraction() -> None:
    raw = '<think>Tôi sẽ lập danh sách nhân vật\n{"ignore": true}</think>\n```json\n[{"name": "Minh",},]\n```'
    assert strip_think_blocks(raw).startswith("```json")
    parsed = extract_json_object(raw)
    assert parsed == [{"name": "Minh"}]

    # Streaming split across tags
    flt = ThinkTagFilter(enabled=True)
    out = "".join([
        flt.feed("Mở đầu "),
        flt.feed("<thi"),
        flt.feed("nk>suy luận bí mật"),
        flt.feed("</thi"),
        flt.feed("nk>kết thúc."),
        flt.flush(),
    ])
    assert out == "Mở đầu kết thúc."
