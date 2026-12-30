"""Phase 2 Companion Canvas FastAPI endpoint tests."""

from __future__ import annotations

from pathlib import Path

import pymupdf
from fastapi.testclient import TestClient

from litchem.canvas import create_canvas_app
from litchem.services import WorkspaceService


def _make_pdf(path: Path, text: str) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()
    return path


def test_canvas_preview_endpoint(tmp_path: Path) -> None:
    """Spec acceptance: /api/chem/preview returns 200 + <svg + inchikey for valid SMILES, 422 for invalid."""
    ws = tmp_path / "ws"
    WorkspaceService(ws).init_workspace()
    client = TestClient(create_canvas_app(ws))

    resp_ok = client.post(
        "/api/chem/preview",
        json={"smiles": "O=P(O)(O)CCCCn1c2ccccc2c2ccccc21", "skill_name": "perovskite-sam"},
    )
    assert resp_ok.status_code == 200
    body = resp_ok.json()
    assert "<svg" in body["svg"]
    assert body["inchikey"]
    assert body["smarts_tags"]["anchor_group"] == "phosphonic_acid"
    assert body["smarts_tags"]["smarts_verified"] is True

    resp_bad = client.post(
        "/api/chem/preview",
        json={"smiles": "NOT_A_VALID_SMILES_999"},
    )
    assert resp_bad.status_code == 422


def test_canvas_resolve_upgrades_paper(tmp_path: Path) -> None:
    """Spec acceptance: POST /api/molecules/{mol_id}/resolve verifies molecule & upgrades paper to VERIFIED."""
    ws = tmp_path / "ws"
    svc = WorkspaceService(ws)
    svc.init_workspace()

    pdf = _make_pdf(tmp_path / "p.pdf", "Canvas resolve test paper")
    svc.ingest_paper(doi="10.1000/canvas-res", main_pdf=pdf, title="Canvas Resolve")
    svc.triage_paper(doi="10.1000/canvas-res", device_arch="p-i-n", primary_category="SAM")

    ctrl = svc.register_molecule(
        aliases=["2PACz"],
        source_doi="10.1000/canvas-res",
        smiles="O=P(O)(O)CCn1c2ccccc2c2ccccc21",
    )
    pending = svc.register_molecule(
        aliases=["4PACz"],
        source_doi="10.1000/canvas-res",
        smiles=None,
        si_excerpt="4-(9H-carbazol-9-yl)butylphosphonic acid.",
    )
    svc.add_comparison_edge(
        doi="10.1000/canvas-res",
        control_mol_id=ctrl["mol_id"],
        target_mol_id=pending["mol_id"],
        design_delta="Extended C2 linker to C4",
        arguments=[
            {
                "mechanism_tag": "ENERGY_LEVEL_ALIGNMENT",
                "summary": "Better energy alignment.",
                "evidence_anchors": ["Fig. 2a (UPS)"],
            }
        ],
    )

    client = TestClient(create_canvas_app(ws))
    state_before = client.get("/api/state").json()
    assert state_before["papers"][0]["triage"]["status"] == "EXTRACTED"

    resp = client.post(
        f"/api/molecules/{pending['mol_id']}/resolve",
        json={
            "smiles": "O=P(O)(O)CCCCn1c2ccccc2c2ccccc21",
            "reviewer_note": "Verified in canvas UI",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["molecule"]["smiles_status"] == "VERIFIED"
    assert "10.1000/canvas-res" in data["upgraded_papers"]

    state_after = client.get("/api/state").json()
    assert state_after["papers"][0]["triage"]["status"] == "VERIFIED"
    assert client.get("/").status_code == 200
