"""Phase 1 schema, logic gate, conflict preservation, and SQLite rebuild tests."""

from __future__ import annotations

from pathlib import Path

import pydantic
import pymupdf as fitz
import pytest

from litchem.models import ComparisonEdge
from litchem.services import WorkspaceService


def _make_dummy_pdf(path: Path, text: str) -> Path:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()
    return path


def test_forbid_pce_fields() -> None:
    """Spec acceptance #1: Passing pce/voc/jsc/ff into ComparisonEdge MUST raise ValidationError."""
    base = {
        "edge_id": "EDGE-00001",
        "doi": "10.5555/litchem-test-001",
        "control_mol_id": "MOL-00001",
        "target_mol_id": "MOL-00002",
        "design_delta": "Extended linker from C2 to C4",
        "arguments": [
            {
                "mechanism_tag": "ENERGY_LEVEL_ALIGNMENT",
                "summary": "Deepened ITO work function.",
                "evidence_anchors": ["Fig. 2b (UPS)"],
            }
        ],
        "skill_version": "perovskite-sam@1.0.0",
        "vocab_sha256": "0" * 64,
    }
    with pytest.raises(pydantic.ValidationError):
        ComparisonEdge.model_validate({**base, "pce": 25.4})

    with pytest.raises(pydantic.ValidationError):
        ComparisonEdge.model_validate({**base, "context": {"voc": 1.18}})


def test_pending_smiles_requires_evidence(tmp_path: Path) -> None:
    """Spec acceptance #4: smiles=None without crop or SI excerpt MUST fail."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()

    with pytest.raises((ValueError, pydantic.ValidationError)):
        svc.register_molecule(
            aliases=["Novel-SAM-X"],
            source_doi="10.5555/litchem-test-pending",
            smiles=None,
        )


def test_conflict_edge_preservation(tmp_path: Path) -> None:
    """Spec acceptance #5: Adding A -> B and B -> A from different DOIs preserves both with conflict_flag=True."""
    ws = tmp_path / "ws"
    svc = WorkspaceService(ws)
    svc.init_workspace()

    pdf1 = _make_dummy_pdf(tmp_path / "p1.pdf", "Paper 1: Me-4PACz vs 4PADCB at 1.55 eV")
    pdf2 = _make_dummy_pdf(tmp_path / "p2.pdf", "Paper 2: 4PADCB vs Me-4PACz at 1.78 eV")

    svc.ingest_paper(doi="10.1000/paper-a", main_pdf=pdf1, title="Paper A")
    svc.triage_paper(doi="10.1000/paper-a", device_arch="p-i-n", primary_category="SAM")
    svc.ingest_paper(doi="10.1000/paper-b", main_pdf=pdf2, title="Paper B")
    svc.triage_paper(doi="10.1000/paper-b", device_arch="p-i-n", primary_category="SAM")

    mol_a = svc.register_molecule(
        aliases=["Me-4PACz"],
        source_doi="10.1000/paper-a",
        smiles="Cc1ccc2c(c1)c3cc(C)ccc3n2CCCCP(=O)(O)O",
    )
    mol_b = svc.register_molecule(
        aliases=["2PACz"],
        source_doi="10.1000/paper-a",
        smiles="O=P(O)(O)CCn1c2ccccc2c2ccccc21",
    )

    svc.add_comparison_edge(
        doi="10.1000/paper-a",
        control_mol_id=mol_a["mol_id"],
        target_mol_id=mol_b["mol_id"],
        design_delta="Shorter linker on 1.55 eV absorber",
        arguments=[
            {
                "mechanism_tag": "WETTABILITY_FILM_QUALITY",
                "summary": "Better precursor wetting.",
                "evidence_anchors": ["Fig. 2a (Contact Angle)"],
            }
        ],
    )
    svc.add_comparison_edge(
        doi="10.1000/paper-b",
        control_mol_id=mol_b["mol_id"],
        target_mol_id=mol_a["mol_id"],
        design_delta="Methylated carbazole with C4 linker on 1.78 eV absorber",
        arguments=[
            {
                "mechanism_tag": "CHARGE_EXTRACTION_TRANSPORT",
                "summary": "Faster hole extraction.",
                "evidence_anchors": ["Fig. 3c (TRPL)"],
            }
        ],
    )

    res = svc.query_library()
    edges = res["comparisons"]
    assert len(edges) == 2
    assert all(e["conflict_flag"] is True for e in edges)


def test_sqlite_rebuild_determinism(tmp_path: Path) -> None:
    """Spec acceptance #6: Deleting db/index.sqlite and calling query_library rebuilds identically."""
    ws = tmp_path / "ws"
    svc = WorkspaceService(ws)
    svc.init_workspace()

    pdf = _make_dummy_pdf(tmp_path / "p.pdf", "Paper for SQLite rebuild test")
    svc.ingest_paper(doi="10.1000/rebuild", main_pdf=pdf, title="Rebuild Test")
    svc.triage_paper(doi="10.1000/rebuild", device_arch="p-i-n", primary_category="SAM")
    svc.register_molecule(
        aliases=["2PACz"],
        source_doi="10.1000/rebuild",
        smiles="O=P(O)(O)CCn1c2ccccc2c2ccccc21",
    )

    before = svc.query_library()
    assert svc.store.sqlite_path.exists()
    svc.store.sqlite_path.unlink()
    assert not svc.store.sqlite_path.exists()

    after = svc.query_library()
    assert svc.store.sqlite_path.exists()
    assert before == after
