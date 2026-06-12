"""
diagnose_html.py — Inspect raw HTML structure of SEC filings to understand
why Docling produces zero headings, and find what markup they actually use.
"""

import requests, time, re
from collections import Counter

SEC_HEADERS = {
    "User-Agent": "University of Sherbrooke amjm6850@usherbrooke.ca",
    "Accept-Encoding": "gzip, deflate",
    "Host": "www.sec.gov"
}

URLS = {
    "2013_alger": "https://www.sec.gov/Archives/edgar/data/809593/000119312513005419/d458468dncsr.htm",
    "2025_blackrock": "https://www.sec.gov/Archives/edgar/data/1097077/000119312525173308/d867700dncsr.htm",
}

for label, url in URLS.items():
    print(f"\n{'='*65}")
    print(f"  {label}")
    print(f"{'='*65}")

    time.sleep(0.3)
    resp = requests.get(url, headers=SEC_HEADERS, timeout=60)
    html = resp.text

    print(f"  Raw HTML size: {len(html):,} chars")

    # Count actual HTML tags used
    tags = re.findall(r'<(\w+)[\s>]', html, re.IGNORECASE)
    tag_counts = Counter(t.lower() for t in tags)
    print("\n  Tag frequency (top 20):")
    for tag, cnt in tag_counts.most_common(20):
        print(f"    <{tag:15s}>  {cnt:6d}")

    # Check for heading tags
    print("\n  Heading tags present:")
    for h in ["h1","h2","h3","h4","h5","h6"]:
        n = html.lower().count(f"<{h}")
        print(f"    <{h}>: {n}")

    # Check for font-size styling (common in old SEC filings)
    font_sizes = re.findall(r'font-size\s*:\s*([^;\"\']+)', html, re.IGNORECASE)
    size_counts = Counter(s.strip() for s in font_sizes)
    print(f"\n  Unique font-size values ({len(size_counts)} total):")
    for sz, cnt in size_counts.most_common(15):
        print(f"    {sz:20s}  {cnt:5d}x")

    # Check for bold/strong patterns that might be headings
    bold_count = html.lower().count("<b>") + html.lower().count("<strong>")
    print(f"\n  <b>/<strong> tags: {bold_count}")

    # Show a snippet around a likely section heading
    # Search for "portfolio matters" or "management discussion" 
    for keyword in ["portfolio matters", "management discussion", 
                    "letter to shareholders", "dear shareholder",
                    "fund performance", "market overview"]:
        idx = html.lower().find(keyword)
        if idx != -1:
            snippet = html[max(0,idx-200):idx+300]
            print(f"\n  Context around '{keyword}':")
            print(f"  {snippet[:400]}")
            break

    # Print first 2000 chars of raw HTML
    print(f"\n  First 1500 chars of raw HTML:")
    print(html[:1500])