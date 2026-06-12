"""
sec_html_parser.py — Custom SEC N-CSR HTML parser.

Handles two eras of SEC filing HTML:
  OLD (pre-2015): <FONT SIZE="3"> and <B> tags, HTML 3.2 style
  NEW (post-2015): <div style="font-size:10pt"> inline CSS

Output: clean list of {text, level, is_bold} blocks,
        deduplicated and ordered for LLM consumption.
"""

import re
import os
import time
import requests
from collections import Counter
from bs4 import BeautifulSoup, NavigableString, Tag

SEC_HEADERS = {
    "User-Agent": "University of Sherbrooke amjm6850@usherbrooke.ca",
    "Accept-Encoding": "gzip, deflate",
    "Host": "www.sec.gov"
}


# ── Fetching ───────────────────────────────────────────────────────────────────

def fetch_filing(url: str, cache_dir: str = "./filings_cache") -> str:
    os.makedirs(cache_dir, exist_ok=True)
    fname = os.path.join(cache_dir, url.split("/")[-1])
    if os.path.exists(fname):
        with open(fname, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    time.sleep(0.2)
    resp = requests.get(url, headers=SEC_HEADERS, timeout=60)
    resp.raise_for_status()
    content = resp.content
    with open(fname, "wb") as f:
        f.write(content)
    return content.decode("utf-8", errors="replace")


# ── Era detection ──────────────────────────────────────────────────────────────

def detect_era(html: str) -> str:
    """
    Returns 'old' for pre-2015 FONT-tag filings,
            'new' for post-2015 CSS-styled filings,
            'txt' for plain text.
    """
    if not html.strip().startswith("<"):
        return "txt"
    font_tag_count = html.upper().count("<FONT ")
    css_pt_count = len(re.findall(r'font-size\s*:\s*\d+pt', html, re.I))
    if font_tag_count > 100:
        return "old"
    elif css_pt_count > 50:
        return "new"
    elif font_tag_count > 10:
        return "old"
    else:
        return "new"  # default to new parser


# ── OLD ERA parser: FONT SIZE tags ────────────────────────────────────────────

FONT_SIZE_TO_LEVEL = {
    # HTML FONT SIZE attribute: 1-7, where 3 is "normal" (12pt equivalent)
    # Values above 3 = headings, below = small
    1: "small",
    2: "small",
    3: "p",
    4: "h3",
    5: "h2",
    6: "h1",
    7: "h1",
}

def parse_old_era(html: str) -> list[dict]:
    """
    Parse old-era SEC HTML using FONT SIZE attributes.
    <FONT SIZE="5"><B>Section Title</B></FONT> → h2 heading
    """
    soup = BeautifulSoup(html, "html.parser")

    # Remove junk
    for tag in soup(["script", "style"]):
        tag.decompose()

    blocks = []
    seen_texts = set()

    # Walk all <FONT> tags — these are the primary structural elements
    for font_tag in soup.find_all("font"):
        size_attr = font_tag.get("size", "3")
        try:
            size = int(str(size_attr).strip().lstrip("+").lstrip("-"))
            size = max(1, min(7, size))
        except (ValueError, TypeError):
            size = 3

        text = font_tag.get_text(separator=" ", strip=True)
        text = re.sub(r'\s+', ' ', text).strip()

        if not text or len(text) < 3:
            continue
        # Skip pure numbers/symbols (page numbers, etc.)
        if re.match(r'^[\d\s\-–—|%$.,]+$', text):
            continue

        # Dedup
        text_key = text[:80]
        if text_key in seen_texts:
            continue
        seen_texts.add(text_key)

        level = FONT_SIZE_TO_LEVEL.get(size, "p")

        # Check if bold
        is_bold = bool(font_tag.find("b")) or bool(font_tag.find("strong"))
        # If paragraph-level but bold and short → promote to h3
        if level == "p" and is_bold and len(text) < 120:
            level = "h3"

        blocks.append({
            "text": text,
            "level": level,
            "is_bold": is_bold,
            "raw_size": size,
        })

    # If very few FONT tags found, fall back to B-tag parsing
    if len(blocks) < 20:
        blocks = parse_by_bold(soup)

    return blocks


# ── NEW ERA parser: CSS font-size in pt ───────────────────────────────────────

def parse_css_pt(style: str) -> float | None:
    """Extract font-size in pt from a CSS style string."""
    if not style:
        return None
    m = re.search(r'font-size\s*:\s*([\d.]+)\s*pt', style, re.I)
    if m:
        return float(m.group(1))
    # Handle px → pt conversion
    m = re.search(r'font-size\s*:\s*([\d.]+)\s*px', style, re.I)
    if m:
        return float(m.group(1)) * 0.75
    return None


def parse_new_era(html: str) -> list[dict]:
    """
    Parse new-era SEC HTML using inline CSS font-size.
    <div style="font-size:14pt;font-weight:bold">Section</div> → h2
    """
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "head"]):
        tag.decompose()

    # Collect all leaf-ish elements with text and style
    raw_blocks = []
    for elem in soup.find_all(True):
        if not isinstance(elem, Tag):
            continue
        # Only process elements that directly contain text
        direct_text = "".join(
            str(c) for c in elem.children
            if isinstance(c, NavigableString)
        ).strip()
        if len(direct_text) < 3:
            continue

        # Gather style from element and ancestors
        style = elem.get("style", "")
        pt = parse_css_pt(style)

        # Walk up to find inherited font-size if not on this element
        if pt is None:
            for parent in elem.parents:
                if not isinstance(parent, Tag):
                    break
                pt = parse_css_pt(parent.get("style", ""))
                if pt is not None:
                    break

        text = re.sub(r'\s+', ' ', direct_text).strip()
        if not text or len(text) < 3:
            continue

        # Bold detection
        style_lower = style.lower()
        is_bold = (
            "font-weight: bold" in style_lower or
            "font-weight:bold" in style_lower or
            elem.name in ("b", "strong") or
            bool(elem.find(["b", "strong"]))
        )

        raw_blocks.append({"text": text, "pt": pt, "is_bold": is_bold})

    if not raw_blocks:
        return []

    # Find baseline font size (most common)
    pts = [b["pt"] for b in raw_blocks if b["pt"] is not None]
    if pts:
        pt_counts = Counter(round(p, 0) for p in pts)
        baseline = pt_counts.most_common(1)[0][0]
    else:
        baseline = 9.0  # common SEC body text size

    # Assign levels
    blocks = []
    seen_texts = set()
    for b in raw_blocks:
        text = b["text"]
        text_key = text[:80]
        if text_key in seen_texts:
            continue
        seen_texts.add(text_key)

        if re.match(r'^[\d\s\-–—|%$.,]+$', text):
            continue

        pt = b["pt"]
        if pt is None:
            level = "h3" if (b["is_bold"] and len(text) < 120) else "p"
        elif pt >= baseline * 1.6:
            level = "h1"
        elif pt >= baseline * 1.3:
            level = "h2"
        elif pt >= baseline * 1.1:
            level = "h3"
        elif pt <= baseline * 0.85:
            level = "small"
        else:
            level = "p"
            if b["is_bold"] and len(text) < 120:
                level = "h3"

        blocks.append({"text": text, "level": level, "is_bold": b["is_bold"], "pt": pt})

    return blocks


# ── Fallback: bold-only detection ─────────────────────────────────────────────

def parse_by_bold(soup) -> list[dict]:
    """Last resort: treat short bold text as headings."""
    blocks = []
    seen = set()
    for elem in soup.find_all(["p", "div", "td", "b", "strong"]):
        text = elem.get_text(separator=" ", strip=True)
        text = re.sub(r'\s+', ' ', text).strip()
        if not text or len(text) < 3 or text[:80] in seen:
            continue
        seen.add(text[:80])
        if re.match(r'^[\d\s\-–—|%$.,]+$', text):
            continue
        is_bold = elem.name in ("b", "strong") or bool(elem.find(["b", "strong"]))
        level = "h3" if (is_bold and len(text) < 120) else "p"
        blocks.append({"text": text, "level": level, "is_bold": is_bold})
    return blocks


# ── TXT parser ────────────────────────────────────────────────────────────────

def parse_txt(content: str) -> list[dict]:
    """
    Parse plain text SEC filings.
    Heuristic: ALL CAPS short lines or lines followed by === separators = headings.
    """
    lines = content.split("\n")
    blocks = []
    seen = set()

    for i, line in enumerate(lines):
        text = line.strip()
        if not text or len(text) < 2 or text[:80] in seen:
            continue
        seen.add(text[:80])

        if re.match(r'^[\d\s\-–—|%$.,=*]+$', text):
            continue

        # Heading heuristics for TXT
        is_all_caps = text == text.upper() and len(text) > 3 and any(c.isalpha() for c in text)
        is_short = len(text) < 80
        next_line = lines[i+1].strip() if i+1 < len(lines) else ""
        is_underlined = bool(re.match(r'^[=\-_]{3,}$', next_line))

        if is_underlined or (is_all_caps and is_short):
            level = "h2" if is_underlined else "h3"
        elif is_short and text.endswith(":"):
            level = "h3"
        else:
            level = "p"

        blocks.append({"text": text, "level": level, "is_bold": is_all_caps})

    return blocks


# ── Main dispatcher ────────────────────────────────────────────────────────────

def parse_filing(url_or_path: str) -> list[dict]:
    """
    Main entry point. Given a URL or local path, returns
    list of {text, level, is_bold} blocks ready for LLM.
    """
    # Load content
    if url_or_path.startswith("http"):
        content = fetch_filing(url_or_path)
    else:
        with open(url_or_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

    era = detect_era(content)

    if era == "old":
        blocks = parse_old_era(content)
    elif era == "new":
        blocks = parse_new_era(content)
    else:
        blocks = parse_txt(content)

    return blocks


def blocks_to_text(blocks: list[dict], max_chars: int = 50000) -> str:
    """
    Convert blocks to plain text for LLM input.
    Headings are preserved with === / --- separators.
    Total length capped at max_chars.
    """
    lines = []
    total = 0
    for b in blocks:
        if b["level"] == "small":
            continue
        if b["level"] == "h1":
            line = f"\n{'='*60}\n{b['text'].upper()}\n{'='*60}"
        elif b["level"] == "h2":
            line = f"\n{b['text'].upper()}\n{'-'*len(b['text'])}"
        elif b["level"] == "h3":
            line = f"\n{b['text']}"
        else:
            line = b["text"]

        total += len(line)
        if total > max_chars:
            break
        lines.append(line)

    return "\n".join(lines)


# ── Test ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    test_cases = [
        {
            "url": "https://www.sec.gov/Archives/edgar/data/809593/000119312513005419/d458468dncsr.htm",
            "label": "2013 old-era HTML",
            "fund": "Alger SmallCap Growth Fund",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/1097077/000119312525173308/d867700dncsr.htm",
            "label": "2025 new-era HTML",
            "fund": "BlackRock Advantage Large Cap Core Fund",
        },
        {
            "url": "https://www.sec.gov/Archives/edgar/data/1097077/000119380508000046/e603046_ncsr-largecap.txt",
            "label": "2007 TXT",
            "fund": "BlackRock Large Cap Core Fund",
        },
    ]

    for case in test_cases:
        print(f"\n{'='*65}")
        print(f"  {case['label']}")
        print(f"{'='*65}")

        blocks = parse_filing(case["url"])
        era = detect_era(fetch_filing(case["url"]))
        print(f"  Detected era  : {era}")
        print(f"  Total blocks  : {len(blocks)}")

        heading_blocks = [b for b in blocks if b["level"] in ("h1","h2","h3")]
        print(f"  Heading blocks: {len(heading_blocks)}")

        # Check if fund name appears in headings
        fund_lower = case["fund"].lower()
        fund_in_headings = [b for b in heading_blocks if fund_lower in b["text"].lower()]
        print(f"  Fund name in headings: {len(fund_in_headings)}")

        print(f"\n  First 30 headings:")
        for b in heading_blocks[:30]:
            print(f"    [{b['level']}] {b['text'][:75]}")

        # Convert to text and show sample
        text_out = blocks_to_text(blocks, max_chars=10000)
        print(f"\n  Text output (first 2000 chars):")
        print(text_out[:2000])

        # Save
        out_name = case["label"].replace(" ", "_") + "_parsed.txt"
        with open(out_name, "w", encoding="utf-8") as f:
            f.write(blocks_to_text(blocks))
        print(f"\n  Saved: {out_name}")