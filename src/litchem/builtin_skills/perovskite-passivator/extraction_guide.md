# Extraction Guide — `perovskite-passivator@1.0.0`

## Scope
Use this skill for papers whose primary material contribution is an interfacial or grain-boundary **Passivation** agent (ammonium halide salts, zwitterions, Lewis bases) in `p-i-n` or `n-i-p` perovskite solar cells.

## Key Domain Rule: Preserve Counterions in SMILES
Always include the full salt representation when recording ionic passivators (for example, `[NH3+]CCc1ccccc1.[I-]` for `PEAI` and `[NH3+]CCc1ccccc1.[Br-]` for `PEABr`). LitChemForge does NOT strip salts, because halide counterions govern 2D capping phase formation and defect energetics.

## Workflow
1. Call `triage_paper` with `primary_category="Passivation"`.
2. Register Control and Target molecules via `register_molecule` (or queue novel compounds as `PENDING_SMILES` with `crop_box` / `si_excerpt`).
3. Record within-paper `Target >= Control` comparisons via `add_comparison_edge` using strictly the 5 controlled tags in `mechanisms.yaml`, backed by explicit figure/table anchors and zero efficiency numerical fields.
