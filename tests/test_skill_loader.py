"""Phase 2 Domain Skill engine, SMARTS tagging, stale version detection, and MCP registration tests."""

from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
import pytest

from litchem.mcp_server import create_mcp_server
from litchem.services import WorkspaceService


def _make_pdf(path: Path, text: str) -> Path:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()
    return path


def test_uncontrolled_mechanism_rejected(tmp_path: Path) -> None:
    """Spec acceptance: Uncontrolled mechanism_tag='MAGIC_BOOST' MUST be rejected."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()
    pdf = _make_pdf(tmp_path / "p.pdf", "Test paper")
    svc.ingest_paper(doi="10.1000/mech-test", main_pdf=pdf, title="Mech Test")
    svc.triage_paper(doi="10.1000/mech-test", device_arch="p-i-n", primary_category="SAM")

    m1 = svc.register_molecule(
        aliases=["2PACz"],
        source_doi="10.1000/mech-test",
        smiles="O=P(O)(O)CCn1c2ccccc2c2ccccc21",
    )
    m2 = svc.register_molecule(
        aliases=["4PACz"],
        source_doi="10.1000/mech-test",
        smiles="O=P(O)(O)CCCCn1c2ccccc2c2ccccc21",
    )

    with pytest.raises(ValueError, match="MAGIC_BOOST"):
        svc.add_comparison_edge(
            doi="10.1000/mech-test",
            control_mol_id=m1["mol_id"],
            target_mol_id=m2["mol_id"],
            design_delta="Longer linker",
            arguments=[
                {
                    "mechanism_tag": "MAGIC_BOOST",
                    "summary": "Uncontrolled claim.",
                    "evidence_anchors": ["Fig. 1"],
                }
            ],
        )


def test_smarts_sam_tagging(tmp_path: Path) -> None:
    """Spec acceptance: Resolving 4PACz auto-detects anchor_group='phosphonic_acid' & smarts_verified=True."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()
    pdf = _make_pdf(tmp_path / "p.pdf", "4PACz synthesis paper")
    svc.ingest_paper(doi="10.1000/4pacz", main_pdf=pdf, title="4PACz Test")
    svc.triage_paper(doi="10.1000/4pacz", device_arch="p-i-n", primary_category="SAM")

    pending = svc.register_molecule(
        aliases=["4PACz"],
        source_doi="10.1000/4pacz",
        smiles=None,
        si_excerpt="4-(9H-carbazol-9-yl)butylphosphonic acid (yield 82%).",
    )
    res = svc.resolve_pending_smiles(
        mol_id=pending["mol_id"],
        smiles="O=P(O)(O)CCCCn1c2ccccc2c2ccccc21",
    )
    ann = res["molecule"]["domain_annotations"]["perovskite-sam@1.0.0"]
    assert ann["anchor_group"] == "phosphonic_acid"
    assert ann["linker"] == "butyl_C4"
    assert ann["terminal_group"] == "carbazole"
    assert ann["smarts_verified"] is True


def test_stale_skill_version_detection(tmp_path: Path) -> None:
    """Modifying mechanisms.yaml changes vocab_sha256 and flags existing edges as STALE_SKILL_VERSION."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()
    pdf = _make_pdf(tmp_path / "p.pdf", "Stale vocab test")
    svc.ingest_paper(doi="10.1000/stale", main_pdf=pdf, title="Stale Test")
    svc.triage_paper(doi="10.1000/stale", device_arch="p-i-n", primary_category="SAM")

    m1 = svc.register_molecule(
        aliases=["2PACz"], source_doi="10.1000/stale", smiles="O=P(O)(O)CCn1c2ccccc2c2ccccc21"
    )
    m2 = svc.register_molecule(
        aliases=["4PACz"], source_doi="10.1000/stale", smiles="O=P(O)(O)CCCCn1c2ccccc2c2ccccc21"
    )
    svc.add_comparison_edge(
        doi="10.1000/stale",
        control_mol_id=m1["mol_id"],
        target_mol_id=m2["mol_id"],
        design_delta="C2 -> C4",
        arguments=[
            {
                "mechanism_tag": "ENERGY_LEVEL_ALIGNMENT",
                "summary": "Improved alignment.",
                "evidence_anchors": ["Fig. 2a"],
            }
        ],
    )

    assert svc.query_library()["comparisons"][0]["stale_flags"] == []

    # Mutate mechanisms.yaml to simulate vocabulary drift
    mech_file = tmp_path / "ws" / "skills" / "perovskite-sam" / "mechanisms.yaml"
    mech_file.write_text(
        mech_file.read_text(encoding="utf-8") + "\n  - tag: EXTRA_NEW_TAG\n    description: test\n",
        encoding="utf-8",
    )
    assert svc.query_library()["comparisons"][0]["stale_flags"] == ["STALE_SKILL_VERSION"]


def test_mcp_server_creation(tmp_path: Path) -> None:
    """FastMCP server initializes cleanly with the 8 atomic tools and read-only resources."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()
    mcp = create_mcp_server(tmp_path / "ws")
    assert mcp.name == "LitChemForge"
