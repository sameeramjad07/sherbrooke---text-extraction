"""
src/stage1_fetch.py
Download SEC filings and detect their format.
Format categories:
    old_html  — <FONT SIZE> + <B> tags, pre-2015
    new_html  — inline CSS font-size:Xpt, 2015-2023
    xbrl_html — inline XBRL ix: tags, post-2024
    txt       — plain text
"""

import re
import time
import requests

from src.config import CACHE_DIR, SEC_REQUEST_DELAY, SEC_USER_AGENT

SEC_HEADERS = {
    "User-Agent": SEC_USER_AGENT,
    "Accept-Encoding": "gzip, deflate",
    "Host": "www.sec.gov",
}


def fetch_filing(url: str) -> bytes:
    """
    Download a filing from SEC EDGAR. Caches locally to avoid re-downloading.
    Returns raw bytes.
    """
    fname = CACHE_DIR / url.split("/")[-1]

    if fname.exists():
        return fname.read_bytes()

    time.sleep(SEC_REQUEST_DELAY)
    try:
        resp = requests.get(url, headers=SEC_HEADERS, timeout=60)
        resp.raise_for_status()
    except requests.HTTPError as e:
        raise RuntimeError(f"HTTP {e.response.status_code} fetching {url}") from e
    except requests.RequestException as e:
        raise RuntimeError(f"Network error fetching {url}: {e}") from e

    fname.write_bytes(resp.content)
    return resp.content


def detect_format(raw: bytes) -> str:
    """
    Detect the format of a filing from its raw bytes.
    Returns one of: 'old_html', 'new_html', 'xbrl_html', 'txt'
    """
    try:
        text = raw.decode("utf-8", errors="replace")
    except Exception:
        text = raw.decode("latin-1", errors="replace")

    stripped = text.strip()

    # Not HTML at all
    if not stripped.startswith("<"):
        return "txt"

    # Inline XBRL — definitive marker
    if "ix:nonNumeric" in text or "ix:nonFraction" in text or 'xmlns:ix=' in text:
        return "xbrl_html"

    # Count signature features
    font_tag_count = text.upper().count("<FONT ")
    css_pt_count   = len(re.findall(r'font-size\s*:\s*\d+(\.\d+)?pt', text, re.I))
    css_px_count   = len(re.findall(r'font-size\s*:\s*\d+px', text, re.I))

    if font_tag_count > 50:
        return "old_html"
    elif css_pt_count > 20 or css_px_count > 20:
        return "new_html"
    elif font_tag_count > 5:
        return "old_html"
    else:
        # Rare edge case: minimal styling. Try to figure out from content.
        if "<html" in text.lower() or "<body" in text.lower():
            return "new_html"
        return "txt"


def load_filing(url_or_path: str) -> tuple[bytes, str]:
    """
    Main entry: load a filing (from URL or local path) and detect its format.
    Returns (raw_bytes, format_string).
    """
    if url_or_path.startswith("http"):
        raw = fetch_filing(url_or_path)
    else:
        raw = Path(url_or_path).read_bytes()

    fmt = detect_format(raw)
    return raw, fmt


if __name__ == "__main__":
    # Quick self-test
    test_urls = [
        "https://www.sec.gov/Archives/edgar/data/809593/000119312513005419/d458468dncsr.htm",
        "https://www.sec.gov/Archives/edgar/data/1097077/000119312525173308/d867700dncsr.htm",
        "https://www.sec.gov/Archives/edgar/data/1097077/000119380508000046/e603046_ncsr-largecap.txt",
        "https://www.sec.gov/Archives/edgar/data/1199046/000119312514034759/d649481dncsr.htm",
        "https://www.sec.gov/Archives/edgar/data/793769/000119312516422384/d57836dncsr.htm",
        "https://www.sec.gov/Archives/edgar/data/38721/000003872108000048/fcfarpt0908.txt",
    ]
    for url in test_urls:
        try:
            raw, fmt = load_filing(url)
            print(f"  {fmt:12s}  {len(raw):>10,} bytes  {url.split('/')[-1]}")
        except Exception as e:
            print(f"  ERROR: {e}")