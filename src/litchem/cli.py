"""Unified Typer CLI (`litchem`) sharing WorkspaceService with the FastMCP server."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal

import typer

from litchem.services.workspace_service import WorkspaceService

app = typer.Typer(
    name="litchem",
    help="LitChemForge — Deterministic chemical curation engine & pairwise literature evidence graph.",
    no_args_is_help=True,
)


def _svc(workspace: Path | None) -> WorkspaceService:
    root = workspace or Path(os.environ.get("LITCHEM_WORKSPACE", "."))
    return WorkspaceService(root)


def _echo_json(data: object) -> None:
    typer.echo(json.dumps(data, indent=2, ensure_ascii=False))


@app.command("init")
def cmd_init(
    workspace: Path = typer.Option(Path("."), "--workspace", "-w", help="Target workspace directory."),
    overwrite_skills: bool = typer.Option(False, "--overwrite-skills", help="Overwrite existing skills."),
) -> None:
    """Initialize a LitChemForge workspace with built-in Domain Skills."""
    _echo_json(_svc(workspace).init_workspace(overwrite_skills=overwrite_skills))


@app.command("ingest-paper")
def cmd_ingest_paper(
    doi: str = typer.Option(..., "--doi"),
    main_pdf: Path = typer.Option(..., "--main-pdf"),
    si_pdf: Path | None = typer.Option(None, "--si-pdf"),
    zotero_key: str | None = typer.Option(None, "--zotero-key"),
    title: str | None = typer.Option(None, "--title"),
    year: int | None = typer.Option(None, "--year"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Archive main/SI PDFs into read-only raw_vault and slice text/captions."""
    _echo_json(
        _svc(workspace).ingest_paper(
            doi=doi,
            main_pdf=main_pdf,
            si_pdf=si_pdf,
            zotero_key=zotero_key,
            title=title,
            year=year,
        )
    )


@app.command("triage-paper")
def cmd_triage_paper(
    doi: str = typer.Option(..., "--doi"),
    device_arch: str = typer.Option(..., "--device-arch"),
    primary_category: str = typer.Option(..., "--primary-category"),
    secondary_tag: list[str] = typer.Option([], "--secondary-tag"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Assign device architecture and primary category, routing to a Domain Skill."""
    _echo_json(
        _svc(workspace).triage_paper(
            doi=doi,
            device_arch=device_arch,
            primary_category=primary_category,
            secondary_tags=secondary_tag,
        )
    )


@app.command("register-molecule")
def cmd_register_molecule(
    alias: list[str] = typer.Option(..., "--alias", help="One or more molecule aliases."),
    source_doi: str = typer.Option(..., "--source-doi"),
    smiles: str | None = typer.Option(None, "--smiles"),
    crop_box_json: str | None = typer.Option(None, "--crop-box-json"),
    crop_image_path: str | None = typer.Option(None, "--crop-image-path"),
    si_excerpt: str | None = typer.Option(None, "--si-excerpt"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Register a verified molecule (RDKit + InChIKey dedup) or queue as PENDING_SMILES."""
    crop_box = json.loads(crop_box_json) if crop_box_json else None
    _echo_json(
        _svc(workspace).register_molecule(
            aliases=alias,
            source_doi=source_doi,
            smiles=smiles,
            crop_box=crop_box,
            crop_image_path=crop_image_path,
            si_excerpt=si_excerpt,
        )
    )


@app.command("resolve-pending-smiles")
def cmd_resolve_pending_smiles(
    mol_id: str = typer.Option(..., "--mol-id"),
    smiles: str = typer.Option(..., "--smiles"),
    reviewer_note: str | None = typer.Option(None, "--reviewer-note"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Verify a PENDING_SMILES molecule via RDKit and auto-upgrade linked papers."""
    _echo_json(
        _svc(workspace).resolve_pending_smiles(
            mol_id=mol_id,
            smiles=smiles,
            reviewer_note=reviewer_note,
        )
    )


@app.command("annotate-domain-structure")
def cmd_annotate_domain_structure(
    mol_id: str = typer.Option(..., "--mol-id"),
    skill_name: str = typer.Option(..., "--skill-name"),
    payload_json: str = typer.Option(..., "--payload-json"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Validate and store Domain Skill secondary structure annotations."""
    _echo_json(
        _svc(workspace).annotate_domain_structure(
            mol_id=mol_id,
            skill_name=skill_name,
            payload_json=json.loads(payload_json),
        )
    )


@app.command("add-comparison-edge")
def cmd_add_comparison_edge(
    doi: str = typer.Option(..., "--doi"),
    control_mol_id: str = typer.Option(..., "--control-mol-id"),
    target_mol_id: str = typer.Option(..., "--target-mol-id"),
    design_delta: str = typer.Option(..., "--design-delta"),
    arguments_json: str = typer.Option(..., "--arguments-json"),
    comparison_scope: str = typer.Option("OVERALL", "--scope"),
    context_json: str | None = typer.Option(None, "--context-json"),
    recipe_json: str | None = typer.Option(None, "--recipe-json"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Add a within-paper Target >= Control comparison edge (forbids PCE fields)."""
    _echo_json(
        _svc(workspace).add_comparison_edge(
            doi=doi,
            control_mol_id=control_mol_id,
            target_mol_id=target_mol_id,
            design_delta=design_delta,
            arguments=json.loads(arguments_json),
            comparison_scope=comparison_scope,
            context=json.loads(context_json) if context_json else None,
            recipe=json.loads(recipe_json) if recipe_json else None,
        )
    )


@app.command("query-library")
def cmd_query_library(
    category: str | None = typer.Option(None, "--category"),
    status: str | None = typer.Option(None, "--status"),
    mechanism_tag: str | None = typer.Option(None, "--mechanism-tag"),
    mol_id: str | None = typer.Option(None, "--mol-id"),
    pending_only: bool = typer.Option(False, "--pending-only"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Query the SQLite index (auto-rebuilt from JSONL)."""
    _echo_json(
        _svc(workspace).query_library(
            category=category,
            status=status,
            mechanism_tag=mechanism_tag,
            mol_id=mol_id,
            pending_only=pending_only,
        )
    )


@app.command("export-dataset")
def cmd_export_dataset(
    fmt: Literal["parquet", "csv", "jsonl", "md"] = typer.Option("parquet", "--format", "-f"),
    verified_only: bool = typer.Option(True, "--verified-only/--include-pending"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Export curated datasets to exports/."""
    _echo_json(_svc(workspace).export_dataset(fmt=fmt, verified_only=verified_only))


@app.command("attach-si-pdf")
def cmd_attach_si_pdf(
    doi: str = typer.Option(..., "--doi"),
    si_pdf: Path = typer.Option(..., "--si-pdf"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Attach or update si.pdf for an already-ingested paper."""
    _echo_json(_svc(workspace).attach_si_pdf(doi=doi, si_pdf=si_pdf))


@app.command("delete-comparison-edge")
def cmd_delete_comparison_edge(
    edge_id: str = typer.Option(..., "--edge-id"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Delete an erroneous ComparisonEdge and recompute conflicts."""
    _echo_json(_svc(workspace).delete_comparison_edge(edge_id=edge_id))


@app.command("analyze-graph")
def cmd_analyze_graph(
    verified_only: bool = typer.Option(False, "--verified-only"),
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
) -> None:
    """Run deterministic cycle detection and structure-mechanism aggregation."""
    _echo_json(_svc(workspace).analyze_graph(verified_only=verified_only))


@app.command("mcp")
def cmd_mcp(
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
    transport: Literal["stdio", "streamable-http"] = typer.Option("stdio", "--transport"),
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8766, "--port"),
) -> None:
    """Start the LitChemForge FastMCP server."""
    from litchem.mcp_server import create_mcp_server

    server = create_mcp_server(workspace)
    if transport == "stdio":
        server.run(transport="stdio")
    else:
        server.run(transport="streamable-http", host=host, port=port)


@app.command("canvas")
def cmd_canvas(
    workspace: Path | None = typer.Option(None, "--workspace", "-w"),
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port"),
) -> None:
    """Launch the lightweight 3-view hot-reload Companion Canvas."""
    import uvicorn

    from litchem.canvas.app import create_canvas_app

    root = workspace or Path(os.environ.get("LITCHEM_WORKSPACE", "."))
    fastapi_app = create_canvas_app(root)
    typer.echo(f"LitChemForge Companion Canvas running at http://{host}:{port} (workspace: {root.resolve()})")
    uvicorn.run(fastapi_app, host=host, port=port, log_level="info")


@app.command("demo")
def cmd_demo(
    workspace: Path | None = typer.Option(
        None, "--workspace", "-w", help="Optional target directory for the demo workspace."
    ),
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8765, "--port"),
    no_serve: bool = typer.Option(False, "--no-serve", help="Seed the demo workspace and exit."),
) -> None:
    """Seed a self-contained SAM demo workspace and launch the Companion Canvas."""
    import tempfile

    from litchem.demo import seed_demo_workspace

    target_dir = workspace or Path(tempfile.mkdtemp(prefix="litchem-demo-"))
    summary = seed_demo_workspace(target_dir)
    _echo_json(summary)
    if not no_serve:
        import uvicorn

        from litchem.canvas.app import create_canvas_app

        fastapi_app = create_canvas_app(target_dir)
        typer.echo(f"Demo Canvas running at http://{host}:{port}")
        uvicorn.run(fastapi_app, host=host, port=port, log_level="info")
