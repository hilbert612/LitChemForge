"""Paper entity schema and triage metadata."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

DeviceArch = Literal["p-i-n", "n-i-p", "non-device", "unknown"]
PrimaryCategory = Literal["SAM", "Passivation", "Additive", "Other"]
PaperStatus = Literal["INGESTED", "TRIAGED", "EXTRACTED", "VERIFIED"]


def normalize_doi(doi: str) -> str:
    cleaned = doi.strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix) :].strip()
    if not cleaned:
        raise ValueError("DOI must be a non-empty string.")
    return cleaned


class PaperAssets(BaseModel):
    model_config = ConfigDict(extra="forbid")

    main_pdf_sha256: str = Field(..., min_length=16)
    si_pdf_sha256: str | None = None
    vault_dir: str | None = None


class PaperTriage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device_arch: DeviceArch = "unknown"
    primary_category: PrimaryCategory = "Other"
    secondary_tags: list[str] = Field(default_factory=list)
    routed_skill: str | None = None
    status: PaperStatus = "INGESTED"

    @field_validator("secondary_tags")
    @classmethod
    def _dedup_tags(cls, tags: list[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for t in tags:
            s = t.strip()
            if s and s not in seen:
                seen.add(s)
                result.append(s)
        return result


class Paper(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doi: str
    zotero_key: str | None = None
    title: str = Field(..., min_length=1)
    year: int | None = Field(default=None, ge=1900, le=2100)
    assets: PaperAssets
    triage: PaperTriage = Field(default_factory=PaperTriage)

    @field_validator("doi")
    @classmethod
    def _normalize_doi(cls, value: str) -> str:
        return normalize_doi(value)

    @field_validator("title")
    @classmethod
    def _strip_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Paper title must not be empty.")
        return cleaned
