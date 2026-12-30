"""Tests for passivator skill, transitive cycle analysis, SI attachment, edge revision, and PDF bboxes."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from litchem.core.chem_gate import compute_structural_delta
from litchem.services import WorkspaceService


def _make_pdf(path: Path, text: str, embed_image_path: Path | None = None) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 72), text)
    if embed_image_path is not None:
        page.insert_image(pymupdf.Rect(100, 150, 350, 320), filename=str(embed_image_path))
    doc.save(str(path))
    doc.close()
    return path


def test_passivator_skill_counterion_smarts(tmp_path: Path) -> None:
    """Zero core code changes: Passivation papers route to perovskite-passivator@1.0.0 and distinguish I- vs Br-."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()

    pdf = _make_pdf(tmp_path / "pass.pdf", "Comparing PEAI and PEABr surface passivators.")
    svc.ingest_paper(doi="10.1000/pass-01", main_pdf=pdf, title="PEAI vs PEABr")
    triaged = svc.triage_paper(
        doi="10.1000/pass-01", device_arch="n-i-p", primary_category="Passivation"
    )
    assert triaged["triage"]["routed_skill"] == "perovskite-passivator@1.0.0"

    peai = svc.register_molecule(
        aliases=["PEAI"],
        source_doi="10.1000/pass-01",
        smiles="[NH3+]CCc1ccccc1.[I-]",
    )
    peabr = svc.register_molecule(
        aliases=["PEABr"],
        source_doi="10.1000/pass-01",
        smiles="[NH3+]CCc1ccccc1.[Br-]",
    )
    assert peai["mol_id"] != peabr["mol_id"]
    ann_i = peai["domain_annotations"]["perovskite-passivator@1.0.0"]
    ann_br = peabr["domain_annotations"]["perovskite-passivator@1.0.0"]
    assert ann_i["counterion"] == "iodide"
    assert ann_br["counterion"] == "bromide"
    assert ann_i["functional_group"] == "primary_ammonium"
    assert ann_i["smarts_verified"] is True

    edge = svc.add_comparison_edge(
        doi="10.1000/pass-01",
        control_mol_id=peai["mol_id"],
        target_mol_id=peabr["mol_id"],
        design_delta="Replaced iodide counterion with bromide to tune 2D capping phase",
        arguments=[
            {
                "mechanism_tag": "LOW_DIMENSIONAL_2D_CAPPING",
                "summary": "Forms more uniform wide-bandgap 2D capping layer.",
                "evidence_anchors": ["Fig. 2c (GIWAXS)"],
            }
        ],
    )
    assert edge["skill_version"] == "perovskite-passivator@1.0.0"


def test_transitive_cycle_detection_and_motif_matrix(tmp_path: Path) -> None:
    """analyze_graph detects 3-node transitive cycles (A -> B -> C -> A) and aggregates motif wins."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()

    for i in (1, 2, 3):
        p = _make_pdf(tmp_path / f"p{i}.pdf", f"Paper {i}")
        svc.ingest_paper(doi=f"10.1000/cyc-{i}", main_pdf=p, title=f"Cycle Paper {i}")
        svc.triage_paper(doi=f"10.1000/cyc-{i}", device_arch="p-i-n", primary_category="SAM")

    m_a = svc.register_molecule(
        aliases=["2PACz"], source_doi="10.1000/cyc-1", smiles="O=P(O)(O)CCn1c2ccccc2c2ccccc21"
    )
    m_b = svc.register_molecule(
        aliases=["4PACz"], source_doi="10.1000/cyc-1", smiles="O=P(O)(O)CCCCn1c2ccccc2c2ccccc21"
    )
    m_c = svc.register_molecule(
        aliases=["Me-4PACz"],
        source_doi="10.1000/cyc-2",
        smiles="Cc1ccc2c(c1)c3cc(C)ccc3n2CCCCP(=O)(O)O",
    )

    arg = [{"mechanism_tag": "ENERGY_LEVEL_ALIGNMENT", "summary": "Better dipole.", "evidence_anchors": ["Fig. 1"]}]
    svc.add_comparison_edge("10.1000/cyc-1", m_a["mol_id"], m_b["mol_id"], "A->B", arg)
    svc.add_comparison_edge("10.1000/cyc-2", m_b["mol_id"], m_c["mol_id"], "B->C", arg)
    svc.add_comparison_edge("10.1000/cyc-3", m_c["mol_id"], m_a["mol_id"], "C->A", arg)

    analysis = svc.analyze_graph(verified_only=True)
    assert analysis["is_dag"] is False
    assert len(analysis["direct_conflict_pairs"]) == 0
    assert len(analysis["transitive_cycles"]) == 1
    assert analysis["transitive_cycles"][0]["length"] == 3
    assert analysis["motif_mechanism_matrix"]["anchor_group:phosphonic_acid"]["ENERGY_LEVEL_ALIGNMENT"] == 3


def test_attach_si_pdf_and_edge_revision_delete(tmp_path: Path) -> None:
    """Support attaching SI later and revising/deleting comparison edges cleanly."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()

    main_pdf = _make_pdf(tmp_path / "main.pdf", "Main manuscript")
    si_pdf = _make_pdf(tmp_path / "si.pdf", "Synthesis procedure and 1H NMR")

    p = svc.ingest_paper(doi="10.1000/rev", main_pdf=main_pdf, title="Rev Paper")
    assert p["assets"]["si_pdf_sha256"] is None

    updated_p = svc.attach_si_pdf(doi="10.1000/rev", si_pdf=si_pdf)
    assert updated_p["assets"]["si_pdf_sha256"] is not None
    assert svc.get_paper_context("10.1000/rev")["si_page_count"] == 1

    svc.triage_paper(doi="10.1000/rev", device_arch="p-i-n", primary_category="SAM")
    m1 = svc.register_molecule(["2PACz"], "10.1000/rev", "O=P(O)(O)CCn1c2ccccc2c2ccccc21")
    m2 = svc.register_molecule(["4PACz"], "10.1000/rev", "O=P(O)(O)CCCCn1c2ccccc2c2ccccc21")
    e = svc.add_comparison_edge(
        doi="10.1000/rev",
        control_mol_id=m1["mol_id"],
        target_mol_id=m2["mol_id"],
        design_delta="Initial delta",
        arguments=[{"mechanism_tag": "ENERGY_LEVEL_ALIGNMENT", "summary": "Initial", "evidence_anchors": ["Fig. 1"]}],
    )

    # Update under strict gate (rejects bad tag, accepts valid revision)
    with pytest.raises(ValueError, match="BAD_TAG"):
        svc.update_comparison_edge(
            edge_id=e["edge_id"],
            arguments=[{"mechanism_tag": "BAD_TAG", "summary": "x", "evidence_anchors": ["Fig. 1"]}],
        )

    rev = svc.update_comparison_edge(edge_id=e["edge_id"], design_delta="Corrected delta")
    assert rev["design_delta"] == "Corrected delta"

    # Delete edge -> paper reverts to TRIAGED
    del_res = svc.delete_comparison_edge(e["edge_id"])
    assert del_res["remaining_edges"] == 0
    assert svc.query_library()["papers"][0]["triage"]["status"] == "TRIAGED"


def test_pdf_image_bbox_extraction_and_page_render(tmp_path: Path) -> None:
    """Embedded PDF images expose normalized bboxes in get_paper_context and pages render to PNG."""
    img_path = tmp_path / "fig1.png"
    Image.new("RGB", (120, 80), color=(30, 80, 200)).save(img_path)

    pdf = _make_pdf(tmp_path / "with_fig.pdf", "Fig. 1a. Embedded molecule image.", embed_image_path=img_path)
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()
    svc.ingest_paper(doi="10.1000/img-bbox", main_pdf=pdf, title="Image BBox Test")

    ctx = svc.get_paper_context("10.1000/img-bbox")
    assert len(ctx["main_image_bboxes"]) == 1
    bbox_norm = ctx["main_image_bboxes"][0]["bbox_norm"]
    assert all(0.0 <= v <= 1.0 for v in bbox_norm)

    rendered = svc.render_pdf_page(doi="10.1000/img-bbox", page=1, source="main")
    assert (tmp_path / "ws" / rendered["image_path"]).is_file()


def test_structural_delta_classification() -> None:
    """RDKit structural delta deterministically separates COUNTERION_SWAP, CONGENERIC_MODIFICATION, and SCAFFOLD_HOP."""
    swap = compute_structural_delta("[NH3+]CCc1ccccc1.[I-]", "[NH3+]CCc1ccccc1.[Br-]")
    assert swap["pair_class"] == "COUNTERION_SWAP"
    assert swap["mcs_coverage"] == 1.0
    assert swap["delta_mw"] < 0

    congeneric = compute_structural_delta(
        "O=P(O)(O)CCn1c2ccccc2c2ccccc21",
        "O=P(O)(O)CCCCn1c2ccccc2c2ccccc21",
    )
    assert congeneric["pair_class"] == "CONGENERIC_MODIFICATION"
    assert congeneric["mcs_coverage"] >= 0.55

    hop = compute_structural_delta(
        "O=P(O)(O)CCn1c2ccccc2c2ccccc21",
        "O=C(O)C(F)(F)C(F)(F)C(F)(F)C(F)(F)F",
    )
    assert hop["pair_class"] == "SCAFFOLD_HOP"


def test_structural_delta_backfilled_on_resolve_pending(tmp_path: Path) -> None:
    """When a PENDING_SMILES endpoint is resolved, structural_delta is automatically computed on its edges."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()
    pdf = _make_pdf(tmp_path / "p.pdf", "Pending structural delta test")
    svc.ingest_paper(doi="10.1000/backfill", main_pdf=pdf, title="Backfill Delta")
    svc.triage_paper(doi="10.1000/backfill", device_arch="p-i-n", primary_category="SAM")

    m1 = svc.register_molecule(["2PACz"], "10.1000/backfill", "O=P(O)(O)CCn1c2ccccc2c2ccccc21")
    m2 = svc.register_molecule(["4PACz"], "10.1000/backfill", smiles=None, si_excerpt="SI p. S2")
    edge = svc.add_comparison_edge(
        doi="10.1000/backfill",
        control_mol_id=m1["mol_id"],
        target_mol_id=m2["mol_id"],
        design_delta="Extended C2 to C4",
        arguments=[
            {
                "mechanism_tag": "ENERGY_LEVEL_ALIGNMENT",
                "summary": "Better alignment.",
                "evidence_anchors": ["Fig. 2a"],
            }
        ],
    )
    assert edge["structural_delta"] is None

    svc.resolve_pending_smiles(m2["mol_id"], "O=P(O)(O)CCCCn1c2ccccc2c2ccccc21")
    updated_edge = svc.query_library()["comparisons"][0]
    assert updated_edge["structural_delta"] is not None
    assert updated_edge["structural_delta"]["pair_class"] == "CONGENERIC_MODIFICATION"


def test_scope_aware_conflict_attribution_vs_tradeoff(tmp_path: Path) -> None:
    """Same-scope reversals trigger conflict attribution; cross-scope reversals are surfaced as trade-offs."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()

    for idx in (1, 2, 3):
        pdf = _make_pdf(tmp_path / f"s{idx}.pdf", f"Scope paper {idx}")
        svc.ingest_paper(doi=f"10.1000/scope-{idx}", main_pdf=pdf, title=f"Scope {idx}")
        svc.triage_paper(doi=f"10.1000/scope-{idx}", device_arch="p-i-n", primary_category="SAM")

    m1 = svc.register_molecule(["2PACz"], "10.1000/scope-1", "O=P(O)(O)CCn1c2ccccc2c2ccccc21")
    m2 = svc.register_molecule(["4PACz"], "10.1000/scope-1", "O=P(O)(O)CCCCn1c2ccccc2c2ccccc21")
    m3 = svc.register_molecule(
        ["Me-4PACz"], "10.1000/scope-2", "Cc1ccc2c(c1)c3cc(C)ccc3n2CCCCP(=O)(O)O"
    )

    arg_el = [{"mechanism_tag": "ENERGY_LEVEL_ALIGNMENT", "summary": "UPS", "evidence_anchors": ["Fig. 1"]}]
    arg_st = [
        {"mechanism_tag": "THERMAL_PHOTO_ANCHORING_STABILITY", "summary": "TGA", "evidence_anchors": ["Fig. 2"]}
    ]

    # Cross-scope trade-off between m1 and m2: must NOT set conflict_flag
    e_stab = svc.add_comparison_edge(
        "10.1000/scope-1", m1["mol_id"], m2["mol_id"], "Better thermal stability", arg_st, comparison_scope="STABILITY"
    )
    e_elec = svc.add_comparison_edge(
        "10.1000/scope-1",
        m2["mol_id"],
        m1["mol_id"],
        "Better hole extraction",
        arg_el,
        comparison_scope="INTERFACE_ELECTRONICS",
    )
    assert e_stab["conflict_flag"] is False
    assert e_elec["conflict_flag"] is False

    # Same-scope conflict between m2 and m3 across two contexts
    svc.add_comparison_edge(
        "10.1000/scope-2",
        m2["mol_id"],
        m3["mol_id"],
        "Wins on 1.78 eV rough ITO",
        arg_el,
        comparison_scope="OVERALL",
        context={"perovskite_bandgap_ev": 1.78, "substrate": "rough ITO"},
    )
    svc.add_comparison_edge(
        "10.1000/scope-3",
        m3["mol_id"],
        m2["mol_id"],
        "Wins on 1.55 eV smooth ITO",
        arg_el,
        comparison_scope="OVERALL",
        context={"perovskite_bandgap_ev": 1.55, "substrate": "smooth ITO"},
    )

    graph = svc.analyze_graph(verified_only=True)
    assert len(graph["tradeoff_pairs"]) == 1
    assert len(graph["direct_conflict_pairs"]) == 1
    assert len(graph["conflict_attributions"]) == 1
    diffs = graph["conflict_attributions"][0]["context_diffs"]
    assert any("bandgap_ev: 1.78 vs 1.55" in d for d in diffs)
    assert any("substrate: rough ITO vs smooth ITO" in d for d in diffs)

