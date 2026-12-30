"""End-to-end MCP protocol round-trip tests using FastMCP's in-memory Client."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pymupdf
from fastmcp import Client

from litchem.mcp_server import create_mcp_server
from litchem.services import WorkspaceService


def _make_pdf(path: Path, text: str) -> Path:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    doc.save(str(path))
    doc.close()
    return path


def _extract_json_from_tool_result(result: object) -> dict:
    if hasattr(result, "structured_content") and result.structured_content is not None:
        return dict(result.structured_content)
    content = getattr(result, "content", result)
    if isinstance(content, list) and content:
        text = getattr(content[0], "text", None)
        if text:
            return json.loads(text)
    raise AssertionError(f"Unexpected MCP tool result shape: {result!r}")


def test_mcp_protocol_full_roundtrip(tmp_path: Path) -> None:
    """Verify real MCP protocol tool listing, resource reading, and tool invocation."""
    ws = tmp_path / "mcp-ws"
    WorkspaceService(ws).init_workspace()
    pdf = _make_pdf(tmp_path / "sam.pdf", "Fig. 1a. Comparing 2PACz vs 4PACz in p-i-n cells.")
    mcp = create_mcp_server(ws)

    async def _run() -> None:
        async with Client(mcp) as client:
            tools = await client.list_tools()
            tool_names = {t.name for t in tools}
            expected_tools = {
                "ingest_paper",
                "triage_paper",
                "register_molecule",
                "resolve_pending_smiles",
                "annotate_domain_structure",
                "add_comparison_edge",
                "query_library",
                "export_dataset",
                "get_paper_context",
                "get_skill_spec",
                "attach_si_pdf",
                "update_comparison_edge",
                "delete_comparison_edge",
                "analyze_graph",
            }
            assert expected_tools.issubset(tool_names)

            # Read resource via MCP protocol
            skills_res = await client.read_resource("litchem://skills")
            skills_text = getattr(skills_res[0], "text", str(skills_res[0]))
            skills_list = json.loads(skills_text)
            assert {s["name"] for s in skills_list} >= {"perovskite-sam", "perovskite-passivator"}

            # Call read-only skill tool
            spec = _extract_json_from_tool_result(
                await client.call_tool("get_skill_spec", {"skill_name": "perovskite-sam"})
            )
            assert spec["versioned_id"] == "perovskite-sam@1.0.0"

            # Full ingest -> triage -> context -> molecules -> edge -> analyze_graph over MCP
            ingested = _extract_json_from_tool_result(
                await client.call_tool(
                    "ingest_paper",
                    {"doi": "10.1000/mcp-rt", "main_pdf": str(pdf), "title": "MCP Protocol Paper"},
                )
            )
            assert ingested["triage"]["status"] == "INGESTED"

            triaged = _extract_json_from_tool_result(
                await client.call_tool(
                    "triage_paper",
                    {"doi": "10.1000/mcp-rt", "device_arch": "p-i-n", "primary_category": "SAM"},
                )
            )
            assert triaged["triage"]["routed_skill"] == "perovskite-sam@1.0.0"

            ctx = _extract_json_from_tool_result(
                await client.call_tool("get_paper_context", {"doi": "10.1000/mcp-rt"})
            )
            assert ctx["main_page_count"] == 1
            assert len(ctx["main_captions"]) == 1

            m1 = _extract_json_from_tool_result(
                await client.call_tool(
                    "register_molecule",
                    {
                        "aliases": ["2PACz"],
                        "source_doi": "10.1000/mcp-rt",
                        "smiles": "O=P(O)(O)CCn1c2ccccc2c2ccccc21",
                    },
                )
            )
            m2 = _extract_json_from_tool_result(
                await client.call_tool(
                    "register_molecule",
                    {
                        "aliases": ["4PACz"],
                        "source_doi": "10.1000/mcp-rt",
                        "smiles": "O=P(O)(O)CCCCn1c2ccccc2c2ccccc21",
                    },
                )
            )
            edge = _extract_json_from_tool_result(
                await client.call_tool(
                    "add_comparison_edge",
                    {
                        "doi": "10.1000/mcp-rt",
                        "control_mol_id": m1["mol_id"],
                        "target_mol_id": m2["mol_id"],
                        "design_delta": "C2 -> C4 linker",
                        "arguments": [
                            {
                                "mechanism_tag": "ENERGY_LEVEL_ALIGNMENT",
                                "summary": "Improved dipole alignment.",
                                "evidence_anchors": ["Fig. 1a"],
                            }
                        ],
                    },
                )
            )
            assert edge["edge_id"] == "EDGE-00001"

            graph = _extract_json_from_tool_result(
                await client.call_tool("analyze_graph", {"verified_only": True})
            )
            assert graph["is_dag"] is True
            assert graph["edge_count"] == 1
            assert graph["mechanism_frequencies"]["ENERGY_LEVEL_ALIGNMENT"] == 1

    asyncio.run(_run())
