"""Data models used by studio.services.fx_engine."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

FxCategory = Literal["eq_filter", "dynamics", "space_time", "modulation", "tone_character", "creative"]


ParamType = Literal["float", "int", "choice", "bool"]


class FxParamSchema(BaseModel):
    name: str
    label: str
    param_type: ParamType = "float"
    default: Any
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    step: Optional[float] = None
    unit: str = ""
    choices: List[str] = Field(default_factory=list)


class FxPluginSpec(BaseModel):
    id: str
    label: str
    category: FxCategory
    description: str
    keywords: List[str] = Field(default_factory=list)
    params: List[FxParamSchema] = Field(default_factory=list)


class FxRecipeStep(BaseModel):
    plugin_id: str
    params: Dict[str, Any] = Field(default_factory=dict)


class FxRecipeSpec(BaseModel):
    id: str
    label: str
    description: str = ""
    keywords: List[str] = Field(default_factory=list)
    default_scope: str = "full"
    steps: List[FxRecipeStep] = Field(default_factory=list)
    verified: bool = False
    verification_notes: str = ""
    is_custom: bool = False


class FxVerificationResult(BaseModel):
    verified: bool
    peak_db: Optional[float] = None
    rms_db: Optional[float] = None
    dc_offset: Optional[float] = None
    errors: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    summary: str = ""


class FxRegistryFile(BaseModel):
    recipes: List[FxRecipeSpec] = Field(default_factory=list)
