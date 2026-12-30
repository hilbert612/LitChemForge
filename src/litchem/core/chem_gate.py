"""Deterministic RDKit chemical validation, deduplication, SVG rendering, SMARTS, and structural deltas.

Design Note (Domain-Specific Preservation of Counterions/Salts):
    Unlike drug-discovery pipelines that routinely strip salts via LargestFragmentChooser,
    LitChemForge intentionally preserves full multi-component species by default.
    In perovskite and energy-materials chemistry (e.g., PEAI vs. PEABr passivators or
    ionic additives), counterions directly govern interface energetics and defect passivation.
    Therefore, `chem_gate` performs strict RDKit valence/syntax validation, canonicalization,
    and InChIKey computation on the intact chemical entity.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from rdkit import Chem, DataStructs, RDLogger
from rdkit.Chem import Descriptors, rdFingerprintGenerator, rdFMCS, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D

# Silence RDKit C++ stderr noise so CLI/MCP JSON streams remain clean.
RDLogger.DisableLog("rdApp.*")

_MORGAN_GEN = rdFingerprintGenerator.GetMorganGenerator(radius=2, fpSize=2048)


@dataclass(frozen=True)
class ChemIdentity:
    canonical_smiles: str
    inchikey: str
    molecular_formula: str
    molecular_weight: float


def parse_mol_strict(smiles: str) -> Chem.Mol:
    """Parse SMILES strictly via RDKit, raising ValueError on any syntax or valence failure."""
    if not isinstance(smiles, str) or not smiles.strip():
        raise ValueError("SMILES string must be non-empty.")
    cleaned = smiles.strip()
    mol = Chem.MolFromSmiles(cleaned)
    if mol is None:
        raise ValueError(f"Invalid SMILES rejected by RDKit valence/syntax gate: {cleaned!r}")
    return mol


def canonicalize_smiles(smiles: str) -> ChemIdentity:
    """Validate and canonicalize SMILES without stripping counterions."""
    mol = parse_mol_strict(smiles)
    canonical = Chem.MolToSmiles(mol, canonical=True, isomericSmiles=True)
    inchikey = Chem.MolToInchiKey(mol)
    if not inchikey:
        raise ValueError(f"RDKit failed to compute InChIKey for SMILES: {canonical!r}")
    formula = rdMolDescriptors.CalcMolFormula(mol)
    mw = round(float(Descriptors.MolWt(mol)), 2)
    return ChemIdentity(
        canonical_smiles=canonical,
        inchikey=inchikey,
        molecular_formula=formula,
        molecular_weight=mw,
    )


def render_svg(smiles: str, width: int = 340, height: int = 210) -> str:
    """Render a clean 2D SVG depiction of a validated SMILES string."""
    mol = parse_mol_strict(smiles)
    rdMolDraw2D.PrepareMolForDrawing(mol)
    drawer = rdMolDraw2D.MolDraw2DSVG(width, height)
    opts = drawer.drawOptions()
    opts.clearBackground = True
    drawer.DrawMolecule(mol)
    drawer.FinishDrawing()
    return drawer.GetDrawingText()


def _largest_fragment(mol: Chem.Mol) -> tuple[Chem.Mol, int]:
    frags = Chem.GetMolFrags(mol, asMols=True, sanitizeFrags=True)
    largest = max(frags, key=lambda m: (m.GetNumHeavyAtoms(), Descriptors.MolWt(m)))
    return largest, len(frags)


def compute_structural_delta(control_smiles: str, target_smiles: str) -> dict[str, Any]:
    """Deterministically characterize the chemical transformation from Control to Target.

    Classifies pairs into:
    - `COUNTERION_SWAP`: Both share an identical largest organic core (InChIKey) while differing
      in their intact multi-component salt representation (e.g., PEAI vs. PEABr).
    - `CONGENERIC_MODIFICATION`: Systematic modification on a shared scaffold
      (Morgan Tanimoto >= 0.40 or MCS heavy-atom coverage >= 0.55).
    - `SCAFFOLD_HOP`: Structurally distant replacement across distinct molecular cores.
    """
    ctrl = parse_mol_strict(control_smiles)
    tgt = parse_mol_strict(target_smiles)

    fp_c = _MORGAN_GEN.GetFingerprint(ctrl)
    fp_t = _MORGAN_GEN.GetFingerprint(tgt)
    tanimoto = round(float(DataStructs.TanimotoSimilarity(fp_c, fp_t)), 4)

    ctrl_core, ctrl_nfrags = _largest_fragment(ctrl)
    tgt_core, tgt_nfrags = _largest_fragment(tgt)

    mcs = rdFMCS.FindMCS(
        [ctrl_core, tgt_core],
        timeout=2,
        ringMatchesRingOnly=True,
        completeRingsOnly=True,
    )
    max_heavy = max(ctrl_core.GetNumHeavyAtoms(), tgt_core.GetNumHeavyAtoms(), 1)
    mcs_coverage = round(float(mcs.numAtoms) / max_heavy, 4)
    mcs_smarts = mcs.smartsString if mcs.numAtoms > 0 else None

    is_counterion_swap = (
        (ctrl_nfrags > 1 or tgt_nfrags > 1)
        and Chem.MolToInchiKey(ctrl) != Chem.MolToInchiKey(tgt)
        and Chem.MolToInchiKey(ctrl_core) == Chem.MolToInchiKey(tgt_core)
    )
    if is_counterion_swap:
        pair_class = "COUNTERION_SWAP"
    elif tanimoto >= 0.40 or mcs_coverage >= 0.55:
        pair_class = "CONGENERIC_MODIFICATION"
    else:
        pair_class = "SCAFFOLD_HOP"

    delta_mw = round(float(Descriptors.MolWt(tgt) - Descriptors.MolWt(ctrl)), 2)
    delta_tpsa = round(float(Descriptors.TPSA(tgt) - Descriptors.TPSA(ctrl)), 2)
    delta_clogp = round(float(Descriptors.MolLogP(tgt) - Descriptors.MolLogP(ctrl)), 2)

    return {
        "pair_class": pair_class,
        "tanimoto_similarity": tanimoto,
        "mcs_coverage": mcs_coverage,
        "mcs_smarts": mcs_smarts,
        "delta_mw": delta_mw,
        "delta_tpsa": delta_tpsa,
        "delta_clogp": delta_clogp,
    }


def match_smarts_rules(smiles: str, rules_spec: dict[str, Any]) -> dict[str, Any]:
    """Run declarative SMARTS rules from a Domain Skill to auto-tag secondary structure fields."""
    mol = parse_mol_strict(smiles)
    fields_spec: dict[str, list[dict[str, str]]] = rules_spec.get("fields", {})
    required_fields: list[str] = rules_spec.get("required_for_verified", [])

    annotations: dict[str, Any] = {}
    matched_fields: set[str] = set()

    for field_name, candidates in fields_spec.items():
        matched_label = None
        for entry in candidates:
            pattern_str = entry.get("smarts", "")
            label = entry.get("label", "")
            if not pattern_str or not label:
                continue
            patt = Chem.MolFromSmarts(pattern_str)
            if patt is None:
                raise ValueError(
                    f"Invalid SMARTS pattern in skill rule {field_name}/{label}: {pattern_str!r}"
                )
            if mol.HasSubstructMatch(patt):
                matched_label = label
                matched_fields.add(field_name)
                break
        if matched_label is not None:
            annotations[field_name] = matched_label

    if required_fields:
        smarts_verified = all(f in matched_fields for f in required_fields)
    else:
        smarts_verified = bool(matched_fields)

    annotations["smarts_verified"] = smarts_verified
    return annotations
