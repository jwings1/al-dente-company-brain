"""HTTP client for the Al Dente mock APIs with pagination support."""

from __future__ import annotations

import os
from typing import Any

import httpx

PAGE_LIMIT = 200


def _base_url() -> str:
    # Read at call time (env may be loaded after this module is imported).
    return os.environ.get("MOCK_API_BASE_URL", "https://aldente.yellowtest.it").rstrip("/")


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {os.environ.get('MOCK_API_TOKEN', '')}"}


def _clean_params(params: dict[str, Any] | None) -> dict[str, Any]:
    if not params:
        return {}
    return {k: v for k, v in params.items() if v is not None and v != ""}


def api_get(path: str) -> dict[str, Any]:
    """GET a single resource (e.g. crm/customers/CUST-0132)."""
    path = path.lstrip("/")
    with httpx.Client(timeout=20.0) as client:
        resp = client.get(f"{_base_url()}/{path}", headers=_headers())
        if resp.status_code == 404:
            return {"not_found": True, "status": 404, "path": path,
                    "message": f"No resource exists at {path}."}
        resp.raise_for_status()
        return resp.json()


def api_list(
    endpoint: str,
    params: dict[str, Any] | None = None,
    *,
    fetch_all: bool = True,
) -> dict[str, Any]:
    """GET a list endpoint; optionally paginate through all results."""
    endpoint = endpoint.lstrip("/")
    params = _clean_params(params)
    limit = min(int(params.get("limit", PAGE_LIMIT)), PAGE_LIMIT)
    offset = int(params.get("offset", 0))

    all_rows: list[Any] = []
    pagination: dict[str, Any] = {}

    with httpx.Client(timeout=20.0) as client:
        while True:
            page_params = {**params, "limit": limit, "offset": offset}
            resp = client.get(
                f"{_base_url()}/{endpoint}",
                params=page_params,
                headers=_headers(),
            )
            resp.raise_for_status()
            body = resp.json()
            rows = body.get("data", [])
            pagination = body.get("pagination", {})
            all_rows.extend(rows)

            if not fetch_all:
                return {"data": rows, "pagination": pagination}

            total = pagination.get("total", len(all_rows))
            offset += limit
            if offset >= total or not rows:
                break

    return {
        "data": all_rows,
        "pagination": {
            "offset": 0,
            "limit": len(all_rows),
            "total": pagination.get("total", len(all_rows)),
        },
    }


def get_transcript(
    call_id: str,
    *,
    search: str | None = None,
    speaker: str | None = None,
    fetch_all: bool = False,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """GET call transcript segments (different envelope from list endpoints)."""
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if search:
        params["search"] = search
    if speaker:
        params["speaker"] = speaker

    path = f"calls/{call_id}/transcript"
    all_segments: list[Any] = []
    pagination: dict[str, Any] = {}

    with httpx.Client(timeout=20.0) as client:
        while True:
            resp = client.get(
                f"{_base_url()}/{path}",
                params=params,
                headers=_headers(),
            )
            resp.raise_for_status()
            body = resp.json()
            segments = body.get("segments", [])
            pagination = body.get("pagination", {})
            all_segments.extend(segments)

            if not fetch_all:
                return {
                    "call_id": body.get("call_id", call_id),
                    "segments": segments,
                    "pagination": pagination,
                }

            total = pagination.get("total", len(all_segments))
            params["offset"] = int(params.get("offset", 0)) + limit
            if params["offset"] >= total or not segments:
                break

    return {
        "call_id": call_id,
        "segments": all_segments,
        "pagination": {
            "offset": 0,
            "limit": len(all_segments),
            "total": pagination.get("total", len(all_segments)),
        },
    }


def count_records(endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """Count records matching filters (uses pagination.total when available)."""
    params = _clean_params(params)
    params.setdefault("limit", 1)
    params["offset"] = 0
    endpoint = endpoint.lstrip("/")
    with httpx.Client(timeout=20.0) as client:
        resp = client.get(
            f"{_base_url()}/{endpoint}",
            params=params,
            headers=_headers(),
        )
        resp.raise_for_status()
        body = resp.json()
    total = body.get("pagination", {}).get("total", len(body.get("data", [])))
    return {"count": total, "endpoint": endpoint, "filters": params}


def sum_field(
    endpoint: str,
    field: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fetch all matching rows and sum a numeric field in Python."""
    result = api_list(endpoint, params, fetch_all=True)
    rows = result["data"]
    total = 0.0
    for row in rows:
        val = row.get(field)
        if val is not None:
            total += float(val)
    return {
        "sum": total,
        "count": len(rows),
        "field": field,
        "endpoint": endpoint.lstrip("/"),
        "filters": _clean_params(params),
    }


def group_sum_by_customer_channel(
    endpoint: str,
    value_field: str,
    params: dict[str, Any] | None = None,
    customer_id_field: str = "customer_id",
) -> dict[str, Any]:
    """Sum values grouped by the customer's channel (crm join in code)."""
    opp_result = api_list(endpoint, params, fetch_all=True)
    rows = opp_result["data"]

    customers = api_list("crm/customers", fetch_all=True)["data"]
    channel_by_id = {c["id"]: c.get("channel", "unknown") for c in customers}

    groups: dict[str, float] = {}
    for row in rows:
        cid = row.get(customer_id_field)
        channel = channel_by_id.get(cid, "unknown")
        val = float(row.get(value_field, 0) or 0)
        groups[channel] = groups.get(channel, 0.0) + val

    return {
        "groups": groups,
        "total_sum": sum(groups.values()),
        "record_count": len(rows),
        "endpoint": endpoint.lstrip("/"),
        "filters": _clean_params(params),
    }
