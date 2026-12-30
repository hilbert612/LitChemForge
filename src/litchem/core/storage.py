"""Deterministic Git-friendly JSONL storage with auto-rebuilt SQLite query index."""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path
from typing import Any, ClassVar, TypeVar

from pydantic import BaseModel

from litchem.models import ComparisonEdge, Molecule, Paper, RecipeSnapshot

T = TypeVar("T", bound=BaseModel)


class WorkspaceStore:
    """Manages canonical JSONL files under `db/` and keeps `db/index.sqlite` in sync."""

    JSONL_FILES: ClassVar[dict[str, str]] = {
        "papers": "papers.jsonl",
        "molecules": "molecules.jsonl",
        "comparisons": "comparisons.jsonl",
        "recipes": "recipes.jsonl",
    }

    def __init__(self, workspace_root: Path) -> None:
        self.root = Path(workspace_root).resolve()
        self.db_dir = self.root / "db"
        self.raw_vault_dir = self.root / "raw_vault"
        self.skills_dir = self.root / "skills"
        self.exports_dir = self.root / "exports"
        self.sqlite_path = self.db_dir / "index.sqlite"

    def ensure_dirs(self) -> None:
        for d in (self.db_dir, self.raw_vault_dir, self.skills_dir, self.exports_dir):
            d.mkdir(parents=True, exist_ok=True)
        for fname in self.JSONL_FILES.values():
            fpath = self.db_dir / fname
            if not fpath.exists():
                fpath.write_text("", encoding="utf-8")

    # ------------------------------------------------------------------
    # Low-level deterministic JSONL I/O
    # ------------------------------------------------------------------
    def _jsonl_path(self, table: str) -> Path:
        return self.db_dir / self.JSONL_FILES[table]

    def _read_jsonl(self, table: str, model_cls: type[T]) -> list[T]:
        path = self._jsonl_path(table)
        if not path.exists():
            return []
        items: list[T] = []
        with path.open("r", encoding="utf-8") as fh:
            for line_no, raw in enumerate(fh, start=1):
                stripped = raw.strip()
                if not stripped:
                    continue
                try:
                    data = json.loads(stripped)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Corrupt JSON at {path}:{line_no}: {exc}") from exc
                items.append(model_cls.model_validate(data))
        return items

    def _write_jsonl(self, table: str, items: list[BaseModel], sort_key: str) -> None:
        self.db_dir.mkdir(parents=True, exist_ok=True)
        path = self._jsonl_path(table)
        ordered = sorted(items, key=lambda obj: getattr(obj, sort_key))
        tmp_path = path.with_suffix(".jsonl.tmp")
        with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
            for obj in ordered:
                line = json.dumps(
                    obj.model_dump(mode="json"),
                    sort_keys=True,
                    ensure_ascii=False,
                )
                fh.write(line + "\n")
        os.replace(tmp_path, path)

    # ------------------------------------------------------------------
    # Typed entity load / save
    # ------------------------------------------------------------------
    def load_papers(self) -> list[Paper]:
        return self._read_jsonl("papers", Paper)

    def save_papers(self, papers: list[Paper]) -> None:
        self._write_jsonl("papers", papers, sort_key="doi")

    def load_molecules(self) -> list[Molecule]:
        return self._read_jsonl("molecules", Molecule)

    def save_molecules(self, molecules: list[Molecule]) -> None:
        self._write_jsonl("molecules", molecules, sort_key="mol_id")

    def load_comparisons(self) -> list[ComparisonEdge]:
        return self._read_jsonl("comparisons", ComparisonEdge)

    def save_comparisons(self, comparisons: list[ComparisonEdge]) -> None:
        self._write_jsonl("comparisons", comparisons, sort_key="edge_id")

    def load_recipes(self) -> list[RecipeSnapshot]:
        return self._read_jsonl("recipes", RecipeSnapshot)

    def save_recipes(self, recipes: list[RecipeSnapshot]) -> None:
        self._write_jsonl("recipes", recipes, sort_key="recipe_id")

    # ------------------------------------------------------------------
    # Deterministic ID generators
    # ------------------------------------------------------------------
    @staticmethod
    def _next_prefixed_id(existing_ids: list[str], prefix: str) -> str:
        max_num = 0
        for item_id in existing_ids:
            if item_id.startswith(prefix):
                suffix = item_id[len(prefix) :]
                if suffix.isdigit():
                    max_num = max(max_num, int(suffix))
        return f"{prefix}{max_num + 1:05d}"

    def next_mol_id(self, molecules: list[Molecule]) -> str:
        all_ids = [m.mol_id for m in molecules]
        for m in molecules:
            all_ids.extend(m.merged_from)
        return self._next_prefixed_id(all_ids, "MOL-")

    def next_edge_id(self, edges: list[ComparisonEdge]) -> str:
        return self._next_prefixed_id([e.edge_id for e in edges], "EDGE-")

    def next_recipe_id(self, recipes: list[RecipeSnapshot]) -> str:
        return self._next_prefixed_id([r.recipe_id for r in recipes], "REC-")

    # ------------------------------------------------------------------
    # SQLite index auto-rebuild & structured queries
    # ------------------------------------------------------------------
    def _current_jsonl_fingerprint(self) -> str:
        parts: list[str] = []
        for table, fname in sorted(self.JSONL_FILES.items()):
            path = self.db_dir / fname
            if path.exists():
                st = path.stat()
                parts.append(f"{table}:{st.st_mtime_ns}:{st.st_size}")
            else:
                parts.append(f"{table}:0:0")
        return "|".join(parts)

    def ensure_sqlite_index(self, force: bool = False) -> sqlite3.Connection:
        """Ensure `db/index.sqlite` exists and matches current JSONL fingerprints."""
        fingerprint = self._current_jsonl_fingerprint()
        needs_rebuild = force or not self.sqlite_path.exists()

        if not needs_rebuild:
            try:
                conn = sqlite3.connect(self.sqlite_path)
                conn.row_factory = sqlite3.Row
                row = conn.execute(
                    "SELECT value FROM _meta WHERE key = 'jsonl_fingerprint'"
                ).fetchone()
                if row and row["value"] == fingerprint:
                    return conn
                conn.close()
                needs_rebuild = True
            except sqlite3.Error:
                needs_rebuild = True

        self.rebuild_sqlite_index()
        conn = sqlite3.connect(self.sqlite_path)
        conn.row_factory = sqlite3.Row
        return conn

    def rebuild_sqlite_index(self) -> None:
        """Deterministically rebuild `db/index.sqlite` solely from `db/*.jsonl`."""
        self.db_dir.mkdir(parents=True, exist_ok=True)
        tmp_db = self.sqlite_path.with_suffix(".sqlite.tmp")
        if tmp_db.exists():
            tmp_db.unlink()

        fingerprint = self._current_jsonl_fingerprint()
        papers = self.load_papers()
        molecules = self.load_molecules()
        comparisons = self.load_comparisons()
        recipes = self.load_recipes()

        conn = sqlite3.connect(tmp_db)
        try:
            cur = conn.cursor()
            cur.executescript(
                """
                CREATE TABLE _meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE papers (
                    doi TEXT PRIMARY KEY,
                    zotero_key TEXT,
                    title TEXT NOT NULL,
                    year INTEGER,
                    device_arch TEXT NOT NULL,
                    primary_category TEXT NOT NULL,
                    routed_skill TEXT,
                    status TEXT NOT NULL,
                    raw_json TEXT NOT NULL
                );
                CREATE TABLE molecules (
                    mol_id TEXT PRIMARY KEY,
                    canonical_smiles TEXT,
                    inchikey TEXT,
                    smiles_status TEXT NOT NULL,
                    source_doi TEXT,
                    raw_json TEXT NOT NULL
                );
                CREATE INDEX idx_molecules_inchikey ON molecules(inchikey);
                CREATE INDEX idx_molecules_status ON molecules(smiles_status);
                CREATE TABLE comparisons (
                    edge_id TEXT PRIMARY KEY,
                    doi TEXT NOT NULL,
                    control_mol_id TEXT NOT NULL,
                    target_mol_id TEXT NOT NULL,
                    relation TEXT NOT NULL,
                    comparison_scope TEXT NOT NULL,
                    pair_class TEXT,
                    skill_version TEXT NOT NULL,
                    vocab_sha256 TEXT NOT NULL,
                    conflict_flag INTEGER NOT NULL,
                    recipe_ref_id TEXT,
                    mechanism_tags TEXT NOT NULL,
                    raw_json TEXT NOT NULL
                );
                CREATE INDEX idx_comparisons_doi ON comparisons(doi);
                CREATE INDEX idx_comparisons_mols ON comparisons(control_mol_id, target_mol_id);
                CREATE TABLE recipes (
                    recipe_id TEXT PRIMARY KEY,
                    doi TEXT NOT NULL,
                    raw_json TEXT NOT NULL
                );
                """
            )
            cur.execute(
                "INSERT INTO _meta (key, value) VALUES (?, ?)",
                ("jsonl_fingerprint", fingerprint),
            )
            for p in papers:
                cur.execute(
                    """
                    INSERT INTO papers
                    (doi, zotero_key, title, year, device_arch, primary_category, routed_skill, status, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        p.doi,
                        p.zotero_key,
                        p.title,
                        p.year,
                        p.triage.device_arch,
                        p.triage.primary_category,
                        p.triage.routed_skill,
                        p.triage.status,
                        json.dumps(p.model_dump(mode="json"), sort_keys=True, ensure_ascii=False),
                    ),
                )
            for m in molecules:
                src_doi = m.pending_evidence.source_doi if m.pending_evidence else None
                cur.execute(
                    """
                    INSERT INTO molecules
                    (mol_id, canonical_smiles, inchikey, smiles_status, source_doi, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        m.mol_id,
                        m.canonical_smiles,
                        m.inchikey,
                        m.smiles_status,
                        src_doi,
                        json.dumps(m.model_dump(mode="json"), sort_keys=True, ensure_ascii=False),
                    ),
                )
            for e in comparisons:
                tags = ",".join(a.mechanism_tag for a in e.arguments)
                cur.execute(
                    """
                    INSERT INTO comparisons
                    (edge_id, doi, control_mol_id, target_mol_id, relation, comparison_scope,
                     pair_class, skill_version, vocab_sha256, conflict_flag, recipe_ref_id,
                     mechanism_tags, raw_json)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        e.edge_id,
                        e.doi,
                        e.control_mol_id,
                        e.target_mol_id,
                        e.relation,
                        e.comparison_scope,
                        e.structural_delta.pair_class if e.structural_delta else None,
                        e.skill_version,
                        e.vocab_sha256,
                        int(e.conflict_flag),
                        e.recipe_ref_id,
                        tags,
                        json.dumps(e.model_dump(mode="json"), sort_keys=True, ensure_ascii=False),
                    ),
                )
            for r in recipes:
                cur.execute(
                    "INSERT INTO recipes (recipe_id, doi, raw_json) VALUES (?, ?, ?)",
                    (
                        r.recipe_id,
                        r.doi,
                        json.dumps(r.model_dump(mode="json"), sort_keys=True, ensure_ascii=False),
                    ),
                )
            conn.commit()
        finally:
            conn.close()

        os.replace(tmp_db, self.sqlite_path)

    def query_sqlite(
        self,
        category: str | None = None,
        status: str | None = None,
        mechanism_tag: str | None = None,
        mol_id: str | None = None,
        pending_only: bool = False,
    ) -> dict[str, list[dict[str, Any]]]:
        """Run indexed filters against `db/index.sqlite` (rebuilt automatically if stale)."""
        conn = self.ensure_sqlite_index()
        try:
            # Papers
            paper_sql = "SELECT raw_json FROM papers WHERE 1=1"
            paper_params: list[Any] = []
            if category:
                paper_sql += " AND primary_category = ?"
                paper_params.append(category)
            if status:
                paper_sql += " AND status = ?"
                paper_params.append(status)
            paper_sql += " ORDER BY doi"
            papers = [json.loads(r["raw_json"]) for r in conn.execute(paper_sql, paper_params)]

            # Molecules
            mol_sql = "SELECT raw_json FROM molecules WHERE 1=1"
            mol_params: list[Any] = []
            if pending_only:
                mol_sql += " AND smiles_status = 'PENDING_SMILES'"
            if mol_id:
                mol_sql += " AND mol_id = ?"
                mol_params.append(mol_id)
            mol_sql += " ORDER BY mol_id"
            molecules = [json.loads(r["raw_json"]) for r in conn.execute(mol_sql, mol_params)]

            # Comparisons
            edge_sql = "SELECT raw_json FROM comparisons WHERE 1=1"
            edge_params: list[Any] = []
            if mechanism_tag:
                edge_sql += " AND (',' || mechanism_tags || ',') LIKE ?"
                edge_params.append(f"%,{mechanism_tag},%")
            if mol_id:
                edge_sql += " AND (control_mol_id = ? OR target_mol_id = ?)"
                edge_params.extend([mol_id, mol_id])
            edge_sql += " ORDER BY edge_id"
            comparisons = [json.loads(r["raw_json"]) for r in conn.execute(edge_sql, edge_params)]

            # Recipes
            recipes = [
                json.loads(r["raw_json"])
                for r in conn.execute("SELECT raw_json FROM recipes ORDER BY recipe_id")
            ]

            return {
                "papers": papers,
                "molecules": molecules,
                "comparisons": comparisons,
                "recipes": recipes,
            }
        finally:
            conn.close()
