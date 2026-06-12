"""
src/stage2_parse.py
Extract structured semantic elements from SEC N-CSR filings.

Handles four formats detected by stage1_fetch:
    old_html  — <FONT SIZE> attributes
    new_html  — inline CSS font-size:Xpt
    xbrl_html — inline XBRL (strip XBRL, then parse as new_html)
    txt       — plain text with ALL CAPS heuristics + Docling fallback

Output: list of SemanticElement objects (text + level 1/2/3/0/-1)
  level 1 = top-level heading
  level 2 = section heading
  level 3 = sub-section / bold label
  level 0 = paragraph (body text)
  level -1 = small text / footnotes (excluded from LLM input)
"""

import re
import subprocess
import tempfile
from dataclasses import dataclass
from collections import Counter
from pathlib import Path
from typing import Optional

from bs4 import BeautifulSoup, NavigableString, Tag


# ═══════════════════════════════════════════════════════════════
# Data model
# ═══════════════════════════════════════════════════════════════

@dataclass
class SemanticElement:
    text: str
    level: int           # 1/2/3 = heading, 0 = paragraph, -1 = small/skip
    is_bold: bool
    font_size: Optional[float]  # pt, or None

    @property
    def is_heading(self) -> bool:
        return self.level in (1, 2, 3)

    def to_str(self) -> str:
        if self.level == -1:
            return ""
        if self.level == 1:
            sep = "=" * min(60, max(20, len(self.text)))
            return f"\n{sep}\n{self.text}\n{sep}"
        if self.level == 2:
            return f"\n## {self.text}"
        if self.level == 3:
            return f"\n### {self.text}"
        return self.text


def elements_to_text(elements: list["SemanticElement"], max_chars: int = 120_000) -> str:
    """Render elements to plain text for LLM input."""
    parts: list[str] = []
    total = 0
    for e in elements:
        s = e.to_str()
        if not s:
            continue
        if total + len(s) > max_chars:
            remaining = max_chars - total
            if remaining > 200:
                parts.append(s[:remaining])
            parts.append("\n\n[... truncated ...]")
            break
        parts.append(s)
        total += len(s)
    return "\n".join(parts)


# ═══════════════════════════════════════════════════════════════
# Shared utilities
# ═══════════════════════════════════════════════════════════════

_JUNK_LINE = re.compile(r'^[\d\s.\-–—|%$,():;=*_+/\\@#^~`]+$')
_XBRL_ID   = re.compile(r'^[a-z]{2,12}:[A-Za-z]')  # e.g. blcsfi:C000005174Member

def _clean_text(text: str) -> str:
    return re.sub(r'\s+', ' ', text).strip()

def _is_junk(text: str) -> bool:
    if len(text) < 3:
        return True
    if _JUNK_LINE.match(text):
        return True
    if _XBRL_ID.match(text):
        return True
    return False

class _Deduplicator:
    def __init__(self):
        self._seen: set[str] = set()

    def is_duplicate(self, text: str) -> bool:
        key = text[:120]
        if key in self._seen:
            return True
        self._seen.add(key)
        return False


# ═══════════════════════════════════════════════════════════════
# OLD HTML parser  (<FONT SIZE="N"> era, pre-2015)
# ═══════════════════════════════════════════════════════════════

# HTML FONT SIZE 1-7: 3 = normal body, 4+ = larger, 1-2 = smaller
_FONT_SIZE_MAP = {1: -1, 2: -1, 3: 0, 4: 3, 5: 2, 6: 1, 7: 1}

def parse_old_html(html: str) -> list[SemanticElement]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()

    dedup = _Deduplicator()
    elements = []

    for p in soup.find_all("p"):
        # Find the maximum FONT SIZE attribute within this <P>
        max_size = 3
        for font in p.find_all("font"):
            raw = str(font.get("size", "3")).strip().lstrip("+").lstrip("-")
            try:
                s = max(1, min(7, int(raw)))
                max_size = max(max_size, s)
            except ValueError:
                pass

        text = _clean_text(p.get_text(separator=" ", strip=True))
        if not text or _is_junk(text) or dedup.is_duplicate(text):
            continue

        is_bold = bool(p.find(["b", "strong"]))
        level = _FONT_SIZE_MAP.get(max_size, 0)

        # Promote: body-size bold short text → sub-heading
        if level == 0 and is_bold and len(text) < 150:
            level = 3

        elements.append(SemanticElement(
            text=text,
            level=level,
            is_bold=is_bold,
            font_size=float(max_size) * 3.0,  # rough pt estimate
        ))

    # Fallback if we got almost nothing
    if sum(1 for e in elements if e.level >= 0) < 10:
        elements = _fallback_bold_parse(soup)

    return elements


def _fallback_bold_parse(soup) -> list[SemanticElement]:
    """
    Last resort for HTML with no FONT SIZE tags.
    Walk all <p>, <div>, <td> in order. Bold short text = heading.
    """
    dedup = _Deduplicator()
    elements = []
    for elem in soup.find_all(["p", "div", "td"]):
        text = _clean_text(elem.get_text(separator=" ", strip=True))
        if not text or _is_junk(text) or dedup.is_duplicate(text):
            continue
        is_bold = bool(elem.find(["b", "strong"])) or elem.name in ("b", "strong")
        level = 3 if (is_bold and len(text) < 150) else 0
        elements.append(SemanticElement(text=text, level=level,
                                        is_bold=is_bold, font_size=None))
    return elements


# ═══════════════════════════════════════════════════════════════
# NEW HTML parser  (CSS font-size:Xpt era, 2015-2023)
# ═══════════════════════════════════════════════════════════════

def _css_pt(elem: Tag) -> Optional[float]:
    """Extract font-size in pt from element or nearest ancestor."""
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

def _css_bold(elem: Tag) -> bool:
    style = elem.get("style", "").replace(" ", "").lower()
    return (
        "font-weight:bold" in style or
        elem.name in ("b", "strong") or
        bool(elem.find(["b", "strong"]))
    )

def parse_new_html(html: str) -> list[SemanticElement]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head", "nav"]):
        tag.decompose()

    # Collect raw blocks with direct text content only
    raw = []
    dedup = _Deduplicator()

    for elem in soup.find_all(["p", "div", "span", "td"]):
        direct = " ".join(
            str(c).strip()
            for c in elem.children
            if isinstance(c, NavigableString) and str(c).strip()
        )
        text = _clean_text(direct)
        if not text or _is_junk(text) or dedup.is_duplicate(text):
            continue
        raw.append({"text": text, "pt": _css_pt(elem), "bold": _css_bold(elem)})

    if not raw:
        return _fallback_bold_parse(soup)

    # Compute baseline font size
    pts = [b["pt"] for b in raw if b["pt"] is not None]
    if pts:
        baseline = float(Counter(round(p) for p in pts).most_common(1)[0][0])
    else:
        baseline = 9.0

    elements = []
    for b in raw:
        pt, bold, text = b["pt"], b["bold"], b["text"]
        if pt is not None:
            ratio = pt / baseline
            if ratio >= 1.7:
                level = 1
            elif ratio >= 1.3:
                level = 2
            elif ratio >= 1.1:
                level = 3
            elif ratio <= 0.82:
                level = -1
            else:
                level = 3 if (bold and len(text) < 150) else 0
        else:
            level = 3 if (bold and len(text) < 150) else 0

        elements.append(SemanticElement(text=text, level=level,
                                        is_bold=bold, font_size=pt))
    return elements


# ═══════════════════════════════════════════════════════════════
# XBRL HTML parser  (post-2024 inline XBRL)
# ═══════════════════════════════════════════════════════════════

def parse_xbrl_html(html: str) -> list[SemanticElement]:
    """Strip XBRL wrappers and hidden blocks, then parse as new HTML."""
    soup = BeautifulSoup(html, "html.parser")

    # Remove hidden XBRL data sections
    for tag in soup.find_all(class_=re.compile(r'ix.hid|hidden', re.I)):
        tag.decompose()
    for tag in soup.find_all(attrs={"style": re.compile(r'display\s*:\s*none', re.I)}):
        tag.decompose()

    # Unwrap ix: namespace tags (keep their content)
    for tag in soup.find_all(re.compile(r'^ix:', re.I)):
        tag.unwrap()

    return parse_new_html(str(soup))


# ═══════════════════════════════════════════════════════════════
# TXT parser  (plain text filings)
# ═══════════════════════════════════════════════════════════════

def parse_txt(raw_bytes: bytes) -> list[SemanticElement]:
    """
    Parse plain-text SEC filings.
    Try Docling first (handles pre-formatted TXT well).
    Fall back to heuristic line classifier if Docling fails or not installed.
    """
    # Try Docling
    try:
        elements = _parse_txt_with_docling(raw_bytes)
        if elements and len(elements) > 20:
            return elements
    except Exception:
        pass

    # Heuristic fallback
    try:
        text = raw_bytes.decode("utf-8", errors="replace")
    except Exception:
        text = raw_bytes.decode("latin-1", errors="replace")

    return _parse_txt_heuristic(text)


def _parse_txt_with_docling(raw_bytes: bytes) -> list[SemanticElement]:
    """Write bytes to temp file, run Docling, parse Markdown output."""
    from docling.document_converter import DocumentConverter

    with tempfile.NamedTemporaryFile(suffix=".txt", delete=False) as f:
        f.write(raw_bytes)
        tmp_path = f.name

    try:
        converter = DocumentConverter()
        result = converter.convert(tmp_path)
        md = result.document.export_to_markdown()
    finally:
        Path(tmp_path).unlink(missing_ok=True)

    return _parse_docling_markdown(md)


def _parse_docling_markdown(md: str) -> list[SemanticElement]:
    """Convert Docling-produced Markdown into SemanticElements."""
    dedup = _Deduplicator()
    elements = []

    for line in md.split("\n"):
        line = line.strip()
        if not line or _is_junk(line) or dedup.is_duplicate(line):
            continue

        if line.startswith("# "):
            text = line[2:].strip()
            level = 1
        elif line.startswith("## "):
            text = line[3:].strip()
            level = 2
        elif line.startswith("### "):
            text = line[4:].strip()
            level = 3
        elif line.startswith("```") or line.startswith("---"):
            continue
        else:
            text = line
            level = 0

        if not text or _is_junk(text):
            continue

        elements.append(SemanticElement(
            text=text, level=level,
            is_bold=(level > 0), font_size=None,
        ))
    return elements


def _parse_txt_heuristic(text: str) -> list[SemanticElement]:
    """Heuristic TXT parser: ALL CAPS short lines and underlined lines = headings."""
    # Clean up common TXT artifacts
    text = re.sub(r'<PAGE>', '\n', text)
    text = re.sub(r'\f', '\n', text)
    # Remove Docling Markdown code fences if accidentally present
    text = re.sub(r'```.*?```', '', text, flags=re.DOTALL)

    lines = text.split('\n')
    dedup = _Deduplicator()
    elements = []

    for i, raw_line in enumerate(lines):
        line = raw_line.strip()
        if not line or _is_junk(line) or dedup.is_duplicate(line):
            continue

        next_line = lines[i + 1].strip() if i + 1 < len(lines) else ""

        is_underlined = bool(re.match(r'^[=\-_]{4,}$', next_line))
        is_caps = (
            line == line.upper()
            and len(line) > 4
            and len(line) < 100
            and any(c.isalpha() for c in line)
        )

        if is_underlined and len(line) < 80:
            level = 2
        elif is_caps and is_underlined:
            level = 1
        elif is_caps and len(line) < 80:
            level = 3
        elif line.endswith(":") and len(line) < 80:
            level = 3
        else:
            level = 0

        elements.append(SemanticElement(
            text=line, level=level,
            is_bold=(level > 0), font_size=None,
        ))
    return elements


# ═══════════════════════════════════════════════════════════════
# Main dispatcher
# ═══════════════════════════════════════════════════════════════

def parse_filing(raw: bytes, fmt: str) -> list[SemanticElement]:
    """
    Parse filing bytes according to detected format.
    fmt must be one of: 'old_html', 'new_html', 'xbrl_html', 'txt'
    Returns list of SemanticElement objects.
    """
    if fmt == "txt":
        return parse_txt(raw)

    try:
        html = raw.decode("utf-8", errors="replace")
    except Exception:
        html = raw.decode("latin-1", errors="replace")

    if fmt == "old_html":
        return parse_old_html(html)
    elif fmt == "new_html":
        return parse_new_html(html)
    elif fmt == "xbrl_html":
        return parse_xbrl_html(html)
    else:
        # Unknown format — try old_html as default
        return parse_old_html(html)


# ═══════════════════════════════════════════════════════════════
# Convenience wrapper used by pipeline.py
# ═══════════════════════════════════════════════════════════════

def parse_url(url_or_path: str) -> tuple[list[SemanticElement], str]:
    """
    Full Stage 1+2 in one call.
    Returns (elements, format_string).
    """
    from src.stage1_fetch import load_filing
    raw, fmt = load_filing(url_or_path)
    elements = parse_filing(raw, fmt)
    return elements, fmt