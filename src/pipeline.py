"""
src/pipeline.py
End-to-end N-CSR extraction pipeline: Stages 1–4.

Usage:
  python -m src.pipeline --url <SEC_URL> --fund "Fund Name"
  python -m src.pipeline --csv dataset/data.csv --limit 5
  python -m src.pipeline --stages 1,2 --url <SEC_URL>   # parse only, no GPU
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Optional

import pandas as pd

from src.config import EXTRACTED_DIR, PARSED_DIR, SCOPED_DIR
from src.stage1_fetch import load_filing
from src.stage2_parse import elements_to_text, parse_filing
from src.stage3_scope import get_fund_scope
from src.stage4_extract import LLMEngine, extract_with_retry


def process_filing(
    report_link: str,
    fund_name: str = "",
    *,
    llm: Optional[LLMEngine] = None,
    run_scoping: bool = True,
    run_extraction: bool = True,
    verbose: bool = True,
    save_intermediate: bool = True,
) -> dict[str, Any]:
    """
    Run Stages 1–4 for one filing URL.

    Returns dict with keys: metadata, format, elements_count, scope_strategy,
    scoped_text_len, record (if extraction ran), paths.
    """
    result: dict[str, Any] = {
        "report_link": report_link,
        "fund_name": fund_name,
    }

    # Stage 1: Fetch + detect format
    if verbose:
        print(f"\n[Stage 1] Fetching {report_link.split('/')[-1]}...")
    raw, fmt = load_filing(report_link)
    result["format"] = fmt
    result["raw_bytes"] = len(raw)

    # Stage 2: Parse to semantic elements
    if verbose:
        print(f"[Stage 2] Parsing ({fmt})...")
    elements = parse_filing(raw, fmt)
    result["elements_count"] = len(elements)
    result["headings_count"] = sum(1 for e in elements if e.is_heading)

    fname = report_link.split("/")[-1]
    if save_intermediate:
        parsed_path = PARSED_DIR / f"{fname}_parsed.txt"
        parsed_path.write_text(
            f"SOURCE: {report_link}\nFORMAT: {fmt}\n\n{elements_to_text(elements)}",
            encoding="utf-8",
        )
        result["parsed_path"] = str(parsed_path)

    scoped_text = elements_to_text(elements)
    strategy = "skipped"

    # Stage 3: Fund scope filter
    if run_scoping:
        if verbose:
            print(f"[Stage 3] Scoping for fund: {fund_name or '(none)'}...")
        scoped_text, strategy = get_fund_scope(
            elements, fund_name, llm=llm, verbose=verbose
        )
        result["scope_strategy"] = strategy
        result["scoped_text_len"] = len(scoped_text)

        if save_intermediate:
            scoped_path = SCOPED_DIR / f"{fname}_scoped.txt"
            scoped_path.write_text(
                f"FUND: {fund_name}\nSTRATEGY: {strategy}\n\n{scoped_text}",
                encoding="utf-8",
            )
            result["scoped_path"] = str(scoped_path)

    # Stage 4: LLM extraction
    if run_extraction:
        if llm is None:
            llm = LLMEngine()
        if verbose:
            print("[Stage 4] LLM extraction...")
        record, raw_response = extract_with_retry(scoped_text, fund_name, llm)
        result["record"] = record
        result["raw_llm_response"] = raw_response

        if save_intermediate:
            out_path = EXTRACTED_DIR / f"{fname}_extracted.json"
            payload = {
                "report_link": report_link,
                "fund_name": fund_name,
                "format": fmt,
                "scope_strategy": strategy,
                "record": record,
            }
            out_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            result["extracted_path"] = str(out_path)
            if verbose:
                print(f"  Saved: {out_path}")

    return result


def process_csv_row(
    row: pd.Series,
    llm: Optional[LLMEngine] = None,
    run_scoping: bool = True,
    run_extraction: bool = True,
    fund_name_col: str = "FUND_NAME",
) -> dict[str, Any]:
    """Process one CSV row; merges pipeline output with row metadata."""
    report_link = str(row.get("Report_Link", "")).strip()
    fund_name = str(row.get(fund_name_col, "") or "").strip()
    if fund_name.lower() in ("nan", "none", ""):
        fund_name = ""

    meta = {
        "crsp_portno": row.get("crsp_portno"),
        "Filing_Date": row.get("Filing_Date"),
        "Reporting_Date": row.get("Reporting_Date"),
        "Fiscal_Year": row.get("Fiscal_Year"),
    }

    out = process_filing(
        report_link,
        fund_name,
        llm=llm,
        run_scoping=run_scoping,
        run_extraction=run_extraction,
        verbose=True,
    )
    out["metadata"] = meta
    if "record" in out:
        out["record"] = {**meta, **out["record"]}
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description="N-CSR RecordGuide extraction pipeline")
    parser.add_argument("--url", help="Single SEC Report_Link URL")
    parser.add_argument("--fund", default="", help="FUND_NAME for fund scoping")
    parser.add_argument("--csv", help="Path to dataset CSV")
    parser.add_argument("--limit", type=int, default=1, help="Max rows when using --csv")
    parser.add_argument(
        "--stages",
        default="1,2,3,4",
        help="Stages to run (e.g. '1,2' for parse-only, '1,2,3,4' for full)",
    )
    parser.add_argument("--model", default=None, help="Override LLM model name")
    parser.add_argument("--no-llm-scope", action="store_true", help="Disable LLM scoping in Stage 3")
    args = parser.parse_args()

    stages = {int(s.strip()) for s in args.stages.split(",")}
    run_scoping = 3 in stages
    run_extraction = 4 in stages

    llm = None
    if run_extraction or (run_scoping and not args.no_llm_scope):
        llm = LLMEngine(model_name=args.model) if args.model else LLMEngine()

    if args.url:
        result = process_filing(
            args.url,
            args.fund,
            llm=llm,
            run_scoping=run_scoping,
            run_extraction=run_extraction,
        )
        if "record" in result:
            print("\n=== EXTRACTED RECORD ===")
            print(json.dumps(result["record"], indent=2))
        return

    if args.csv:
        df = pd.read_csv(args.csv, low_memory=False)
        df = df.dropna(subset=["Report_Link"]).head(args.limit)
        results = []
        for _, row in df.iterrows():
            try:
                r = process_csv_row(
                    row,
                    llm=llm,
                    run_scoping=run_scoping,
                    run_extraction=run_extraction,
                )
                results.append(r)
            except Exception as e:
                print(f"ERROR on row {row.get('ID_line')}: {e}")
        summary_path = EXTRACTED_DIR / "batch_summary.json"
        summary_path.write_text(
            json.dumps(
                [{"link": r["report_link"], "strategy": r.get("scope_strategy"),
                  "record": r.get("record")} for r in results],
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
        print(f"\nBatch complete: {len(results)} filings → {summary_path}")
        return

    parser.print_help()
    sys.exit(1)


if __name__ == "__main__":
    main()
