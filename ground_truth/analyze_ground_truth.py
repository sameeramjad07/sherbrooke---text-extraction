"""
analyze_ground_truth.py  (v2 — matches actual P*.txt format)

The actual format observed in P5.txt:
  - File header:  "Line_Number 5" and "Series S000009160"
  - Each filing block starts with "Filing_Date YYYY-MM-DD"  (NOT Filling_Date)
  - Fields appear as:  FIELDNAME <value_on_same_line_or_nothing>
  - Multi-line text fields (Letter_SM, Letter_CEO, GEC, MDFP, Comments_RA)
    run until the next line that starts with a known field name
  - Single-line fields (Filing_Date, Reporting_Date, Table_Contents,
    Letter_CEO_Title, Letter_SM_Title, Letter_GEC, Letter_MDFP,
    GEC_Title, MDFP_Title, MDFP_GEC) are one line only

Usage:
  python analyze_ground_truth.py --folder /path/to/txt/files --out ./inventory_output
"""

import os, re, argparse, csv, json
from collections import Counter
from typing import Optional

# ── Field definitions ──────────────────────────────────────────────────────────
# Order matters for parsing — put longer names before shorter ones that are prefixes
ALL_FIELDS = [
    "Filing_Date",
    "Reporting_Date",
    "Table_Contents",
    "Letter_CEO_Title",   # must come before Letter_CEO
    "Letter_CEO",
    "Letter_SM_Title",    # must come before Letter_SM
    "Letter_SM",
    "Letter_GEC",
    "Letter_MDFP",
    "GEC_Title",          # must come before GEC
    "GEC",
    "MDFP_Title",         # must come before MDFP
    "MDFP",
    "MDFP_GEC",
    "Comments_RA",
]

# These fields can span multiple lines
TEXT_FIELDS = {"Letter_CEO", "Letter_SM", "GEC", "MDFP", "Comments_RA"}

# Regex: a line that starts with a known field name followed by space/tab/end
FIELD_PATTERN = re.compile(
    r'^(' + '|'.join(re.escape(f) for f in ALL_FIELDS) + r')(?:\s+(.*))?$'
)


def parse_p_file(filepath: str) -> dict:
    """Parse a complete P*.txt file into structured data."""
    with open(filepath, "r", encoding="utf-8", errors="replace") as fh:
        lines = fh.readlines()

    filename = os.path.basename(filepath)
    m = re.match(r'P(\d+)\.txt', filename, re.I)
    file_number = int(m.group(1)) if m else None

    # Extract header fields
    line_number = file_number
    series = None
    for line in lines[:10]:
        line = line.rstrip('\n')
        if line.startswith("Line_Number"):
            try:
                line_number = int(line.split()[1])
            except (IndexError, ValueError):
                pass
        elif line.startswith("Series"):
            parts = line.split(None, 1)
            if len(parts) > 1:
                series = parts[1].strip()

    # ── Split into filing blocks ───────────────────────────────────────────
    # A new block starts whenever a line is exactly "Filing_Date YYYY-..."
    filing_starts = []
    for i, raw in enumerate(lines):
        line = raw.rstrip('\n')
        if re.match(r'^Filing_Date\s+\d{4}', line):
            filing_starts.append(i)

    if not filing_starts:
        return {
            "line_number": line_number,
            "series": series,
            "filename": filename,
            "filepath": filepath,
            "filings": [],
        }

    # Slice into blocks
    blocks = []
    for idx, start in enumerate(filing_starts):
        end = filing_starts[idx + 1] if idx + 1 < len(filing_starts) else len(lines)
        blocks.append(lines[start:end])

    filings = []
    for block in blocks:
        record = parse_filing_block(block)
        record["_filename"] = filename
        record["_line_number"] = line_number
        record["_series"] = series
        filings.append(record)

    return {
        "line_number": line_number,
        "series": series,
        "filename": filename,
        "filepath": filepath,
        "filings": filings,
    }


def parse_filing_block(block_lines: list) -> dict:
    """
    Parse one filing block (from Filing_Date onward).
    Returns dict with all field values.
    """
    record = {f: None for f in ALL_FIELDS}
    stripped = [l.rstrip('\n') for l in block_lines]

    i = 0
    while i < len(stripped):
        line = stripped[i]
        m = FIELD_PATTERN.match(line)
        if not m:
            i += 1
            continue

        field = m.group(1)
        value_start = (m.group(2) or "").strip()

        if field in TEXT_FIELDS:
            # Collect lines until next field label
            value_lines = [value_start] if value_start else []
            j = i + 1
            while j < len(stripped):
                if FIELD_PATTERN.match(stripped[j]):
                    break
                value_lines.append(stripped[j])
                j += 1
            # Strip trailing blank lines
            while value_lines and not value_lines[-1].strip():
                value_lines.pop()
            full_value = "\n".join(value_lines).strip()
            record[field] = full_value if full_value else None
            i = j
        else:
            record[field] = value_start if value_start else None
            i += 1

    return record


# ── Classification helpers ──────────────────────────────────────────────────────

def classify_binary(val: Optional[str]) -> str:
    if val is None:
        return "missing"
    v = str(val).strip().upper()
    if v == "1":   return "1"
    if v == "0":   return "0"
    if v == "NA":  return "NA"
    return f"other"


def classify_text(val: Optional[str]) -> str:
    if val is None:
        return "missing"
    v = str(val).strip().upper()
    if v == "NA":               return "NA"
    if len(val.strip()) < 20:   return "very_short"
    return "has_text"


# ── Main analysis ───────────────────────────────────────────────────────────────

def run_analysis(folder: str, out_dir: str):
    os.makedirs(out_dir, exist_ok=True)

    txt_files = sorted([
        os.path.join(folder, f)
        for f in os.listdir(folder)
        if re.match(r'P\d+\.txt', f, re.I)
    ], key=lambda p: int(re.search(r'\d+', os.path.basename(p)).group()))

    print(f"\n{'='*65}")
    print(f"  GROUND TRUTH ANNOTATION INVENTORY")
    print(f"{'='*65}")
    print(f"  Folder : {folder}")
    print(f"  Files  : {len(txt_files)} P*.txt files found")
    print(f"{'='*65}\n")

    if not txt_files:
        print("ERROR: No P*.txt files found.")
        return

    all_parsed = []
    all_filings = []
    parse_errors = []

    for fp in txt_files:
        try:
            parsed = parse_p_file(fp)
            all_parsed.append(parsed)
            all_filings.extend(parsed["filings"])
        except Exception as e:
            parse_errors.append((os.path.basename(fp), str(e)))
            print(f"  WARNING: {os.path.basename(fp)}: {e}")

    print(f"  Parsed {len(all_parsed)} portfolio files")
    print(f"  Total filing entries  : {len(all_filings)}")
    if parse_errors:
        print(f"  Parse errors          : {len(parse_errors)}")
    print()

    if not all_filings:
        print("ERROR: Zero filing entries parsed. Check file format.")
        return

    N = len(all_filings)

    # ── Filings per portfolio ──────────────────────────────────────────────
    fpp = Counter(r["_line_number"] for r in all_filings if r["_line_number"])
    counts = list(fpp.values())
    print("FILINGS PER PORTFOLIO:")
    print(f"  Portfolios with data  : {len(fpp)}")
    print(f"  Min / Max / Avg       : {min(counts)} / {max(counts)} / {sum(counts)/len(counts):.1f}")
    dist = Counter(counts)
    print("  Distribution:")
    for k in sorted(dist):
        print(f"    {k:3d} filings → {dist[k]:4d} portfolios")
    print()

    # ── Year distribution ──────────────────────────────────────────────────
    years = []
    for r in all_filings:
        fd = r.get("Filing_Date") or r.get("Reporting_Date")
        if fd:
            m = re.match(r'(\d{4})', str(fd).strip())
            if m:
                years.append(int(m.group(1)))
    year_counts = Counter(years)
    print("YEAR DISTRIBUTION (Filing_Date):")
    for yr in sorted(year_counts):
        bar = "█" * (year_counts[yr] // max(1, N // 200))
        print(f"  {yr}: {year_counts[yr]:4d}  {bar}")
    print()

    # ── Helper: print binary field stats ──────────────────────────────────
    def binary_stats(label, field):
        vals = Counter(classify_binary(r.get(field)) for r in all_filings)
        print(f"{label}:")
        for k in ["1", "0", "NA", "missing", "other"]:
            if k in vals:
                print(f"  {k:10s}: {vals[k]:5d}  ({100*vals[k]/N:.1f}%)")

    def text_stats(label, field):
        vals = Counter(classify_text(r.get(field)) for r in all_filings)
        print(f"{label}:")
        for k in ["has_text", "NA", "very_short", "missing"]:
            if k in vals:
                print(f"  {k:12s}: {vals[k]:5d}  ({100*vals[k]/N:.1f}%)")

    def title_stats(label, title_field):
        with_title = sum(
            1 for r in all_filings
            if r.get(title_field)
            and str(r[title_field]).strip().upper() not in ("NA", "")
        )
        print(f"  → WITH a title: {with_title} ({100*with_title/N:.1f}%)")

    # ── Field-by-field stats ───────────────────────────────────────────────
    binary_stats("TABLE OF CONTENTS", "Table_Contents")
    print()

    binary_stats("LETTER_CEO (binary present/absent)", "Letter_CEO")
    title_stats("", "Letter_CEO_Title")
    print()

    binary_stats("LETTER_SM (binary present/absent)", "Letter_SM")
    title_stats("", "Letter_SM_Title")
    print()

    binary_stats("LETTER_GEC (letter discusses econ conditions?)", "Letter_GEC")
    print()

    binary_stats("LETTER_MDFP (letter contains fund perf discussion?)", "Letter_MDFP")
    print()

    text_stats("GEC SECTION TEXT", "GEC")
    title_stats("", "GEC_Title")
    print()

    text_stats("MDFP SECTION TEXT", "MDFP")
    title_stats("", "MDFP_Title")
    mdfp_na = sum(1 for r in all_filings if str(r.get("MDFP","") or "").strip().upper() == "NA")
    print(f"  → MDFP explicitly NA: {mdfp_na} ({100*mdfp_na/N:.1f}%)")
    print()

    binary_stats("MDFP_GEC (MDFP contains econ discussion?)", "MDFP_GEC")
    print()

    has_comments = sum(
        1 for r in all_filings
        if r.get("Comments_RA")
        and str(r["Comments_RA"]).strip().upper() not in ("NA", "")
    )
    print(f"COMMENTS_RA (RA flagged inconsistencies):")
    print(f"  Has comment : {has_comments:5d}  ({100*has_comments/N:.1f}%)")
    print(f"  No comment  : {N-has_comments:5d}  ({100*(N-has_comments)/N:.1f}%)")
    print()

    # ── Key co-occurrence patterns ─────────────────────────────────────────
    print("KEY CO-OCCURRENCE PATTERNS:")

    c1 = sum(1 for r in all_filings
             if classify_binary(r.get("Letter_CEO")) == "0"
             and classify_binary(r.get("Letter_SM")) == "0"
             and classify_text(r.get("MDFP")) == "has_text")
    print(f"  No CEO + No SM letter, but has MDFP        : {c1:5d}")

    c2 = sum(1 for r in all_filings
             if classify_binary(r.get("Letter_MDFP")) == "1"
             and classify_text(r.get("MDFP")) == "NA")
    print(f"  MDFP inside letter (Letter_MDFP=1, MDFP=NA): {c2:5d}")

    c3 = sum(1 for r in all_filings if classify_text(r.get("GEC")) == "has_text")
    print(f"  Standalone GEC section present              : {c3:5d}")

    c4 = sum(1 for r in all_filings
             if classify_binary(r.get("Letter_CEO")) == "1"
             and classify_binary(r.get("Letter_SM")) == "1")
    print(f"  Both CEO and SM letters present             : {c4:5d}")

    c5 = sum(1 for r in all_filings if classify_text(r.get("MDFP")) in ("NA","missing"))
    print(f"  MDFP = NA or missing                        : {c5:5d}")

    c6 = sum(1 for r in all_filings if classify_binary(r.get("Letter_CEO")) == "1")
    print(f"  CEO letter present                          : {c6:5d}  ({100*c6/N:.1f}%)")

    c7 = sum(1 for r in all_filings if classify_binary(r.get("Letter_SM")) == "1")
    print(f"  SM letter present                           : {c7:5d}  ({100*c7/N:.1f}%)")
    print()

    # ── Title frequency tables ─────────────────────────────────────────────
    def top_titles(label, field, n=25):
        titles = [
            str(r[field]).strip()
            for r in all_filings
            if r.get(field) and str(r[field]).strip().upper() not in ("NA","")
        ]
        counts = Counter(titles)
        print(f"{label} (total unique: {len(counts)}, total present: {len(titles)}):")
        for title, cnt in counts.most_common(n):
            print(f"  {cnt:4d}x  {title[:72]}")
        print()

    top_titles("TOP 25 MDFP TITLES",       "MDFP_Title")
    top_titles("TOP 25 CEO LETTER TITLES", "Letter_CEO_Title")
    top_titles("TOP 25 SM LETTER TITLES",  "Letter_SM_Title")
    top_titles("TOP 25 GEC TITLES",        "GEC_Title")

    # ── Portfolios with 0 parsed filings ──────────────────────────────────
    zero = [p for p in all_parsed if len(p["filings"]) == 0]
    print(f"PORTFOLIOS WITH 0 PARSED FILINGS: {len(zero)}")
    for p in zero[:20]:
        print(f"  {p['filename']}")
    print()

    # ── Save outputs ───────────────────────────────────────────────────────
    csv_path = os.path.join(out_dir, "ground_truth_parsed.csv")
    csv_fields = ["_filename", "_line_number", "_series"] + ALL_FIELDS
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=csv_fields, extrasaction="ignore")
        writer.writeheader()
        for record in all_filings:
            row = dict(record)
            for tf in TEXT_FIELDS:
                if row.get(tf) and len(str(row[tf])) > 600:
                    row[tf] = str(row[tf])[:600] + "...[truncated]"
            writer.writerow(row)
    print(f"  Saved CSV  → {csv_path}")

    json_path = os.path.join(out_dir, "ground_truth_full.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(all_parsed, f, indent=2, ensure_ascii=False)
    print(f"  Saved JSON → {json_path}")

    # ── Summary report ─────────────────────────────────────────────────────
    report_lines = [
        f"Total portfolios : {len(all_parsed)}",
        f"Total filings    : {N}",
        f"Portfolios/0 filings: {len(zero)}",
        f"Parse errors     : {len(parse_errors)}",
        f"CEO letter rate  : {100*c6/N:.1f}%",
        f"SM letter rate   : {100*c7/N:.1f}%",
        f"MDFP present rate: {100*sum(1 for r in all_filings if classify_text(r.get('MDFP'))=='has_text')/N:.1f}%",
        f"GEC present rate : {100*c3/N:.1f}%",
    ]
    report_path = os.path.join(out_dir, "inventory_report.txt")
    with open(report_path, "w", encoding="utf-8") as f:
        f.write("\n".join(report_lines))
    print(f"  Saved report → {report_path}")
    print()
    print(f"{'='*65}  DONE  {'='*65}\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", required=True,
                        help="Folder containing P*.txt annotation files")
    parser.add_argument("--out", default="./inventory_output",
                        help="Output directory")
    args = parser.parse_args()
    if not os.path.isdir(args.folder):
        print(f"ERROR: Folder not found: {args.folder}")
        return
    run_analysis(args.folder, args.out)

if __name__ == "__main__":
    main()