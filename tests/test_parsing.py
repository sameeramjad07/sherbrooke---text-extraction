"""
tests/test_parsing.py
Test Stage 1 + 2 on a set of real SEC filings.
No manual format labels or fund names needed — everything is auto-detected.
Run from project root:  python tests/test_parsing.py
"""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.stage1_fetch import load_filing, detect_format
from src.stage2_parse import parse_filing, elements_to_text

TEST_URLS = [
    # Old HTML
    "https://www.sec.gov/Archives/edgar/data/1199046/000119312514034759/d649481dncsr.htm",
    "https://www.sec.gov/Archives/edgar/data/1260667/000116204416001608/ancorancsr.htm",
    "https://www.sec.gov/Archives/edgar/data/1331971/000092881614001693/a_jhfundsii.htm",
    "https://www.sec.gov/Archives/edgar/data/939934/000119312521239188/d164206dncsr.htm",
    "https://www.sec.gov/Archives/edgar/data/102764/000118811210000499/t67022_ncsr.htm",
    "https://www.sec.gov/Archives/edgar/data/793769/000119312516422384/d57836dncsr.htm",
    "https://www.sec.gov/Archives/edgar/data/320351/000032035108000008/sel.htm",
    # XBRL HTML
    "https://www.sec.gov/Archives/edgar/data/1097077/000119312525173308/d867700dncsr.htm",
    # TXT
    "https://www.sec.gov/Archives/edgar/data/1005020/000093506908002917/g49153virtusoppstrust.txt",
    "https://www.sec.gov/Archives/edgar/data/1005020/000095012310112071/g06773nvcsr.txt",
    "https://www.sec.gov/Archives/edgar/data/38721/000003872108000048/fcfarpt0908.txt",
    "https://www.sec.gov/Archives/edgar/data/1097077/000119380508000046/e603046_ncsr-largecap.txt",
]

os.makedirs("output/parsed", exist_ok=True)

results = []

for url in TEST_URLS:
    filename = url.split("/")[-1]
    print(f"\n{'='*65}")
    print(f"  {filename}")
    print(f"{'='*65}")

    try:
        raw, fmt = load_filing(url)
        elements = parse_filing(raw, fmt)

        headings  = [e for e in elements if e.level in (1, 2, 3)]
        body      = [e for e in elements if e.level == 0]
        small     = [e for e in elements if e.level == -1]

        print(f"  Format    : {fmt}")
        print(f"  Total     : {len(elements)} elements")
        print(f"  Headings  : {len(headings)}  (L1={sum(1 for e in headings if e.level==1)}  L2={sum(1 for e in headings if e.level==2)}  L3={sum(1 for e in headings if e.level==3)})")
        print(f"  Body      : {len(body)}")
        print(f"  Small/skip: {len(small)}")

        # Show first 30 headings
        print(f"\n  First 30 headings:")
        for e in headings[:30]:
            print(f"    [L{e.level}] {e.text[:80]}")

        # Save structured output
        text_out = elements_to_text(elements)
        out_path = f"output/parsed/{filename}_parsed.txt"
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(f"SOURCE: {url}\n")
            f.write(f"FORMAT: {fmt}\n")
            f.write(f"ELEMENTS: {len(elements)} total | {len(headings)} headings | {len(body)} paragraphs\n")
            f.write("=" * 65 + "\n\n")
            f.write(text_out)

        print(f"\n  Saved: {out_path}  ({len(text_out):,} chars)")

        results.append({
            "url": url,
            "format": fmt,
            "elements": len(elements),
            "headings": len(headings),
            "body": len(body),
            "ok": len(elements) > 0,
        })

    except Exception as e:
        print(f"  ERROR: {type(e).__name__}: {e}")
        results.append({"url": url, "format": "ERROR", "elements": 0,
                         "headings": 0, "body": 0, "ok": False})

# Summary
print(f"\n\n{'='*65}")
print(f"  SUMMARY")
print(f"{'='*65}")
print(f"  {'File':<45} {'Format':<12} {'Elem':>6} {'Head':>6} {'OK'}")
print(f"  {'-'*45} {'-'*12} {'-'*6} {'-'*6} {'-'*4}")
for r in results:
    fname = r["url"].split("/")[-1][:44]
    ok = "OK" if r["ok"] else "FAIL"
    print(f"  {fname:<45} {r['format']:<12} {r['elements']:>6} {r['headings']:>6} {ok}")

ok_count  = sum(1 for r in results if r["ok"])
fail_count = len(results) - ok_count
print(f"\n  Passed: {ok_count}/{len(results)}   Failed: {fail_count}/{len(results)}")