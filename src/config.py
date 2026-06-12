"""
Project-wide configuration. Override via environment variables on the server.
"""

import os
from pathlib import Path

# ── Paths ─────────────────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CACHE_DIR = PROJECT_ROOT / "cache" / "filings"
OUTPUT_DIR = PROJECT_ROOT / "output"
PARSED_DIR = OUTPUT_DIR / "parsed"
EXTRACTED_DIR = OUTPUT_DIR / "extracted"
SCOPED_DIR = OUTPUT_DIR / "scoped"

for d in (CACHE_DIR, PARSED_DIR, EXTRACTED_DIR, SCOPED_DIR):
    d.mkdir(parents=True, exist_ok=True)

# ── SEC EDGAR ─────────────────────────────────────────────────────────────────
SEC_USER_AGENT = os.environ.get(
    "SEC_USER_AGENT",
    "University of Sherbrooke amjm6850@usherbrooke.ca",
)
SEC_REQUEST_DELAY = float(os.environ.get("SEC_REQUEST_DELAY", "0.2"))

# ── LLM (vLLM on A100) ───────────────────────────────────────────────────────
DEFAULT_MODEL = os.environ.get("NCSR_MODEL", "Qwen/Qwen2.5-14B-Instruct")
TENSOR_PARALLEL_SIZE = int(os.environ.get("NCSR_TENSOR_PARALLEL", "1"))
GPU_MEMORY_UTILIZATION = float(os.environ.get("NCSR_GPU_MEM", "0.90"))
MAX_MODEL_LEN = int(os.environ.get("NCSR_MAX_MODEL_LEN", "32768"))

# Sampling
EXTRACTION_TEMPERATURE = float(os.environ.get("NCSR_TEMPERATURE", "0.05"))
EXTRACTION_MAX_TOKENS = int(os.environ.get("NCSR_MAX_TOKENS", "4096"))
SCOPING_MAX_TOKENS = int(os.environ.get("NCSR_SCOPE_MAX_TOKENS", "8192"))

# ── Stage 3 ───────────────────────────────────────────────────────────────────
WINDOW_CHARS = int(os.environ.get("NCSR_WINDOW_CHARS", "40000"))
MIN_SECTION_CHARS = int(os.environ.get("NCSR_MIN_SECTION", "300"))
COVER_PAGE_FRACTION = float(os.environ.get("NCSR_COVER_FRACTION", "0.08"))
ENABLE_LLM_SCOPING = os.environ.get("NCSR_LLM_SCOPING", "1") == "1"
