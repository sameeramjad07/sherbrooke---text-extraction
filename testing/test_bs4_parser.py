"""
test_bs4_parser.py — Alternative to Docling for SEC filings that use
font-size/bold styling instead of semantic heading tags.

Strategy:
  1. Download HTML
  2. Parse with BeautifulSoup
  3. Extract text blocks with their font sizes
  4. Tag blocks as headings based on font size distribution
  5. Output structured Markdown with proper heading hierarchy

This mimics what the thesis did (font-tag assignment) but uses a simpler,
more robust implementation.
"""

import requests, time, re, os
from collections import Counter
from bs4 import BeautifulSoup

SEC_HEADERS = {
    "User-Agent": "University of Sherbrooke amjm6850@usherbrooke.ca",
    "Accept-Encoding": "gzip, deflate",
    "Host": "www.sec.gov"
}


def fetch_html(url: str, cache_dir: str = "./filings_cache") -> str:
    os.makedirs(cache_dir, exist_ok=True)
    fname = os.path.join(cache_dir, url.split("/")[-1])
    if os.path.exists(fname):
        with open(fname, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    time.sleep(0.2)
    resp = requests.get(url, headers=SEC_HEADERS, timeout=60)
    resp.raise_for_status()
    with open(fname, "wb") as f:
        f.write(resp.content)
    return resp.text


def parse_font_size(style_str: str) -> float | None:
    """Extract font-size in pt or px from a style string."""
    if not style_str:
        return None
    m = re.search(r'font-size\s*:\s*([\d.]+)\s*(pt|px|em|%)', style_str, re.I)
    if not m:
        return None
    val = float(m.group(1))
    unit = m.group(2).lower()
    # Normalize to approximate "pt"
    if unit == "px":
        val = val * 0.75
    elif unit == "em":
        val = val * 12
    elif unit == "%":
        val = val / 100 * 12
    return val


def extract_blocks(html: str) -> list[dict]:
    """
    Extract text blocks from HTML with font size and bold info.
    Returns list of dicts: {text, font_size, is_bold, tag}
    """
    soup = BeautifulSoup(html, "html.parser")

    # Remove script/style/nav elements
    for tag in soup(["script", "style", "nav", "footer", "head"]):
        tag.decompose()

    blocks = []

    # Walk all text-containing elements
    for elem in soup.find_all(True):
        # Only process leaf-like elements with actual text
        text = elem.get_text(separator=" ", strip=True)
        if not text or len(text) < 3:
            continue
        # Skip if it's just whitespace or page numbers
        if re.match(r'^[\s\d\-–—|]+$', text):
            continue

        # Get style from element or parent
        style = elem.get("style", "")
        if not style and elem.parent:
            style = elem.parent.get("style", "")

        font_size = parse_font_size(style)

        # Check for bold (tag name or style)
        tag_name = elem.name.lower() if elem.name else ""
        is_bold = (
            tag_name in ("b", "strong") or
            "font-weight: bold" in style.lower() or
            "font-weight:bold" in style.lower() or
            bool(elem.find(["b", "strong"]))
        )

        # Check if it's a semantic heading
        is_heading = tag_name in ("h1", "h2", "h3", "h4", "h5", "h6")

        blocks.append({
            "text": text[:500],  # cap at 500 chars per block
            "font_size": font_size,
            "is_bold": is_bold,
            "is_heading": is_heading,
            "tag": tag_name,
        })

    return blocks


def assign_heading_levels(blocks: list[dict]) -> list[dict]:
    """
    Assign heading levels based on font size distribution.
    Most frequent font size = paragraph baseline.
    Larger = headings (h1/h2/h3), smaller = footnotes.
    """
    # Get font sizes of blocks that have them
    sizes = [b["font_size"] for b in blocks if b["font_size"] is not None]
    if not sizes:
        # Fall back to bold detection only
        for b in blocks:
            b["level"] = "h2" if (b["is_bold"] and len(b["text"]) < 120) else "p"
        return blocks

    size_counts = Counter(round(s, 1) for s in sizes)
    # Baseline = most common size
    baseline = size_counts.most_common(1)[0][0]

    for b in blocks:
        s = b["font_size"]
        if s is None:
            b["level"] = "p"
        elif s >= baseline * 1.5:
            b["level"] = "h1"
        elif s >= baseline * 1.2:
            b["level"] = "h2"
        elif s >= baseline * 1.05:
            b["level"] = "h3"
        elif s <= baseline * 0.85:
            b["level"] = "small"
        else:
            b["level"] = "p"

        # Override: semantic headings always get heading level
        if b["is_heading"]:
            b["level"] = b["tag"]  # h1, h2, etc.

        # Boost: bold short text at baseline = likely a heading
        if b["level"] == "p" and b["is_bold"] and len(b["text"]) < 100:
            b["level"] = "h3"

    return blocks


def blocks_to_markdown(blocks: list[dict]) -> str:
    """Convert tagged blocks to Markdown."""
    lines = []
    seen = set()  # deduplicate consecutive identical blocks

    for b in blocks:
        text = b["text"].strip()
        if not text or text in seen:
            continue
        seen.add(text)

        level = b.get("level", "p")
        if level == "h1":
            lines.append(f"\n# {text}\n")
        elif level == "h2":
            lines.append(f"\n## {text}\n")
        elif level == "h3":
            lines.append(f"\n### {text}\n")
        elif level == "small":
            pass  # skip footnotes
        else:
            lines.append(text)

    return "\n".join(lines)


# ── Test on the 2013 filing ───────────────────────────────────────────────────
if __name__ == "__main__":
    URL = "https://www.sec.gov/Archives/edgar/data/809593/000119312513005419/d458468dncsr.htm"

    print("Fetching HTML...")
    html = fetch_html(URL)
    print(f"HTML size: {len(html):,} chars")

    print("Extracting blocks...")
    blocks = extract_blocks(html)
    print(f"Total blocks: {len(blocks)}")

    # Show font size distribution
    sizes = [b["font_size"] for b in blocks if b["font_size"]]
    if sizes:
        size_counts = Counter(round(s,1) for s in sizes)
        print(f"\nFont size distribution (top 15):")
        for sz, cnt in size_counts.most_common(15):
            print(f"  {sz:6.1f}pt : {cnt:5d}x")
    else:
        print("\nNo font sizes found in CSS styles — falling back to bold detection")

    print("\nAssigning heading levels...")
    blocks = assign_heading_levels(blocks)

    heading_blocks = [b for b in blocks if b["level"] not in ("p", "small")]
    print(f"Heading blocks found: {len(heading_blocks)}")
    print("\nFirst 40 headings:")
    for b in heading_blocks[:40]:
        print(f"  [{b['level']}] {b['text'][:80]}")

    print("\nConverting to Markdown...")
    md = blocks_to_markdown(blocks)
    print(f"Markdown length: {len(md):,} chars")

    out = "2013_alger_bs4.md"
    with open(out, "w", encoding="utf-8") as f:
        f.write(md)
    print(f"Saved to {out}")

    print("\nFirst 3000 chars of output:")
    print(md[:3000])