"""Tool definitions and execution for the agent loop."""

from __future__ import annotations

import json
from typing import Any

from agent import api_client, artifacts
from agent.kb import get_kb

# Tracks sources used during a run for verticale inference.
_run_sources: list[str] = []
_run_verticale_weight: dict[str, float] = {"crm": 0.0, "erp": 0.0, "calls": 0.0, "kb": 0.0}

# crm/customers is usually a premise/identity check, not the heart of the
# answer; weight it low so it does not dominate verticale inference.
_LOW_WEIGHT_ENDPOINTS = ("crm/customers",)

# Tools that produce a finished deliverable. When the model calls one, the loop
# returns its output directly instead of feeding a large artifact back through
# another (slow) LLM turn.
ARTIFACT_TOOLS = {"build_customer_deck", "build_low_stock_report", "generate_file_artifact"}


def reset_run_tracking() -> None:
    global _run_sources, _run_verticale_weight
    _run_sources = []
    _run_verticale_weight = {"crm": 0.0, "erp": 0.0, "calls": 0.0, "kb": 0.0}


def get_run_sources() -> list[str]:
    return list(dict.fromkeys(_run_sources))


def infer_verticale(llm_choice: str | None = None) -> str:
    """Pick the dominant vertical.

    Trust the model's semantic choice when it actually used that vertical;
    otherwise fall back to the highest-weighted vertical from tool usage.
    """
    used = {k for k, v in _run_verticale_weight.items() if v > 0}
    if llm_choice in _run_verticale_weight and llm_choice in used:
        return llm_choice
    if used:
        return max(_run_verticale_weight, key=_run_verticale_weight.get)  # type: ignore[arg-type]
    return llm_choice if llm_choice in _run_verticale_weight else "crm"


def _track(endpoint: str) -> None:
    endpoint = endpoint.lstrip("/")
    _run_sources.append(endpoint)
    weight = 0.4 if endpoint.startswith(_LOW_WEIGHT_ENDPOINTS) else 1.0
    if endpoint.startswith("crm/"):
        _run_verticale_weight["crm"] += weight
    elif endpoint.startswith("erp/"):
        _run_verticale_weight["erp"] += weight
    elif endpoint.startswith("calls/") or endpoint == "calls":
        _run_verticale_weight["calls"] += weight


def _track_kb(doc_id: str) -> None:
    _run_sources.append(doc_id)
    _run_verticale_weight["kb"] += 1.0


def _truncate(data: Any, max_chars: int = 12000) -> Any:
    text = json.dumps(data, ensure_ascii=False, default=str)
    if len(text) <= max_chars:
        return data
    return {"truncated": True, "preview": text[:max_chars] + "..."}


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "api_get",
            "description": "Fetch a single API resource by path, e.g. crm/customers/CUST-0132 or calls/CALL-58020.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "API path without leading slash."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "api_list",
            "description": (
                "List API records with optional filters. Set fetch_all=true to paginate through "
                "every page (required for aggregates). Endpoints: crm/customers, crm/opportunities, "
                "crm/orders, crm/invoices, calls, erp/production-orders, erp/inventory, "
                "erp/suppliers, erp/bom, erp/shipments."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "endpoint": {"type": "string"},
                    "params": {
                        "type": "object",
                        "description": "Query filters (exact match, case-sensitive).",
                        "additionalProperties": True,
                    },
                    "fetch_all": {
                        "type": "boolean",
                        "description": "If true, paginate until all records are retrieved.",
                        "default": True,
                    },
                },
                "required": ["endpoint"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_call_transcript",
            "description": (
                "Fetch call transcript segments. Use search= to extract relevant parts instead of "
                "downloading the full transcript."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "call_id": {"type": "string"},
                    "search": {"type": "string", "description": "Keyword filter on segments."},
                    "fetch_all": {
                        "type": "boolean",
                        "description": "Only set true when you need every segment.",
                        "default": False,
                    },
                },
                "required": ["call_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "count_records",
            "description": "Count records matching filters using pagination.total (does not download all rows).",
            "parameters": {
                "type": "object",
                "properties": {
                    "endpoint": {"type": "string"},
                    "params": {"type": "object", "additionalProperties": True},
                },
                "required": ["endpoint"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "sum_field",
            "description": (
                "Fetch all matching records (paginated) and sum a numeric field in Python. "
                "Use for totals like opportunity value (field value_eur)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "endpoint": {"type": "string"},
                    "field": {"type": "string", "description": "Numeric field to sum, e.g. value_eur."},
                    "params": {"type": "object", "additionalProperties": True},
                },
                "required": ["endpoint", "field"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "group_sum_by_customer_channel",
            "description": (
                "Sum a numeric field on CRM opportunities/orders grouped by customer channel "
                "(GDO / distributor / horeca). Joins with crm/customers in code."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "endpoint": {"type": "string", "default": "crm/opportunities"},
                    "value_field": {"type": "string", "default": "value_eur"},
                    "params": {"type": "object", "additionalProperties": True},
                },
                "required": ["params"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "count_calls",
            "description": (
                "Scan the ENTIRE call log (auto-paginated) and count calls whose topic/summary "
                "contains a substring, e.g. 'broken pasta'. Optional filters type (sales/support) "
                "and outcome (complaint_open/follow_up/order_placed/resolved). Returns the exact "
                "count and the matching calls. Use this for 'how many calls about X' questions."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "contains": {"type": "string", "description": "Substring matched against topic+summary (case-insensitive)."},
                    "type": {"type": "string"},
                    "outcome": {"type": "string"},
                },
                "required": ["contains"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_customer",
            "description": (
                "Find CRM customers by name (uses the correct 'search' filter; efficient). Returns "
                "matches with id, company_name, channel, city, status. Use this to resolve a customer "
                "name to its id and to verify a customer exists before answering about it. If it "
                "returns found=false, the customer does not exist in the CRM."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Customer name or fragment."},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_call_transcripts",
            "description": (
                "Surgically extract transcript snippets matching a term across a customer's calls "
                "(or one specific call). Use for 'a call mentioned figure X' questions: pass the "
                "customer_id and a search term (the product name, 'euro', 'price', or the digits) "
                "to find the exact spoken figure without downloading whole transcripts. Provide "
                "customer_id OR call_id."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "search": {"type": "string", "description": "Term to find in transcript segments."},
                    "customer_id": {"type": "string"},
                    "call_id": {"type": "string"},
                },
                "required": ["search"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_customer_deck",
            "description": (
                "Build a ready 4-slide HTML sales deck for a customer (profile, open deals with "
                "count+total value, order/lot status, recent call complaints), with all real "
                "figures injected. Use for 'generate a deck/briefing for the rep visiting <customer>'. "
                "Return the html field as the answer."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "customer_id": {"type": "string", "description": "e.g. CUST-0132"},
                },
                "required": ["customer_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "build_low_stock_report",
            "description": (
                "Build a downloadable file listing all products/materials below minimum stock "
                "(real figures pulled live from erp/inventory). Use for requests like 'generate a "
                "PDF/Excel with the products below minimum stock'. format is one of pdf, xlsx, docx. "
                "Returns an absolute artifact_url to put in the response."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "format": {
                        "type": "string",
                        "description": "pdf, xlsx, or docx.",
                        "default": "pdf",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_file_artifact",
            "description": (
                "Generate a downloadable binary file (docx, pdf, pptx, or xlsx) from structured "
                "content you provide. Use ONLY when the question explicitly asks for a downloadable "
                "file in one of those formats and no dedicated builder fits. You MUST first fetch the "
                "real data with the other tools, then pass it here as sections. Returns an absolute "
                "artifact_url to put in the response."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "format": {"type": "string", "description": "docx, pdf, pptx, or xlsx."},
                    "title": {"type": "string"},
                    "subtitle": {"type": "string"},
                    "sections": {
                        "type": "array",
                        "description": (
                            "Ordered content blocks. Each block: {heading, paragraphs[], bullets[], "
                            "table:{columns[], rows[[]]}}. Put real figures here."
                        ),
                        "items": {
                            "type": "object",
                            "properties": {
                                "heading": {"type": "string"},
                                "paragraphs": {"type": "array", "items": {"type": "string"}},
                                "bullets": {"type": "array", "items": {"type": "string"}},
                                "table": {
                                    "type": "object",
                                    "properties": {
                                        "columns": {"type": "array", "items": {"type": "string"}},
                                        "rows": {
                                            "type": "array",
                                            "items": {"type": "array", "items": {}},
                                        },
                                    },
                                },
                            },
                        },
                    },
                },
                "required": ["format", "title", "sections"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_kb_documents",
            "description": (
                "List all knowledge-base documents (doc_id, title, type, SKUs). Cheap manifest to "
                "find the right document before reading it."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge_base",
            "description": (
                "Search company KB documents (whole-doc retrieval). Returns full document text. "
                "SKU codes resolve to the matching product spec sheet; pricing questions also return "
                "the wholesale price list."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "max_results": {"type": "integer", "default": 4},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_kb_document",
            "description": "Fetch a KB document by id, e.g. DOC-015.",
            "parameters": {
                "type": "object",
                "properties": {
                    "doc_id": {"type": "string"},
                },
                "required": ["doc_id"],
            },
        },
    },
]


def execute_tool(name: str, arguments: dict[str, Any]) -> str:
    try:
        if name == "api_get":
            path = arguments["path"]
            _track(path)
            result = api_client.api_get(path)
            return json.dumps(_truncate(result), ensure_ascii=False)

        if name == "api_list":
            endpoint = arguments["endpoint"]
            params = arguments.get("params") or {}
            fetch_all = arguments.get("fetch_all", True)
            _track(endpoint)
            result = api_client.api_list(endpoint, params, fetch_all=fetch_all)
            return json.dumps(_truncate(result), ensure_ascii=False)

        if name == "get_call_transcript":
            call_id = arguments["call_id"]
            _track(f"calls/{call_id}/transcript")
            result = api_client.get_transcript(
                call_id,
                search=arguments.get("search"),
                fetch_all=arguments.get("fetch_all", False),
            )
            return json.dumps(_truncate(result), ensure_ascii=False)

        if name == "count_records":
            endpoint = arguments["endpoint"]
            params = arguments.get("params") or {}
            _track(endpoint)
            result = api_client.count_records(endpoint, params)
            return json.dumps(result, ensure_ascii=False)

        if name == "sum_field":
            endpoint = arguments["endpoint"]
            field = arguments["field"]
            params = arguments.get("params") or {}
            _track(endpoint)
            result = api_client.sum_field(endpoint, field, params)
            return json.dumps(result, ensure_ascii=False)

        if name == "group_sum_by_customer_channel":
            endpoint = arguments.get("endpoint", "crm/opportunities")
            value_field = arguments.get("value_field", "value_eur")
            params = arguments.get("params") or {}
            _track(endpoint)
            result = api_client.group_sum_by_customer_channel(
                endpoint, value_field, params
            )
            return json.dumps(result, ensure_ascii=False)

        if name == "count_calls":
            contains = str(arguments["contains"]).lower()
            ctype = arguments.get("type")
            outcome = arguments.get("outcome")
            _track("calls")
            filters: dict[str, Any] = {}
            if ctype:
                filters["type"] = ctype
            if outcome:
                filters["outcome"] = outcome
            calls = api_client.api_list("calls", filters, fetch_all=True)["data"]
            matches = [
                c
                for c in calls
                if contains in (str(c.get("topic", "")) + " " + str(c.get("summary", ""))).lower()
            ]
            return json.dumps(
                {
                    "count": len(matches),
                    "exact_answer": len(matches),
                    "note": "Report the 'count' value as the exact number. Do NOT recount the matches list.",
                    "total_calls_scanned": len(calls),
                    "filter_contains": contains,
                    "matching_call_ids": [c.get("id") for c in matches],
                },
                ensure_ascii=False,
            )

        if name == "find_customer":
            query = str(arguments["name"]).strip()
            _track("crm/customers")
            rows = api_client.api_list(
                "crm/customers", {"search": query}, fetch_all=True
            )["data"]
            return json.dumps(
                {
                    "found": bool(rows),
                    "count": len(rows),
                    "query": query,
                    "customers": [
                        {
                            "id": c.get("id"),
                            "company_name": c.get("company_name"),
                            "channel": c.get("channel"),
                            "city": c.get("city"),
                            "status": c.get("status"),
                        }
                        for c in rows
                    ],
                },
                ensure_ascii=False,
            )

        if name == "search_call_transcripts":
            search = str(arguments["search"])
            customer_id = arguments.get("customer_id")
            call_id = arguments.get("call_id")
            _track("calls")
            if call_id:
                target_calls = [{"id": call_id, "topic": None}]
            elif customer_id:
                target_calls = api_client.api_list(
                    "calls", {"customer_id": customer_id}, fetch_all=True
                )["data"]
            else:
                return json.dumps(
                    {"error": "Provide customer_id or call_id to scope the transcript search."}
                )
            matches = []
            for c in target_calls:
                cid = c.get("id")
                t = api_client.get_transcript(cid, search=search)
                segs = t.get("segments", [])
                if segs:
                    _track(f"calls/{cid}/transcript")
                    matches.append(
                        {
                            "call_id": cid,
                            "topic": c.get("topic"),
                            "snippets": [s.get("text") for s in segs[:8]],
                        }
                    )
            return json.dumps(
                {"search": search, "matching_calls": matches}, ensure_ascii=False
            )

        if name == "build_customer_deck":
            customer_id = arguments["customer_id"]
            for ep in ("crm/customers", "crm/opportunities", "crm/orders"):
                _track(ep)
            result = artifacts.build_customer_deck(customer_id)
            return json.dumps(_truncate(result, max_chars=20000), ensure_ascii=False)

        if name == "build_low_stock_report":
            _track("erp/inventory")
            result = artifacts.build_low_stock_report(arguments.get("format", "pdf"))
            return json.dumps(result, ensure_ascii=False)

        if name == "generate_file_artifact":
            result = artifacts.generate_file_artifact(
                fmt=arguments.get("format", "pdf"),
                title=arguments.get("title", "Al Dente report"),
                sections=arguments.get("sections") or [],
                subtitle=arguments.get("subtitle"),
                filename=arguments.get("filename"),
            )
            return json.dumps(result, ensure_ascii=False)

        if name == "list_kb_documents":
            kb = get_kb()
            return json.dumps({"documents": kb.manifest()}, ensure_ascii=False)

        if name == "search_knowledge_base":
            query = arguments["query"]
            max_results = int(arguments.get("max_results", 4))
            kb = get_kb()
            results = kb.search(query, max_results=max_results)
            for r in results:
                _track_kb(r["doc_id"])
            return json.dumps(_truncate(results), ensure_ascii=False)

        if name == "get_kb_document":
            doc_id = arguments["doc_id"]
            kb = get_kb()
            doc = kb.get_by_id(doc_id)
            if doc is None:
                return json.dumps({"error": f"Document {doc_id} not found."})
            _track_kb(doc["doc_id"])
            return json.dumps(_truncate(doc), ensure_ascii=False)

        return json.dumps({"error": f"Unknown tool: {name}"})
    except Exception as exc:  # noqa: BLE001 - return errors to the model
        return json.dumps({"error": str(exc), "tool": name})
