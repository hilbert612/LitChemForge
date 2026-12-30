"""Pairwise within-paper ComparisonEdge schema (strictly forbids PCE/performance fields)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from litchem.models.paper import normalize_doi

ComparisonScope = Literal[
    "OVERALL",
    "INTERFACE_ELECTRONICS",
    "FILM_MORPHOLOGY",
    "STABILITY",
]

PairChemClass = Literal[
    "COUNTERION_SWAP",
    "CONGENERIC_MODIFICATION",
    "SCAFFOLD_HOP",
]


class MechanismArgument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mechanism_tag: str = Field(..., min_length=1)
    summary: str = Field(..., min_length=1)
    evidence_anchors: list[str] = Field(..., min_length=1)

    @field_validator("mechanism_tag", "summary")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be empty.")
        return cleaned

    @field_validator("evidence_anchors")
    @classmethod
    def _clean_anchors(cls, anchors: list[str]) -> list[str]:
        cleaned = [a.strip() for a in anchors if a and a.strip()]
        if not cleaned:
            raise ValueError("evidence_anchors must contain at least one non-empty figure/table anchor.")
        return cleaned


class ComparisonContext(BaseModel):
    """Experimental context metadata. Strictly forbids device efficiency metrics (pce/voc/jsc/ff)."""

    model_config = ConfigDict(extra="forbid")

    perovskite_bandgap_ev: float | None = Field(default=None, gt=0.5, lt=4.0)
    deposition_method: str | None = None
    substrate: str | None = None


class StructuralDelta(BaseModel):
    """Deterministic RDKit chemical transformation metadata computed when both endpoints are VERIFIED."""

    model_config = ConfigDict(extra="forbid")

    pair_class: PairChemClass
    tanimoto_similarity: float = Field(..., ge=0.0, le=1.0)
    mcs_coverage: float = Field(..., ge=0.0, le=1.0)
    mcs_smarts: str | None = None
    delta_mw: float
    delta_tpsa: float
    delta_clogp: float


class ComparisonEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge_id: str = Field(..., pattern=r"^EDGE-\d{5,}$")
    doi: str
    control_mol_id: str = Field(..., pattern=r"^MOL-\d{5,}$")
    target_mol_id: str = Field(..., pattern=r"^MOL-\d{5,}$")
    relation: Literal["TARGET_GE_CONTROL"] = "TARGET_GE_CONTROL"
    comparison_scope: ComparisonScope = "OVERALL"
    design_delta: str = Field(..., min_length=1)
    arguments: list[MechanismArgument] = Field(..., min_length=1, max_length=2)
    context: ComparisonContext | None = None
    recipe_ref_id: str | None = Field(default=None, pattern=r"^REC-\d{5,}$")
    structural_delta: StructuralDelta | None = None
    skill_version: str = Field(..., min_length=1)
    vocab_sha256: str = Field(..., min_length=16)
    conflict_flag: bool = False

    @field_validator("doi")
    @classmethod
    def _norm_doi(cls, value: str) -> str:
        return normalize_doi(value)

    @field_validator("design_delta")
    @classmethod
    def _strip_delta(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("design_delta must not be empty.")
        return cleaned

    @model_validator(mode="after")
    def _block_self_loop(self) -> ComparisonEdge:
        if self.control_mol_id == self.target_mol_id:
            raise ValueError(
                f"Self-loop comparison is forbidden: control_mol_id == target_mol_id ({self.control_mol_id})."
            )
        return self
