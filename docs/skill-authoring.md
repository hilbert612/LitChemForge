# Authoring Pluggable Domain Skills

LitChemForge decouples domain-specific chemistry rules from its core engine. Adding a new material class (for example, `perovskite-passivator` or `perovskite-additive`) requires **zero changes to Python core code**.

## Directory Contract

Create a folder under `<workspace>/skills/<skill-name>/` with 5 files:

```text
skills/perovskite-passivator/
├── skill.yaml
├── sub_schema.json
├── mechanisms.yaml
├── smarts_rules.yaml
└── extraction_guide.md
```

### 1. `skill.yaml`
Binds the skill to a `primary_category` (`SAM`, `Passivation`, `Additive`, or `Other`):

```yaml
name: perovskite-passivator
version: "1.0.0"
primary_category: Passivation
description: Interfacial defect passivators for p-i-n and n-i-p perovskite solar cells.
```

### 2. `sub_schema.json`
Standard JSON Schema validating `Molecule.domain_annotations["<skill>@<version>"]`. Set `"additionalProperties": false` to prevent schema drift.

### 3. `mechanisms.yaml`
Controlled vocabulary list for `ComparisonEdge.arguments[].mechanism_tag`. LitChemForge computes a SHA256 digest (`vocab_sha256`) over the sorted tag list; if you edit `mechanisms.yaml` later, `query_library` automatically flags older edges with `STALE_SKILL_VERSION`.

### 4. `smarts_rules.yaml`
Declarative RDKit SMARTS patterns run automatically whenever a verified molecule is registered or resolved:

```yaml
required_for_verified:
  - functional_group

fields:
  functional_group:
    - label: primary_ammonium
      smarts: "[NX4;H3+]"
    - label: Lewis_base_carbonyl
      smarts: "[CX3]=[OX1]"
```

### 5. `extraction_guide.md`
Concise instructions served to external MCP agents via `litchem://skills/<skill-name>`.
