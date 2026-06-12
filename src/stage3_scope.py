"""
src/stage3_scope.py
Fund Scope Filter — Stage 3 of the N-CSR pipeline.

Problem: One N-CSR filing covers an entire fund family (5–20+ funds).
We need only the text relevant to one specific fund (identified by FUND_NAME).

Strategies (tried in order):
  A. Heading boundary — fund name as heading, extract until next same-level heading.
  B. Text window — fund name in body text, extract surrounding window.
  C. LLM scoping (optional) — when A/B fail or section is too short; uses a fast LLM call.
  D. Full document — fund not found; Stage 4 LLM handles attribution with fund name anchor.

Cover-page false positives are handled by scoring ALL heading matches and preferring
candidates with substantial body content after them (not just the first mention).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Optional

from src.config import (
    COVER_PAGE_FRACTION,
    ENABLE_LLM_SCOPING,
    MIN_SECTION_CHARS,
    WINDOW_CHARS,
)
from src.stage2_parse import SemanticElement, elements_to_text

if TYPE_CHECKING:
    from src.stage4_extract import LLMEngine

# TOC lines: "Section Name .............. 12"
_TOC_LINE = re.compile(r"\.{4,}\s*\d+\s*$")
_COVER_PHRASES = {
    "exact name of registrant",
    "address of principal executive",
    "form n-csr",
    "form n-csrs",
    "securities and exchange commission",
    "investment company act file number",
    "zip code",
    "telephone number",
}


def _normalize(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _fund_match_score(fund_name: str, text: str) -> float:
    fund_words = set(_normalize(fund_name).split())
    head_words = set(_normalize(text).split())
    stops = {
        "fund", "the", "a", "of", "and", "inc", "llc", "lp", "class",
        "series", "portfolio", "trust", "shares", "institutional", "investor",
        "advisory", "investments", "management",
    }
    fund_words -= stops
    head_words -= stops
    if not fund_words:
        return 0.0
    return len(fund_words & head_words) / len(fund_words)


def _is_cover_or_toc(elem: SemanticElement) -> bool:
    t = elem.text.lower()
    if _TOC_LINE.search(elem.text):
        return True
    if any(p in t for p in _COVER_PHRASES):
        return True
    if "(exact name" in t or "zip code" in t:
        return True
    return False


def _content_chars_after(
    elements: list[SemanticElement],
    start_idx: int,
    max_elements: int = 80,
) -> int:
    total = 0
    for elem in elements[start_idx + 1 : start_idx + 1 + max_elements]:
        if elem.level == -1:
            continue
        if elem.is_heading and elem.level <= elements[start_idx].level:
            break
        total += len(elem.text)
    return total


def _extract_heading_section(
    elements: list[SemanticElement],
    start_idx: int,
    start_level: int,
    max_chars: int = WINDOW_CHARS,
) -> str:
    section_elements = [elements[start_idx]]
    for elem in elements[start_idx + 1 :]:
        if elem.is_heading and elem.level <= start_level:
            break
        section_elements.append(elem)
    return elements_to_text(section_elements, max_chars=max_chars)


def _find_best_heading_match(
    elements: list[SemanticElement],
    fund_name: str,
    total_text_len: int,
) -> tuple[int, int] | None:
    """
    Score all heading matches; pick the best by match quality + content richness + position.
    """
    cover_cutoff = max(5, int(len(elements) * COVER_PAGE_FRACTION))
    candidates: list[tuple[float, int, int]] = []

    for i, elem in enumerate(elements):
        if not elem.is_heading:
            continue
        if _is_cover_or_toc(elem):
            continue

        score = _fund_match_score(fund_name, elem.text)
        if score < 0.5:
            continue

        content_after = _content_chars_after(elements, i)
        position_bonus = 0.0
        if i >= cover_cutoff or total_text_len < 10_000:
            position_bonus = 0.15
        elif i >= cover_cutoff // 2:
            position_bonus = 0.05

        # Prefer headings with real content (not cover-page name listing)
        content_bonus = min(0.3, content_after / 5000)
        combined = score + position_bonus + content_bonus

        candidates.append((combined, i, elem.level))

    if not candidates:
        return None

    candidates.sort(key=lambda x: x[0], reverse=True)
    best_score, best_idx, best_level = candidates[0]

    # Require minimum match quality
    if best_score < 0.55:
        return None

    return best_idx, best_level


def _find_text_mention(
    full_text: str,
    fund_name: str,
    total_len: int,
) -> int | None:
    cover_cutoff = int(total_len * COVER_PAGE_FRACTION)
    if total_len < 10_000:
        cover_cutoff = 0

    fund_norm = _normalize(fund_name)
    if not fund_norm:
        return None

    text_lower = full_text.lower()
    first_word = fund_norm.split()[0]
    if len(first_word) < 3:
        return None

    positions: list[tuple[int, float]] = []
    start = 0
    while True:
        idx = text_lower.find(first_word, start)
        if idx == -1:
            break
        snippet = _normalize(full_text[idx : idx + len(fund_name) + 40])
        match_score = _fund_match_score(fund_name, snippet)
        if match_score > 0.5:
            positions.append((idx, match_score))
        start = idx + 1
        if len(positions) > 30:
            break

    if not positions:
        return None

    # Prefer later occurrences past cover; among those, prefer best match score
    past_cover = [(i, s) for i, s in positions if i > cover_cutoff]
    pool = past_cover if past_cover else positions
    pool.sort(key=lambda x: (x[1], x[0]), reverse=True)
    return pool[0][0]


def scope_with_llm(
    full_text: str,
    fund_name: str,
    llm: "LLMEngine",
) -> str | None:
    """Strategy C: LLM-assisted fund scoping for Structure B documents."""
    from src.schema import build_scoping_prompt

    # Truncate for scoping call — send first + middle + end if very long
    if len(full_text) > 60_000:
        chunk = (
            full_text[:25_000]
            + "\n\n[... middle omitted ...]\n\n"
            + full_text[len(full_text) // 2 - 5000 : len(full_text) // 2 + 15000]
            + "\n\n[... end section ...]\n\n"
            + full_text[-15_000:]
        )
    else:
        chunk = full_text

    prompt = build_scoping_prompt(fund_name, chunk)
    response = llm.generate(prompt, max_tokens=8192, temperature=0.05)
    response = response.strip()

    if not response or response.upper() == "FUND_NOT_FOUND":
        return None
    if len(response) < MIN_SECTION_CHARS:
        return None
    return response


def get_fund_scope(
    elements: list[SemanticElement],
    fund_name: str,
    llm: Optional["LLMEngine"] = None,
    verbose: bool = False,
) -> tuple[str, str]:
    """
    Main entry point for Stage 3.

    Returns (scoped_text, strategy_used) where strategy_used is one of:
        'heading_boundary', 'text_window', 'llm_scope', 'full_document'
    """
    if not fund_name or not fund_name.strip():
        full = elements_to_text(elements, max_chars=WINDOW_CHARS)
        if verbose:
            print("  [Stage3] No fund name — using full document")
        return full, "full_document"

    full_text = elements_to_text(elements, max_chars=200_000)
    total_len = len(full_text)

    # ── Strategy A: Heading boundary ─────────────────────────────────────────
    result = _find_best_heading_match(elements, fund_name, total_len)
    if result is not None:
        start_idx, level = result
        section = _extract_heading_section(elements, start_idx, level)
        if len(section) >= MIN_SECTION_CHARS:
            if verbose:
                print(
                    f"  [Stage3] Strategy A: heading at element {start_idx} "
                    f"(level {level}), {len(section)} chars"
                )
            return section, "heading_boundary"

    # ── Strategy B: Text window ───────────────────────────────────────────────
    mention_idx = _find_text_mention(full_text, fund_name, total_len)
    if mention_idx is not None:
        start = max(0, mention_idx - 5_000)
        end = min(total_len, mention_idx + WINDOW_CHARS)
        section = full_text[start:end]
        if len(section) >= MIN_SECTION_CHARS:
            if verbose:
                print(
                    f"  [Stage3] Strategy B: mention at char {mention_idx}, "
                    f"{len(section)} chars"
                )
            return section, "text_window"

    # ── Strategy C: LLM scoping ───────────────────────────────────────────────
    if ENABLE_LLM_SCOPING and llm is not None:
        scoped = scope_with_llm(full_text, fund_name, llm)
        if scoped:
            if verbose:
                print(f"  [Stage3] Strategy C: LLM scope, {len(scoped)} chars")
            return scoped, "llm_scope"

    # ── Strategy D: Full document ─────────────────────────────────────────────
    if verbose:
        print(
            f"  [Stage3] Strategy D: fund '{fund_name}' not scoped, "
            f"full document ({total_len} chars, truncated to {WINDOW_CHARS})"
        )
    truncated = elements_to_text(elements, max_chars=WINDOW_CHARS)
    return truncated, "full_document"
