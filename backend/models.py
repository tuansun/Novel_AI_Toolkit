"""Pydantic v2 schemas for Novel AI Toolkit API and internal engines."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class LLMConfig(BaseModel):
    provider: str = "lm_studio"
    base_url: str = "http://localhost:1234/v1"
    api_key: str = "lm-studio"
    model: str = "local-model"
    vram_preset: str = "balanced_8k"
    context_window: int = Field(default=8192, ge=1024, le=131072)
    max_output_tokens: int = Field(default=1000, ge=128, le=8192)
    temperature: float = Field(default=0.72, ge=0.0, le=2.0)
    top_p: float = Field(default=0.90, ge=0.05, le=1.0)
    repeat_penalty: float = Field(default=1.10, ge=1.0, le=2.0)
    strip_think_tags: bool = True
    timeout_seconds: int = Field(default=180, ge=10, le=900)


class CharacterStateEntry(BaseModel):
    name: str
    location: str = ""
    status: str = ""
    inventory: str = ""
    goal: str = ""


class PlotThreadEntry(BaseModel):
    title: str
    status: Literal["open", "resolved"] = "open"
    notes: str = ""


class WorldState(BaseModel):
    timeline: str = ""
    current_location: str = ""
    character_states: list[CharacterStateEntry] = Field(default_factory=list)
    active_threads: list[PlotThreadEntry] = Field(default_factory=list)
    recent_facts: list[str] = Field(default_factory=list)


class ProjectCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    genre: str = "Fantasy"
    lang_main: str = "Tiếng Việt"
    lang_sub: str = ""
    reference_author: str = "Brandon Sanderson"
    core_idea: str = ""


class ProjectUpdate(BaseModel):
    title: str | None = None
    genre: str | None = None
    lang_main: str | None = None
    lang_sub: str | None = None
    reference_author: str | None = None
    core_idea: str | None = None
    main_plot: str | None = None
    global_outline: str | None = None
    rolling_arc_summary: str | None = None
    world_state: WorldState | None = None


class CharacterCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    role: str = ""
    motivation: str = ""
    conflict: str = ""
    abilities_cost: str = ""
    speech_traits: str = ""
    prompt_card: str = ""
    is_active: bool = True


class CharacterUpdate(BaseModel):
    name: str | None = None
    role: str | None = None
    motivation: str | None = None
    conflict: str | None = None
    abilities_cost: str | None = None
    speech_traits: str | None = None
    prompt_card: str | None = None
    is_active: bool | None = None


class WorldRuleCreate(BaseModel):
    category: str = "Hệ thống sức mạnh"
    title: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    limits_and_costs: str = ""
    priority: int = Field(default=1, ge=1, le=5)


class WorldRuleUpdate(BaseModel):
    category: str | None = None
    title: str | None = None
    description: str | None = None
    limits_and_costs: str | None = None
    priority: int | None = None


class ChapterCreate(BaseModel):
    chapter_number: int | None = Field(default=None, ge=1)
    title: str = ""
    outline_brief: str = ""
    content: str = ""
    edited_content: str = ""
    summary: str = ""
    status: str = "draft"


class ChapterUpdate(BaseModel):
    chapter_number: int | None = Field(default=None, ge=1)
    title: str | None = None
    outline_brief: str | None = None
    content: str | None = None
    edited_content: str | None = None
    summary: str | None = None
    ending_anchor: str | None = None
    status: str | None = None


class SceneCreate(BaseModel):
    scene_number: int | None = Field(default=None, ge=1)
    title: str = ""
    location: str = ""
    pov_character: str = ""
    characters_present: list[str] = Field(default_factory=list)
    goal: str = ""
    conflict_cost: str = ""
    ending_hook: str = ""
    content: str = ""
    summary: str = ""
    status: str = "planned"


class SceneUpdate(BaseModel):
    scene_number: int | None = Field(default=None, ge=1)
    title: str | None = None
    location: str | None = None
    pov_character: str | None = None
    characters_present: list[str] | None = None
    goal: str | None = None
    conflict_cost: str | None = None
    ending_hook: str | None = None
    content: str | None = None
    summary: str | None = None
    status: str | None = None


class FactCreate(BaseModel):
    chapter_number: int = Field(default=0, ge=0)
    fact_type: str = "canon"
    entity_tags: str = ""
    content: str = Field(..., min_length=1)
    is_active: bool = True


class FactUpdate(BaseModel):
    chapter_number: int | None = Field(default=None, ge=0)
    fact_type: str | None = None
    entity_tags: str | None = None
    content: str | None = None
    is_active: bool | None = None


class WorldbuildingGenRequest(BaseModel):
    step: Literal["plot", "characters", "world_rules", "outline"]
    extra_instruction: str = ""
    chapter_count: int = Field(default=12, ge=3, le=40)


class PlanScenesRequest(BaseModel):
    num_scenes: int = Field(default=4, ge=2, le=7)
    extra_instruction: str = ""


class WriteSceneRequest(BaseModel):
    extra_instruction: str = ""
    target_words: int = Field(default=550, ge=150, le=1800)


class EditChapterRequest(BaseModel):
    text: str | None = None
    mode: Literal["polish", "anti_slop", "pacing", "custom"] = "polish"
    prev_context: str = ""
    custom_instruction: str = ""


class QualityCheckRequest(BaseModel):
    text: str | None = None
    scene_id: int | None = None


class RuleUpdateRequest(BaseModel):
    content: str


class ContextSection(BaseModel):
    key: str
    label: str
    tokens: int
    budget: int
    preview: str


class ContextPreviewResponse(BaseModel):
    context_window: int
    max_output_tokens: int
    budget_tokens: int
    total_tokens: int
    utilization_pct: float
    breakdown: list[ContextSection]
    warnings: list[str] = Field(default_factory=list)
    recalled_memories: list[dict[str, Any]] = Field(default_factory=list)
    system_prompt: str = ""
    user_prompt: str = ""


class SlopHit(BaseModel):
    phrase: str
    count: int
    category: str = ""
    severity: Literal["warning", "critical"] = "warning"


class LoopHit(BaseModel):
    kind: Literal["internal_repeat", "cross_scene_overlap", "cross_chapter_overlap", "repeated_sentence"]
    excerpt: str
    detail: str
    ratio: float = 0.0


class StructureWarning(BaseModel):
    code: str
    message: str
    severity: Literal["info", "warning", "critical"] = "warning"


class QualityReport(BaseModel):
    word_count: int
    score: int
    status: Literal["good", "warning", "needs_revision"]
    slop_hits: list[SlopHit] = Field(default_factory=list)
    loop_hits: list[LoopHit] = Field(default_factory=list)
    structure_warnings: list[StructureWarning] = Field(default_factory=list)
    summary_text: str = ""


class MemoryExtractionProposal(BaseModel):
    chapter_number: int
    chapter_summary: str
    updated_world_state: WorldState
    new_facts: list[dict[str, Any]] = Field(default_factory=list)
    updated_rolling_arc: str = ""
    warnings: list[str] = Field(default_factory=list)


class ExportRequest(BaseModel):
    mode: Literal["full", "chapter", "bible"] = "full"
    chapter_id: int | None = None
    use_edited: bool = True
