"""Unified business logic & deterministic validation gates for LitChemForge."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import pandas as pd
import yaml

from litchem.core.chem_gate import (
    canonicalize_smiles,
    compute_structural_delta,
    match_smarts_rules,
    render_svg,
)
from litchem.core.graph_analysis import analyze_evidence_graph
from litchem.core.pdf_vault import (
    attach_si_pdf_asset,
    crop_pdf_region,
    doi_vault_slug,
    ingest_pdf_assets,
    load_parsed_text,
    render_pdf_page_png,
)
from litchem.core.skill_loader import LoadedSkill, SkillRegistry
from litchem.core.storage import WorkspaceStore
from litchem.models import (
    ComparisonContext,
    ComparisonEdge,
    MechanismArgument,
    Molecule,
    Paper,
    PaperAssets,
    PaperTriage,
    PendingEvidence,
    RecipeSnapshot,
    StructuralDelta,
)
from litchem.models.paper import normalize_doi

WORKSPACE_GITIGNORE = """# LitChemForge workspace .gitignore
# Raw PDFs/SI, parsed caches, local SQLite index, and exports stay local.
# Canonical JSONL under db/ and domain skills under skills/ are Git-tracked.
raw_vault/
db/index.sqlite
db/*.tmp
exports/
"""


class WorkspaceService:
    """Single source of truth backing the CLI, MCP server, and Companion Canvas."""

    def __init__(self, workspace_root: Path | str) -> None:
        self.root = Path(workspace_root).resolve()
        self.store = WorkspaceStore(self.root)
        self.skills = SkillRegistry(self.store.skills_dir)

    # ------------------------------------------------------------------
    # Workspace lifecycle
    # ------------------------------------------------------------------
    def init_workspace(self, overwrite_skills: bool = False) -> dict[str, Any]:
        self.store.ensure_dirs()
        gitignore = self.root / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text(WORKSPACE_GITIGNORE, encoding="utf-8")

        config_path = self.root / "config.yaml"
        installed_skills = self.skills.install_builtin_skills(overwrite=overwrite_skills)
        if not config_path.exists():
            cfg = {
                "workspace_version": "1.0",
                "active_skills": installed_skills,
                "zotero_proxy_path": None,
            }
            config_path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")

        self.store.rebuild_sqlite_index()
        return {
            "workspace": str(self.root),
            "installed_skills": installed_skills,
            "db_dir": str(self.store.db_dir),
        }

    # ------------------------------------------------------------------
    # 1. ingest_paper
    # ------------------------------------------------------------------
    def ingest_paper(
        self,
        doi: str,
        main_pdf: str | Path,
        si_pdf: str | Path | None = None,
        zotero_key: str | None = None,
        title: str | None = None,
        year: int | None = None,
    ) -> dict[str, Any]:
        self.store.ensure_dirs()
        norm_doi = normalize_doi(doi)
        papers = self.store.load_papers()
        if any(p.doi == norm_doi for p in papers):
            raise ValueError(f"Duplicate DOI rejected: {norm_doi!r} is already ingested.")

        vault_info = ingest_pdf_assets(
            raw_vault_dir=self.store.raw_vault_dir,
            normalized_doi=norm_doi,
            main_pdf=Path(main_pdf),
            si_pdf=Path(si_pdf) if si_pdf else None,
        )

        resolved_title = (title or "").strip()
        if not resolved_title:
            parsed = load_parsed_text(self.store.raw_vault_dir, norm_doi)
            first_page = parsed["main"]["pages"][0]["text"] if parsed["main"]["pages"] else ""
            first_line = next((ln.strip() for ln in first_page.splitlines() if ln.strip()), "")
            resolved_title = first_line[:200] if first_line else norm_doi

        paper = Paper(
            doi=norm_doi,
            zotero_key=zotero_key,
            title=resolved_title,
            year=year,
            assets=PaperAssets(
                main_pdf_sha256=vault_info["main_pdf_sha256"],
                si_pdf_sha256=vault_info["si_pdf_sha256"],
                vault_dir=vault_info["vault_slug"],
            ),
            triage=PaperTriage(status="INGESTED"),
        )
        papers.append(paper)
        self.store.save_papers(papers)
        self.store.rebuild_sqlite_index()
        return paper.model_dump(mode="json")

    def attach_si_pdf(self, doi: str, si_pdf: str | Path) -> dict[str, Any]:
        """Attach or replace si.pdf for an already-ingested paper without disrupting records."""
        norm_doi = normalize_doi(doi)
        papers = self.store.load_papers()
        target = next((p for p in papers if p.doi == norm_doi), None)
        if target is None:
            raise ValueError(f"Paper not found for DOI: {norm_doi!r}")

        info = attach_si_pdf_asset(
            raw_vault_dir=self.store.raw_vault_dir,
            normalized_doi=norm_doi,
            si_pdf=Path(si_pdf),
        )
        target.assets.si_pdf_sha256 = info["si_pdf_sha256"]
        self.store.save_papers(papers)
        self.store.rebuild_sqlite_index()
        return target.model_dump(mode="json")

    # ------------------------------------------------------------------
    # 2. triage_paper
    # ------------------------------------------------------------------
    def triage_paper(
        self,
        doi: str,
        device_arch: str,
        primary_category: str,
        secondary_tags: list[str] | None = None,
    ) -> dict[str, Any]:
        norm_doi = normalize_doi(doi)
        papers = self.store.load_papers()
        target = next((p for p in papers if p.doi == norm_doi), None)
        if target is None:
            raise ValueError(f"Paper not found for DOI: {norm_doi!r}")

        matched_skill = self.skills.find_for_category(primary_category)
        new_status = "TRIAGED" if target.triage.status == "INGESTED" else target.triage.status

        target.triage = PaperTriage(
            device_arch=device_arch,  # type: ignore[arg-type]
            primary_category=primary_category,  # type: ignore[arg-type]
            secondary_tags=secondary_tags or [],
            routed_skill=matched_skill.versioned_id if matched_skill else None,
            status=new_status,
        )
        self.store.save_papers(papers)
        self.store.rebuild_sqlite_index()
        return target.model_dump(mode="json")

    # ------------------------------------------------------------------
    # 3. register_molecule
    # ------------------------------------------------------------------
    def register_molecule(
        self,
        aliases: list[str],
        source_doi: str,
        smiles: str | None = None,
        crop_box: dict[str, Any] | None = None,
        crop_image_path: str | None = None,
        si_excerpt: str | None = None,
    ) -> dict[str, Any]:
        self.store.ensure_dirs()
        norm_doi = normalize_doi(source_doi)
        clean_aliases = [a.strip() for a in aliases if a and a.strip()]
        if not clean_aliases:
            raise ValueError("aliases must contain at least one non-empty molecule name/label.")

        molecules = self.store.load_molecules()
        paper_skill = self._resolve_skill_for_doi(norm_doi)

        if smiles is not None and smiles.strip():
            identity = canonicalize_smiles(smiles)
            existing = next((m for m in molecules if m.inchikey == identity.inchikey), None)
            if existing is not None:
                merged_aliases = list(dict.fromkeys([*existing.aliases, *clean_aliases]))
                existing.aliases = merged_aliases
                if paper_skill and paper_skill.versioned_id not in existing.domain_annotations:
                    self._apply_smarts_annotation(existing, paper_skill)
                self.store.save_molecules(molecules)
                self.store.rebuild_sqlite_index()
                result = existing.model_dump(mode="json")
                result["deduplicated"] = True
                return result

            mol_id = self.store.next_mol_id(molecules)
            mol = Molecule(
                mol_id=mol_id,
                canonical_smiles=identity.canonical_smiles,
                inchikey=identity.inchikey,
                aliases=clean_aliases,
                smiles_status="VERIFIED",
            )
            if paper_skill is not None:
                self._apply_smarts_annotation(mol, paper_skill)
            molecules.append(mol)
            self.store.save_molecules(molecules)
            self.store.rebuild_sqlite_index()
            result = mol.model_dump(mode="json")
            result["deduplicated"] = False
            return result

        # PENDING_SMILES path
        mol_id = self.store.next_mol_id(molecules)
        resolved_crop_rel: str | None = None

        if crop_box is not None:
            page_num = int(crop_box["page"])
            bbox = crop_box["bbox"]
            pdf_kind = crop_box.get("source", "main")
            slug = doi_vault_slug(norm_doi)
            pdf_file = self.store.raw_vault_dir / slug / ("si.pdf" if pdf_kind == "si" else "main.pdf")
            out_png = self.store.raw_vault_dir / slug / "crops" / f"{mol_id}.png"
            crop_pdf_region(pdf_file, out_png, page=page_num, bbox=bbox)
            resolved_crop_rel = out_png.relative_to(self.root).as_posix()
        elif crop_image_path is not None and crop_image_path.strip():
            candidate = Path(crop_image_path)
            abs_candidate = candidate if candidate.is_absolute() else (self.root / candidate)
            if not abs_candidate.is_file():
                raise ValueError(f"crop_image_path does not exist on disk: {abs_candidate}")
            try:
                resolved_crop_rel = abs_candidate.resolve().relative_to(self.root).as_posix()
            except ValueError:
                resolved_crop_rel = str(abs_candidate.resolve())

        evidence = PendingEvidence(
            source_doi=norm_doi,
            crop_image_path=resolved_crop_rel,
            si_synthesis_excerpt=si_excerpt.strip() if si_excerpt else None,
        )
        mol = Molecule(
            mol_id=mol_id,
            canonical_smiles=None,
            inchikey=None,
            aliases=clean_aliases,
            smiles_status="PENDING_SMILES",
            pending_evidence=evidence,
        )
        molecules.append(mol)
        self.store.save_molecules(molecules)
        self.store.rebuild_sqlite_index()
        result = mol.model_dump(mode="json")
        result["deduplicated"] = False
        return result

    # ------------------------------------------------------------------
    # 4. resolve_pending_smiles (with cascading FK rewrite on merge)
    # ------------------------------------------------------------------
    def resolve_pending_smiles(
        self,
        mol_id: str,
        smiles: str,
        reviewer_note: str | None = None,
    ) -> dict[str, Any]:
        molecules = self.store.load_molecules()
        target = next((m for m in molecules if m.mol_id == mol_id), None)
        if target is None:
            raise ValueError(f"Molecule not found: {mol_id!r}")

        identity = canonicalize_smiles(smiles)
        existing = next(
            (m for m in molecules if m.inchikey == identity.inchikey and m.mol_id != mol_id),
            None,
        )

        edges = self.store.load_comparisons()
        merged_into: str | None = None
        rewritten_edges = 0

        if existing is not None:
            # Merge pending molecule into existing verified molecule and cascade-rewrite edges.
            merged_into = existing.mol_id
            existing.aliases = list(dict.fromkeys([*existing.aliases, *target.aliases]))
            existing.merged_from = list(
                dict.fromkeys([*existing.merged_from, target.mol_id, *target.merged_from])
            )
            for k, v in target.domain_annotations.items():
                if k not in existing.domain_annotations:
                    existing.domain_annotations[k] = v
            if reviewer_note:
                existing.reviewer_note = reviewer_note

            for edge in edges:
                changed = False
                if edge.control_mol_id == mol_id:
                    edge.control_mol_id = existing.mol_id
                    changed = True
                if edge.target_mol_id == mol_id:
                    edge.target_mol_id = existing.mol_id
                    changed = True
                if changed:
                    if edge.control_mol_id == edge.target_mol_id:
                        raise ValueError(
                            f"Merging {mol_id} into {existing.mol_id} would create a self-loop on {edge.edge_id}."
                        )
                    rewritten_edges += 1

            # Recompute bidirectional conflicts after FK rewrite
            self._recompute_conflict_flags(edges)
            molecules = [m for m in molecules if m.mol_id != mol_id]
            final_mol = existing
        else:
            target.canonical_smiles = identity.canonical_smiles
            target.inchikey = identity.inchikey
            target.smiles_status = "VERIFIED"
            if reviewer_note:
                target.reviewer_note = reviewer_note
            final_mol = target

        # Auto-run SMARTS tagging for relevant active skills
        skills_to_apply = self._skills_for_molecule(final_mol, edges)
        for skill in skills_to_apply:
            self._apply_smarts_annotation(final_mol, skill)

        self.store.save_molecules(molecules)
        # Recompute structural deltas on any edge whose endpoints are now both VERIFIED
        edges_dirty = rewritten_edges > 0
        mol_map_after = {m.mol_id: m for m in molecules}
        for edge in edges:
            if edge.control_mol_id == final_mol.mol_id or edge.target_mol_id == final_mol.mol_id:
                delta = self._compute_edge_delta(edge.control_mol_id, edge.target_mol_id, mol_map_after)
                if delta != edge.structural_delta:
                    edge.structural_delta = delta
                    edges_dirty = True
        if edges_dirty:
            self._recompute_conflict_flags(edges)
            self.store.save_comparisons(edges)

        upgraded_papers = self._sync_paper_verification_states(molecules, edges)
        self.store.rebuild_sqlite_index()

        return {
            "molecule": final_mol.model_dump(mode="json"),
            "merged_into": merged_into,
            "rewritten_edges": rewritten_edges,
            "upgraded_papers": upgraded_papers,
        }

    # ------------------------------------------------------------------
    # 5. annotate_domain_structure
    # ------------------------------------------------------------------
    def annotate_domain_structure(
        self,
        mol_id: str,
        skill_name: str,
        payload_json: dict[str, Any],
    ) -> dict[str, Any]:
        skill = self.skills.get_skill(skill_name)
        skill.validate_annotation(payload_json)

        molecules = self.store.load_molecules()
        mol = next((m for m in molecules if m.mol_id == mol_id), None)
        if mol is None:
            raise ValueError(f"Molecule not found: {mol_id!r}")

        mol.domain_annotations[skill.versioned_id] = payload_json
        self.store.save_molecules(molecules)
        self.store.rebuild_sqlite_index()
        return mol.model_dump(mode="json")

    # ------------------------------------------------------------------
    # 6. add_comparison_edge
    # ------------------------------------------------------------------
    def add_comparison_edge(
        self,
        doi: str,
        control_mol_id: str,
        target_mol_id: str,
        design_delta: str,
        arguments: list[dict[str, Any]],
        comparison_scope: str = "OVERALL",
        context: dict[str, Any] | None = None,
        recipe: dict[str, Any] | None = None,
        **extra_fields: Any,
    ) -> dict[str, Any]:
        norm_doi = normalize_doi(doi)
        papers = self.store.load_papers()
        paper = next((p for p in papers if p.doi == norm_doi), None)
        if paper is None:
            raise ValueError(f"Paper not found for DOI: {norm_doi!r}")
        if not paper.triage.routed_skill:
            raise ValueError(
                f"Paper {norm_doi!r} has no routed_skill. Run triage_paper with a supported category first."
            )

        skill = self.skills.get_skill(paper.triage.routed_skill)

        molecules = self.store.load_molecules()
        mol_map = {m.mol_id: m for m in molecules}
        if control_mol_id not in mol_map:
            raise ValueError(f"control_mol_id not found: {control_mol_id!r}")
        if target_mol_id not in mol_map:
            raise ValueError(f"target_mol_id not found: {target_mol_id!r}")

        parsed_args = [MechanismArgument.model_validate(a) for a in arguments]
        for arg in parsed_args:
            skill.validate_mechanism_tag(arg.mechanism_tag)

        parsed_context = ComparisonContext.model_validate(context) if context is not None else None

        recipe_ref_id: str | None = None
        recipes = self.store.load_recipes()
        if recipe is not None:
            recipe_ref_id = self.store.next_recipe_id(recipes)
            recipe_payload = dict(recipe)
            recipe_payload.setdefault("doi", norm_doi)
            recipe_payload["recipe_id"] = recipe_ref_id
            rec_obj = RecipeSnapshot.model_validate(recipe_payload)
            recipes.append(rec_obj)

        edges = self.store.load_comparisons()
        edge_id = self.store.next_edge_id(edges)
        structural_delta = self._compute_edge_delta(control_mol_id, target_mol_id, mol_map)
        edge_payload: dict[str, Any] = {
            "edge_id": edge_id,
            "doi": norm_doi,
            "control_mol_id": control_mol_id,
            "target_mol_id": target_mol_id,
            "comparison_scope": comparison_scope,
            "design_delta": design_delta,
            "arguments": [a.model_dump() for a in parsed_args],
            "context": parsed_context.model_dump() if parsed_context else None,
            "recipe_ref_id": recipe_ref_id,
            "structural_delta": structural_delta.model_dump() if structural_delta else None,
            "skill_version": skill.versioned_id,
            "vocab_sha256": skill.vocab_sha256,
            **extra_fields,
        }
        new_edge = ComparisonEdge.model_validate(edge_payload)
        edges.append(new_edge)

        # Bidirectional conflict preservation (never overwrite)
        self._recompute_conflict_flags(edges)

        if recipe is not None:
            self.store.save_recipes(recipes)
        self.store.save_comparisons(edges)
        self._sync_paper_verification_states(molecules, edges)
        self.store.rebuild_sqlite_index()
        return new_edge.model_dump(mode="json")

    def update_comparison_edge(
        self,
        edge_id: str,
        design_delta: str | None = None,
        arguments: list[dict[str, Any]] | None = None,
        comparison_scope: str | None = None,
        context: dict[str, Any] | None = None,
        recipe: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Revise an existing ComparisonEdge under the exact same strict validation gates."""
        edges = self.store.load_comparisons()
        idx = next((i for i, e in enumerate(edges) if e.edge_id == edge_id), None)
        if idx is None:
            raise ValueError(f"ComparisonEdge not found: {edge_id!r}")

        current = edges[idx]
        skill = self.skills.get_skill(current.skill_version)

        payload = current.model_dump(mode="json")
        if comparison_scope is not None:
            payload["comparison_scope"] = comparison_scope
        if design_delta is not None:
            payload["design_delta"] = design_delta
        if arguments is not None:
            parsed_args = [MechanismArgument.model_validate(a) for a in arguments]
            for arg in parsed_args:
                skill.validate_mechanism_tag(arg.mechanism_tag)
            payload["arguments"] = [a.model_dump() for a in parsed_args]
            payload["vocab_sha256"] = skill.vocab_sha256
        if context is not None:
            payload["context"] = ComparisonContext.model_validate(context).model_dump()

        recipes = self.store.load_recipes()
        if recipe is not None:
            recipe_payload = dict(recipe)
            recipe_payload.setdefault("doi", current.doi)
            if current.recipe_ref_id:
                recipe_payload["recipe_id"] = current.recipe_ref_id
                rec_obj = RecipeSnapshot.model_validate(recipe_payload)
                recipes = [rec_obj if r.recipe_id == current.recipe_ref_id else r for r in recipes]
            else:
                new_rec_id = self.store.next_recipe_id(recipes)
                recipe_payload["recipe_id"] = new_rec_id
                recipes.append(RecipeSnapshot.model_validate(recipe_payload))
                payload["recipe_ref_id"] = new_rec_id
            self.store.save_recipes(recipes)

        updated = ComparisonEdge.model_validate(payload)
        edges[idx] = updated
        self._recompute_conflict_flags(edges)
        self.store.save_comparisons(edges)
        self.store.rebuild_sqlite_index()
        return updated.model_dump(mode="json")

    def delete_comparison_edge(self, edge_id: str) -> dict[str, Any]:
        """Remove a ComparisonEdge, recompute conflicts, and re-sync paper status."""
        edges = self.store.load_comparisons()
        removed = next((e for e in edges if e.edge_id == edge_id), None)
        if removed is None:
            raise ValueError(f"ComparisonEdge not found: {edge_id!r}")

        remaining = [e for e in edges if e.edge_id != edge_id]
        self._recompute_conflict_flags(remaining)
        self.store.save_comparisons(remaining)

        molecules = self.store.load_molecules()
        if not any(e.doi == removed.doi for e in remaining):
            papers = self.store.load_papers()
            for p in papers:
                if p.doi == removed.doi and p.triage.status in ("EXTRACTED", "VERIFIED"):
                    p.triage.status = "TRIAGED"
            self.store.save_papers(papers)
        else:
            self._sync_paper_verification_states(molecules, remaining)

        self.store.rebuild_sqlite_index()
        return {"deleted_edge_id": edge_id, "doi": removed.doi, "remaining_edges": len(remaining)}

    def analyze_graph(self, verified_only: bool = False) -> dict[str, Any]:
        """Run deterministic cycle detection, conflict attribution, trade-off & motif-mechanism stats."""
        return analyze_evidence_graph(
            molecules=self.store.load_molecules(),
            edges=self.store.load_comparisons(),
            recipes=self.store.load_recipes(),
            verified_only=verified_only,
        )

    def render_pdf_page(
        self,
        doi: str,
        page: int = 1,
        source: Literal["main", "si"] = "main",
        dpi: int = 150,
    ) -> dict[str, Any]:
        """Render a single PDF page to PNG inside raw_vault/<slug>/pages/ for visual inspection."""
        norm_doi = normalize_doi(doi)
        slug = doi_vault_slug(norm_doi)
        pdf_file = self.store.raw_vault_dir / slug / ("si.pdf" if source == "si" else "main.pdf")
        out_png = self.store.raw_vault_dir / slug / "pages" / f"{source}_p{page}.png"
        render_pdf_page_png(pdf_file, out_png, page=page, dpi=dpi)
        return {
            "doi": norm_doi,
            "source": source,
            "page": page,
            "image_path": out_png.relative_to(self.root).as_posix(),
        }

    # ------------------------------------------------------------------
    # 7. query_library (with STALE_SKILL_VERSION detection)
    # ------------------------------------------------------------------
    def query_library(
        self,
        category: str | None = None,
        status: str | None = None,
        mechanism_tag: str | None = None,
        mol_id: str | None = None,
        pending_only: bool = False,
    ) -> dict[str, Any]:
        data = self.store.query_sqlite(
            category=category,
            status=status,
            mechanism_tag=mechanism_tag,
            mol_id=mol_id,
            pending_only=pending_only,
        )
        loaded_skills = {s.name: s for s in self.skills.list_skills()}

        for edge in data["comparisons"]:
            skill_name = str(edge.get("skill_version", "")).split("@")[0]
            active = loaded_skills.get(skill_name)
            stale = (
                active is None
                or edge.get("skill_version") != active.versioned_id
                or edge.get("vocab_sha256") != active.vocab_sha256
            )
            edge["stale_flags"] = ["STALE_SKILL_VERSION"] if stale else []

        for mol in data["molecules"]:
            stale_keys: list[str] = []
            for ver_key in mol.get("domain_annotations", {}):
                skill_name = ver_key.split("@")[0]
                active = loaded_skills.get(skill_name)
                if active is None or ver_key != active.versioned_id:
                    stale_keys.append(ver_key)
            mol["stale_flags"] = ["STALE_SKILL_VERSION"] if stale_keys else []

        return data

    # ------------------------------------------------------------------
    # 8. export_dataset
    # ------------------------------------------------------------------
    def export_dataset(
        self,
        fmt: Literal["parquet", "csv", "jsonl", "md"] = "parquet",
        verified_only: bool = True,
    ) -> dict[str, Any]:
        self.store.exports_dir.mkdir(parents=True, exist_ok=True)
        papers = {p.doi: p for p in self.store.load_papers()}
        molecules = self.store.load_molecules()
        edges = self.store.load_comparisons()
        recipes = {r.recipe_id: r for r in self.store.load_recipes()}

        if verified_only:
            valid_mols = [m for m in molecules if m.smiles_status == "VERIFIED"]
            valid_mol_ids = {m.mol_id for m in valid_mols}
            valid_edges = [
                e
                for e in edges
                if e.control_mol_id in valid_mol_ids and e.target_mol_id in valid_mol_ids
            ]
        else:
            valid_mols = molecules
            valid_edges = edges

        mol_map = {m.mol_id: m for m in valid_mols}
        edge_rows: list[dict[str, Any]] = []
        for e in valid_edges:
            ctrl = mol_map.get(e.control_mol_id)
            tgt = mol_map.get(e.target_mol_id)
            paper = papers.get(e.doi)
            rec = recipes.get(e.recipe_ref_id) if e.recipe_ref_id else None
            edge_rows.append(
                {
                    "edge_id": e.edge_id,
                    "doi": e.doi,
                    "paper_title": paper.title if paper else None,
                    "device_arch": paper.triage.device_arch if paper else None,
                    "primary_category": paper.triage.primary_category if paper else None,
                    "control_mol_id": e.control_mol_id,
                    "control_alias": ctrl.aliases[0] if ctrl and ctrl.aliases else None,
                    "control_smiles": ctrl.canonical_smiles if ctrl else None,
                    "control_inchikey": ctrl.inchikey if ctrl else None,
                    "target_mol_id": e.target_mol_id,
                    "target_alias": tgt.aliases[0] if tgt and tgt.aliases else None,
                    "target_smiles": tgt.canonical_smiles if tgt else None,
                    "target_inchikey": tgt.inchikey if tgt else None,
                    "relation": e.relation,
                    "comparison_scope": e.comparison_scope,
                    "pair_class": e.structural_delta.pair_class if e.structural_delta else None,
                    "tanimoto_similarity": (
                        e.structural_delta.tanimoto_similarity if e.structural_delta else None
                    ),
                    "mcs_coverage": e.structural_delta.mcs_coverage if e.structural_delta else None,
                    "delta_mw": e.structural_delta.delta_mw if e.structural_delta else None,
                    "delta_tpsa": e.structural_delta.delta_tpsa if e.structural_delta else None,
                    "delta_clogp": e.structural_delta.delta_clogp if e.structural_delta else None,
                    "design_delta": e.design_delta,
                    "mechanism_tags": ";".join(a.mechanism_tag for a in e.arguments),
                    "evidence_anchors": ";".join(
                        anc for a in e.arguments for anc in a.evidence_anchors
                    ),
                    "perovskite_bandgap_ev": e.context.perovskite_bandgap_ev if e.context else None,
                    "deposition_method": e.context.deposition_method if e.context else None,
                    "conflict_flag": e.conflict_flag,
                    "recipe_diff": rec.control_vs_target_diff if rec else None,
                    "skill_version": e.skill_version,
                }
            )

        mol_rows = [
            {
                "mol_id": m.mol_id,
                "aliases": ";".join(m.aliases),
                "canonical_smiles": m.canonical_smiles,
                "inchikey": m.inchikey,
                "smiles_status": m.smiles_status,
                "domain_annotations_json": json.dumps(m.domain_annotations, sort_keys=True),
            }
            for m in valid_mols
        ]

        output_files: list[str] = []
        if fmt == "parquet":
            edges_out = self.store.exports_dir / "comparisons.parquet"
            mols_out = self.store.exports_dir / "molecules.parquet"
            pd.DataFrame(edge_rows).to_parquet(edges_out, index=False)
            pd.DataFrame(mol_rows).to_parquet(mols_out, index=False)
            output_files = [str(edges_out), str(mols_out)]
        elif fmt == "csv":
            edges_out = self.store.exports_dir / "comparisons.csv"
            mols_out = self.store.exports_dir / "molecules.csv"
            pd.DataFrame(edge_rows).to_csv(edges_out, index=False)
            pd.DataFrame(mol_rows).to_csv(mols_out, index=False)
            output_files = [str(edges_out), str(mols_out)]
        elif fmt == "jsonl":
            edges_out = self.store.exports_dir / "comparisons.jsonl"
            with edges_out.open("w", encoding="utf-8", newline="\n") as fh:
                for row in edge_rows:
                    fh.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
            output_files = [str(edges_out)]
        elif fmt == "md":
            md_out = self.store.exports_dir / "audit_report.md"
            lines = [
                "# LitChemForge Curation Audit Report",
                "",
                f"- Verified Only: `{verified_only}`",
                f"- Molecules Exported: `{len(valid_mols)}`",
                f"- Comparison Edges Exported: `{len(valid_edges)}`",
                "",
                "## Pairwise Comparisons",
                "",
                "| Edge | DOI | Control -> Target | Mechanisms | Conflict |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
            for row in edge_rows:
                lines.append(
                    f"| {row['edge_id']} | `{row['doi']}` | "
                    f"{row['control_alias'] or row['control_mol_id']} -> "
                    f"{row['target_alias'] or row['target_mol_id']} | "
                    f"{row['mechanism_tags']} | {row['conflict_flag']} |"
                )
            md_out.write_text("\n".join(lines) + "\n", encoding="utf-8")
            output_files = [str(md_out)]
        else:
            raise ValueError(f"Unsupported export format: {fmt!r}")

        return {
            "format": fmt,
            "verified_only": verified_only,
            "molecule_count": len(valid_mols),
            "edge_count": len(valid_edges),
            "files": output_files,
        }

    # ------------------------------------------------------------------
    # Read-only helpers for MCP Resources & Companion Canvas
    # ------------------------------------------------------------------
    def get_paper_context(self, doi: str, max_chars: int = 12000) -> dict[str, Any]:
        norm_doi = normalize_doi(doi)
        parsed = load_parsed_text(self.store.raw_vault_dir, norm_doi)
        main_text = "\n\n".join(p["text"] for p in parsed["main"]["pages"])[:max_chars]
        si_text = ""
        if parsed.get("si"):
            si_text = "\n\n".join(p["text"] for p in parsed["si"]["pages"])[:max_chars]
        return {
            "doi": norm_doi,
            "vault_slug": parsed["vault_slug"],
            "main_page_count": parsed["main"]["page_count"],
            "main_captions": parsed["main"]["captions"],
            "main_image_bboxes": parsed["main"].get("image_bboxes", []),
            "main_text_excerpt": main_text,
            "si_page_count": parsed["si"]["page_count"] if parsed.get("si") else 0,
            "si_synthesis_excerpts": parsed["si"]["synthesis_excerpts"] if parsed.get("si") else [],
            "si_image_bboxes": parsed["si"].get("image_bboxes", []) if parsed.get("si") else [],
            "si_text_excerpt": si_text,
        }

    def get_skill_spec(self, skill_name: str = "perovskite-sam") -> dict[str, Any]:
        skill = self.skills.get_skill(skill_name)
        return {
            "name": skill.name,
            "version": skill.version,
            "versioned_id": skill.versioned_id,
            "primary_category": skill.primary_category,
            "description": skill.description,
            "vocab_sha256": skill.vocab_sha256,
            "mechanisms": skill.mechanisms,
            "sub_schema": skill.sub_schema,
            "extraction_guide": skill.extraction_guide,
        }

    def preview_smiles(
        self, smiles: str, skill_name: str | None = "perovskite-sam"
    ) -> dict[str, Any]:
        identity = canonicalize_smiles(smiles)
        svg = render_svg(identity.canonical_smiles)
        smarts_tags: dict[str, Any] = {}
        if skill_name:
            try:
                skill = self.skills.get_skill(skill_name)
                smarts_tags = match_smarts_rules(identity.canonical_smiles, skill.smarts_rules)
            except ValueError:
                smarts_tags = {}

        molecules = self.store.load_molecules()
        duplicate = next((m for m in molecules if m.inchikey == identity.inchikey), None)
        return {
            "canonical_smiles": identity.canonical_smiles,
            "inchikey": identity.inchikey,
            "molecular_formula": identity.molecular_formula,
            "molecular_weight": identity.molecular_weight,
            "svg": svg,
            "smarts_tags": smarts_tags,
            "existing_mol_id": duplicate.mol_id if duplicate else None,
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _resolve_skill_for_doi(self, normalized_doi: str) -> LoadedSkill | None:
        papers = self.store.load_papers()
        paper = next((p for p in papers if p.doi == normalized_doi), None)
        if paper and paper.triage.routed_skill:
            try:
                return self.skills.get_skill(paper.triage.routed_skill)
            except ValueError:
                return None
        return None

    def _skills_for_molecule(
        self, mol: Molecule, edges: list[ComparisonEdge]
    ) -> list[LoadedSkill]:
        dois: set[str] = set()
        if mol.pending_evidence:
            dois.add(mol.pending_evidence.source_doi)
        for e in edges:
            if e.control_mol_id == mol.mol_id or e.target_mol_id == mol.mol_id:
                dois.add(e.doi)

        found: dict[str, LoadedSkill] = {}
        for d in dois:
            sk = self._resolve_skill_for_doi(d)
            if sk is not None:
                found[sk.versioned_id] = sk
        return list(found.values())

    @staticmethod
    def _apply_smarts_annotation(mol: Molecule, skill: LoadedSkill) -> None:
        if not mol.canonical_smiles or not skill.smarts_rules:
            return
        auto_tags = match_smarts_rules(mol.canonical_smiles, skill.smarts_rules)
        existing = dict(mol.domain_annotations.get(skill.versioned_id, {}))
        merged = {**auto_tags, **existing}
        merged["smarts_verified"] = auto_tags.get("smarts_verified", False)
        skill.validate_annotation(merged)
        mol.domain_annotations[skill.versioned_id] = merged

    @staticmethod
    def _compute_edge_delta(
        control_mol_id: str,
        target_mol_id: str,
        mol_map: dict[str, Molecule],
    ) -> StructuralDelta | None:
        ctrl = mol_map.get(control_mol_id)
        tgt = mol_map.get(target_mol_id)
        if not ctrl or not tgt or not ctrl.canonical_smiles or not tgt.canonical_smiles:
            return None
        return StructuralDelta.model_validate(
            compute_structural_delta(ctrl.canonical_smiles, tgt.canonical_smiles)
        )

    @staticmethod
    def _recompute_conflict_flags(edges: list[ComparisonEdge]) -> None:
        """Mark conflict_flag=True only for reversals within the same comparison_scope.

        Cross-scope reversals (e.g., STABILITY vs INTERFACE_ELECTRONICS) represent physical
        trade-offs rather than contradictions and are surfaced in `analyze_graph().tradeoff_pairs`.
        """
        scoped_pairs = {(e.control_mol_id, e.target_mol_id, e.comparison_scope) for e in edges}
        for e in edges:
            e.conflict_flag = (e.target_mol_id, e.control_mol_id, e.comparison_scope) in scoped_pairs

    def _sync_paper_verification_states(
        self, molecules: list[Molecule], edges: list[ComparisonEdge]
    ) -> list[str]:
        mol_status = {m.mol_id: m.smiles_status for m in molecules}
        papers = self.store.load_papers()
        upgraded: list[str] = []
        changed = False

        for p in papers:
            paper_edges = [e for e in edges if e.doi == p.doi]
            if not paper_edges:
                continue
            referenced_ids = {e.control_mol_id for e in paper_edges} | {
                e.target_mol_id for e in paper_edges
            }
            has_pending = any(mol_status.get(mid) == "PENDING_SMILES" for mid in referenced_ids)
            if has_pending:
                if p.triage.status != "EXTRACTED":
                    p.triage.status = "EXTRACTED"
                    changed = True
            else:
                if p.triage.status != "VERIFIED":
                    p.triage.status = "VERIFIED"
                    upgraded.append(p.doi)
                    changed = True

        if changed:
            self.store.save_papers(papers)
        return upgraded
