# LitChemForge

[![CI](https://github.com/hilbert612/LitChemForge/actions/workflows/ci.yml/badge.svg)](https://github.com/hilbert612/LitChemForge/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB.svg)](pyproject.toml)
[![MCP](https://img.shields.io/badge/MCP-FastMCP-0F766E.svg)](src/litchem/mcp_server.py)
[![RDKit](https://img.shields.io/badge/Cheminformatics-RDKit-1D4ED8.svg)](src/litchem/core/chem_gate.py)

[English](README.md) | [简体中文](README_CN.md) | [项目主页与在线交互沙盒](https://hilbert612.github.io/LitChemForge/)

**LitChemForge** 是一个面向钙钛矿与能源材料文献的**本地优先确定性化学清洗引擎与文献内偏序证据图谱**。

外部大语言模型 Agent（Claude Desktop、Claude Code、Cursor、Codex 等）通过统一的 **MCP Server / CLI** 完成语义阅读、文献分流与机理抽取；本地确定性内核严格把关 RDKit 化学结构合法性、`InChIKey` 去重、受控机理词表、PDF/SI SHA256 溯源以及 Git 友好的文本持久化。

---

## 核心科学设计原则

1. **文献内偏序比较边（`Target >= Control`）**  
   绝对器件性能指标（`PCE`、`Voc`、`Jsc`、`FF`）受不同实验室的基底粗糙度、手套箱气氛、前驱体老化和测试条件影响极大，跨文献直接横向比较容易引入严重噪声。因此 `ComparisonEdge` 在 Schema 层显式禁止性能数值字段（`extra="forbid"`），仅记录高置信的文献内相对偏序关系，并强制附带 1–2 条受控机理论据及图表锚点。
2. **防幻觉化学门禁（`RDKit` + `PENDING_SMILES`）**  
   所有 `VERIFIED` 分子必须通过 RDKit 价键与语法校验、Canonical SMILES 标准化与 `InChIKey` 去重。尚未确认结构的新分子禁止猜测 SMILES，必须附带 PDF 自动裁图或 SI 合成节选挂起为 `PENDING_SMILES`，交由人工或多模态模型复核。
3. **能源材料领域特化：默认保留反离子（不盲目去盐）**  
   与药物化学中常见的 `LargestFragmentChooser` 去盐流程不同，LitChemForge 默认**保留完整化学组分**。在钙钛矿与能源材料体系中（如 `PEAI` 与 `PEABr` 钝化剂或离子型添加剂），反离子本身直接决定界面能级与缺陷钝化行为，盲目去盐会破坏关键化学信息。详见 [docs/architecture.md](docs/architecture.md)。
4. **物理维度权衡、自动冲突归因与 RDKit 化学变换分型**  
   当比较边两端分子均为 `VERIFIED` 时，底座自动基于 RDKit（`rdFMCS` + Morgan 指纹）计算确定性化学变换元数据，自动区分 **`COUNTERION_SWAP`（仅反离子替换）**、**`CONGENERIC_MODIFICATION`（同母核系统修饰）** 与 **`SCAFFOLD_HOP`（跨骨架跃迁）**。可选 `comparison_scope`（`OVERALL` / `INTERFACE_ELECTRONICS` / `FILM_MORPHOLOGY` / `STABILITY`）区分同维度冲突（自动生成带隙/基底/溶剂差异归因报告）与跨维度物理权衡（`tradeoff_pairs`）。`PENDING_SMILES` 回填命中已有 `InChIKey` 时自动级联重写外键并留痕 `merged_from`。
5. **可插拔 Domain Skill（零改底座扩展材料体系）**  
   特定材料类别的二级分子结构拆解（如 SAM 的 `Terminal / Linker / Anchor`，或钝化剂的 `Functional Group / Counterion / Scaffold`）、SMARTS 自动标注规则和受控机理词表全部解耦为独立的 `skills/<skill_name>/` 插件目录。内置两个开箱即用的领域 Skill：**`perovskite-sam@1.0.0`** 与 **`perovskite-passivator@1.0.0`**。
6. **可计算的偏序证据图谱分析（`analyze_graph`）**  
   除 2 节点直接反转冲突外，内置基于 NetworkX 的纯确定性图分析：检测跨多篇文献的传递性矛盾环（`A → B → C → A`），并按分子结构片段 × 受控机理标签输出结构化聚合统计。

---

## 快速开始

### 1. 使用 `uv` 安装

```bash
git clone https://github.com/hilbert612/LitChemForge.git
cd LitChemForge
uv sync --extra dev
```

### 2. 10 秒体验内置示例（`litchem demo`）

无需准备 PDF 或配置 API Key，一条命令即可生成包含 4 篇钙钛矿 SAM 示例文献、1 个 `PENDING_SMILES` 挂起分子及裁图、4 条偏序比较边（含 1 组跨文献冲突边）的沙盒工作区并启动 3 视图伴生画布：

```bash
uv run litchem demo
```

浏览器打开 `http://127.0.0.1:8765` 即可体验：
- **视图 1 — 文献分流看板**：按器件结构（`p-i-n` / `n-i-p`）与主类别筛选。
- **视图 2 — `PENDING_SMILES` 审校队列**：输入候选 SMILES（或点击测试非法 SMILES 拦截）实时触发后端 RDKit 校验、2D SVG 渲染、`InChIKey` 去重与 SMARTS 自动初标。
- **视图 3 — 偏序证据链与工艺卡片**：查看偏序子图、受控机理论据、图表锚点及可折叠的 Control vs. Target Recipe 差异抽屉。

### 3. 初始化正式工作区与接入 MCP 客户端

```bash
uv run litchem init --workspace ./my-sam-workspace
```

在 Claude Desktop / Cursor 等 MCP 客户端中配置（默认 `stdio` 传输）：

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

---

## 文档与测试

- [架构与科学设计说明](docs/architecture.md)
- [编写新的 Domain Skill 指南](docs/skill-authoring.md)
- 运行全部自动化测试：`uv run pytest -v`

## 开源协议与引用

本项目基于 [Apache License 2.0](LICENSE) 开源。学术使用请参考 [CITATION.cff](CITATION.cff) 引用。
