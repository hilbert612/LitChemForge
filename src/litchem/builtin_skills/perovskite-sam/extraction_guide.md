# Extraction Guide — `perovskite-sam@1.0.0`

## Scope
Use this skill for papers whose primary material contribution is a **Self-Assembled Monolayer (SAM)** hole-selective contact in inverted (`p-i-n`) perovskite solar cells or tandems.

## Workflow for External Agents
1. **Triage**: Call `triage_paper` with `primary_category="SAM"` and `device_arch="p-i-n"` (or `"non-device"` for purely spectroscopic/computational studies).
2. **Register Molecules (Control & Target)**:
   - For well-known commercial/literature SAMs (e.g., `2PACz`, `Me-4PACz`, `4PACz`), supply verified SMILES to `register_molecule`.
   - For newly synthesized molecules without confirmed SMILES, **do NOT guess SMILES**. Call `register_molecule` with `smiles=None` and provide either a `crop_box` from Fig. 1 / Scheme 1 or a verbatim `si_excerpt` from the Supporting Information.
3. **Add Pairwise Comparison Edges**:
   - Record only within-paper relative comparisons (`Target >= Control`) via `add_comparison_edge`.
   - **Do NOT include PCE, Voc, Jsc, or FF numerical fields**; the schema gate rejects them.
   - Provide `design_delta` describing the structural modification between Control and Target.
   - Provide **1 or 2** mechanism arguments using strictly the controlled tags in `mechanisms.yaml`, each backed by explicit figure/table anchors (e.g., `["Fig. 2b (UPS)", "Fig. 2d (DFT)"]`).
   - Optionally attach a `recipe` object capturing substrate, solvent, concentration, deposition, annealing, washing, and any Control-vs-Target processing differences.
4. **Domain Structure Annotation**:
   - Verified molecules are auto-tagged via `smarts_rules.yaml`. Refine `terminal_group`, `linker`, or `anchor_group` via `annotate_domain_structure` when novel scaffolds fall outside built-in SMARTS patterns.
