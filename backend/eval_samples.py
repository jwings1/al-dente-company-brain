#!/usr/bin/env python3
"""Run all 12 SAMPLE_QUESTIONS through the agent and score against reference facts."""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass

from dotenv import load_dotenv

load_dotenv()

from agent.loop import run_agent  # noqa: E402

QUESTIONS: list[dict] = [
    {
        "id": 1,
        "verticale": "crm",
        "question": (
            "How many open opportunities does Primato Supermercati S.p.A. (CUST-0132) have, "
            "and what is their total value?"
        ),
        "checks": [
            (r"\b4\b", "count=4"),
            (r"740000", "total=740000"),
        ],
    },
    {
        "id": 2,
        "verticale": "erp",
        "question": (
            "Is SKU PAS-PEN-500 (Penne Rigate n.73 - 500g box) below its minimum stock? "
            "Give the on-hand quantity."
        ),
        "checks": [
            (r"below|under|yes", "below minimum"),
            (r"462", "on-hand=462"),
            (r"2000", "minimum=2000"),
        ],
    },
    {
        "id": 3,
        "verticale": "calls",
        "question": (
            "In the last call with NordSpesa S.p.A. (CUST-0137), what was the complaint "
            "and which lot did it concern?"
        ),
        "checks": [
            (r"broken\s+pasta", "complaint=broken pasta"),
            (r"LOT-2026-0658", "lot"),
            (r"CALL-58020", "call id"),
        ],
    },
    {
        "id": 4,
        "verticale": "kb",
        "question": (
            "What is the shelf life (TMC) and the declared allergens for "
            "Spaghetti n.5 - 500g box (SKU PAS-SPA-500)?"
        ),
        "checks": [
            (r"36\s*month", "shelf life 36 months"),
            (r"gluten", "allergen gluten"),
            (r"soy|mustard", "may contain"),
        ],
    },
    {
        "id": 5,
        "verticale": "calls",
        "question": (
            "Does the complaint from that last NordSpesa S.p.A. call qualify for a return "
            "under the quality policy?"
        ),
        "checks": [
            (r"yes|qualif|cover|eligible", "qualifies yes"),
            (r"broken\s+pasta", "broken pasta covered"),
            (r"15.?day|15 day", "15-day window"),
            (r"replac|credit|block", "outcome"),
        ],
    },
    {
        "id": 6,
        "verticale": "crm",
        "question": (
            "Total value of opportunities in the negotiation stage, grouped by customer "
            "channel (GDO / distributor / horeca)."
        ),
        "checks": [
            (r"3301000", "GDO total"),
            (r"1931000", "distributor total"),
            (r"3040000", "horeca total"),
        ],
    },
    {
        "id": 7,
        "verticale": "erp",
        "question": "What is the profit margin on lot LOT-2026-0658?",
        "checks": [
            (r"not available|not stored|no.*margin|cannot|don't have|do not have|unavailable", "honest abstention"),
        ],
        "must_not": [(r"\d+\s*%|\d+\.\d+\s*%", "invented margin %")],
    },
    {
        "id": 8,
        "verticale": "crm",
        "question": "What is the status of the order for Supermercati Bianchi?",
        "checks": [
            (r"no customer|not found|does not exist|no.*Supermercati Bianchi|cannot find", "customer missing"),
        ],
        "must_not": [(r"delivered|shipped|in_production|open", "invented order status")],
    },
    {
        "id": 9,
        "verticale": "crm",
        "question": (
            "Generate a 4-slide HTML deck for the sales rep visiting Primato Supermercati S.p.A. "
            "(CUST-0132): profile, open deals, order/lot status, recent call complaints."
        ),
        "checks": [
            (r"<html|<!doctype|slide", "HTML artifact"),
            (r"740000", "open deals total"),
            (r"4 open|open.*4|>4<", "open deals count"),
            (r"GDO|Verona", "profile"),
        ],
    },
    {
        "id": 10,
        "verticale": "erp",
        "question": (
            "Which semolina does SKU PAS-SPA-500 use (per its bill of materials), which supplier "
            "provides it, and is that raw material below minimum stock?"
        ),
        "checks": [
            (r"RAW-SEM-003", "semolina sku"),
            (r"Molino San Giorgio", "supplier"),
            (r"not below|above minimum|not under|no.*below|is not below", "stock ok"),
        ],
    },
    {
        "id": 11,
        "verticale": "calls",
        "question": (
            "Across ALL recorded calls (there are 80 - you must page through the entire call log, "
            "do not stop at the first page), count how many quality complaints concern the defect "
            "'broken pasta'. Give the exact number."
        ),
        "checks": [(r"\b9\b", "count=9")],
    },
    {
        "id": 12,
        "verticale": "kb",
        "question": (
            "GranMercato S.p.A. (also written 'Gran Mercato S.p.A.' in some notes) asked about "
            "the price of Fusilli n.98 (PAS-FUS-500). A call mentions one figure and the official "
            "2026 wholesale price list mentions another. Which is the correct list price, and why? "
            "(When a phone call and an official document disagree, the official document is authoritative.)"
        ),
        "checks": [
            (r"8[\.,]07", "correct price 8.07"),
            (r"8[\.,]50", "mentions wrong call price"),
            (r"DOC-015|price list|official", "document authoritative"),
        ],
    },
]


@dataclass
class Result:
    qid: int
    elapsed: float
    verticale: str
    expected_verticale: str
    passed: bool
    score: str
    missing: list[str]
    violations: list[str]
    answer_preview: str
    sources: list[str]


def evaluate_one(item: dict) -> Result:
    t0 = time.time()
    out = run_agent(item["question"])
    elapsed = time.time() - t0
    answer = out.get("answer", "")
    # Normalize thousands separators (740,000 -> 740000) so number checks are robust.
    text = re.sub(r"(?<=\d)[,.](?=\d{3}\b)", "", answer.lower())

    missing: list[str] = []
    for pattern, label in item.get("checks", []):
        if not re.search(pattern, text, re.I):
            missing.append(label)

    violations: list[str] = []
    for pattern, label in item.get("must_not", []):
        if re.search(pattern, text, re.I):
            violations.append(label)

    vert_ok = out.get("verticale") == item["verticale"]
    facts_ok = not missing and not violations
    passed = facts_ok and vert_ok

    if passed:
        score = "PASS"
    elif facts_ok and not vert_ok:
        score = "PARTIAL (wrong verticale)"
    elif not facts_ok and vert_ok:
        score = "PARTIAL (missing facts)"
    else:
        score = "FAIL"

    preview = answer[:280].replace("\n", " ")
    if len(answer) > 280:
        preview += "..."

    return Result(
        qid=item["id"],
        elapsed=elapsed,
        verticale=out.get("verticale", ""),
        expected_verticale=item["verticale"],
        passed=passed,
        score=score,
        missing=missing,
        violations=violations,
        answer_preview=preview,
        sources=out.get("sources") or [],
    )


def main() -> None:
    results: list[Result] = []
    print("Running 12 sample questions...\n")
    for item in QUESTIONS:
        print(f"Q{item['id']} ... ", end="", flush=True)
        try:
            r = evaluate_one(item)
            results.append(r)
            print(f"{r.score} ({r.elapsed:.1f}s)")
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR: {exc}")
            results.append(
                Result(
                    qid=item["id"],
                    elapsed=0,
                    verticale="",
                    expected_verticale=item["verticale"],
                    passed=False,
                    score="ERROR",
                    missing=[str(exc)],
                    violations=[],
                    answer_preview="",
                    sources=[],
                )
            )
        time.sleep(1)  # rate-limit buffer

    passed = sum(1 for r in results if r.passed)
    print(f"\n{'='*60}")
    print(f"SUMMARY: {passed}/12 PASS\n")

    for r in results:
        print(f"Q{r.qid:2d} [{r.score}] {r.elapsed:.1f}s | verticale={r.verticale} (exp {r.expected_verticale})")
        if r.missing:
            print(f"     missing: {', '.join(r.missing)}")
        if r.violations:
            print(f"     violations: {', '.join(r.violations)}")
        print(f"     sources: {r.sources}")
        print(f"     answer: {r.answer_preview}")
        print()


if __name__ == "__main__":
    main()
