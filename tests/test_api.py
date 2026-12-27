"""End-to-end API tests using FastAPI TestClient and mocked LLM responses."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import database
from backend.main import app


def _mock_stream(*_args, **_kwargs):
    async def _gen():
        yield "Gió đêm thổi qua hành lang đá lạnh. "
        yield "Minh siết chặt chìa khóa đồng, tay trái vẫn còn nhói đau."

    return _gen()


def test_full_studio_api_lifecycle(tmp_path: Path) -> None:
    test_db = tmp_path / "api_test.db"
    with patch.object(database, "DB_PATH", test_db):
        database.init_db(test_db)
        with TestClient(app) as client:
            # 1. Health & UI root
            assert client.get("/api/health").json()["ok"] is True
            html_res = client.get("/")
            assert html_res.status_code == 200
            assert "Novel AI Studio" in html_res.text

            # 2. LLM presets & config
            presets = client.get("/api/llm/presets").json()
            assert any(p["id"] == "unsloth_studio" for p in presets["providers"])
            assert any(v["context_window"] == 8192 for v in presets["vram_presets"])

            cfg_res = client.put("/api/llm/config", json={
                "provider": "unsloth_studio",
                "base_url": "http://localhost:8888/v1",
                "api_key": "sk-test",
                "model": "qwen-7b",
                "vram_preset": "balanced_8k",
                "context_window": 8192,
                "max_output_tokens": 1000,
                "temperature": 0.72,
                "top_p": 0.9,
                "repeat_penalty": 1.1,
                "strip_think_tags": True,
                "timeout_seconds": 120,
            })
            assert cfg_res.status_code == 200
            assert cfg_res.json()["base_url"] == "http://localhost:8888/v1"

            # 3. Create project, character, world rule
            proj = client.post("/api/projects", json={
                "title": "Bụi Tro Thành Cổ",
                "genre": "Dark Fantasy",
                "reference_author": "Brandon Sanderson",
                "core_idea": "Người điều khiển tro phải trả giá bằng nhiệt độ cơ thể.",
            }).json()
            pid = proj["id"]

            char = client.post(f"/api/projects/{pid}/characters", json={
                "name": "Minh",
                "role": "Nhân vật chính",
                "abilities_cost": "Dùng tro làm giảm thân nhiệt",
                "prompt_card": "Cựu thợ rèn điềm tĩnh, bị thương vai trái.",
            }).json()
            assert char["name"] == "Minh"

            rule = client.post(f"/api/projects/{pid}/world-rules", json={
                "category": "Phép thuật",
                "title": "Thuật Tro Tàn",
                "limits_and_costs": "Không thể tạo tro từ hư vô; mất thân nhiệt nhanh.",
                "priority": 1,
            }).json()
            assert rule["title"] == "Thuật Tro Tàn"

            # 4. Create chapter & scene
            ch = client.post(f"/api/projects/{pid}/chapters", json={
                "title": "Đêm Mưa Tro",
                "outline_brief": "Minh đột nhập tháp Bắc lấy chìa khóa đồng.",
            }).json()
            cid = ch["id"]

            sc = client.post(f"/api/chapters/{cid}/scenes", json={
                "title": "Lối Vào Tháp Bắc",
                "location": "Tháp Bắc",
                "pov_character": "Minh",
                "characters_present": ["Minh"],
                "goal": "Mở cánh cửa đá bằng tro tàn",
                "conflict_cost": "Bàn tay bị cóng lạnh",
                "ending_hook": "Nghe tiếng chuông báo động tầng trên",
            }).json()
            sid = sc["id"]

            # 5. Context preview stays within budget
            preview = client.post(f"/api/chapters/{cid}/scenes/{sid}/context-preview", json={}).json()
            assert preview["total_tokens"] <= preview["budget_tokens"]
            assert "Thuật Tro Tàn" in preview["user_prompt"]

            # 6. Stream write scene (mocked LLM)
            with patch("backend.writing_engine.LLMClient.stream_chat", side_effect=_mock_stream):
                with client.stream("POST", f"/api/chapters/{cid}/scenes/{sid}/write", json={"target_words": 200}) as r:
                    assert r.status_code == 200
                    body = "".join(r.iter_text())
            assert "event: token" in body
            assert "event: done" in body
            assert "chìa khóa đồng" in body

            # 7. Extract & commit chapter memory
            mock_extract_json = json.dumps({
                "chapter_summary": "Minh mở được cửa tháp Bắc và giữ chìa khóa đồng nhưng tay bị cóng lạnh.",
                "updated_world_state": {
                    "timeline": "Ngày 1, nửa đêm",
                    "current_location": "Tầng 1 Tháp Bắc",
                    "character_states": [{"name": "Minh", "location": "Tầng 1 Tháp Bắc", "status": "Tay bị cóng lạnh", "inventory": "Chìa khóa đồng"}],
                    "active_threads": [{"title": "Chuông báo động tầng trên", "status": "open"}],
                    "recent_facts": ["Cửa đá tháp Bắc đã bị mở."],
                },
                "new_facts": [{"fact_type": "canon", "entity_tags": "Minh, Tháp Bắc", "content": "Minh đã dùng tro mở cửa đá Tháp Bắc."}],
                "updated_rolling_arc": "Minh thâm nhập Tháp Bắc để tìm sự thật.",
            }, ensure_ascii=False)

            async def _mock_complete(*_a, **_kw):
                return mock_extract_json

            with patch("backend.memory_engine.LLMClient.complete", side_effect=_mock_complete):
                prop = client.post(f"/api/chapters/{cid}/memory/extract").json()
            assert prop["chapter_number"] == 1
            assert "Tháp Bắc" in prop["updated_world_state"]["current_location"]

            commit_res = client.post(f"/api/chapters/{cid}/memory/commit", json=prop).json()
            assert commit_res["ok"] is True
            assert commit_res["inserted_facts"] == 1

            # 8. FTS5 search finds committed memory
            hits = client.get(f"/api/projects/{pid}/memory/search?q=Tháp Bắc").json()
            assert len(hits) >= 1

            # 9. Quality check & rules endpoint & export
            qc = client.post(f"/api/chapters/{cid}/quality-check", json={}).json()
            assert "score" in qc
            rules_res = client.get("/api/rules").json()
            assert rules_res["parsed_banned_count"] >= 15

            exp = client.post(f"/api/projects/{pid}/export", json={"mode": "full"}).json()
            assert "Bụi Tro Thành Cổ" in exp["markdown"]
            assert "Đêm Mưa Tro" in exp["markdown"]
