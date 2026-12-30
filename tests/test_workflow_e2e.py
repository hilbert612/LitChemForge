"""Phase 3 end-to-end SAM pipeline & demo workspace verification tests."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pymupdf

from litchem.demo import seed_demo_workspace
from litchem.services import WorkspaceService


def _make_pdf(path: Path, text: str) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()
    return path


def test_full_sam_e2e_pipeline(tmp_path: Path) -> None:
    """Spec Phase 3 acceptance: init -> ingest (main+SI) -> triage -> register (1 verified, 1 pending)
    -> add edge (with recipe) -> export(verified_only=True) excludes pending
    -> resolve_pending_smiles -> export(verified_only=True) includes verified edge with zero PCE columns.
    """
    ws = tmp_path / "sam-ws"
    svc = WorkspaceService(ws)
    svc.init_workspace()

    main_pdf = _make_pdf(tmp_path / "main.pdf", "Fig. 1a. Chemical structures of Me-4PACz and F-BzPACz.")
    si_pdf = _make_pdf(tmp_path / "si.pdf", "Synthesis of F-BzPACz: pale-yellow solid (yield 78%).")

    paper = svc.ingest_paper(
        doi="10.5555/litchem-e2e-sam-01",
        main_pdf=main_pdf,
        si_pdf=si_pdf,
        title="Asymmetric Fluorinated Benzocarbazole SAM",
        year=2024,
    )
    assert paper["triage"]["status"] == "INGESTED"
    assert paper["assets"]["si_pdf_sha256"] is not None

    triaged = svc.triage_paper(
        doi="10.5555/litchem-e2e-sam-01",
        device_arch="p-i-n",
        primary_category="SAM",
        secondary_tags=["Passivation"],
    )
    assert triaged["triage"]["routed_skill"] == "perovskite-sam@1.0.0"

    ctrl = svc.register_molecule(
        aliases=["Me-4PACz"],
        source_doi="10.5555/litchem-e2e-sam-01",
        smiles="Cc1ccc2c(c1)c3cc(C)ccc3n2CCCCP(=O)(O)O",
    )
    pending = svc.register_molecule(
        aliases=["F-BzPACz"],
        source_doi="10.5555/litchem-e2e-sam-01",
        smiles=None,
        crop_box={"page": 1, "bbox": [0.05, 0.05, 0.9, 0.3], "source": "main"},
        si_excerpt="Synthesis of F-BzPACz: pale-yellow solid (yield 78%).",
    )
    assert pending["smiles_status"] == "PENDING_SMILES"
    assert (ws / pending["pending_evidence"]["crop_image_path"]).is_file()

    svc.add_comparison_edge(
        doi="10.5555/litchem-e2e-sam-01",
        control_mol_id=ctrl["mol_id"],
        target_mol_id=pending["mol_id"],
        design_delta="Fluorinated benzocarbazole terminal replacing dimethyl-carbazole",
        arguments=[
            {
                "mechanism_tag": "ENERGY_LEVEL_ALIGNMENT",
                "summary": "Deepened ITO work function.",
                "evidence_anchors": ["Fig. 2b (UPS)"],
            }
        ],
        context={"perovskite_bandgap_ev": 1.55, "deposition_method": "spin-coating"},
        recipe={
            "substrate": "ITO",
            "solvent": "EtOH:DMF (4:1)",
            "concentration_mg_ml": "0.5 mg/mL",
            "control_vs_target_diff": "Added DMF cosolvent for target solubility.",
        },
    )

    # Export before resolution: pending molecule and its edge MUST be excluded
    exp_before = svc.export_dataset(fmt="parquet", verified_only=True)
    assert exp_before["molecule_count"] == 1
    assert exp_before["edge_count"] == 0

    # Resolve pending molecule -> paper upgrades to VERIFIED
    resolved = svc.resolve_pending_smiles(
        mol_id=pending["mol_id"],
        smiles="O=P(O)(O)CCCCn1c2ccc(F)cc2c2ccc3ccccc3c21",
    )
    assert resolved["molecule"]["smiles_status"] == "VERIFIED"
    assert "10.5555/litchem-e2e-sam-01" in resolved["upgraded_papers"]

    # Export after resolution: Parquet + CSV contain clean verified edge and zero PCE columns
    exp_parquet = svc.export_dataset(fmt="parquet", verified_only=True)
    assert exp_parquet["molecule_count"] == 2
    assert exp_parquet["edge_count"] == 1

    df_edges = pd.read_parquet(ws / "exports" / "comparisons.parquet")
    assert len(df_edges) == 1
    forbidden_cols = {"pce", "voc", "jsc", "ff"}
    assert forbidden_cols.isdisjoint({c.lower() for c in df_edges.columns})

    exp_csv = svc.export_dataset(fmt="csv", verified_only=True)
    assert (ws / "exports" / "comparisons.csv").is_file()
    assert exp_csv["edge_count"] == 1


def test_demo_workspace_seeding(tmp_path: Path) -> None:
    """Verify `litchem demo` seeds SAM + Passivator papers, 1 pending molecule, 1 conflict pair, and COUNTERION_SWAP."""
    demo_dir = tmp_path / "demo-ws"
    summary = seed_demo_workspace(demo_dir)
    assert summary["papers"] == 5
    assert summary["edges"] == 5

    svc = WorkspaceService(demo_dir)
    data = svc.query_library()
    pending = [m for m in data["molecules"] if m["smiles_status"] == "PENDING_SMILES"]
    conflicts = [e for e in data["comparisons"] if e["conflict_flag"] is True]
    assert len(pending) == 1
    assert len(conflicts) == 2

    graph = svc.analyze_graph(verified_only=False)
    assert graph["pair_class_counts"]["COUNTERION_SWAP"] == 1
    assert len(graph["conflict_attributions"]) == 1
    assert any("bandgap_ev" in d for d in graph["conflict_attributions"][0]["context_diffs"])
