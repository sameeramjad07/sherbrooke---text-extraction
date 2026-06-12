# N-CSR RecordGuide Extraction Pipeline

Automated extraction of structured fund-report sections from SEC Form N-CSR filings, replicating the manual annotation work done by research assistants (RAs) on the RecordGuide schema.

## Problem

Each row in the dataset is a **fund-year pair** (`crsp_portno`, `Fiscal_Year`) pointing to an SEC filing (`Report_Link`). One filing often covers **many funds** in a single document. The task is to extract, per fund:

| Field | Description |
|-------|-------------|
| `Table_Contents` | Binary: filing has a table of contents |
| `Letter_CEO` / `Letter_SM` | Full text of CEO / senior-manager letters, or NA |
| `Letter_GEC` / `Letter_MDFP` | Binary flags: letter discusses economy / fund performance |
| `GEC` / `MDFP` | Standalone section text (or NA) |
| `*_Title` fields | Section titles |
| `MDFP_GEC` | Binary: MDFP also discusses economic conditions |

The hard cases: no semantic HTML headings, MDFP embedded inside shareholder letters, and fund attribution within multi-fund blobs.

## Architecture

```
CSV row (crsp_portno, Report_Link, FUND_NAME)
        │
        ▼
┌───────────────────────────────────────┐
│  STAGE 1: Fetch + Format Detection    │
│  SEC download (User-Agent header)     │
│  Auto-detect: old_html | new_html |   │
│               xbrl_html | txt         │
└───────────────────┬───────────────────┘
                    ▼
┌───────────────────────────────────────┐
│  STAGE 2: Semantic Element Extraction │
│  Custom N-CSR HTML parser (not Docling)│
│  FONT SIZE / CSS pt → heading levels  │
│  TXT → Docling or heuristic fallback  │
│  Output: SemanticElement list         │
└───────────────────┬───────────────────┘
                    ▼
┌───────────────────────────────────────┐
│  STAGE 3: Fund Scope Filter           │
│  A. Heading boundary match            │
│  B. Text window around fund mention   │
│  C. LLM scoping (optional fallback)   │
│  D. Full document (last resort)       │
└───────────────────┬───────────────────┘
                    ▼
┌───────────────────────────────────────┐
│  STAGE 4: LLM Section Extraction      │
│  Qwen2.5-14B-Instruct via vLLM        │
│  Fund-scoped text → RecordGuide JSON  │
└───────────────────┬───────────────────┘
                    ▼
         RecordGuide JSON / CSV row
                    │
                    ▼
┌───────────────────────────────────────┐
│  STAGE 5: Evaluation (future)         │
│  Compare vs 552 P*.txt ground truth   │
└───────────────────────────────────────┘
```

### Design decisions

- **Docling dropped for HTML**: SEC N-CSR HTML uses `<FONT SIZE>` and inline CSS, not semantic `<h1>` tags. Docling produced zero headings on tested filings.
- **Custom parser inspired by sec-parser**: Walks the DOM, classifies elements by visual properties, deduplicates table triplication.
- **Structure helps the LLM**: Heading markers (`##`, `###`) are soft signals for fund boundaries and section identification — especially for the fund-attribution problem.
- **LLM for semantics**: Section identification by content (MDFP inside letters, untitled sections) cannot be solved by structure alone.

## Project structure

```
sherbrooke/
├── data/                          # Place dataset CSV here (or use dataset/)
├── dataset/data.csv               # Main dataset (22k+ rows)
├── ground_truth/
│   ├── TXT files from edgar/      # 552 P*.txt RA annotations
│   └── analyze_ground_truth.py    # Ground truth inventory script
├── cache/filings/                 # Downloaded SEC filings (auto-created)
├── output/
│   ├── parsed/                    # Stage 2 structured text
│   ├── scoped/                    # Stage 3 fund-scoped text
│   └── extracted/                 # Stage 4 JSON output
├── src/
│   ├── config.py                  # Paths, SEC headers, LLM settings
│   ├── schema.py                  # RecordGuide field definitions + prompts
│   ├── stage1_fetch.py            # Download + format detection
│   ├── stage2_parse.py            # Semantic element extraction
│   ├── stage3_scope.py            # Fund scope filter
│   ├── stage4_extract.py          # LLM extraction (vLLM)
│   └── pipeline.py                # End-to-end orchestration
├── tests/
│   ├── test_parsing.py            # Stage 1+2 tests
│   ├── test_scoping.py            # Stage 3 tests (no GPU)
│   └── test_extraction_mock.py    # JSON parsing unit tests
└── requirements.txt
```

## Setup (GPU server)

```bash
# Create environment
conda create -n ncsr python=3.11 -y
conda activate ncsr

cd ~/sherbrooke   # project root

pip install -r requirements.txt

# Set your SEC User-Agent (required by EDGAR)
export SEC_USER_AGENT="University of Sherbrooke your.email@usherbrooke.ca"
```

### Hardware

Two NVIDIA A100 40GB GPUs. Default model: **Qwen2.5-14B-Instruct** (1 GPU, leaves second free for parallel jobs).

| Model | GPUs | Use case |
|-------|------|----------|
| Qwen2.5-14B-Instruct | 1 | Default — speed/quality balance |
| Qwen2.5-32B-Instruct | 2 | Harder fund-attribution cases |

## Usage

### Test parsing only (Stages 1–2, no GPU)

```bash
python tests/test_parsing.py
```

### Test fund scoping (Stage 3, no GPU)

```bash
python tests/test_scoping.py
```

### Parse + scope one filing (Stages 1–3)

```bash
python -m src.pipeline \
  --url "https://www.sec.gov/Archives/edgar/data/1199046/000119312514034759/d649481dncsr.htm" \
  --fund "Roosevelt Multi-Cap Fund" \
  --stages 1,2,3
```

### Full pipeline with LLM extraction (Stages 1–4)

```bash
python -m src.pipeline \
  --url "https://www.sec.gov/Archives/edgar/data/1199046/000119312514034759/d649481dncsr.htm" \
  --fund "Roosevelt Multi-Cap Fund" \
  --stages 1,2,3,4
```

### Batch from CSV

```bash
python -m src.pipeline \
  --csv dataset/data.csv \
  --limit 3 \
  --stages 1,2,3,4
```

### Environment variables

| Variable | Default | Description |
|----------|---------|-------------|
| `SEC_USER_AGENT` | (see config.py) | Required for SEC downloads |
| `NCSR_MODEL` | `Qwen/Qwen2.5-14B-Instruct` | LLM model |
| `NCSR_TENSOR_PARALLEL` | `1` | GPU count for vLLM |
| `NCSR_LLM_SCOPING` | `1` | Enable LLM fallback in Stage 3 |
| `NCSR_TEMPERATURE` | `0.05` | Extraction temperature |

## Format detection (automatic)

No manual labels needed. Stage 1 inspects file content:

| Format | Detection signal | Parser |
|--------|------------------|--------|
| `old_html` | Many `<FONT SIZE>` tags | FONT SIZE → heading levels |
| `new_html` | CSS `font-size:Xpt` | Relative pt ratio → levels |
| `xbrl_html` | `ix:nonNumeric` tags | Strip XBRL, then new_html parser |
| `txt` | Does not start with `<` | Docling, then heuristic fallback |

## Missing CSV columns

The current `data.csv` is missing columns present in the original RA workbook. Request from professor:

- `FUND_NAME` — critical for Stage 3 fund scoping
- `series_cik` — EDGAR series identifier
- `Line_Number` — links CSV rows to P*.txt ground truth files
- `MGMT_NAME` — management company name

Until `FUND_NAME` arrives, pass `--fund` manually or cross-reference Series codes from P*.txt files.

## Ground truth inventory

```bash
python ground_truth/analyze_ground_truth.py \
  --folder "ground_truth/TXT files from edgar" \
  --out ground_truth/inventory_output
```

Produces `ground_truth_parsed.csv` and `ground_truth_full.json`.

## Current status

| Phase | Status |
|-------|--------|
| Phase 0: Setup & inventory | Done |
| Phase 1: Document ingestion | Working (HTML + TXT; some edge cases remain) |
| Phase 2: Parsing | Working for most filings; Harbor/Value Line need parser tuning |
| Phase 3: Fund scoping | Implemented with heading + window strategies |
| Phase 4: LLM extraction | Implemented (Qwen2.5-14B via vLLM) |
| Phase 5: Evaluation | Blocked on `Line_Number` / `FUND_NAME` columns |

## Known limitations

1. **Cover-page false matches**: Fund names on cover pages can trigger wrong scoping; mitigated by scoring all heading candidates.
2. **Structure B documents**: Section-first layout (letter covers all funds) needs LLM scoping or full-document + fund anchor in Stage 4.
3. **Tables/images**: Financial tables and charts are skipped — not needed for the four target text sections.
4. **PDF/scanned filings**: Rare in this dataset (~0% in sample); olmOCR can be added if needed.

## References

- RecordGuide schema: professor's `RecordGuide.docx`
- RA instructions: `Instructions.docx`
- Section title vocabulary: unique title `.txt` files
- Professor tool suggestions: Docling, olmOCR, Qwen-VL (evaluated; custom HTML parser chosen for N-CSR HTML)
