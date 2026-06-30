"""LLM agent loop for POST /ask."""

from __future__ import annotations

import json
import os
import re
import time
from typing import Any

from openai import OpenAI

from agent.tools import (
    ARTIFACT_TOOLS,
    TOOL_DEFINITIONS,
    execute_tool,
    get_run_sources,
    infer_verticale,
    reset_run_tracking,
)

MAX_STEPS = 7
TIMEOUT_SEC = 25
FINALIZE_AFTER_SEC = 14  # force a tool-free final answer once budget is reached

SYSTEM_PROMPT = """You are the company brain of Al Dente S.r.l., a pasta manufacturer.
Answer questions using ONLY the provided tools (Al Dente APIs + knowledge base documents).
Never invent facts. If a figure is not present in the sources, say it is not available.

Data rules:
- Fetch real data with tools before answering. Be efficient: prefer one targeted, filtered call.
- For counts/totals/aggregates use count_records, sum_field, group_sum_by_customer_channel, or
  count_calls — never do arithmetic yourself.
- Opportunity monetary values use field value_eur. Open opportunities = stage qualification OR negotiation.
- For 'how many calls about X' use count_calls (it scans the whole call log) and report its 'count'
  value verbatim as the exact number; do not recount or adjust it.
- For a customer sales deck/briefing use build_customer_deck and return its html as the answer.
- Downloadable files: for 'products below minimum stock' as a PDF/Excel/Word file use
  build_low_stock_report(format). For any other explicit docx/pdf/pptx/xlsx request, fetch the real
  data first, then call generate_file_artifact with the figures. Put the returned artifact_url in the
  response; never claim a file exists without calling the builder.
- KB: use list_kb_documents / search_knowledge_base / get_kb_document. A product SKU resolves to its
  spec sheet (shelf life, allergens); pricing questions use the wholesale price list. When an official
  document and a phone call disagree, the official document is authoritative.
- Returns/quality complaints (DOC-011): when judging if a complaint qualifies for a return, state
  whether the defect is covered, the 15-day window, the required evidence (lot number + photo), AND the
  outcome — replacement or credit note on the lot value, plus that the affected lot is blocked.
- For a value-discrepancy question ("a call says one figure, a document says another"), extract BOTH
  figures: call search_call_transcripts with the customer_id and a term (the product name or "euro")
  to get the spoken figure(s), and read the official document. Report both values, then state which is
  authoritative and which is incorrect.

Honesty (traps exist):
- To resolve or verify a customer by name use find_customer (efficient, correct filter). If it returns
  found=false, state explicitly "There is no customer named X in the CRM" — do not invent a status.
- API list filters are exact-match and limited (e.g. crm/customers only filters by search/channel/status);
  an unknown filter is ignored and returns unfiltered data, so do not rely on guessed parameter names.
- Some metrics (e.g. profit margin, cost) are not stored anywhere. If after checking the relevant
  source the field is absent, state clearly the figure is not available — do NOT guess. One or two
  checks are enough to conclude a metric is not available.

Verticale = the source the question is fundamentally ABOUT (the dominant source), not every source touched:
- crm: customers, opportunities, orders, invoices.
- erp: production lots, inventory, suppliers, bill of materials, shipments.
- calls: anything centered on a phone call / complaint / negotiation (even if you also read a KB policy).
- kb: questions answered primarily by the documents (specs, allergens, policies, price list).

Completeness: always include the specific record identifiers you used (call id like CALL-#####, lot id,
order id, SKU, document id) and the key figures, so the answer is fully traceable. Answer every part of
a multi-part question.

When you have enough data, respond with ONLY a JSON object (no markdown fences, no extra text):
{
  "answer": "<natural language answer or inline HTML artifact>",
  "verticale": "<one of: crm, erp, calls, kb>",
  "artifact_url": null
}

Do not include a sources field — the system tracks sources from tool calls.
Numbers in the answer may use thousands separators normally (e.g. 740,000 EUR)."""

FINALIZE_NUDGE = (
    "Stop calling tools now. Using only the data already gathered above, give your final answer "
    "as the JSON object {\"answer\", \"verticale\", \"artifact_url\"}. If a requested figure was not "
    "found in the sources, state clearly that it is not available — do not invent it."
)


def _get_client() -> OpenAI:
    return OpenAI(
        api_key=os.environ["LLM_API_KEY"],
        base_url=os.environ["LLM_BASE_URL"],
    )


def _complete(client: OpenAI, **kwargs: Any) -> Any:
    """Call the chat completion API with a short retry/backoff on transient errors."""
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            return client.chat.completions.create(**kwargs)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt == 0:
                time.sleep(0.6)
    raise last_exc  # type: ignore[misc]


def _extract_content(message: Any) -> str:
    content = getattr(message, "content", None) or ""
    if not content and hasattr(message, "model_extra"):
        content = (message.model_extra or {}).get("reasoning_content") or ""
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
            elif hasattr(block, "text"):
                parts.append(block.text)
        content = "".join(parts)
    return str(content).strip()


def _parse_final_json(text: str) -> dict[str, Any] | None:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
        if isinstance(obj, dict) and "answer" in obj:
            return obj
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{[\s\S]*\"answer\"[\s\S]*\}", text)
    if match:
        try:
            obj = json.loads(match.group(0))
            if isinstance(obj, dict) and "answer" in obj:
                return obj
        except json.JSONDecodeError:
            return None
    return None


def run_agent(question: str) -> dict[str, Any]:
    reset_run_tracking()
    model = os.environ.get("MODEL", "")
    if not model:
        return _fallback("MODEL is not configured.")

    client = _get_client()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": question},
    ]
    start = time.monotonic()
    last_text = ""

    for step in range(MAX_STEPS):
        elapsed = time.monotonic() - start
        if elapsed > TIMEOUT_SEC:
            break

        # When the budget is nearly spent (or steps run out), force one final
        # tool-free turn so the model concludes (crucial for trap questions).
        force_final = elapsed > FINALIZE_AFTER_SEC or step == MAX_STEPS - 1

        try:
            if force_final:
                messages.append({"role": "user", "content": FINALIZE_NUDGE})
                response = _complete(
                    client,
                    model=model,
                    messages=messages,
                    temperature=0.1,
                )
            else:
                response = _complete(
                    client,
                    model=model,
                    messages=messages,
                    tools=TOOL_DEFINITIONS,
                    tool_choice="auto",
                    temperature=0.1,
                )
        except Exception as exc:  # noqa: BLE001
            return _fallback(f"I cannot answer right now: {exc}")

        choice = response.choices[0].message
        last_text = _extract_content(choice)
        tool_calls = [] if force_final else (getattr(choice, "tool_calls", None) or [])

        if force_final:
            parsed = _parse_final_json(last_text)
            if parsed:
                return {
                    "answer": str(parsed["answer"]),
                    "sources": get_run_sources(),
                    "verticale": infer_verticale(parsed.get("verticale")),
                    "artifact_url": parsed.get("artifact_url"),
                }
            return {
                "answer": last_text or "I could not complete the answer within the time limit.",
                "sources": get_run_sources(),
                "verticale": infer_verticale(),
                "artifact_url": None,
            }

        assistant_msg: dict[str, Any] = {"role": "assistant", "content": last_text or None}
        if tool_calls:
            assistant_msg["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in tool_calls
            ]
        messages.append(assistant_msg)

        if not tool_calls:
            parsed = _parse_final_json(last_text)
            if parsed:
                verticale = infer_verticale(parsed.get("verticale"))
                return {
                    "answer": str(parsed["answer"]),
                    "sources": get_run_sources(),
                    "verticale": verticale,
                    "artifact_url": parsed.get("artifact_url"),
                }
            if last_text:
                return {
                    "answer": last_text,
                    "sources": get_run_sources(),
                    "verticale": infer_verticale(),
                    "artifact_url": None,
                }
            break

        for tc in tool_calls:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            result = execute_tool(tc.function.name, args)

            # A finished deliverable: return it directly instead of paying for
            # another LLM turn to echo a large artifact (keeps us under 30s).
            if tc.function.name in ARTIFACT_TOOLS:
                shortcut = _artifact_shortcut(result)
                if shortcut is not None:
                    return shortcut

            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": result,
                }
            )

    if last_text:
        parsed = _parse_final_json(last_text)
        if parsed:
            return {
                "answer": str(parsed["answer"]),
                "sources": get_run_sources(),
                "verticale": infer_verticale(parsed.get("verticale")),
                "artifact_url": parsed.get("artifact_url"),
            }
        return {
            "answer": last_text,
            "sources": get_run_sources(),
            "verticale": infer_verticale(),
            "artifact_url": None,
        }

    return _fallback("I could not complete the answer within the time limit.")


def _artifact_shortcut(result: str) -> dict[str, Any] | None:
    """Turn an artifact tool result into a final /ask response, if it is one."""
    try:
        data = json.loads(result)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(data, dict) or data.get("error"):
        return None

    if data.get("html"):
        return {
            "answer": str(data["html"]),
            "sources": get_run_sources(),
            "verticale": infer_verticale(data.get("verticale")),
            "artifact_url": None,
        }

    if data.get("artifact_url"):
        summary = data.get("summary") or (
            f"The requested {data.get('format', 'file')} has been generated. "
            "Download it from the link below."
        )
        return {
            "answer": f"{summary}\n\n{data['artifact_url']}",
            "sources": get_run_sources(),
            "verticale": infer_verticale(data.get("verticale")),
            "artifact_url": data["artifact_url"],
        }
    return None


def _fallback(message: str) -> dict[str, Any]:
    return {
        "answer": message,
        "sources": get_run_sources(),
        "verticale": infer_verticale() if get_run_sources() else "crm",
        "artifact_url": None,
    }
