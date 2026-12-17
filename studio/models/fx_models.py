"""Data models used by studio.cockpit.routes.fx."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class FxVerifyRequest(BaseModel):
    plugin_id: Optional[str] = None
    recipe_id: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    steps: List[Dict[str, Any]] = Field(default_factory=list)
    scope: str = "full"
    bpm: float = 124.0


class FxAttachRequest(BaseModel):
    target_id: str = "master"
    plugin_id: Optional[str] = None
    recipe_id: Optional[str] = None
    params: Dict[str, Any] = Field(default_factory=dict)
    scope: str = "full"
    label: Optional[str] = None


class FxUpdateRequest(BaseModel):
    params: Optional[Dict[str, Any]] = None
    scope: Optional[str] = None
    enabled: Optional[bool] = None
    label: Optional[str] = None


class FxReorderRequest(BaseModel):
    target_id: str = "master"
    ordered_ids: List[str] = Field(default_factory=list)
