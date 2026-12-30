"""Molecule entity schema with anti-hallucination SMILES gates."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from litchem.models.paper import normalize_doi

SmilesStatus = Literal["VERIFIED", "PENDING_SMILES"]


class PendingEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_doi: str
    crop_image_path: str | None = None
    si_synthesis_excerpt: str | None = None

    @field_validator("source_doi")
    @classmethod
    def _norm_doi(cls, value: str) -> str:
        return normalize_doi(value)

    @model_validator(mode="after")
    def _require_at_least_one_evidence(self) -> PendingEvidence:
        has_crop = bool(self.crop_image_path and self.crop_image_path.strip())
        has_excerpt = bool(self.si_synthesis_excerpt and self.si_synthesis_excerpt.strip())
        if not (has_crop or has_excerpt):
            raise ValueError(
                "PendingEvidence requires at least one of 'crop_image_path' or 'si_synthesis_excerpt'."
            )
        return self


class Molecule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mol_id: str = Field(..., pattern=r"^MOL-\d{5,}$")
    canonical_smiles: str | None = None
    inchikey: str | None = None
    aliases: list[str] = Field(default_factory=list)
    smiles_status: SmilesStatus
    pending_evidence: PendingEvidence | None = None
    domain_annotations: dict[str, dict[str, Any]] = Field(default_factory=dict)
    merged_from: list[str] = Field(default_factory=list)
    reviewer_note: str | None = None

    @field_validator("aliases")
    @classmethod
    def _dedup_aliases(cls, aliases: list[str]) -> list[str]:
        seen: set[str] = set()
        deduped: list[str] = []
        for alias in aliases:
            cleaned = alias.strip()
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                deduped.append(cleaned)
        return deduped

    @model_validator(mode="after")
    def _validate_status_invariants(self) -> Molecule:
        if self.smiles_status == "VERIFIED":
            if not self.canonical_smiles or not self.inchikey:
                raise ValueError(
                    "VERIFIED molecules must have non-empty 'canonical_smiles' and 'inchikey'."
                )
        elif self.smiles_status == "PENDING_SMILES" and self.pending_evidence is None:
            raise ValueError(
                "PENDING_SMILES molecules must include 'pending_evidence' with a crop or SI excerpt."
            )
        return self
