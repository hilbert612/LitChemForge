# LitChemForge

[![CI](https://github.com/hilbert612/LitChemForge/actions/workflows/ci.yml/badge.svg)](https://github.com/hilbert612/LitChemForge/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![MCP](https://img.shields.io/badge/MCP-FastMCP-0F766E.svg)](src/litchem/mcp_server.py)
[![RDKit](https://img.shields.io/badge/Cheminformatics-RDKit-1D4ED8.svg)](src/litchem/core/chem_gate.py)

[English](README.md) | [简体中文](README_CN.md) | [Project Page & Interactive Sandbox](https://hilbert612.github.io/LitChemForge/)

**LitChemForge** is a local-first, deterministic chemical curation engine and pairwise literature evidence graph for perovskite and energy materials research.

External LLM agents (Claude Desktop, Claude Code, Cursor, Codex, etc.) perform semantic reading, triage, and extraction through a unified **MCP Server / CLI**, while the local deterministic kernel enforces RDKit chemical validity, `InChIKey` deduplication, controlled mechanism vocabularies, SHA256 asset lineage, and Git-friendly persistence.

---

## Scientific Design Principles

1. **Within-Paper Partial-Order Comparisons (`Target >= Control`)**  
   Absolute device performance metrics (`PCE`, `Voc`, `Jsc`, `FF`) vary significantly across laboratories due to substrate roughness, glovebox atmosphere, precursor aging, and measurement protocols. To prevent cross-laboratory noise from contaminating downstream modeling, `ComparisonEdge` intentionally forbids efficiency fields (`extra="forbid"`) and records only within-paper relative partial-order relations backed by 1–2 controlled mechanistic arguments and explicit figure/table anchors.
2. **Anti-Hallucination Chemical Gate (`RDKit` + `PENDING_SMILES`)**  
   Every `VERIFIED` molecule must pass strict RDKit valence/syntax validation, canonicalization, and `InChIKey` deduplication. Novel molecules without confirmed SMILES cannot be guessed; they are queued as `PENDING_SMILES` with an auto-cropped figure region or SI synthesis excerpt for human or multimodal review.
3. **Domain-Specific Preservation of Counterions (No Blind Salt Stripping)**  
   Unlike drug-discovery pipelines that routinely strip salts via `LargestFragmentChooser`, LitChemForge **preserves intact multi-component species by default**. In perovskite and energy-materials chemistry (e.g., `PEAI` vs. `PEABr` passivators or ionic additives), counterions directly govern interface energetics and defect passivation. See [docs/architecture.md](docs/architecture.md) for details.
4. **Scope-Aware Conflict Attribution, Trade-offs & RDKit Structural Deltas**  
   Every verified comparison edge automatically computes deterministic RDKit transformation metadata (`COUNTERION_SWAP`, `CONGENERIC_MODIFICATION`, or `SCAFFOLD_HOP`, plus Morgan Tanimoto, MCS coverage, and $\Delta\text{MW}/\Delta\text{TPSA}/\Delta\text{cLogP}$). Optional `comparison_scope` (`OVERALL`, `INTERFACE_ELECTRONICS`, `FILM_MORPHOLOGY`, `STABILITY`) distinguishes true same-scope contradictions (with automatic context/recipe diff attribution) from cross-scope physical trade-offs. When a `PENDING_SMILES` entry resolves to an existing `InChIKey`, aliases merge and all `ComparisonEdge` foreign keys cascade-rewrite deterministically.
5. **Pluggable Domain Skills (Zero Core Changes)**  
   Material-specific structural breakdowns (e.g., SAM `Terminal / Linker / Anchor`, or Passivator `Functional Group / Counterion / Scaffold`), SMARTS auto-tagging rules, and controlled mechanism vocabularies live in standalone `skills/<skill_name>/` packages. Ships with two built-in skills: **`perovskite-sam@1.0.0`** and **`perovskite-passivator@1.0.0`**.

---

## Architecture

```mermaid
flowchart LR
    A["External LLM Agents<br/>(Claude / Cursor / Codex)"] --> B["Unified MCP Server &amp; CLI<br/>(8 Atomic Tools + Read-Only Resources)"]
    B --> C["Deterministic Core<br/>(Pydantic Gates · RDKit · PyMuPDF)"]
    C --> D["Git-Tracked JSONL<br/>(db/*.jsonl)"]
    C --> E["Local Read-Only Vault<br/>(raw_vault/ · .gitignore)"]
    D --> F["Auto-Rebuilt SQLite Index<br/>(db/index.sqlite)"]
    D --> G["3-View Companion Canvas<br/>(FastAPI + watchfiles SSE)"]
    S["Pluggable Domain Skills<br/>(perovskite-sam@1.0.0)"] -.-> C
```

---

## Quick Start

### 1. Install with `uv`

```bash
git clone https://github.com/hilbert612/LitChemForge.git
cd LitChemForge
uv sync --extra dev
```

### 2. Try the 10-Second Interactive Demo

No PDFs or LLM API keys required. Seed a self-contained perovskite-SAM workspace (4 papers, 1 `PENDING_SMILES` molecule with cropped figure, 4 pairwise edges including 1 cross-paper conflict) and launch the 3-view Companion Canvas:

```bash
uv run litchem demo
```

Open `http://127.0.0.1:8765` to explore:
- **View 1 — Triage Board**: Filter by device architecture (`p-i-n`, `n-i-p`) and primary category (`SAM`, `Passivation`, `Additive`).
- **View 2 — `PENDING_SMILES` Queue**: Paste a candidate SMILES (or test the invalid SMILES gate) to trigger live RDKit 2D SVG rendering, `InChIKey` deduplication, and automatic SMARTS tagging.
- **View 3 — Pairwise Evidence & Recipes**: Inspect partial-order subgraphs, controlled mechanism cards with figure anchors, and collapsible Control-vs-Target recipe diffs.

### 3. Initialize Your Own Workspace

```bash
uv run litchem init --workspace ./my-sam-workspace
```

---

## Connecting to MCP Clients (Claude Desktop / Cursor / Claude Code)

Add LitChemForge to your MCP client configuration (default transport is `stdio`):

```json
{
  "mcpServers": {
    "litchemforge": {
      "command": "uv",
      "args": [
        "--directory",
        "/path/to/LitChemForge",
        "run",
        "litchem",
        "mcp",
        "--workspace",
        "/path/to/my-sam-workspace"
      ]
    }
  }
}
```

### Exposed MCP Surface

| Category | Name | Purpose |
| :--- | :--- | :--- |
| **Tool** | `ingest_paper` | Read-only PDF/SI archiving with SHA256 lineage & text/caption slicing |
| **Tool** | `triage_paper` | Validate device arch & primary category enums; bind matching Domain Skill |
| **Tool** | `register_molecule` | RDKit canonicalization + `InChIKey` dedup, or queue `PENDING_SMILES` with crop/SI excerpt |
| **Tool** | `resolve_pending_smiles` | Verify pending SMILES via RDKit, cascade-merge duplicates, run SMARTS, upgrade papers |
| **Tool** | `annotate_domain_structure` | Validate & store secondary structure annotations against `sub_schema.json` |
| **Tool** | `add_comparison_edge` | Record `Target >= Control` edge (forbids PCE fields, enforces controlled tags & anchors) |
| **Tool** | `query_library` | Query auto-rebuilt SQLite index with `STALE_SKILL_VERSION` detection |
| **Tool** | `export_dataset` | Export clean Parquet / CSV / JSONL / Markdown (`verified_only=True` by default) |
| **Tool** | `get_paper_context` | Read sliced text, captions, embedded image bounding boxes, and SI excerpts |
| **Tool** | `get_skill_spec` | Inspect a Domain Skill's controlled vocabulary, `sub_schema.json`, and extraction guide |
| **Tool** | `attach_si_pdf` | Attach or update `si.pdf` for an already-ingested paper without disrupting records |
| **Tool** | `update_comparison_edge` | Revise an existing `ComparisonEdge` under the same strict validation gates |
| **Tool** | `delete_comparison_edge` | Remove an erroneous edge and recompute conflicts & paper verification status |
| **Tool** | `analyze_graph` | Run deterministic direct/transitive cycle detection and motif–mechanism statistics |
| **Resource** | `litchem://skills` | List installed Domain Skills and vocabulary hashes |
| **Resource** | `litchem://skills/{skill_name}` | Retrieve controlled mechanism vocabulary, `sub_schema.json`, and extraction guide |
| **Resource** | `litchem://papers/{doi_slug}/context` | Read sliced text, captions, and SI synthesis excerpts without local FS access |
| **Prompt** | `curate_sam_paper_prompt` | Guided extraction prompt bound to `perovskite-sam@1.0.0` |

---

## Documentation

- [Architecture & Scientific Design Rationale](docs/architecture.md)
- [Authoring New Domain Skills](docs/skill-authoring.md)

## Running Tests

```bash
uv run pytest -v
```

## License & Citation

Licensed under the [Apache License 2.0](LICENSE).  
If you use LitChemForge in academic research, please cite it using [CITATION.cff](CITATION.cff).
