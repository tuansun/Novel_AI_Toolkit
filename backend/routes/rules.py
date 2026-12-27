"""Craft & anti-slop Markdown rule file routes."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from backend.models import RuleUpdateRequest
from backend.rules_loader import list_rules, parse_banned_phrases, save_rule

router = APIRouter(prefix="/api/rules", tags=["rules"])


@router.get("")
def get_all_rules() -> dict:
    items = list_rules()
    return {
        "rules": items,
        "parsed_banned_count": len(parse_banned_phrases()),
    }


@router.put("/{slug}")
def update_rule(slug: str, payload: RuleUpdateRequest) -> dict:
    try:
        updated = save_rule(slug, payload.content)
        return {
            "rule": updated,
            "parsed_banned_count": len(parse_banned_phrases()),
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
