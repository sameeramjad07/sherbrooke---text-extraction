"""
detect_formats_v2.py — Checks format distribution and samples a few filings
to confirm they're actually downloadable with the SEC User-Agent header.
"""

import pandas as pd
import requests
import time
import os
from collections import Counter

SEC_HEADERS = {
    "User-Agent": "University of Sherbrooke amjm6850@usherbrooke.ca",
    "Accept-Encoding": "gzip, deflate",
    "Host": "www.sec.gov"
}

# ── Load CSV — adjust path ────────────────────────────────────────────────────
CSV_PATH = "./data.csv"   # <-- change this to your actual CSV filename
df = pd.read_csv(CSV_PATH)

# Deduplicate: one row per (crsp_portno, Fiscal_Year)
df = df.drop_duplicates(subset=["crsp_portno", "Fiscal_Year"], keep="first")
print(f"Total unique (portfolio, year) pairs : {len(df)}")
print(f"Unique Report_Links                  : {df['Report_Link'].nunique()}")

# ── Format distribution ───────────────────────────────────────────────────────
all_urls = df["Report_Link"].dropna().unique()
format_counts = Counter()
for url in all_urls:
    url = str(url).strip()
    ext = url.split(".")[-1].lower().split("?")[0]
    if ext in ("htm", "html"):
        format_counts["HTML"] += 1
    elif ext == "txt":
        format_counts["TXT"] += 1
    elif ext == "pdf":
        format_counts["PDF"] += 1
    else:
        format_counts[f"other:{ext[:8]}"] += 1

print("\nFormat distribution (all unique links):")
total = sum(format_counts.values())
for k, v in format_counts.most_common():
    print(f"  {k:20s}: {v:5d}  ({100*v/total:.1f}%)")

# ── Year distribution ─────────────────────────────────────────────────────────
df["year"] = pd.to_datetime(df["Filing_Date"], errors="coerce").dt.year
print("\nYear distribution (fund-year pairs):")
print(df["year"].value_counts().sort_index().to_string())

# ── Test downloading 5 random HTML and 2 TXT links ───────────────────────────
print("\n--- Testing downloads with SEC User-Agent ---")
html_urls = [u for u in all_urls if str(u).lower().endswith((".htm", ".html"))]
txt_urls  = [u for u in all_urls if str(u).lower().endswith(".txt")]

import random
random.seed(42)
test_urls = random.sample(html_urls, min(5, len(html_urls))) + \
            random.sample(txt_urls,  min(2, len(txt_urls)))

os.makedirs("./filings_cache", exist_ok=True)
for url in test_urls:
    url = str(url).strip()
    fname = os.path.join("./filings_cache", url.split("/")[-1])
    try:
        time.sleep(0.2)
        resp = requests.get(url, headers=SEC_HEADERS, timeout=30)
        resp.raise_for_status()
        with open(fname, "wb") as f:
            f.write(resp.content)
        print(f"  OK  {len(resp.content)//1024:5d} KB  {url.split('/')[-1]}")
    except Exception as e:
        print(f"  ERR {str(e)[:60]}  {url.split('/')[-1]}")

print("\nDone.")