"""Deterministic partial-order evidence graph analysis (cycles, trade-offs, conflict attribution, motif stats)."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

import networkx as nx

from litchem.models import ComparisonEdge, Molecule, RecipeSnapshot


def _edge_context_snapshot(
    edge: ComparisonEdge, recipe_map: dict[str, RecipeSnapshot]
) -> dict[str, Any]:
    rec = recipe_map.get(edge.recipe_ref_id) if edge.recipe_ref_id else None
    ctx = edge.context
    return {
        "edge_id": edge.edge_id,
        "doi": edge.doi,
        "comparison_scope": edge.comparison_scope,
        "bandgap_ev": ctx.perovskite_bandgap_ev if ctx else None,
        "substrate": (ctx.substrate if ctx and ctx.substrate else (rec.substrate if rec else None)),
        "deposition_method": ctx.deposition_method if ctx else (rec.deposition if rec else None),
        "solvent": rec.solvent if rec else None,
        "annealing": rec.annealing if rec else None,
        "mechanism_tags": [a.mechanism_tag for a in edge.arguments],
    }


def _diff_snapshots(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    diffs: list[str] = []
    for field in ("bandgap_ev", "substrate", "deposition_method", "solvent", "annealing"):
        va, vb = a.get(field), b.get(field)
        if va != vb and (va is not None or vb is not None):
            diffs.append(f"{field}: {va} vs {vb}")
    if set(a.get("mechanism_tags", [])) != set(b.get("mechanism_tags", [])):
        diffs.append(
            f"mechanism_tags: {','.join(a.get('mechanism_tags', []))} vs {','.join(b.get('mechanism_tags', []))}"
        )
    return diffs


def analyze_evidence_graph(
    molecules: list[Molecule],
    edges: list[ComparisonEdge],
    recipes: list[RecipeSnapshot] | None = None,
    verified_only: bool = False,
) -> dict[str, Any]:
    """Run deterministic graph-theoretic, conflict-attribution, trade-off, and structure-mechanism diagnostics."""
    mol_map = {m.mol_id: m for m in molecules}
    recipe_map = {r.recipe_id: r for r in (recipes or [])}

    if verified_only:
        valid_ids = {m.mol_id for m in molecules if m.smiles_status == "VERIFIED"}
        active_edges = [
            e for e in edges if e.control_mol_id in valid_ids and e.target_mol_id in valid_ids
        ]
    else:
        active_edges = list(edges)

    def _alias(mid: str) -> str:
        m = mol_map.get(mid)
        return m.aliases[0] if (m and m.aliases) else mid

    # Scope-aware cycle detection (evaluate DAG consistency within each comparison_scope)
    edges_by_scope: dict[str, list[ComparisonEdge]] = defaultdict(list)
    for e in active_edges:
        edges_by_scope[e.comparison_scope].append(e)

    g_all = nx.DiGraph()
    for e in active_edges:
        g_all.add_edge(e.control_mol_id, e.target_mol_id)

    direct_conflicts: list[dict[str, Any]] = []
    transitive_cycles: list[dict[str, Any]] = []
    for scope, scope_edges in sorted(edges_by_scope.items()):
        gs = nx.DiGraph()
        for e in scope_edges:
            gs.add_edge(e.control_mol_id, e.target_mol_id)
        for cyc in sorted(nx.simple_cycles(gs), key=lambda c: (len(c), c)):
            entry = {
                "comparison_scope": scope,
                "length": len(cyc),
                "mol_ids": cyc,
                "aliases": [_alias(mid) for mid in cyc],
            }
            if len(cyc) == 2:
                direct_conflicts.append(entry)
            else:
                transitive_cycles.append(entry)

    # Automatic Conflict Attribution (same-scope reversals) vs. Physical Trade-offs (cross-scope reversals)
    conflict_attributions: list[dict[str, Any]] = []
    tradeoff_pairs: list[dict[str, Any]] = []
    seen_conflict_pairs: set[tuple[str, str]] = set()
    seen_tradeoff_pairs: set[tuple[str, str]] = set()

    for i, e1 in enumerate(active_edges):
        for e2 in active_edges[i + 1 :]:
            if not (e1.control_mol_id == e2.target_mol_id and e1.target_mol_id == e2.control_mol_id):
                continue
            pair_key = (min(e1.edge_id, e2.edge_id), max(e1.edge_id, e2.edge_id))
            snap1 = _edge_context_snapshot(e1, recipe_map)
            snap2 = _edge_context_snapshot(e2, recipe_map)
            if e1.comparison_scope == e2.comparison_scope:
                if pair_key not in seen_conflict_pairs:
                    seen_conflict_pairs.add(pair_key)
                    conflict_attributions.append(
                        {
                            "comparison_scope": e1.comparison_scope,
                            "pair_aliases": [_alias(e1.control_mol_id), _alias(e1.target_mol_id)],
                            "forward_edge": snap1,
                            "reverse_edge": snap2,
                            "context_diffs": _diff_snapshots(snap1, snap2),
                        }
                    )
            else:
                if pair_key not in seen_tradeoff_pairs:
                    seen_tradeoff_pairs.add(pair_key)
                    tradeoff_pairs.append(
                        {
                            "pair_aliases": [_alias(e1.control_mol_id), _alias(e1.target_mol_id)],
                            "edge_a": {
                                "edge_id": e1.edge_id,
                                "doi": e1.doi,
                                "winner": _alias(e1.target_mol_id),
                                "comparison_scope": e1.comparison_scope,
                            },
                            "edge_b": {
                                "edge_id": e2.edge_id,
                                "doi": e2.doi,
                                "winner": _alias(e2.target_mol_id),
                                "comparison_scope": e2.comparison_scope,
                            },
                        }
                    )

    # Molecule win/loss, pair_class distribution, and motif-mechanism matrix
    wins: Counter[str] = Counter()
    losses: Counter[str] = Counter()
    mech_counts: Counter[str] = Counter()
    pair_class_counts: Counter[str] = Counter()
    motif_mech_wins: dict[str, Counter[str]] = defaultdict(Counter)

    for e in active_edges:
        wins[e.target_mol_id] += 1
        losses[e.control_mol_id] += 1
        if e.structural_delta is not None:
            pair_class_counts[e.structural_delta.pair_class] += 1
        tgt = mol_map.get(e.target_mol_id)
        for arg in e.arguments:
            mech_counts[arg.mechanism_tag] += 1
            if tgt and tgt.domain_annotations:
                for ann in tgt.domain_annotations.values():
                    for field, val in ann.items():
                        if field == "smarts_verified" or not isinstance(val, str):
                            continue
                        motif_mech_wins[f"{field}:{val}"][arg.mechanism_tag] += 1

    all_nodes = sorted(set(wins.keys()) | set(losses.keys()))
    leaderboard = sorted(
        [
            {
                "mol_id": mid,
                "alias": _alias(mid),
                "smiles_status": mol_map[mid].smiles_status if mid in mol_map else "UNKNOWN",
                "target_wins": wins[mid],
                "control_appearances": losses[mid],
                "net_score": wins[mid] - losses[mid],
            }
            for mid in all_nodes
        ],
        key=lambda row: (-row["net_score"], -row["target_wins"], row["mol_id"]),
    )

    motif_summary = {
        motif: dict(sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])))
        for motif, counts in sorted(motif_mech_wins.items())
    }

    return {
        "verified_only": verified_only,
        "node_count": g_all.number_of_nodes(),
        "edge_count": len(active_edges),
        "is_dag": len(direct_conflicts) == 0 and len(transitive_cycles) == 0,
        "direct_conflict_pairs": direct_conflicts,
        "conflict_attributions": conflict_attributions,
        "transitive_cycles": transitive_cycles,
        "tradeoff_pairs": tradeoff_pairs,
        "pair_class_counts": dict(sorted(pair_class_counts.items())),
        "mechanism_frequencies": dict(sorted(mech_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "molecule_summary": leaderboard,
        "motif_mechanism_matrix": motif_summary,
    }
