"""
test_docling_v2.py — Tests Docling on SEC filings with proper User-Agent header.
Downloads files locally first to avoid 403 errors, then passes local path to Docling.
"""

import requests
import os
import time
from docling.document_converter import DocumentConverter

# ── SEC requires this header or it returns 403 ────────────────────────────────
SEC_HEADERS = {
    "User-Agent": "University of Sherbrooke amjm6850@usherbrooke.ca",
    "Accept-Encoding": "gzip, deflate",
    "Host": "www.sec.gov"
}

CACHE_DIR = "./filings_cache"
os.makedirs(CACHE_DIR, exist_ok=True)


def download_sec_filing(url: str) -> str:
    """Download a SEC filing to local cache, return local path."""
    filename = url.split("/")[-1]
    local_path = os.path.join(CACHE_DIR, filename)

    if os.path.exists(local_path):
        print(f"  [cache hit] {filename}")
        return local_path

    print(f"  [downloading] {url}")
    time.sleep(0.2)  # be polite to SEC servers
    resp = requests.get(url, headers=SEC_HEADERS, timeout=60)
    resp.raise_for_status()

    with open(local_path, "wb") as f:
        f.write(resp.content)
    print(f"  [saved] {local_path} ({len(resp.content)//1024} KB)")
    return local_path


# ── Test URLs: one recent HTML, one mid-era HTML, one old TXT ─────────────────
TEST_CASES = [
    {
        "url": "https://www.sec.gov/Archives/edgar/data/1097077/000119312525173308/d867700dncsr.htm",
        "label": "2025 BlackRock HTML",
        "fund": "BlackRock Advantage Large Cap Core Fund",
    },
    {
        "url": "https://www.sec.gov/Archives/edgar/data/809593/000119312513005419/d458468dncsr.htm",
        "label": "2013 Alger HTML",
        "fund": "Alger SmallCap Growth Fund",
    },
    {
        "url": "https://www.sec.gov/Archives/edgar/data/1097077/000119380508000046/e603046_ncsr-largecap.txt",
        "label": "2007 BlackRock TXT",
        "fund": "BlackRock Large Cap Core Fund",
    },
]

converter = DocumentConverter()

for case in TEST_CASES:
    print(f"\n{'='*65}")
    print(f"  {case['label']}")
    print(f"  Fund: {case['fund']}")
    print(f"{'='*65}")

    try:
        local_path = download_sec_filing(case["url"])
        result = converter.convert(local_path)
        md = result.document.export_to_markdown()

        print(f"  Markdown length : {len(md):,} chars")
        print(f"  Lines           : {md.count(chr(10)):,}")

        # Count heading levels to assess structure quality
        h1 = md.count("\n# ")
        h2 = md.count("\n## ")
        h3 = md.count("\n### ")
        print(f"  Headings        : H1={h1}  H2={h2}  H3={h3}")

        # Check if fund name appears
        fund_lower = case["fund"].lower()
        appearances = md.lower().count(fund_lower)
        print(f"  Fund name appearances: {appearances}")

        # Print first 3000 chars
        print(f"\n--- First 3000 chars ---")
        print(md[:3000])

        # Save full output
        out_name = case["label"].replace(" ", "_").replace("/", "") + "_docling.md"
        with open(out_name, "w", encoding="utf-8") as f:
            f.write(md)
        print(f"\n  [saved full output] {out_name}")

    except Exception as e:
        print(f"  ERROR: {type(e).__name__}: {e}")

print(f"\n{'='*65}")
print("  Done. Check the saved .md files for full output.")
print(f"{'='*65}\n")