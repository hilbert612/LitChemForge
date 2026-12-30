"""FastAPI backend + watchfiles SSE hot-reload for the LitChemForge Companion Canvas."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict
from watchfiles import awatch

from litchem.services.workspace_service import WorkspaceService

STATIC_DIR = Path(__file__).resolve().parent / "static"


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    smiles: str
    skill_name: str | None = "perovskite-sam"


class ResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    smiles: str
    reviewer_note: str | None = None


def create_canvas_app(workspace_root: Path | str) -> FastAPI:
    root = Path(workspace_root).resolve()
    svc = WorkspaceService(root)

    app = FastAPI(
        title="LitChemForge Companion Canvas",
        version="0.1.0",
        docs_url="/api/docs",
    )

    @app.get("/", response_class=HTMLResponse)
    def index() -> HTMLResponse:
        html_path = STATIC_DIR / "index.html"
        return HTMLResponse(html_path.read_text(encoding="utf-8"))

    @app.get("/api/state")
    def get_state() -> dict[str, Any]:
        data = svc.query_library()
        skills = [
            {
                "name": s.name,
                "version": s.version,
                "versioned_id": s.versioned_id,
                "primary_category": s.primary_category,
                "vocab_sha256": s.vocab_sha256,
            }
            for s in svc.skills.list_skills()
        ]
        return {
            "workspace": str(root),
            "skills": skills,
            "graph_analysis": svc.analyze_graph(verified_only=False),
            **data,
        }

    @app.post("/api/chem/preview")
    def preview_chem(req: PreviewRequest) -> dict[str, Any]:
        try:
            return svc.preview_smiles(req.smiles, skill_name=req.skill_name)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.post("/api/molecules/{mol_id}/resolve")
    def resolve_molecule(mol_id: str, req: ResolveRequest) -> dict[str, Any]:
        try:
            return svc.resolve_pending_smiles(
                mol_id=mol_id,
                smiles=req.smiles,
                reviewer_note=req.reviewer_note,
            )
        except ValueError as exc:
            msg = str(exc)
            status_code = 404 if "Molecule not found" in msg else 422
            raise HTTPException(status_code=status_code, detail=msg) from exc

    @app.get("/api/vault/{rel_path:path}")
    def serve_vault_asset(rel_path: str) -> FileResponse:
        vault_root = svc.store.raw_vault_dir.resolve()
        candidate = (root / rel_path).resolve()
        if not candidate.is_file():
            candidate = (vault_root / rel_path).resolve()
        try:
            candidate.relative_to(vault_root)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail="Access outside raw_vault is forbidden.") from exc
        if not candidate.is_file():
            raise HTTPException(status_code=404, detail="Vault asset not found.")
        return FileResponse(candidate)

    @app.get("/api/events")
    async def sse_events() -> StreamingResponse:
        db_dir = svc.store.db_dir
        db_dir.mkdir(parents=True, exist_ok=True)

        async def event_stream():
            yield "event: connected\ndata: {}\n\n"
            stop_event = asyncio.Event()
            try:
                async for changes in awatch(db_dir, stop_event=stop_event):
                    changed_files = [
                        Path(p).name for _, p in changes if str(p).endswith(".jsonl")
                    ]
                    if changed_files:
                        payload = json.dumps({"files": sorted(set(changed_files))})
                        yield f"event: reload\ndata: {payload}\n\n"
            except asyncio.CancelledError:
                stop_event.set()
                raise

        return StreamingResponse(event_stream(), media_type="text/event-stream")

    return app
