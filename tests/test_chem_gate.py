"""Phase 1 RDKit chemical gate, deduplication, counterion preservation, and FK cascade tests."""

from __future__ import annotations

from pathlib import Path

import pymupdf as fitz
import pytest

from litchem.core.chem_gate import canonicalize_smiles
from litchem.services import WorkspaceService


def _make_pdf(path: Path, text: str) -> Path:
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()
    return path


def test_rdkit_deduplication(tmp_path: Path) -> None:
    """Spec acceptance #2: Two different valid SMILES of 2PACz MUST merge into one mol_id."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()

    m1 = svc.register_molecule(
        aliases=["2PACz"],
        source_doi="10.1000/dedup-1",
        smiles="O=P(O)(O)CCn1c2ccccc2c2ccccc21",
    )
    m2 = svc.register_molecule(
        aliases=["[2-(9H-carbazol-9-yl)ethyl]phosphonic acid"],
        source_doi="10.1000/dedup-2",
        smiles="c1ccc2c(c1)c1ccccc1n2CCP(=O)(O)O",
    )

    assert m1["mol_id"] == m2["mol_id"]
    assert m2["deduplicated"] is True
    assert set(m2["aliases"]) == {"2PACz", "[2-(9H-carbazol-9-yl)ethyl]phosphonic acid"}
    assert len(svc.store.load_molecules()) == 1


def test_invalid_smiles_rejected(tmp_path: Path) -> None:
    """Spec acceptance #3: Malformed SMILES raises ValueError and writes nothing to molecules.jsonl."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()

    with pytest.raises(ValueError):
        svc.register_molecule(
            aliases=["Hallucinated-SAM"],
            source_doi="10.1000/bad-smiles",
            smiles="C1(C)(C)(C)(C)(C)INVALID",
        )

    assert svc.store.load_molecules() == []


def test_counterion_preserved_no_salt_stripping() -> None:
    """Domain-specific rule: PEAI and PEABr MUST NOT be collapsed by salt stripping."""
    peai = canonicalize_smiles("NCCc1ccccc1.[I-]")
    peabr = canonicalize_smiles("NCCc1ccccc1.[Br-]")
    assert peai.inchikey != peabr.inchikey
    assert "I" in peai.molecular_formula
    assert "Br" in peabr.molecular_formula


def test_resolve_pending_merge_cascades_edge_fk(tmp_path: Path) -> None:
    """Resolving a PENDING_SMILES molecule to an existing InChIKey cascades FK rewrites in comparisons."""
    svc = WorkspaceService(tmp_path / "ws")
    svc.init_workspace()

    pdf = _make_pdf(tmp_path / "p.pdf", "Comparison between 2PACz and pending alias of Me-4PACz")
    svc.ingest_paper(doi="10.1000/cascade", main_pdf=pdf, title="Cascade Test")
    svc.triage_paper(doi="10.1000/cascade", device_arch="p-i-n", primary_category="SAM")

    ctrl = svc.register_molecule(
        aliases=["2PACz"],
        source_doi="10.1000/cascade",
        smiles="O=P(O)(O)CCn1c2ccccc2c2ccccc21",
    )
    existing_me4 = svc.register_molecule(
        aliases=["Me-4PACz"],
        source_doi="10.1000/older",
        smiles="Cc1ccc2c(c1)c3cc(C)ccc3n2CCCCP(=O)(O)O",
    )
    pending_alias = svc.register_molecule(
        aliases=["SAM-M4-Unknown"],
        source_doi="10.1000/cascade",
        smiles=None,
        si_excerpt="Synthesized according to SI p. S3.",
    )

    svc.add_comparison_edge(
        doi="10.1000/cascade",
        control_mol_id=ctrl["mol_id"],
        target_mol_id=pending_alias["mol_id"],
        design_delta="Dimethylated carbazole with C4 linker",
        arguments=[
            {
                "mechanism_tag": "CHARGE_EXTRACTION_TRANSPORT",
                "summary": "Faster hole extraction.",
                "evidence_anchors": ["Fig. 3a (TRPL)"],
            }
        ],
    )

    res = svc.resolve_pending_smiles(
        mol_id=pending_alias["mol_id"],
        smiles="O=P(O)(O)CCCCn1c2ccc(C)cc2c2cc(C)ccc21",
        reviewer_note="Confirmed identical to Me-4PACz",
    )
    assert res["merged_into"] == existing_me4["mol_id"]
    assert res["rewritten_edges"] == 1
    assert "10.1000/cascade" in res["upgraded_papers"]

    edges = svc.store.load_comparisons()
    assert edges[0].target_mol_id == existing_me4["mol_id"]
    mols = {m.mol_id: m for m in svc.store.load_molecules()}
    assert pending_alias["mol_id"] not in mols
    assert pending_alias["mol_id"] in mols[existing_me4["mol_id"]].merged_from
