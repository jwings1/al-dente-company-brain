#!/usr/bin/env python3
"""One-time crawl that compiles the company knowledge graph into static/graph.json.

Nodes: customers, products (finished goods), raw materials, suppliers, KB spec docs.
Edges:
  customer  -[orders]->      product   (from order lines)
  customer  -[complaint]->   product   (from support calls -> related lot -> SKU)
  product   -[bom]->         material  (bill of materials)
  material  -[supplied_by]-> supplier  (raw material supplier_id)
  product   -[spec]->        document  (KB product specification sheet)

The graph is a STRUCTURAL snapshot for the UI; live values (stock, deal totals)
are always answered from the API at query time, never from this file.

Run:  uv run python build_graph.py
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

from agent import api_client  # noqa: E402
from agent.kb import get_kb  # noqa: E402

OUT = Path(__file__).resolve().parent / "static" / "graph.json"


def main() -> None:
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    edge_ids: set[str] = set()

    def add_node(node_id: str, label: str, ntype: str, **extra) -> None:
        if node_id and node_id not in nodes:
            nodes[node_id] = {"data": {"id": node_id, "label": label, "type": ntype, **extra}}

    def add_edge(source: str, target: str, etype: str) -> None:
        if not source or not target or source not in nodes or target not in nodes:
            return
        eid = f"{source}__{etype}__{target}"
        if eid in edge_ids:
            return
        edge_ids.add(eid)
        edges.append({"data": {"id": eid, "source": source, "target": target, "type": etype}})

    print("Fetching customers...")
    customers = api_client.api_list("crm/customers", fetch_all=True)["data"]
    for c in customers:
        add_node(
            c["id"], c.get("company_name", c["id"]), "customer",
            channel=c.get("channel"), city=c.get("city"), status=c.get("status"),
        )

    print("Fetching finished goods...")
    finished = api_client.api_list("erp/inventory", {"type": "finished_good"}, fetch_all=True)["data"]
    for p in finished:
        add_node(
            p["sku"], p.get("description", p["sku"]), "product",
            on_hand=p.get("on_hand"), min_stock=p.get("min_stock"), below_min=p.get("below_min"),
        )

    print("Fetching raw materials...")
    raws = api_client.api_list("erp/inventory", {"type": "raw_material"}, fetch_all=True)["data"]
    for m in raws:
        add_node(
            m["sku"], m.get("description", m["sku"]), "material",
            on_hand=m.get("on_hand"), below_min=m.get("below_min"),
        )

    print("Fetching suppliers...")
    suppliers = api_client.api_list("erp/suppliers", fetch_all=True)["data"]
    for s in suppliers:
        add_node(s["id"], s.get("name", s["id"]), "supplier", category=s.get("category"), city=s.get("city"))

    # material -> supplier
    for m in raws:
        add_edge(m["sku"], m.get("supplier_id"), "supplied_by")

    # KB spec documents -> product
    kb = get_kb()
    for doc in kb.documents:
        if doc.is_spec and doc.skus:
            add_node(doc.doc_id, doc.title, "document", doc_type=doc.doc_type)
            for sku in doc.skus:
                if sku in nodes:
                    add_edge(sku, doc.doc_id, "spec")

    # product -> material via BOM (one call per finished SKU)
    print(f"Fetching BOM for {len(finished)} products...")
    for p in finished:
        sku = p["sku"]
        try:
            bom_rows = api_client.api_list("erp/bom", {"sku": sku}, fetch_all=True)["data"]
        except Exception:  # noqa: BLE001
            continue
        for row in bom_rows:
            for comp in row.get("components", []):
                raw_sku = comp.get("raw_sku")
                if raw_sku and raw_sku not in nodes:
                    add_node(raw_sku, comp.get("description", raw_sku), "material")
                add_edge(sku, raw_sku, "bom")

    # customer -> product via order lines
    print("Fetching orders...")
    orders = api_client.api_list("crm/orders", fetch_all=True)["data"]
    for o in orders:
        cid = o.get("customer_id")
        for line in o.get("lines", []):
            sku = line.get("sku")
            if sku and sku not in nodes:
                add_node(sku, line.get("description", sku), "product")
            add_edge(cid, sku, "orders")

    # customer -> product via complaints (calls -> related lot -> SKU)
    print("Fetching production orders + calls for complaint links...")
    prod_orders = api_client.api_list("erp/production-orders", fetch_all=True)["data"]
    lot_to_sku = {po["id"]: po.get("sku") for po in prod_orders}
    calls = api_client.api_list("calls", fetch_all=True)["data"]
    for call in calls:
        if "complaint" not in str(call.get("outcome", "")).lower():
            continue
        sku = lot_to_sku.get(call.get("related_lot_id"))
        if sku:
            add_edge(call.get("customer_id"), sku, "complaint")

    type_counts: dict[str, int] = {}
    for n in nodes.values():
        t = n["data"]["type"]
        type_counts[t] = type_counts.get(t, 0) + 1
    edge_counts: dict[str, int] = {}
    for e in edges:
        t = e["data"]["type"]
        edge_counts[t] = edge_counts.get(t, 0) + 1

    graph = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "stats": {
            "nodes": len(nodes),
            "edges": len(edges),
            "node_types": type_counts,
            "edge_types": edge_counts,
        },
        "elements": {"nodes": list(nodes.values()), "edges": edges},
    }

    OUT.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nWrote {OUT}")
    print(f"  nodes: {len(nodes)} {type_counts}")
    print(f"  edges: {len(edges)} {edge_counts}")


if __name__ == "__main__":
    main()
