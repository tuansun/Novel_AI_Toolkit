"""Unit tests for FTS5 Vietnamese memory search, WorldState, and ContextCompiler token budgets."""

from __future__ import annotations

from pathlib import Path

from backend.database import build_fts_query, get_conn, init_db
from backend.memory_engine import (
    commit_chapter_memory,
    get_ending_anchor,
    get_world_state,
    save_world_state,
    search_memory,
    sync_fact_fts,
)
from backend.models import (
    CharacterStateEntry,
    MemoryExtractionProposal,
    PlotThreadEntry,
    WorldState,
)
from backend.token_budget import ContextCompiler, estimate_tokens


def _setup_temp_db(tmp_path: Path) -> Path:
    db = tmp_path / "test_novel.db"
    init_db(db)
    return db


def test_fts_query_sanitizes_vietnamese_and_operators() -> None:
    q = build_fts_query('Minh (mất "chìa khóa-đồng"): NOT OR AND trời mưa?')
    assert q
    # Every term must be double-quoted and joined by OR
    parts = [p.strip() for p in q.split(" OR ")]
    assert all(p.startswith('"') and p.endswith('"') for p in parts)
    assert '"minh"' in parts
    assert '"chìa"' in parts
    assert '"not"' not in parts


def test_memory_fts5_search_and_ending_anchor(tmp_path: Path) -> None:
    db = _setup_temp_db(tmp_path)
    with get_conn(db) as conn:
        cur = conn.execute(
            """
            INSERT INTO projects (title, genre, lang_main, reference_author, core_idea, world_state_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("Bụi Tro", "Fantasy", "Tiếng Việt", "Brandon Sanderson", "Ý tưởng", "{}", "2026-01-01", "2026-01-01"),
        )
        pid = cur.lastrowid

        cur = conn.execute(
            """
            INSERT INTO memory_facts (project_id, chapter_number, fact_type, entity_tags, content, is_active, created_at)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (pid, 1, "item", "Minh, chìa khóa đồng", "Minh giấu chiếc chìa khóa đồng sau bức tượng đá ở tháp Bắc.", "2026-01-01"),
        )
        sync_fact_fts(conn, pid, cur.lastrowid)

        hits = search_memory(conn, pid, "chìa khóa đồng (bị vỡ)?", limit=5)
        assert len(hits) == 1
        assert "tượng đá" in hits[0]["content"]

        # Create chapter 1 and commit memory proposal
        ch1 = conn.execute(
            """
            INSERT INTO chapters (project_id, chapter_number, title, content, updated_at)
            VALUES (?, 1, 'Khởi đầu', ?, '2026-01-01')
            """,
            (pid, " ".join(f"từ_{i}" for i in range(420))),
        ).lastrowid

        prop = MemoryExtractionProposal(
            chapter_number=1,
            chapter_summary="Minh phá ấn ở tháp Bắc nhưng bị thương vai trái.",
            updated_world_state=WorldState(
                timeline="Ngày 2, bình minh",
                current_location="Cổng Tây thành cổ",
                character_states=[
                    CharacterStateEntry(name="Minh", location="Cổng Tây", status="Bị thương vai trái", inventory="Chìa khóa đồng")
                ],
                active_threads=[
                    PlotThreadEntry(title="Ai đã mở phong ấn tầng hầm?", status="open")
                ],
                recent_facts=["Phong ấn tầng hầm đã nứt."],
            ),
            new_facts=[{"fact_type": "injury", "entity_tags": "Minh", "content": "Minh bị thương ở vai trái khi phá ấn."}],
            updated_rolling_arc="Hành trình bắt đầu từ sự cố tháp Bắc.",
        )
        commit_chapter_memory(conn, pid, ch1, prop)

        ws = get_world_state(conn, pid)
        assert ws.timeline == "Ngày 2, bình minh"
        assert ws.character_states[0].status == "Bị thương vai trái"

        anchor, _, _, prev_ch_text = get_ending_anchor(conn, pid, 999, 2, 1, max_words=100)
        assert len(anchor.split()) == 100
        assert "từ_419" in anchor
        assert "từ_0" in prev_ch_text


def test_context_compiler_respects_4k_and_8k_budgets() -> None:
    compiler = ContextCompiler()
    huge_text = " ".join(["Cảnh mưa tro rơi dày đặc trên mái ngói rêu phong của thành trì cũ."] * 350)
    ws = WorldState(
        timeline="Ngày 10",
        current_location="Tháp chuông",
        character_states=[
            CharacterStateEntry(name="Minh", location="Tháp chuông", status="Cạn kiệt năng lượng", inventory="Đá tro"),
            CharacterStateEntry(name="Lan", location="Chợ đen", status="Đang bị truy lùng", inventory="Mật thư"),
        ],
        active_threads=[PlotThreadEntry(title="Âm mưu hội đồng tro", status="open", notes=huge_text[:1200])],
        recent_facts=[f"Sự thật số {i}: " + "thông tin chi tiết quan trọng " * 10 for i in range(10)],
    )
    chars = [
        {"name": "Minh", "role": "Chính", "prompt_card": "Cựu thợ rèn dùng tro, trả giá bằng nhiệt thân thể.", "is_active": 1},
        {"name": "Lan", "role": "Đồng minh", "prompt_card": "Thương buôn mật thư sắc sảo.", "is_active": 1},
        {"name": "Nhân vật phụ xa", "role": "Phụ", "prompt_card": "Không xuất hiện ở cảnh này.", "is_active": 1},
    ]
    rules = [
        {"category": "Phép thuật", "title": "Lò Tro", "description": "Điều khiển tro bụi", "limits_and_costs": "Mất thân nhiệt nhanh", "priority": 1},
    ]

    for ctx_win, max_out in ((4096, 700), (8192, 1000)):
        compiled = compiler.compile_scene_prompt(
            context_window=ctx_win,
            max_output_tokens=max_out,
            project={"title": "Test", "lang_main": "Tiếng Việt", "reference_author": "Brandon Sanderson", "rolling_arc_summary": huge_text[:900]},
            chapter={"chapter_number": 5, "title": "Tháp Chuông", "outline_brief": "Minh đối đầu sát thủ."},
            scene={"scene_number": 2, "title": "Trên đỉnh tháp", "location": "Tháp chuông", "pov_character": "Minh", "goal": "Giữ mật thư", "conflict_cost": "Không đủ tro"},
            present_names=["Minh"],
            world_state=ws,
            all_characters=chars,
            world_rules=rules,
            ending_anchor=huge_text,
            earlier_scene_summaries=[{"scene_number": 1, "summary": "Minh leo lên cầu thang đá bị sập."}],
            recent_chapter_summaries=[{"chapter_number": 4, "title": "Mưa Tro", "summary": "Minh trốn khỏi chợ đen."}],
            recalled_memories=[{"source_type": "fact", "chapter_number": 1, "content": "Minh từng sửa chuông đồng ở đây."}],
        )
        assert compiled.total_tokens <= compiled.budget_tokens
        assert compiled.total_tokens + max_out < ctx_win
        # Filtered bible must include Minh and exclude unrelated side character
        assert "Minh" in compiled.user_prompt
        assert "Nhân vật phụ xa" not in compiled.user_prompt
        assert estimate_tokens(compiled.system_prompt) > 0
