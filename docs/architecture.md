# LitChemForge Architecture & Scientific Design Rationale

## 1. Separation of Intelligence and Determinism

LitChemForge separates **semantic literature comprehension** (delegated to external LLM agents via MCP/CLI) from **deterministic chemical & logical enforcement** (executed locally in Python):

- **External Agent Layer**: Reads sliced PDF text/captions, triages device architecture and material class, proposes within-paper mechanistic arguments with figure anchors, and supplies candidate SMILES.
- **Deterministic Local Kernel (`src/litchem/`)**: Enforces strict Pydantic v2 schemas (`extra="forbid"`), RDKit valence/syntax gates, `InChIKey` deduplication, controlled vocabulary validation, SHA256 asset lineage, and reproducible Parquet/CSV exports.

Both the Typer CLI (`litchem`) and FastMCP server (`litchem mcp`) call the exact same `WorkspaceService`, ensuring zero behavioral drift between human and agent workflows.

---

## 2. Why Counterions Are Preserved by Default (No Blind Salt Stripping)

In pharmaceutical cheminformatics, standardization pipelines routinely apply `rdMolStandardize.LargestFragmentChooser` to strip counterions (e.g., collapsing HCl salts to their parent free base).

In **perovskite and energy materials research**, this heuristic is scientifically harmful:
- Halide counterions in ammonium passivators (`PEAI` vs. `PEABr` vs. `PEACl`) directly modify halide vacancy healing, 2D capping dimensionality, and band alignment.
- Ionic liquid additives (`[BMIM][BF4]` vs. `[BMIM][PF6]`) exhibit fundamentally different defect-coordination chemistry driven by the anion.

Therefore, `litchem.core.chem_gate` validates and canonicalizes the **intact chemical species** without stripping fragments. Two salts with different counterions always receive distinct `InChIKey` identifiers.

---

## 3. Dual-Track Molecule Curation & Cascading Foreign-Key Merge

Novel molecules synthesized in recent papers frequently lack PubChem entries. Allowing an LLM to guess SMILES introduces silent structural hallucinations.

LitChemForge enforces a dual-track state machine:
1. **Verified Track**: Known SMILES pass `RDKit.Chem.MolFromSmiles` → Canonical SMILES + `InChIKey` → deduplicate & merge `aliases` → auto-run active Skill SMARTS tagging.
2. **Pending Track (`PENDING_SMILES`)**: When `smiles=None`, the caller MUST supply either a PDF `crop_box` (supporting normalized `[0, 1]` ratios or PDF points), an existing `crop_image_path`, or a non-empty `si_excerpt`.
3. **Cascading Merge on Resolution**: When `resolve_pending_smiles(mol_id, smiles)` computes an `InChIKey` that already exists in `molecules.jsonl` (e.g., `MOL-00012`), the service:
   - Merges `aliases` and non-conflicting `domain_annotations` into `MOL-00012`.
   - Appends the retired ID to `merged_from` for full provenance.
   - Atomically rewrites all `control_mol_id` / `target_mol_id` references in `comparisons.jsonl` to `MOL-00012` (blocking self-loops and recomputing conflict flags).
   - Automatically upgrades any linked `EXTRACTED` paper to `VERIFIED` once zero referenced molecules remain `PENDING_SMILES`.

---

## 4. Deterministic Structural Delta & Scope-Aware Conflict Attribution

Whenever both endpoints of a `ComparisonEdge` are `VERIFIED` (at creation time or upon `resolve_pending_smiles`), `litchem.core.chem_gate.compute_structural_delta` deterministically annotates the chemical transformation:
- **`COUNTERION_SWAP`**: Identical largest organic core `InChIKey` with distinct intact multi-component salt `InChIKey` (e.g., `PEAI` vs. `PEABr`).
- **`CONGENERIC_MODIFICATION`**: Shared-scaffold modification (`Morgan Tanimoto >= 0.40` or `MCS coverage >= 0.55`).
- **`SCAFFOLD_HOP`**: Structurally distant core replacement.

Edges also carry an optional controlled `comparison_scope` (`OVERALL`, `INTERFACE_ELECTRONICS`, `FILM_MORPHOLOGY`, `STABILITY`). Reversals within the same scope set `conflict_flag=True` and trigger automatic **Conflict Attribution** (side-by-side diffs of bandgap, substrate, solvent, annealing, and mechanism tags in `analyze_graph`), while cross-scope reversals are preserved as non-conflicting **`tradeoff_pairs`**.

---

## 5. Git-Friendly JSONL + Auto-Rebuilt SQLite Index

| Path | Git-Tracked | Role |
| :--- | :--- | :--- |
| `db/*.jsonl` | Yes | Canonical source of truth (sorted keys, sorted by primary key, atomic replace). |
| `skills/<name>/` | Yes | Versioned Domain Skill contracts, vocabularies, and SMARTS rules. |
| `db/index.sqlite` | No (`.gitignore`) | Ephemeral query index rebuilt automatically whenever JSONL mtime/size changes. |
| `raw_vault/<hash>/` | No (`.gitignore`) | Read-only `main.pdf`, `si.pdf`, `parsed_text.json`, and cropped figure PNGs. |
| `exports/` | No (`.gitignore`) | Clean Parquet / CSV / JSONL / Markdown snapshots (`verified_only=True` by default). |
