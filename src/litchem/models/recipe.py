"""Optional RecipeSnapshot schema for control vs. target processing diffs."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator

from litchem.models.paper import normalize_doi


class RecipeSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    recipe_id: str = Field(..., pattern=r"^REC-\d{5,}$")
    doi: str
    substrate: str | None = None
    solvent: str | None = None
    concentration_mg_ml: float | str | None = None
    deposition: str | None = None
    annealing: str | None = None
    washing_step: str | None = None
    control_vs_target_diff: str | None = None

    @field_validator("doi")
    @classmethod
    def _norm_doi(cls, value: str) -> str:
        return normalize_doi(value)
