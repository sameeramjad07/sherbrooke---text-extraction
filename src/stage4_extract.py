"""
src/stage4_extract.py
LLM Section Extraction — Stage 4 of the N-CSR pipeline.

Uses Qwen2.5-14B-Instruct via vLLM on the GPU server.
Fills all RecordGuide fields as structured JSON.
"""

from __future__ import annotations

import json
import re
from typing import Any, Optional

from src.config import (
    DEFAULT_MODEL,
    EXTRACTION_MAX_TOKENS,
    EXTRACTION_TEMPERATURE,
    GPU_MEMORY_UTILIZATION,
    MAX_MODEL_LEN,
    TENSOR_PARALLEL_SIZE,
)
from src.schema import (
    ALL_EXTRACTED_FIELDS,
    BINARY_FIELDS,
    TEXT_FIELDS,
    TITLE_FIELDS,
    build_extraction_prompt,
    empty_record,
)


class LLMEngine:
    """Lazy-loaded vLLM wrapper — model loads on first generate() call."""

    def __init__(
        self,
        model_name: str = DEFAULT_MODEL,
        tensor_parallel_size: int = TENSOR_PARALLEL_SIZE,
        max_model_len: int = MAX_MODEL_LEN,
        gpu_memory_utilization: float = GPU_MEMORY_UTILIZATION,
    ):
        self.model_name = model_name
        self.tensor_parallel_size = tensor_parallel_size
        self.max_model_len = max_model_len
        self.gpu_memory_utilization = gpu_memory_utilization
        self._llm = None
        self._sampling_cls = None

    def _ensure_loaded(self) -> None:
        if self._llm is not None:
            return
        from vllm import LLM, SamplingParams

        self._sampling_cls = SamplingParams
        self._llm = LLM(
            model=self.model_name,
            tensor_parallel_size=self.tensor_parallel_size,
            max_model_len=self.max_model_len,
            gpu_memory_utilization=self.gpu_memory_utilization,
            trust_remote_code=True,
        )

    def generate(
        self,
        prompt: str,
        max_tokens: int = EXTRACTION_MAX_TOKENS,
        temperature: float = EXTRACTION_TEMPERATURE,
    ) -> str:
        self._ensure_loaded()
        params = self._sampling_cls(
            temperature=temperature,
            max_tokens=max_tokens,
        )
        outputs = self._llm.generate([prompt], params)
        return outputs[0].outputs[0].text.strip()


# ── JSON parsing helpers ──────────────────────────────────────────────────────

_JSON_BLOCK = re.compile(r"\{[\s\S]*\}")


def parse_json_response(text: str) -> dict[str, Any]:
    """Extract and parse JSON from LLM output (handles markdown fences)."""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    match = _JSON_BLOCK.search(text)
    if match:
        return json.loads(match.group())

    raise ValueError(f"Could not parse JSON from LLM response: {text[:300]}...")


def _coerce_binary(value: Any) -> int:
    if value is None:
        return 0
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return 1 if value else 0
    s = str(value).strip().upper()
    if s in ("1", "TRUE", "YES"):
        return 1
    if s in ("0", "FALSE", "NO", "NA", ""):
        return 0
    return 0


def _coerce_na_string(value: Any) -> str | None:
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.upper() == "NA" or s.upper() == "N/A":
        return None
    return s


def validate_and_normalize(record: dict[str, Any]) -> dict[str, Any]:
    """Normalize LLM output to match ground-truth conventions."""
    out = empty_record()

    for field in ALL_EXTRACTED_FIELDS:
        raw = record.get(field)
        if field in BINARY_FIELDS:
            out[field] = _coerce_binary(raw)
        elif field in TEXT_FIELDS or field in TITLE_FIELDS:
            out[field] = _coerce_na_string(raw)
        else:
            out[field] = _coerce_na_string(raw)

    return out


def extract_recordguide(
    scoped_text: str,
    fund_name: str,
    llm: LLMEngine,
    max_input_chars: int = 28_000,
) -> dict[str, Any]:
    """
    Stage 4 main entry: extract RecordGuide fields from fund-scoped text.

    Returns normalized dict with all ALL_EXTRACTED_FIELDS.
    """
    if len(scoped_text) > max_input_chars:
        scoped_text = (
            scoped_text[: max_input_chars - 200]
            + "\n\n[... document truncated for context limit ...]"
        )

    prompt = build_extraction_prompt(fund_name, scoped_text)
    raw_response = llm.generate(prompt)
    parsed = parse_json_response(raw_response)
    return validate_and_normalize(parsed)


def extract_with_retry(
    scoped_text: str,
    fund_name: str,
    llm: LLMEngine,
    max_retries: int = 2,
) -> tuple[dict[str, Any], str]:
    """
    Extract with JSON parse retries. Returns (record, raw_response).
    """
    last_error = None
    prompt = build_extraction_prompt(
        fund_name,
        scoped_text[:28_000] if len(scoped_text) > 28_000 else scoped_text,
    )

    for attempt in range(max_retries + 1):
        suffix = "" if attempt == 0 else "\n\nReturn ONLY valid JSON. No markdown."
        raw = llm.generate(prompt + suffix)
        try:
            parsed = parse_json_response(raw)
            return validate_and_normalize(parsed), raw
        except (ValueError, json.JSONDecodeError) as e:
            last_error = e
            continue

    raise ValueError(f"Extraction failed after {max_retries + 1} attempts: {last_error}")
