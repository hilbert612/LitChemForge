"""Self-contained demo workspace seeder for `litchem demo`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pymupdf

from litchem.services import WorkspaceService


def _create_synthetic_pdf(path: Path, title: str, body: str, draw_box: bool = False) -> Path:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 60), title, fontsize=14)
    page.insert_textbox(pymupdf.Rect(50, 90, 545, 360), body, fontsize=10.5)
    if draw_box:
        # Draw a clean schematic placeholder region in Fig. 1a so crop_box produces a readable PNG
        rect = pymupdf.Rect(60, 380, 520, 560)
        page.draw_rect(rect, color=(0.11, 0.31, 0.85), width=1.5)
        page.insert_text((80, 415), "Fig. 1a — Novel SAM Candidate: F-BzPACz", fontsize=12)
        page.insert_text(
            (80, 445),
            "Terminal: 9-fluoro-7H-benzo[c]carbazole  |  Linker: C4 butyl  |  Anchor: -PO3H2",
            fontsize=10,
        )
        page.insert_text(
            (80, 475),
            "Candidate SMILES (verify via RDKit gate):",
            fontsize=10,
        )
        page.insert_text(
            (80, 498),
            "O=P(O)(O)CCCCn1c2ccc(F)cc2c2ccc3ccccc3c21",
            fontsize=10,
        )
    doc.save(str(path))
    doc.close()
    return path


def seed_demo_workspace(workspace_root: Path | str) -> dict[str, Any]:
    """Create a realistic perovskite-SAM demo workspace with 4 papers, 1 PENDING_SMILES, and 1 conflict pair."""
    root = Path(workspace_root).resolve()
    svc = WorkspaceService(root)
    svc.init_workspace(overwrite_skills=True)

    fixtures = root / "_demo_pdfs"
    fixtures.mkdir(parents=True, exist_ok=True)

    p1_main = _create_synthetic_pdf(
        fixtures / "paper1_main.pdf",
        "Asymmetric Fluorinated Benzocarbazole SAM for Buried Interface Dipole Control",
        (
            "Fig. 1a. Chemical structures of Me-4PACz (control) and F-BzPACz (target).\n\n"
            "Fig. 2b. UPS spectra showing deepened ITO work function with F-BzPACz.\n\n"
            "Fig. 1e. DLS measurements indicating suppressed micelle aggregation in ethanol."
        ),
        draw_box=True,
    )
    p1_si = _create_synthetic_pdf(
        fixtures / "paper1_si.pdf",
        "Supporting Information — Synthesis of F-BzPACz",
        (
            "General Procedure (Synthesis, p. S4): (4-(9-fluoro-7H-benzo[c]carbazol-7-yl)butyl)"
            "phosphonic acid (F-BzPACz) was isolated as a pale-yellow solid (yield 78%). "
            "1H NMR (400 MHz, DMSO-d6) confirmed the butyl phosphonic acid anchor."
        ),
    )
    p2_main = _create_synthetic_pdf(
        fixtures / "paper2_main.pdf",
        "Methyl-Substituted Carbazole Phosphonic Acid SAM for Fast Hole Extraction",
        "Fig. 3c. TRPL decay curves comparing 2PACz and Me-4PACz on 1.68 eV perovskite.",
    )
    p3_main = _create_synthetic_pdf(
        fixtures / "paper3_main.pdf",
        "Buried Interface Coverage Comparison of 4PADCB vs. Me-4PACz on Rough ITO",
        "Fig. 2a. Contact angle and buried-interface SEM of 4PADCB vs. Me-4PACz (1.78 eV).",
    )
    p4_main = _create_synthetic_pdf(
        fixtures / "paper4_main.pdf",
        "Baseline Study of Me-4PACz vs. 4PADCB on Smooth ITO (1.55 eV)",
        "Fig. 3b. TRPL comparison showing Me-4PACz outperforming 4PADCB on smooth 1.55 eV films.",
    )
    p5_main = _create_synthetic_pdf(
        fixtures / "paper5_main.pdf",
        "Halide Counterion Effects in Phenethylammonium Passivation (PEAI vs. PEABr)",
        "Fig. 2c. GIWAXS patterns comparing PEAI and PEABr 2D capping phases on 1.68 eV perovskite.",
    )

    # 1. Ingest & triage 4 papers
    svc.ingest_paper(
        doi="10.5555/litchem-demo-sam-01",
        main_pdf=p1_main,
        si_pdf=p1_si,
        title="Asymmetric Fluorinated Benzocarbazole SAM for Buried Interface Dipole Control",
        year=2024,
    )
    svc.triage_paper(
        doi="10.5555/litchem-demo-sam-01",
        device_arch="p-i-n",
        primary_category="SAM",
        secondary_tags=["Passivation"],
    )

    svc.ingest_paper(
        doi="10.5555/litchem-demo-sam-02",
        main_pdf=p2_main,
        title="Methyl-Substituted Carbazole Phosphonic Acid SAM for Fast Hole Extraction",
        year=2024,
    )
    svc.triage_paper(doi="10.5555/litchem-demo-sam-02", device_arch="p-i-n", primary_category="SAM")

    svc.ingest_paper(
        doi="10.5555/litchem-demo-sam-03",
        main_pdf=p3_main,
        title="Buried Interface Coverage Comparison of 4PADCB vs. Me-4PACz on Rough ITO",
        year=2025,
    )
    svc.triage_paper(doi="10.5555/litchem-demo-sam-03", device_arch="p-i-n", primary_category="SAM")

    svc.ingest_paper(
        doi="10.5555/litchem-demo-sam-04",
        main_pdf=p4_main,
        title="Baseline Study of Me-4PACz vs. 4PADCB on Smooth ITO (1.55 eV)",
        year=2025,
    )
    svc.triage_paper(doi="10.5555/litchem-demo-sam-04", device_arch="p-i-n", primary_category="SAM")

    svc.ingest_paper(
        doi="10.5555/litchem-demo-pass-01",
        main_pdf=p5_main,
        title="Halide Counterion Effects in Phenethylammonium Passivation (PEAI vs. PEABr)",
        year=2024,
    )
    svc.triage_paper(
        doi="10.5555/litchem-demo-pass-01", device_arch="n-i-p", primary_category="Passivation"
    )

    # 2. Register molecules (3 verified + 1 PENDING_SMILES with cropped Fig. 1a)
    m_2pacz = svc.register_molecule(
        aliases=["2PACz"],
        source_doi="10.5555/litchem-demo-sam-02",
        smiles="O=P(O)(O)CCn1c2ccccc2c2ccccc21",
    )
    m_me4pacz = svc.register_molecule(
        aliases=["Me-4PACz"],
        source_doi="10.5555/litchem-demo-sam-02",
        smiles="Cc1ccc2c(c1)c3cc(C)ccc3n2CCCCP(=O)(O)O",
    )
    m_4padcb = svc.register_molecule(
        aliases=["4PADCB"],
        source_doi="10.5555/litchem-demo-sam-03",
        smiles="O=P(O)(O)CCCCn1c2ccc3ccccc3c2c2c1ccc1ccccc21",
    )
    m_fbzpacz = svc.register_molecule(
        aliases=["F-BzPACz"],
        source_doi="10.5555/litchem-demo-sam-01",
        smiles=None,
        crop_box={"page": 1, "bbox": [0.08, 0.44, 0.90, 0.68], "source": "main"},
        si_excerpt="(4-(9-fluoro-7H-benzo[c]carbazol-7-yl)butyl)phosphonic acid (F-BzPACz) was isolated as a pale-yellow solid (yield 78%).",
    )
    m_peai = svc.register_molecule(
        aliases=["PEAI"],
        source_doi="10.5555/litchem-demo-pass-01",
        smiles="[NH3+]CCc1ccccc1.[I-]",
    )
    m_peabr = svc.register_molecule(
        aliases=["PEABr"],
        source_doi="10.5555/litchem-demo-pass-01",
        smiles="[NH3+]CCc1ccccc1.[Br-]",
    )

    # 3. Add pairwise comparison edges (including 1 intentional cross-paper conflict)
    svc.add_comparison_edge(
        doi="10.5555/litchem-demo-sam-01",
        control_mol_id=m_me4pacz["mol_id"],
        target_mol_id=m_fbzpacz["mol_id"],
        design_delta="Extended dimethyl-carbazole terminal into asymmetric fluorinated benzocarbazole.",
        arguments=[
            {
                "mechanism_tag": "ENERGY_LEVEL_ALIGNMENT",
                "summary": "Fluorine substitution deepens ITO work function and lowers hole extraction barrier.",
                "evidence_anchors": ["Fig. 2b (UPS)", "Fig. 2d (DFT Dipole)"],
            },
            {
                "mechanism_tag": "ANTI_AGGREGATION_PACKING",
                "summary": "Asymmetric benzocarbazole suppresses ethanol micelle aggregation for uniform coverage.",
                "evidence_anchors": ["Fig. 1e (DLS)", "Fig. 3a (KPFM)"],
            },
        ],
        context={"perovskite_bandgap_ev": 1.55, "deposition_method": "spin-coating"},
        recipe={
            "substrate": "ITO (15 ohm/sq)",
            "solvent": "EtOH:DMF (4:1 v/v)",
            "concentration_mg_ml": "0.5 mg/mL",
            "deposition": "Spin-coating 3000 rpm, 30 s",
            "annealing": "100 C, 10 min (N2)",
            "washing_step": "Dynamic EtOH rinse x1",
            "control_vs_target_diff": "Target uses EtOH:DMF (4:1) due to lower solubility in pure EtOH; other steps match Control.",
        },
    )
    svc.add_comparison_edge(
        doi="10.5555/litchem-demo-sam-02",
        control_mol_id=m_2pacz["mol_id"],
        target_mol_id=m_me4pacz["mol_id"],
        design_delta="Introduced 3,6-dimethyl substituents on carbazole and extended ethyl linker to butyl.",
        arguments=[
            {
                "mechanism_tag": "CHARGE_EXTRACTION_TRANSPORT",
                "summary": "Faster interfacial hole extraction and suppressed non-radiative recombination.",
                "evidence_anchors": ["Fig. 3c (TRPL)", "Fig. 3d (PLQY)"],
            }
        ],
        context={"perovskite_bandgap_ev": 1.68, "deposition_method": "spin-coating"},
    )
    svc.add_comparison_edge(
        doi="10.5555/litchem-demo-sam-03",
        control_mol_id=m_me4pacz["mol_id"],
        target_mol_id=m_4padcb["mol_id"],
        design_delta="Replaced dimethyl-carbazole with dibenzocarbazole terminal on rough ITO.",
        arguments=[
            {
                "mechanism_tag": "WETTABILITY_FILM_QUALITY",
                "summary": "Improved precursor wettability reduces buried voids on rough ITO.",
                "evidence_anchors": ["Fig. 2a (Contact Angle)", "Fig. 2e (Buried SEM)"],
            }
        ],
        context={"perovskite_bandgap_ev": 1.78, "deposition_method": "spin-coating", "substrate": "rough ITO"},
        recipe={
            "substrate": "Rough ITO",
            "solvent": "EtOH",
            "concentration_mg_ml": "0.5 mg/mL",
            "deposition": "Spin-coating 4000 rpm, 30 s",
            "annealing": "100 C, 10 min",
            "control_vs_target_diff": "Same deposition recipe; direction conflicts with 1.55 eV smooth-ITO study.",
        },
    )
    svc.add_comparison_edge(
        doi="10.5555/litchem-demo-sam-04",
        control_mol_id=m_4padcb["mol_id"],
        target_mol_id=m_me4pacz["mol_id"],
        design_delta="Smaller dimethyl-carbazole headgroup packs more densely on smooth ITO.",
        arguments=[
            {
                "mechanism_tag": "CHARGE_EXTRACTION_TRANSPORT",
                "summary": "Faster hole extraction on smooth 1.55 eV perovskite films.",
                "evidence_anchors": ["Fig. 3b (TRPL)"],
            }
        ],
        context={"perovskite_bandgap_ev": 1.55, "deposition_method": "spin-coating", "substrate": "smooth ITO"},
    )
    svc.add_comparison_edge(
        doi="10.5555/litchem-demo-pass-01",
        control_mol_id=m_peai["mol_id"],
        target_mol_id=m_peabr["mol_id"],
        comparison_scope="FILM_MORPHOLOGY",
        design_delta="Swapped iodide counterion for bromide to form a more uniform 2D capping phase.",
        arguments=[
            {
                "mechanism_tag": "LOW_DIMENSIONAL_2D_CAPPING",
                "summary": "Bromide counterion produces a uniform wide-bandgap 2D capping layer.",
                "evidence_anchors": ["Fig. 2c (GIWAXS)"],
            }
        ],
        context={"perovskite_bandgap_ev": 1.68, "deposition_method": "spin-coating"},
    )

    return {
        "workspace": str(root),
        "papers": 5,
        "molecules": 6,
        "pending_mol_id": m_fbzpacz["mol_id"],
        "edges": 5,
        "hint_valid_smiles_for_pending": "O=P(O)(O)CCCCn1c2ccc(F)cc2c2ccc3ccccc3c21",
    }
