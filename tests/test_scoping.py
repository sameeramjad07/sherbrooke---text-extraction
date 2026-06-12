"""
tests/test_scoping.py
Test Stage 3 fund scoping (no GPU required).
Run from project root:  python tests/test_scoping.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.stage1_fetch import load_filing
from src.stage2_parse import parse_filing
from src.stage3_scope import get_fund_scope

# (url, fund_name) — fund names for manual testing until FUND_NAME column arrives
CASES = [
    (
        "https://www.sec.gov/Archives/edgar/data/1199046/000119312514034759/d649481dncsr.htm",
        "Roosevelt Multi-Cap Fund",
    ),
    (
        "https://www.sec.gov/Archives/edgar/data/1260667/000116204416001608/ancorancsr.htm",
        "Ancora Trust Fund",
    ),
    (
        "https://www.sec.gov/Archives/edgar/data/1331971/000092881614001693/a_jhfundsii.htm",
        "JOHN HANCOCK FUNDS II",
    ),
    (
        "https://www.sec.gov/Archives/edgar/data/320351/000032035108000008/sel.htm",
        "Fidelity Select Portfolios",
    ),
    (
        "https://www.sec.gov/Archives/edgar/data/38721/000003872108000048/fcfarpt0908.txt",
        "FRANKLIN CUSTODIAN FUNDS",
    ),
]

print(f"\n{'='*70}")
print("  STAGE 3 SCOPING TEST (structural only, no LLM)")
print(f"{'='*70}\n")

results = []
for url, fund in CASES:
    fname = url.split("/")[-1]
    print(f"\n--- {fname} / {fund} ---")
    try:
        raw, fmt = load_filing(url)
        elements = parse_filing(raw, fmt)
        scoped, strategy = get_fund_scope(elements, fund, llm=None, verbose=True)
        ok = len(scoped) >= 300
        print(f"  Strategy: {strategy}  |  Length: {len(scoped):,} chars  |  OK: {ok}")
        print(f"  Preview: {scoped[:400].replace(chr(10), ' ')[:400]}...")
        results.append((fname, strategy, len(scoped), ok))
    except Exception as e:
        print(f"  ERROR: {e}")
        results.append((fname, "error", 0, False))

print(f"\n{'='*70}")
print(f"  {'File':<35} {'Strategy':<18} {'Chars':>8}  OK")
print(f"  {'-'*35} {'-'*18} {'-'*8}  --")
for fname, strat, n, ok in results:
    print(f"  {fname:<35} {strat:<18} {n:>8}  {'OK' if ok else 'FAIL'}")

passed = sum(1 for *_, ok in results if ok)
print(f"\n  Passed: {passed}/{len(results)}")
