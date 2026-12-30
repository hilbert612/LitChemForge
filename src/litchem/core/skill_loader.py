"""Pluggable Domain Skill loader, controlled vocabulary validator, and version tracker."""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema
import yaml


def builtin_skills_root() -> Path:
    return Path(__file__).resolve().parent.parent / "builtin_skills"


@dataclass(frozen=True)
class LoadedSkill:
    name: str
    version: str
    primary_category: str
    description: str
    skill_dir: Path
    sub_schema: dict[str, Any]
    mechanisms: list[dict[str, str]]
    mechanism_tags: set[str]
    vocab_sha256: str
    smarts_rules: dict[str, Any]
    extraction_guide: str

    @property
    def versioned_id(self) -> str:
        return f"{self.name}@{self.version}"

    def validate_annotation(self, payload: dict[str, Any]) -> None:
        """Validate `domain_annotations` payload against this skill's `sub_schema.json`."""
        try:
            jsonschema.validate(instance=payload, schema=self.sub_schema)
        except jsonschema.ValidationError as exc:
            raise ValueError(
                f"Domain annotation failed schema validation for {self.versioned_id}: {exc.message}"
            ) from exc

    def validate_mechanism_tag(self, tag: str) -> None:
        if tag not in self.mechanism_tags:
            allowed = ", ".join(sorted(self.mechanism_tags))
            raise ValueError(
                f"Uncontrolled mechanism_tag {tag!r} rejected by {self.versioned_id}. "
                f"Allowed tags: [{allowed}]"
            )


class SkillRegistry:
    """Discovers and loads Domain Skills from `<workspace>/skills/`."""

    def __init__(self, skills_dir: Path) -> None:
        self.skills_dir = Path(skills_dir)

    def install_builtin_skills(self, overwrite: bool = False) -> list[str]:
        """Copy bundled skills (e.g., `perovskite-sam`) into the workspace `skills/` dir."""
        src_root = builtin_skills_root()
        installed: list[str] = []
        if not src_root.is_dir():
            return installed
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        for child in sorted(src_root.iterdir()):
            if not child.is_dir() or not (child / "skill.yaml").is_file():
                continue
            dst = self.skills_dir / child.name
            if dst.exists():
                if not overwrite:
                    installed.append(child.name)
                    continue
                shutil.rmtree(dst)
            shutil.copytree(child, dst)
            installed.append(child.name)
        return installed

    def list_skills(self) -> list[LoadedSkill]:
        if not self.skills_dir.is_dir():
            return []
        skills: list[LoadedSkill] = []
        for child in sorted(self.skills_dir.iterdir()):
            if child.is_dir() and (child / "skill.yaml").is_file():
                skills.append(self._load_skill_dir(child))
        return skills

    def get_skill(self, name_or_versioned: str) -> LoadedSkill:
        """Load a skill by name (`perovskite-sam`) or versioned id (`perovskite-sam@1.0.0`)."""
        base_name = name_or_versioned.split("@")[0].strip()
        skill_dir = self.skills_dir / base_name
        if not (skill_dir / "skill.yaml").is_file():
            raise ValueError(f"Domain skill not found in workspace: {name_or_versioned!r}")
        return self._load_skill_dir(skill_dir)

    def find_for_category(self, primary_category: str) -> LoadedSkill | None:
        for skill in self.list_skills():
            if skill.primary_category == primary_category:
                return skill
        return None

    @staticmethod
    def _load_skill_dir(skill_dir: Path) -> LoadedSkill:
        meta = yaml.safe_load((skill_dir / "skill.yaml").read_text(encoding="utf-8"))
        sub_schema = json.loads((skill_dir / "sub_schema.json").read_text(encoding="utf-8"))
        mech_doc = yaml.safe_load((skill_dir / "mechanisms.yaml").read_text(encoding="utf-8"))
        smarts_rules = yaml.safe_load((skill_dir / "smarts_rules.yaml").read_text(encoding="utf-8"))
        guide = (skill_dir / "extraction_guide.md").read_text(encoding="utf-8")

        raw_mechs = mech_doc.get("mechanisms", [])
        mechanisms: list[dict[str, str]] = []
        tags: list[str] = []
        for entry in raw_mechs:
            if isinstance(entry, str):
                mechanisms.append({"tag": entry, "description": ""})
                tags.append(entry)
            elif isinstance(entry, dict) and "tag" in entry:
                mechanisms.append(
                    {"tag": str(entry["tag"]), "description": str(entry.get("description", ""))}
                )
                tags.append(str(entry["tag"]))

        canonical_vocab = json.dumps(sorted(tags), ensure_ascii=False).encode("utf-8")
        vocab_sha256 = hashlib.sha256(canonical_vocab).hexdigest()

        return LoadedSkill(
            name=str(meta["name"]),
            version=str(meta["version"]),
            primary_category=str(meta["primary_category"]),
            description=str(meta.get("description", "")),
            skill_dir=skill_dir,
            sub_schema=sub_schema,
            mechanisms=mechanisms,
            mechanism_tags=set(tags),
            vocab_sha256=vocab_sha256,
            smarts_rules=smarts_rules or {},
            extraction_guide=guide,
        )
