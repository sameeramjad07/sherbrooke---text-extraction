"""
ncsr_parser.py — Structured N-CSR parser inspired by sec-parser's approach.

Produces a semantic tree of elements for use with an LLM.
Handles three HTML eras + TXT format.

Output per document:
  - List of SemanticElement objects (ordered, deduplicated)
  - Each has: text, element_type, level, is_bold, font_size
  - Exportable as structured text with [H1]/[H2]/[H3]/[P] markers

Element types:
  TITLE     — section heading (fund name, section name, etc.)
  PARAGRAPH — body text
  SMALL     — footnote / caption (usually skipped for LLM)
"""

import re
import os
import time
import requests
from dataclasses import dataclass
from collections import Counter
from bs4 import BeautifulSoup, NavigableString, Tag
from typing import Optional

SEC_HEADERS = {
    "User-Agent": "University of Sherbrooke amjm6850@usherbrooke.ca",
    "Accept-Encoding": "gzip, deflate",
    "Host": "www.sec.gov"
}
CACHE_DIR = "./filings_cache"


# ═══════════════════════════════════════════════════════════════════════════════
# Data model
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class SemanticElement:
    text: str
    element_type: str   # "TITLE" | "PARAGRAPH" | "SMALL"
    level: int          # 1=top heading, 2=sub, 3=sub-sub, 0=paragraph, -1=small
    is_bold: bool
    font_size: Optional[float]  # in pt, None if unknown

    def to_str(self) -> str:
        if self.level == 1:
            bar = "=" * min(len(self.text), 60)
            return f"\n{bar}\n{self.text}\n{bar}"
        elif self.level == 2:
            return f"\n## {self.text}"
        elif self.level == 3:
            return f"\n### {self.text}"
        elif self.level == -1:
            return ""  # skip footnotes
        else:
            return self.text


# ═══════════════════════════════════════════════════════════════════════════════
# Fetching
# ═══════════════════════════════════════════════════════════════════════════════

def fetch(url: str) -> bytes:
    os.makedirs(CACHE_DIR, exist_ok=True)
    fname = os.path.join(CACHE_DIR, url.split("/")[-1])
    if os.path.exists(fname):
        with open(fname, "rb") as f:
            return f.read()
    time.sleep(0.25)
    r = requests.get(url, headers=SEC_HEADERS, timeout=60)
    r.raise_for_status()
    with open(fname, "wb") as f:
        f.write(r.content)
    return r.content


def load(url_or_path: str) -> tuple[str, str]:
    """Returns (text, format_hint)."""
    if url_or_path.startswith("http"):
        raw = fetch(url_or_path)
    else:
        with open(url_or_path, "rb") as f:
            raw = f.read()
    text = raw.decode("utf-8", errors="replace")

    if not text.strip().startswith("<"):
        return text, "txt"

    # Detect era by counting signature tags
    font_count = text.upper().count("<FONT ")
    xbrl_count = text.count("ix:nonNumeric") + text.count("ix:nonFraction")
    css_pt_count = len(re.findall(r'font-size\s*:\s*\d+(\.\d+)?pt', text, re.I))

    if xbrl_count > 20:
        return text, "xbrl"
    elif font_count > 100:
        return text, "old"
    elif css_pt_count > 30:
        return text, "new"
    elif font_count > 10:
        return text, "old"
    else:
        return text, "new"


# ═══════════════════════════════════════════════════════════════════════════════
# OLD ERA parser  (<FONT SIZE="N"> + <B> tags)
# ═══════════════════════════════════════════════════════════════════════════════

def parse_old(html: str) -> list[SemanticElement]:
    """
    Old-era SEC HTML (pre-2015).
    Structure is encoded in <FONT SIZE="N"> attributes.
    SIZE 1-2 = footnote, 3 = body, 4 = subheading, 5-7 = heading.
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()

    elements = []
    seen = set()

    # The key insight for old HTML: walk <P> tags in document order.
    # Each <P> is one logical block. Font size inside it tells us the level.
    for p_tag in soup.find_all("p"):

        # Find largest FONT SIZE in this paragraph
        max_size = 3  # default body
        for font in p_tag.find_all("font"):
            raw = str(font.get("size", "3")).strip().lstrip("+")
            try:
                s = int(raw)
                max_size = max(max_size, s)
            except ValueError:
                pass

        # Get clean text
        text = p_tag.get_text(separator=" ", strip=True)
        text = re.sub(r'\s+', ' ', text).strip()
        if not text or len(text) < 3:
            continue
        if re.match(r'^[\d\s.\-–—|%$,()=*_]+$', text):
            continue

        key = text[:100]
        if key in seen:
            continue
        seen.add(key)

        is_bold = bool(p_tag.find(["b", "strong"]))

        # Classify
        if max_size >= 5:
            elem_type, level = "TITLE", 1
        elif max_size == 4:
            elem_type, level = "TITLE", 2
        elif max_size == 3 and is_bold and len(text) < 150:
            elem_type, level = "TITLE", 3
        elif max_size <= 2:
            elem_type, level = "SMALL", -1
        else:
            elem_type, level = "PARAGRAPH", 0

        elements.append(SemanticElement(
            text=text,
            element_type=elem_type,
            level=level,
            is_bold=is_bold,
            font_size=float(max_size) * 3,  # rough pt equivalent
        ))

    return elements


# ═══════════════════════════════════════════════════════════════════════════════
# NEW ERA parser  (inline CSS font-size:Xpt)
# ═══════════════════════════════════════════════════════════════════════════════

def _get_pt(elem: Tag) -> Optional[float]:
    """Walk element + ancestors for font-size in pt."""
    for node in [elem] + list(elem.parents):
        if not isinstance(node, Tag):
            break
        style = node.get("style", "")
        m = re.search(r'font-size\s*:\s*([\d.]+)\s*pt', style, re.I)
        if m:
            return float(m.group(1))
        m = re.search(r'font-size\s*:\s*([\d.]+)\s*px', style, re.I)
        if m:
            return float(m.group(1)) * 0.75
    return None


def _is_bold(elem: Tag) -> bool:
    style = elem.get("style", "").lower()
    return (
        "font-weight:bold" in style.replace(" ", "") or
        elem.name in ("b", "strong") or
        bool(elem.find(["b", "strong"]))
    )


def parse_new(html: str) -> list[SemanticElement]:
    """
    New-era SEC HTML (2015-2024, CSS-styled).
    Walk <p> and leaf <div>/<span> in document order.
    Use font-size CSS to assign heading levels.
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head", "nav"]):
        tag.decompose()

    # Collect raw blocks
    raw = []
    seen = set()

    for elem in soup.find_all(["p", "div", "span", "td"]):
        # Direct text content only (avoid double-counting containers)
        direct_texts = [
            c.strip()
            for c in elem.children
            if isinstance(c, NavigableString) and c.strip()
        ]
        if not direct_texts:
            continue
        text = " ".join(direct_texts)
        text = re.sub(r'\s+', ' ', text).strip()
        if not text or len(text) < 4:
            continue
        # Skip XBRL identifiers
        if re.match(r'^[a-z]{2,12}:[A-Za-z]', text):
            continue
        if re.match(r'^[\d\s.\-–—|%$,():=*_xX]+$', text):
            continue

        key = text[:100]
        if key in seen:
            continue
        seen.add(key)

        pt = _get_pt(elem)
        bold = _is_bold(elem)
        raw.append({"text": text, "pt": pt, "bold": bold})

    if not raw:
        return []

    # Find baseline font size (most common pt value)
    pts = [b["pt"] for b in raw if b["pt"] is not None]
    if pts:
        pt_counts = Counter(round(p) for p in pts)
        baseline = float(pt_counts.most_common(1)[0][0])
    else:
        baseline = 9.0

    elements = []
    for b in raw:
        pt = b["pt"]
        bold = b["bold"]
        text = b["text"]

        if pt is not None:
            if pt >= baseline * 1.7:
                elem_type, level = "TITLE", 1
            elif pt >= baseline * 1.3:
                elem_type, level = "TITLE", 2
            elif pt >= baseline * 1.1:
                elem_type, level = "TITLE", 3
            elif pt <= baseline * 0.85:
                elem_type, level = "SMALL", -1
            else:
                if bold and len(text) < 150:
                    elem_type, level = "TITLE", 3
                else:
                    elem_type, level = "PARAGRAPH", 0
        else:
            if bold and len(text) < 150:
                elem_type, level = "TITLE", 3
            else:
                elem_type, level = "PARAGRAPH", 0

        elements.append(SemanticElement(
            text=text,
            element_type=elem_type,
            level=level,
            is_bold=bold,
            font_size=pt,
        ))

    return elements


# ═══════════════════════════════════════════════════════════════════════════════
# XBRL HTML cleaner  (post-2024 inline XBRL)
# ═══════════════════════════════════════════════════════════════════════════════

def parse_xbrl(html: str) -> list[SemanticElement]:
    """Strip XBRL hidden sections, then apply new-era parser."""
    soup = BeautifulSoup(html, "html.parser")
    # Remove hidden XBRL data
    for tag in soup.find_all(class_=re.compile(r'ix_hid|hidden', re.I)):
        tag.decompose()
    for tag in soup.find_all(re.compile(r'^ix:', re.I)):
        tag.unwrap()  # keep content, remove XBRL wrapper tags
    return parse_new(str(soup))


# ═══════════════════════════════════════════════════════════════════════════════
# TXT parser
# ═══════════════════════════════════════════════════════════════════════════════

def parse_txt(text: str) -> list[SemanticElement]:
    """
    Plain-text SEC filings.
    ALL CAPS lines or lines followed by === = headings.
    """
    # Remove page markers and Docling artifacts
    text = re.sub(r'<PAGE>', '\n', text)
    text = re.sub(r'\f', '\n', text)
    text = re.sub(r'```.*?```', '', text, flags=re.DOTALL)

    lines = text.split('\n')
    elements = []
    seen = set()

    for i, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line or len(line) < 3:
            continue
        if re.match(r'^[\d\s.\-–—|%$,()=*_]+$', line):
            continue
        key = line[:100]
        if key in seen:
            continue
        seen.add(key)

        next_line = lines[i + 1].strip() if i + 1 < len(lines) else ""
        is_underlined = bool(re.match(r'^[=\-_]{4,}$', next_line))
        is_caps = (
            line == line.upper() and
            len(line) > 4 and len(line) < 100 and
            any(c.isalpha() for c in line)
        )

        if is_underlined and len(line) < 80:
            level = 2
        elif is_caps and len(line) < 80:
            level = 3
        elif line.endswith(":") and len(line) < 80:
            level = 3
        else:
            level = 0

        elements.append(SemanticElement(
            text=line,
            element_type="TITLE" if level > 0 else "PARAGRAPH",
            level=level,
            is_bold=is_caps,
            font_size=None,
        ))

    return elements


# ═══════════════════════════════════════════════════════════════════════════════
# Main dispatcher + export
# ═══════════════════════════════════════════════════════════════════════════════

def parse_filing(url_or_path: str) -> tuple[list[SemanticElement], str]:
    """
    Parse any supported SEC N-CSR filing.
    Returns (elements, format_name).
    """
    text, fmt = load(url_or_path)

    if fmt == "old":
        elements = parse_old(text)
    elif fmt == "new":
        elements = parse_new(text)
    elif fmt == "xbrl":
        elements = parse_xbrl(text)
    else:
        elements = parse_txt(text)

    return elements, fmt


def elements_to_llm_text(
    elements: list[SemanticElement],
    max_chars: int = 100_000,
) -> str:
    """
    Convert elements to structured text for LLM input.
    Headings get clear markers; footnotes are skipped.
    """
    parts = []
    total = 0
    for e in elements:
        s = e.to_str()
        if not s:
            continue
        total += len(s)
        if total > max_chars:
            parts.append("\n\n[... document truncated ...]")
            break
        parts.append(s)
    return "\n".join(parts)


def find_fund_section(
    elements: list[SemanticElement],
    fund_name: str,
    window_chars: int = 30_000,
) -> str:
    """
    Stage 3: Fund Scope Filter.

    Find the section of the document that belongs to `fund_name`.
    Strategy:
      1. Find heading elements that fuzzy-match the fund name
      2. Extract all content from that heading to the next
         heading at the same or higher level
      3. If no heading match, return a window around the first
         text mention of the fund name
      4. If fund not found at all, return full document text
         (let the LLM figure it out)
    """
    fund_lower = fund_name.lower()

    # Step 1: Find matching heading
    match_idx = None
    match_level = None
    for i, e in enumerate(elements):
        if e.element_type == "TITLE" and fund_lower in e.text.lower():
            match_idx = i
            match_level = e.level
            break

    # Step 2: Collect until next same-or-higher heading
    if match_idx is not None:
        section_elements = []
        for e in elements[match_idx:]:
            if (e.element_type == "TITLE" and
                e.level <= match_level and
                e is not elements[match_idx]):
                break
            section_elements.append(e)

        section_text = elements_to_llm_text(section_elements, max_chars=window_chars)
        if len(section_text) > 200:
            return section_text

    # Step 3: Fallback — window around first text mention
    full_text = elements_to_llm_text(elements)
    idx = full_text.lower().find(fund_lower)
    if idx != -1:
        start = max(0, idx - 2000)
        end = min(len(full_text), idx + window_chars)
        return full_text[start:end]

    # Step 4: Return full document (let LLM handle it)
    return elements_to_llm_text(elements, max_chars=window_chars)


# ═══════════════════════════════════════════════════════════════════════════════
# Test
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    test_cases = [
        {
            "url": "https://www.sec.gov/Archives/edgar/data/1199046/000119312514034759/d649481dncsr.htm",
            "label": "htm file",
            "fund": "Unified Series Trust",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/1260667/000116204416001608/ancorancsr.htm",
            "label": "htm file",
            "fund": "Ancora Trust Fund",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/1331971/000092881614001693/a_jhfundsii.htm",
            "label": "htm file",
            "fund": "JOHN HANCOCK FUNDS II Fund",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/939934/000119312521239188/d164206dncsr.htm",
            "label": "htm file",
            "fund": "SEI Institutional Investments Trust Fund",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/102764/000118811210000499/t67022_ncsr.htm",
            "label": "htm file",
            "fund": "Value Line Larger Companies Fund",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/793769/000119312516422384/d57836dncsr.htm",
            "label": "htm file",
            "fund": "Harbor Funds",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/320351/000032035108000008/sel.htm",
            "label": "htm file",
            "fund": "Fidelity Select Portfolios Fund",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/1005020/000093506908002917/g49153virtusoppstrust.txt",
            "label": "txt file",
            "fund": "Virtus Worldwide Strategies Fund",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/1005020/000095012310112071/g06773nvcsr.txt",
            "label": "txt file",
            "fund": "Virtus Opportunities Trust Fund",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/38721/000003872108000048/fcfarpt0908.txt",
            "label": "txt file",
            "fund": "FRANKLIN CUSTODIAN FUNDS",
        },
    ]

    for case in test_cases:
        print(f"\n{'='*65}")
        print(f"  {case['label']}")
        print(f"{'='*65}")

        elements, fmt = parse_filing(case["url"])

        titles = [e for e in elements if e.element_type == "TITLE"]
        paras  = [e for e in elements if e.element_type == "PARAGRAPH"]
        print(f"  Format    : {fmt}")
        print(f"  Elements  : {len(elements)} total | {len(titles)} titles | {len(paras)} paragraphs")

        print(f"\n  All title elements:")
        for e in titles[:50]:
            print(f"    [L{e.level}] {e.text[:80]}")

        print(f"\n  --- Fund section for '{case['fund']}' ---")
        section = find_fund_section(elements, case["fund"])
        print(f"  Section length: {len(section)} chars")
        print(section[:3000])

        # Save
        out = case["label"].replace(" ", "_") + "_structured.txt"
        with open(out, "w", encoding="utf-8") as f:
            f.write(elements_to_llm_text(elements))
        print(f"\n  Full output saved: {out}")