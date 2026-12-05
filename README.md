# Pharma Radar

**Evidence-first pharmaceutical research, clinical intelligence and portfolio analysis.**

Pharma Radar is a research-oriented platform for identifying therapeutic candidates, investigating clinical and regulatory evidence, and exploring pharmaceutical development and commercialization strategies. It combines structured data retrieval, biomedical normalization, reproducible scientific calculations, local language models, and decision-support tools in a single workflow.

The project covers molecular and cellular therapeutics. Its commercial analysis is primarily oriented toward the Russian pharmaceutical market, while its evidence sources include international clinical trial registries, regulatory authorities, scientific publications and biomedical databases.

## Key capabilities

- **Research query planning.** Convert natural-language research questions into explicit criteria for indications, interventions, modalities, trial phases, registry sources and dates.
- **Clinical and regulatory intelligence.** Retrieve and examine trial records, primary publications, regulatory documents, and dated evidence. Preserve the difference between study registration, results publication, regulatory review and approval.
- **Biomedical normalization.** Resolve therapeutic names and identifiers using terminology and product reference sources. Preserve ambiguity rather than merging uncertain identities.
- **Scientific calculations.** Recalculate supported effect estimates and confidence intervals, retain study populations and treatment-arm attribution, and avoid unsupported pooling of clinical outcomes.
- **Molecular analysis.** Retrieve chemical structure information and calculate supported descriptors, molecular similarity, conformer comparisons and protein sequence alignments using RDKit and Biopython.
- **Evidence recovery.** Run deterministic tools first, then use an optional local language model to propose additional research tasks. Record attempted actions, source provenance and unresolved gaps.
- **Strategic and commercial analysis.** Evaluate 12 criteria across eight strategic profiles, explore uncertainty-aware decision ranges, and calculate conditional patient flows, product consumption, cash flows, NPV and break-even prices.
- **Interactive research workspace.** Inspect candidate dossiers, source coverage, clinical findings, research limitations and economic scenarios through a browser-based interface.

## Screenshots
Selected views from the research interface (Russian-language UI). The economic and cohort examples are illustrative scenarios; historical benchmark results apply only to the displayed release and tasks.

### Research workspace

Natural-language registry search and research-mode controls.

![Research workspace](docs/screenshots/demo_starting-page.webp)

### Agent orchestration

Live execution view of the evidence retrieval, specialist research and decision workflow.

![Agent orchestration](docs/screenshots/demo_execution.webp)

### Evidence coverage radar

Trial-level record completeness and navigation to candidate dossiers.

![Evidence coverage radar](docs/screenshots/demo-radar.webp)

### Evidence graph and strategic review

Evidence links, unresolved criteria and conditional strategy ranges.

![Evidence graph and strategic review](docs/screenshots/demo_proof-base.webp)

### Therapeutic product history

Interactive timeline of regulatory events and therapeutic classes.

![Therapeutic product history](docs/screenshots/demo_product-history-timeline.webp)

### Target cohort bounds

Illustrative cohort-size bounds under incomplete biomarker testing.

![Target cohort bounds](docs/screenshots/demo_cohort.webp)

### Pharmacoeconomic scenarios

Illustrative treatment-cycle consumption and incremental budget calculations.

![Pharmacoeconomic scenarios](docs/screenshots/demo_economics.webp)

### Market and competition scenarios

Historical market observations and conditional stress-test scenarios.

![Market and competition scenarios](docs/screenshots/demo_market-share.webp)

### Decision-quality benchmarking

Historical v5.4 comparison on a bounded set of control tasks; not a current general performance claim.

![Decision-quality benchmarking](docs/screenshots/demo_benchmark.webp)

## Architecture

```mermaid
flowchart TD
    A[Research question] --> B[Semantic query planning]
    B --> C[Registry and publication retrieval]
    C --> D[Identity normalization and evidence validation]
    D --> E[Clinical and molecular calculations]
    E --> F[Candidate dossiers and evidence gaps]
    F --> G[Bounded evidence recovery]
    G --> D
    F --> H[Strategic and commercial scenarios]
    H --> I[Research workspace and reports]
```

The research pipeline separates **source observations, reproducible calculations, assumptions, and hypotheses**. Missing evidence is represented explicitly, not silently replaced with a favorable score or a model-generated fact. The optional model-assisted layer does not independently establish clinical efficacy, commercial value or legal clearance.

### Repository layout

```text
pharma-radar/
├── biomedical_normalization/   # Entity resolution and terminology contracts
├── retrieval_coverage/         # Source adapters and retrieval coverage
├── pharma_orchestra/           # Agent orchestration and tool contracts
├── core/                       # Core execution components
├── domain/                     # Domain logic
├── static/                     # Browser interface and visualizations
├── schemas/                    # Structured data contracts
├── planning/                   # Agent capability registry
├── policies/                   # Decision and research policies
├── fixtures/                   # Selected distributable test inputs
├── tests/                      # Additional tests
├── checks/                     # Verification scripts
├── independent_validation/     # Validation methods and tools
├── clinical_intelligence_docs/ # Clinical method documentation
├── docs/                       # Technical documentation
├── experiments/                # Research experiments
├── examples/                   # Examples
├── server.py                   # Web application entry point
├── universal_*.py              # Universal Research workflow
├── clinical_*.py               # Clinical intelligence and statistics
├── commercial_*.py             # Commercial and financial models
├── semantic_*.py               # Query interpretation and scope enforcement
├── decision_*.py               # Evidence assessment and decision support
├── test_*.py                   # Automated tests
├── requirements.lock           # Pinned Python dependencies
├── LICENSE
├── DATA_LICENSES.md
└── THIRD_PARTY_NOTICES.md
```

## Data sources and coverage

The software includes adapters or import paths for international clinical and regulatory sources, including ClinicalTrials.gov, CTIS, FDA, EMA, Health Canada, PMDA and the Russian State Register of Medicines (GRLS), along with biomedical reference sources such as MeSH, RxNorm, HGNC and ChEMBL. Publication discovery and evidence retrieval use sources including PubMed and Europe PMC.

Japanese and Chinese registry integration distinguishes explicit cross-references in ClinicalTrials.gov from original national registry records. Access to jRCT, UMIN, CDE and ChiCTR remains subject to source-specific permissions and technical availability. An adapter or cross-reference is not evidence that the underlying national database has been acquired in full.

The availability of a source, its coverage and its redistribution rights are separate questions. See [DATA_LICENSES.md](DATA_LICENSES.md) for source conditions and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for external software and models.

## Getting started

The following commands are a starting point for developers inspecting the source release, not a fully validated installation procedure.

### 1. Clone the repository and install dependencies

```bash
git clone https://github.com/spicmaff/pharma-radar.git
cd pharma-radar

python3.14 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.lock
python -m pip install -r requirements-clinical.txt -r requirements-regulatory.txt
```

The full environment may additionally require Node.js and node-llama-cpp, local model weights, an embedding runtime, and a separate RDKit/Biopython environment. Install and configure these components only when the corresponding workflows are needed.

### 2. Configure local data and runtimes

Use separate local directories for data and source snapshots. Relevant environment variables include:

| Variable | Purpose |
| --- | --- |
| `RADAR_DATA` | Local application data and research outputs |
| `RADAR_PLAN` | Local planning and method artifacts required by applicable workflows |
| `RADAR_WAREHOUSE` | Acquired source snapshots and indexes |
| `RADAR_PORT` | Web application port |
| `RADAR_AUTO_RUN` | Automatic research worker setting |
| `RADAR_LOCAL_DIR` | Optional local language-model runtime |
| `RADAR_E5_MODEL` | Optional local embedding model |
| `RADAR_MOLECULAR_PYTHON` | Python executable for the molecular worker |

For example, after configuring the required local inputs, the ClinicalTrials.gov snapshot acquisition and indexing tools can be invoked with:

```bash
export RADAR_WAREHOUSE="$PWD/../pharma-radar-warehouse"
python universal_warehouse.py ctgov_full
python universal_index.py
```

Review storage requirements and source terms first. The warehouse code enforces a disk-space reserve. Other sources may require additional import steps, permissions, or a separately obtained snapshot. The current public release does not provide a complete automated bootstrap for every source.

### 3. Explore the application

Once the required planning artifacts, runtime configuration and source data are available:

```bash
export RADAR_DATA="$PWD/var"
export RADAR_PORT=18982
export RADAR_AUTO_RUN=0
python server.py
```

The Universal Research interface is served at `http://127.0.0.1:18982/universal`. Access remains subject to the application's authorization controls; do not expose the research service or its local operator token publicly.

The research engine also has a command-line entry point. For example, with a compatible local warehouse and required inputs:

```bash
python universal_engine.py \
  "Досье по клиническому исследованию NCT03574597" \
  var/select-demo --offline --no-model
```

## Testing and reproducibility

The repository includes automated tests for clinical statistics, commercial models, semantic query interpretation, data contracts, source coverage and orchestration. A starting point for focused method checks is:

```bash
python -m unittest test_clinical_statistics test_commercial_methods
```

Tests that depend on excluded research fixtures, historical captures, planning materials or external models require those inputs. The validation results from the full private environment must not be interpreted as a passing test result for a fresh public clone.

Useful reproducibility targets include the SELECT study (NCT03574597), olaparib course-consumption calculations, and a date-bounded prostate cancer portfolio search. Reproducing numerical outputs requires recording the exact source versions, retrieval dates, input assumptions and model configurations. Live registry results can change over time.

## Contributing

Issue reports, reproducible research examples and code contributions are welcome. When reporting numerical discrepancies, include the query scope, relevant source identifiers, source dates, assumptions and expected result. Do not attach confidential records, credentials or datasets that you are not permitted to redistribute.

## License

The original project software in this repository is licensed under the **GNU General Public License, version 3 only (GPL-3.0-only)**. See [LICENSE](LICENSE).

Third-party datasets, publications, dependencies and model weights retain their own licenses and terms. See [DATA_LICENSES.md](DATA_LICENSES.md) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
