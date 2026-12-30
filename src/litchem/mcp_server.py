"""FastMCP server exposing LitChemForge's 8 atomic tools and read-only context resources."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Literal

from fastmcp import FastMCP

from litchem.services.workspace_service import WorkspaceService


def create_mcp_server(workspace_root: Path | str | None = None) -> FastMCP:
    resolved_root = Path(
        workspace_root or os.environ.get("LITCHEM_WORKSPACE") or Path.cwd()
    ).resolve()
    svc = WorkspaceService(resolved_root)

    mcp = FastMCP(
        name="LitChemForge",
        instructions=(
            "Deterministic chemical curation engine and pairwise literature evidence graph. "
            "Never include PCE/Voc/Jsc/FF numerical fields in comparison edges. "
            "Never guess SMILES for novel molecules: leave smiles=None and provide crop_box or si_excerpt."
        ),
    )

    # ------------------------------------------------------------------
    # 8 Atomic Tools (exact parity with CLI)
    # ------------------------------------------------------------------
    @mcp.tool()
    def ingest_paper(
        doi: str,
        main_pdf: str,
        si_pdf: str | None = None,
        zotero_key: str | None = None,
        title: str | None = None,
        year: int | None = None,
    ) -> dict[str, Any]:
        """Archive main/SI PDFs read-only with SHA256 lineage and slice text/captions."""
        return svc.ingest_paper(
            doi=doi,
            main_pdf=main_pdf,
            si_pdf=si_pdf,
            zotero_key=zotero_key,
            title=title,
            year=year,
        )

    @mcp.tool()
    def triage_paper(
        doi: str,
        device_arch: Literal["p-i-n", "n-i-p", "non-device", "unknown"],
        primary_category: Literal["SAM", "Passivation", "Additive", "Other"],
        secondary_tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Validate architecture & primary category enums and bind the matching Domain Skill."""
        return svc.triage_paper(
            doi=doi,
            device_arch=device_arch,
            primary_category=primary_category,
            secondary_tags=secondary_tags,
        )

    @mcp.tool()
    def register_molecule(
        aliases: list[str],
        source_doi: str,
        smiles: str | None = None,
        crop_box: dict[str, Any] | None = None,
        crop_image_path: str | None = None,
        si_excerpt: str | None = None,
    ) -> dict[str, Any]:
        """Register a molecule via RDKit canonicalization/InChIKey dedup, or queue as PENDING_SMILES."""
        return svc.register_molecule(
            aliases=aliases,
            source_doi=source_doi,
            smiles=smiles,
            crop_box=crop_box,
            crop_image_path=crop_image_path,
            si_excerpt=si_excerpt,
        )

    @mcp.tool()
    def resolve_pending_smiles(
        mol_id: str,
        smiles: str,
        reviewer_note: str | None = None,
    ) -> dict[str, Any]:
        """Resolve a PENDING_SMILES record via RDKit, merge duplicates with FK cascade, and run SMARTS."""
        return svc.resolve_pending_smiles(
            mol_id=mol_id,
            smiles=smiles,
            reviewer_note=reviewer_note,
        )

    @mcp.tool()
    def annotate_domain_structure(
        mol_id: str,
        skill_name: str,
        payload_json: dict[str, Any],
    ) -> dict[str, Any]:
        """Validate and persist secondary structural annotations against a Domain Skill's sub_schema.json."""
        return svc.annotate_domain_structure(
            mol_id=mol_id,
            skill_name=skill_name,
            payload_json=payload_json,
        )

    @mcp.tool()
    def add_comparison_edge(
        doi: str,
        control_mol_id: str,
        target_mol_id: str,
        design_delta: str,
        arguments: list[dict[str, Any]],
        comparison_scope: Literal[
            "OVERALL", "INTERFACE_ELECTRONICS", "FILM_MORPHOLOGY", "STABILITY"
        ] = "OVERALL",
        context: dict[str, Any] | None = None,
        recipe: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Record a within-paper Target >= Control comparison edge with automatic RDKit structural delta."""
        return svc.add_comparison_edge(
            doi=doi,
            control_mol_id=control_mol_id,
            target_mol_id=target_mol_id,
            design_delta=design_delta,
            arguments=arguments,
            comparison_scope=comparison_scope,
            context=context,
            recipe=recipe,
        )

    @mcp.tool()
    def query_library(
        category: str | None = None,
        status: str | None = None,
        mechanism_tag: str | None = None,
        mol_id: str | None = None,
        pending_only: bool = False,
    ) -> dict[str, Any]:
        """Query the auto-synced SQLite index with STALE_SKILL_VERSION checks."""
        return svc.query_library(
            category=category,
            status=status,
            mechanism_tag=mechanism_tag,
            mol_id=mol_id,
            pending_only=pending_only,
        )

    @mcp.tool()
    def export_dataset(
        format: Literal["parquet", "csv", "jsonl", "md"] = "parquet",
        verified_only: bool = True,
    ) -> dict[str, Any]:
        """Export clean datasets to exports/, excluding PENDING_SMILES records when verified_only=True."""
        return svc.export_dataset(fmt=format, verified_only=verified_only)

    # ------------------------------------------------------------------
    # Read-Only & Revision Tools (full autonomous closure for pure-MCP clients)
    # ------------------------------------------------------------------
    @mcp.tool()
    def get_paper_context(doi: str, max_chars: int = 12000) -> dict[str, Any]:
        """Read sliced text, captions, embedded image bounding boxes, and SI excerpts for a paper."""
        return svc.get_paper_context(doi=doi, max_chars=max_chars)

    @mcp.tool()
    def get_skill_spec(skill_name: str = "perovskite-sam") -> dict[str, Any]:
        """Inspect a Domain Skill's controlled mechanism vocabulary, sub_schema, and extraction guide."""
        return svc.get_skill_spec(skill_name=skill_name)

    @mcp.tool()
    def attach_si_pdf(doi: str, si_pdf: str) -> dict[str, Any]:
        """Attach or update si.pdf for an already-ingested paper without disrupting curated edges."""
        return svc.attach_si_pdf(doi=doi, si_pdf=si_pdf)

    @mcp.tool()
    def update_comparison_edge(
        edge_id: str,
        design_delta: str | None = None,
        arguments: list[dict[str, Any]] | None = None,
        comparison_scope: Literal[
            "OVERALL", "INTERFACE_ELECTRONICS", "FILM_MORPHOLOGY", "STABILITY"
        ]
        | None = None,
        context: dict[str, Any] | None = None,
        recipe: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Revise an existing ComparisonEdge under the same strict validation gates."""
        return svc.update_comparison_edge(
            edge_id=edge_id,
            design_delta=design_delta,
            arguments=arguments,
            comparison_scope=comparison_scope,
            context=context,
            recipe=recipe,
        )

    @mcp.tool()
    def delete_comparison_edge(edge_id: str) -> dict[str, Any]:
        """Delete an erroneous ComparisonEdge and recompute conflicts and paper verification status."""
        return svc.delete_comparison_edge(edge_id=edge_id)

    @mcp.tool()
    def analyze_graph(verified_only: bool = False) -> dict[str, Any]:
        """Run deterministic cycle detection (direct & transitive), win/loss tallies, and motif-mechanism stats."""
        return svc.analyze_graph(verified_only=verified_only)

    # ------------------------------------------------------------------
    # Read-Only MCP Resources & Prompts (closes the pure-MCP client loop)
    # ------------------------------------------------------------------
    @mcp.resource("litchem://skills")
    def list_skills_resource() -> str:
        """List installed Domain Skills in this workspace."""
        items = [
            {
                "name": s.name,
                "version": s.version,
                "primary_category": s.primary_category,
                "vocab_sha256": s.vocab_sha256,
            }
            for s in svc.skills.list_skills()
        ]
        return json.dumps(items, indent=2, ensure_ascii=False)

    @mcp.resource("litchem://skills/{skill_name}")
    def get_skill_resource(skill_name: str) -> str:
        """Return controlled mechanism vocabulary, sub_schema, and extraction guide for a Domain Skill."""
        return json.dumps(svc.get_skill_spec(skill_name), indent=2, ensure_ascii=False)

    @mcp.resource("litchem://papers/{doi_slug}/context")
    def get_paper_context_resource(doi_slug: str) -> str:
        """Return sliced text, captions, and SI synthesis excerpts for an ingested paper by DOI or vault slug."""
        papers = svc.store.load_papers()
        matched = next(
            (p for p in papers if p.assets.vault_dir == doi_slug or p.doi == doi_slug.lower()),
            None,
        )
        if matched is None:
            raise ValueError(f"Paper not found for slug/DOI: {doi_slug!r}")
        return json.dumps(svc.get_paper_context(matched.doi), indent=2, ensure_ascii=False)

    @mcp.prompt()
    def curate_sam_paper_prompt(doi: str) -> str:
        """Structured extraction prompt for curating a perovskite SAM paper via LitChemForge."""
        spec = svc.get_skill_spec("perovskite-sam")
        tags = ", ".join(m["tag"] for m in spec["mechanisms"])
        return (
            f"Curate paper DOI `{doi}` into LitChemForge using skill `{spec['versioned_id']}`.\n"
            f"Allowed mechanism_tag values: [{tags}].\n"
            "Rules:\n"
            "1. Do NOT record PCE, Voc, Jsc, or FF numerical values.\n"
            "2. Do NOT hallucinate SMILES for novel molecules; pass smiles=None with crop_box or si_excerpt.\n"
            "3. Every ComparisonEdge requires 1–2 controlled mechanism arguments with figure/table anchors.\n\n"
            f"{spec['extraction_guide']}"
        )

    return mcp
