"""
tests/test_extraction_mock.py
Unit tests for JSON parsing / normalization (no GPU).
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.stage4_extract import parse_json_response, validate_and_normalize


SAMPLE_LLM_OUTPUT = """{
  "Table_Contents": 1,
  "Letter_CEO": "NA",
  "Letter_CEO_Title": "NA",
  "Letter_SM": "Dear Shareholders, we review the year...",
  "Letter_SM_Title": "Dear Shareholders",
  "Letter_GEC": 1,
  "Letter_MDFP": 1,
  "GEC": "NA",
  "GEC_Title": "NA",
  "MDFP": "The fund gained 4.86% for the year...",
  "MDFP_Title": "Portfolio Matters",
  "MDFP_GEC": 0
}"""


def test_parse_and_validate():
    parsed = parse_json_response(SAMPLE_LLM_OUTPUT)
    record = validate_and_normalize(parsed)
    assert record["Table_Contents"] == 1
    assert record["Letter_GEC"] == 1
    assert record["Letter_MDFP"] == 1
    assert record["Letter_SM"] is not None
    assert record["Letter_CEO"] is None  # NA → None
    assert record["MDFP_GEC"] == 0
    print("All mock extraction tests passed.")


if __name__ == "__main__":
    test_parse_and_validate()
