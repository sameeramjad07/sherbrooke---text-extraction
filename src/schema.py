"""
RecordGuide schema — fields the RAs annotated in P*.txt files.
Matches analyze_ground_truth.py field definitions.
"""

from typing import Any

# Binary / flag fields (0 or 1 in ground truth)
BINARY_FIELDS = [
    "Table_Contents",
    "Letter_GEC",
    "Letter_MDFP",
    "MDFP_GEC",
]

# Title fields (string or NA)
TITLE_FIELDS = [
    "Letter_CEO_Title",
    "Letter_SM_Title",
    "GEC_Title",
    "MDFP_Title",
]

# Full-text section fields (string or NA)
TEXT_FIELDS = [
    "Letter_CEO",
    "Letter_SM",
    "GEC",
    "MDFP",
]

# Metadata fields (from CSV / filing, not LLM-extracted)
METADATA_FIELDS = [
    "Filing_Date",
    "Reporting_Date",
    "crsp_portno",
    "FUND_NAME",
    "Report_Link",
    "Fiscal_Year",
]

ALL_EXTRACTED_FIELDS = [
    "Table_Contents",
    "Letter_CEO",
    "Letter_CEO_Title",
    "Letter_SM",
    "Letter_SM_Title",
    "Letter_GEC",
    "Letter_MDFP",
    "GEC",
    "GEC_Title",
    "MDFP",
    "MDFP_Title",
    "MDFP_GEC",
]

RECORD_GUIDE_JSON_SCHEMA = """{
  "Table_Contents": 0 or 1,
  "Letter_CEO": "full text of CEO letter, or NA if absent",
  "Letter_CEO_Title": "section title string or NA",
  "Letter_SM": "full text of senior-manager letter (non-CEO), or NA if absent",
  "Letter_SM_Title": "section title string or NA",
  "Letter_GEC": 0 or 1,
  "Letter_MDFP": 0 or 1,
  "GEC": "full text of standalone General Economic Conditions section, or NA",
  "GEC_Title": "title of GEC section or NA",
  "MDFP": "full text of Management Discussion of Fund Performance for the target fund only, or NA",
  "MDFP_Title": "title of MDFP section or NA",
  "MDFP_GEC": 0 or 1
}"""

FIELD_DEFINITIONS = """
Field definitions (from RecordGuide):

Table_Contents — 1 if the filing has a table of contents, else 0.

Letter_CEO — Full text of a letter to shareholders from the CEO (or equivalent
  principal executive), or NA if absent.

Letter_CEO_Title — Title of the CEO letter (e.g. "Letter to Shareholders"), or NA.

Letter_SM — Full text of a letter from a senior manager who is NOT the CEO
  (portfolio manager, chairman, etc.), or NA if absent.

Letter_SM_Title — Title of the senior-manager letter, or NA.

Letter_GEC — 1 if ANY shareholder letter discusses general economic conditions
  (macro outlook, interest rates, market environment). 0 if not.

Letter_MDFP — 1 if ANY shareholder letter contains discussion of THIS FUND's
  performance (even if there is no separate MDFP section). This is the "embedded
  MDFP in letter" case.

GEC — Full text of a STANDALONE section discussing general economic conditions.
  Use NA if no such section exists (even if Letter_GEC=1).

GEC_Title — Title of the standalone GEC section, or NA.

MDFP — Full text of Management's Discussion of Fund Performance for the TARGET
  FUND ONLY. If performance discussion is inside a letter, extract only the
  paragraphs about this fund. Use NA if absent.

MDFP_Title — Title of the MDFP section (e.g. "Management's Discussion of Fund
  Performance"), or NA if embedded in a letter without a separate title.

MDFP_GEC — 1 if the MDFP section (standalone or embedded) also discusses general
  economic conditions. 0 otherwise.
"""


def empty_record() -> dict[str, Any]:
    return {f: None for f in ALL_EXTRACTED_FIELDS}


def build_extraction_prompt(fund_name: str, document_text: str) -> str:
    return f"""You are an expert analyst of SEC Form N-CSR mutual fund annual reports.

Your task: extract RecordGuide fields for ONE specific fund from the document below.

TARGET FUND: "{fund_name}"

{FIELD_DEFINITIONS}

Rules:
1. Extract content for "{fund_name}" ONLY — ignore other funds in the same filing.
2. Binary fields must be 0 or 1 (integers), never true/false strings.
3. Use "NA" for missing titles or absent text sections.
4. If MDFP paragraphs appear inside a shareholder letter (no separate section),
   set Letter_MDFP=1 and put the fund-specific paragraphs in MDFP.
5. Letter_CEO and Letter_SM hold the full letter text when present, or "NA".
6. Return ONLY valid JSON matching this schema — no markdown, no explanation:

{RECORD_GUIDE_JSON_SCHEMA}

DOCUMENT:
{document_text}

JSON:"""


def build_scoping_prompt(fund_name: str, document_text: str) -> str:
    return f"""You are analyzing a multi-fund SEC N-CSR report.

The filing covers many funds. Extract ONLY the passages relevant to:
"{fund_name}"

Include:
- Any shareholder letter paragraphs about this fund
- This fund's performance discussion (MDFP), whether standalone or embedded
- This fund's economic outlook if fund-specific
- Section headings that introduce this fund's content

Exclude:
- Cover page, table of contents, other funds' sections
- Financial statements, holdings tables, expense tables

Return the extracted text only — no JSON, no commentary.
If the fund is not mentioned, return: FUND_NOT_FOUND

DOCUMENT:
{document_text}

RELEVANT TEXT FOR "{fund_name}":"""
