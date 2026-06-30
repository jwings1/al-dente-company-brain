"""Deterministic artifact builders.

These fetch the real data and inject it into a fixed template so the facts are
guaranteed to be present (the LLM polishing prose can drop numbers; code does not).
"""

from __future__ import annotations

import html
import os
import re
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import quote

from agent import api_client

OPEN_STAGES = {"qualification", "negotiation"}

_STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
_FILES_DIR = _STATIC_DIR / "files"
_PASTA_SVG = (_STATIC_DIR / "pasta-texture.svg").read_text(encoding="utf-8")


def _pasta_data_uri(stroke: str, opacity: str) -> str:
    """Inline the pasta texture as a recolored data URI (self-contained decks)."""
    svg = _PASTA_SVG.replace('stroke="#EAE6DC"', f'stroke="{stroke}"')
    svg = svg.replace('opacity="0.055"', f'opacity="{opacity}"')
    return "data:image/svg+xml," + quote(svg, safe="")

# Brand palette reused across binary artifacts.
_BRAND_BLU = (19, 41, 75)
_BRAND_ROSSO = (200, 16, 46)
_BRAND_GRANO = (224, 165, 38)
_BRAND_INK = (26, 24, 20)


def _eur(value: float) -> str:
    return f"{value:,.0f} EUR"


def _public_base_url() -> str:
    return os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")


def _new_artifact_path(prefix: str, ext: str) -> tuple[Path, str]:
    """Return (absolute filesystem path, absolute public URL) for a new file."""
    _FILES_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^a-z0-9]+", "-", prefix.lower()).strip("-") or "artifact"
    name = f"{safe}-{uuid.uuid4().hex[:8]}.{ext}"
    return _FILES_DIR / name, f"{_public_base_url()}/files/{name}"


def _esc(value: Any) -> str:
    return html.escape(str(value if value is not None else "-"))


def build_customer_deck(customer_id: str) -> dict[str, Any]:
    """Build a 4-slide HTML sales deck for a customer, with real figures."""
    try:
        customer = api_client.api_get(f"crm/customers/{customer_id}")
    except Exception:  # noqa: BLE001
        return {"error": f"Customer {customer_id} not found in CRM.", "sources": ["crm/customers"]}

    opps = api_client.api_list(
        "crm/opportunities", {"customer_id": customer_id}, fetch_all=True
    )["data"]
    open_opps = [o for o in opps if o.get("stage") in OPEN_STAGES]
    open_total = sum(float(o.get("value_eur", 0) or 0) for o in open_opps)

    orders = api_client.api_list(
        "crm/orders", {"customer_id": customer_id}, fetch_all=True
    )["data"]
    prod_orders = api_client.api_list(
        "erp/production-orders", {"customer_id": customer_id}, fetch_all=True
    )["data"]
    calls = api_client.api_list(
        "calls", {"customer_id": customer_id}, fetch_all=True
    )["data"]
    complaints = [
        c
        for c in calls
        if "complaint" in (str(c.get("outcome", "")) + str(c.get("topic", ""))).lower()
    ]

    name = customer.get("company_name", customer_id)
    contact = customer.get("contact", {}) or {}

    sources = [
        f"crm/customers/{customer_id}",
        "crm/opportunities",
        "crm/orders",
        "erp/production-orders",
        "calls",
    ]

    facts = {
        "company_name": name,
        "channel": customer.get("channel"),
        "city": customer.get("city"),
        "status": customer.get("status"),
        "open_opportunities": len(open_opps),
        "open_opportunities_value_eur": open_total,
        "orders_count": len(orders),
        "production_orders_count": len(prod_orders),
        "complaints_count": len(complaints),
    }

    # --- Slide markup -----------------------------------------------------
    deals_rows = "".join(
        f"<tr><td>{_esc(o.get('id'))}</td><td>{_esc(o.get('title'))}</td>"
        f"<td>{_esc(o.get('stage'))}</td><td style='text-align:right'>{_eur(float(o.get('value_eur', 0) or 0))}</td></tr>"
        for o in open_opps
    ) or "<tr><td colspan='4'>No open opportunities on record.</td></tr>"

    if orders or prod_orders:
        order_rows = "".join(
            f"<tr><td>{_esc(o.get('id'))}</td><td>{_esc(o.get('status'))}</td><td>{_esc(o.get('order_date', o.get('created_at', '-')))}</td></tr>"
            for o in orders
        )
        lot_rows = "".join(
            f"<tr><td>{_esc(p.get('id'))}</td><td>{_esc(p.get('sku'))}</td><td>{_esc(p.get('status'))}</td></tr>"
            for p in prod_orders
        )
        order_block = (
            f"<table><tr><th>Order</th><th>Status</th><th>Date</th></tr>{order_rows}</table>"
            if orders
            else "<p>No orders on record.</p>"
        )
        lot_block = (
            f"<table><tr><th>Lot / prod. order</th><th>SKU</th><th>Status</th></tr>{lot_rows}</table>"
            if prod_orders
            else "<p>No production lots on record.</p>"
        )
    else:
        order_block = "<p>No orders on record for this customer.</p>"
        lot_block = "<p>No production lots on record for this customer.</p>"

    if complaints:
        complaint_rows = "".join(
            f"<li><strong>{_esc(c.get('id'))}</strong> ({_esc(c.get('date'))}): "
            f"{_esc(c.get('topic'))} — lot {_esc(c.get('related_lot_id'))}</li>"
            for c in complaints
        )
        complaints_block = f"<ul>{complaint_rows}</ul>"
    else:
        complaints_block = "<p>No complaints on record for this customer.</p>"

    pasta_light = _pasta_data_uri("#EAE6DC", "0.06")  # over the dark cover band
    pasta_dark = _pasta_data_uri("#1A1814", "0.04")   # over the cream body

    deck = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Sales briefing — {_esc(name)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Fraunces:ital,opsz,wght@0,9..144,400..700;1,9..144,400..600&family=Inter:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
  :root {{
    --rosso:#D81E2C; --grano:#D8A53A; --ink:#1A1814; --muted:#74705F;
    --cream:#F4EFE4; --panna:#FBF8F1; --line:#E6DFD0; --night:#131316;
    --serif:"Fraunces","Playfair Display",Georgia,serif;
    --sans:"Inter",ui-sans-serif,system-ui,sans-serif;
    --mono:ui-monospace,"SF Mono",Menlo,monospace;
  }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: var(--sans); margin: 0; color: var(--ink);
    background-color: var(--cream);
    background-image: url("{pasta_dark}"); background-size: 560px 560px; }}
  .deck {{ max-width: 880px; margin: 0 auto; padding: 32px 20px 56px; }}

  /* Cover band — subtle mesh + pasta texture on near-black */
  .cover {{ position: relative; overflow: hidden; border-radius: 14px; padding: 34px 36px 30px;
    margin-bottom: 26px; color: #ECEAE4; background-color: var(--night);
    background-image:
      url("{pasta_light}"),
      radial-gradient(620px 360px at 8% 0%, rgba(216,30,44,.20), transparent 60%),
      radial-gradient(680px 420px at 96% 6%, rgba(27,58,102,.45), transparent 58%),
      radial-gradient(520px 360px at 80% 110%, rgba(216,165,58,.10), transparent 55%);
    background-repeat: repeat, no-repeat, no-repeat, no-repeat;
    background-size: 360px 360px, auto, auto, auto; }}
  .logo {{ display:inline-flex; flex-direction:column; align-items:flex-start; gap:4px; margin-bottom:18px; }}
  .logo .eb {{ font:600 9px/1 var(--mono); letter-spacing:.26em; text-transform:uppercase; color:#6E6D67; }}
  .logo .oval {{ font-family:var(--serif); font-style:italic; font-weight:600; font-size:19px; color:#fff;
    background:var(--rosso); padding:5px 18px; border-radius:999px; line-height:1; }}
  .cover .doc {{ font:600 10px/1 var(--mono); letter-spacing:.2em; text-transform:uppercase; color:var(--grano); }}
  .cover h1 {{ font-family:var(--serif); font-weight:500; font-size:30px; margin:8px 0 5px; letter-spacing:-.01em; }}
  .cover .sub {{ color:#9C9A91; font-size:13.5px; font-family:var(--mono); letter-spacing:.04em; }}

  .slide {{ padding: 22px 4px 26px; border-bottom: 1px solid var(--line); }}
  .slide:last-of-type {{ border-bottom: none; }}
  .slide h2 {{ font:600 11px/1 var(--mono); letter-spacing: .2em; text-transform: uppercase;
    color: var(--rosso); margin: 0 0 14px; }}
  .slide h3 {{ font-family:var(--serif); font-weight:500; font-size: 23px; color: var(--ink); margin: 0 0 4px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 10px; }}
  th, td {{ text-align: left; padding: 9px 10px; border-bottom: 1px solid var(--line); font-size: 13.5px; }}
  th {{ color: var(--muted); font: 600 11px/1 var(--mono); letter-spacing: .08em; text-transform: uppercase;
    border-bottom: 1px solid var(--grano); }}
  .kpi {{ font-family:var(--serif); font-size: 34px; font-weight: 600; color: var(--ink); margin: 4px 0; }}
  .kpi b {{ color: var(--rosso); font-weight: 600; }}
  .muted {{ color: var(--muted); font-family: var(--mono); font-size: 12.5px; letter-spacing: .03em; }}
  ul {{ padding-left: 18px; }} li {{ margin: 5px 0; }}
  .foot {{ color:var(--muted); font:10px/1.5 var(--mono); letter-spacing:.1em;
    text-transform:uppercase; margin-top: 26px; }}
</style></head><body>
<div class="deck">

<div class="cover">
  <span class="logo"><span class="eb">Pastificio Italiano</span><span class="oval">Al&nbsp;Dente</span></span>
  <div class="doc">Sales briefing</div>
  <h1>{_esc(name)}</h1>
  <div class="sub">{_esc(customer_id)} · {_esc(customer.get('channel'))} · {_esc(customer.get('city'))}, {_esc(customer.get('country'))}</div>
</div>

<section class="slide">
  <h2>01 · Customer profile</h2>
  <h3>{_esc(name)}</h3>
  <p class="muted">{_esc(customer_id)} · {_esc(customer.get('channel'))} · {_esc(customer.get('city'))}, {_esc(customer.get('country'))} · status: {_esc(customer.get('status'))}</p>
  <p>Customer since {_esc(customer.get('customer_since'))}.<br>
  Contact: {_esc(contact.get('name'))} ({_esc(contact.get('role'))}) — {_esc(contact.get('email'))} · {_esc(contact.get('phone'))}</p>
</section>

<section class="slide">
  <h2>02 · Open deals</h2>
  <p class="kpi">{len(open_opps)} open · <b>{_eur(open_total)}</b></p>
  <table><tr><th>Opportunity</th><th>Title</th><th>Stage</th><th style="text-align:right">Value</th></tr>{deals_rows}</table>
</section>

<section class="slide">
  <h2>03 · Order &amp; lot status</h2>
  {order_block}
  {lot_block}
</section>

<section class="slide">
  <h2>04 · Recent call complaints</h2>
  {complaints_block}
</section>

<div class="foot">Al Dente S.r.l. · Company Brain · figures pulled live from CRM / ERP / calls<br>
Built by Lorenzo Germano · lorenzogermano.pages.dev</div>
</div>
</body></html>"""

    return {"html": deck, "facts": facts, "sources": sources}


# ---------------------------------------------------------------------------
# Binary artifacts (docx / pptx / pdf / xlsx)
# ---------------------------------------------------------------------------


def _fetch_below_min_inventory() -> dict[str, list[dict[str, Any]]]:
    """Fetch finished goods and raw materials below their minimum stock."""
    rows = api_client.api_list(
        "erp/inventory", {"below_min": "true"}, fetch_all=True
    )["data"]
    finished = [r for r in rows if r.get("type") == "finished_good"]
    raws = [r for r in rows if r.get("type") == "raw_material"]
    # Fall back to type partitioning if the field is absent.
    if not finished and not raws:
        finished = [r for r in rows if "PAS-" in str(r.get("sku", ""))]
        raws = [r for r in rows if "RAW-" in str(r.get("sku", ""))]
    return {"finished": finished, "raw": raws, "all": rows}


def _shortfall(row: dict[str, Any]) -> float:
    on_hand = float(row.get("on_hand", 0) or 0)
    min_stock = float(row.get("min_stock", 0) or 0)
    return max(min_stock - on_hand, 0.0)


def build_low_stock_report(fmt: str = "pdf") -> dict[str, Any]:
    """Deterministic report of products/materials below minimum stock.

    Supports pdf (one-page summary) and xlsx (a sheet per inventory section).
    All figures are pulled live from erp/inventory so the facts are guaranteed.
    """
    fmt = (fmt or "pdf").lower().lstrip(".")
    data = _fetch_below_min_inventory()
    finished, raws = data["finished"], data["raw"]
    sources = ["erp/inventory"]

    summary = (
        f"Below-minimum stock report: {len(finished)} finished products and "
        f"{len(raws)} raw materials are below their minimum stock level "
        f"({len(data['all'])} items total)."
    )

    if fmt in ("xlsx", "excel"):
        url = _build_low_stock_xlsx(finished, raws)
    elif fmt in ("docx", "word"):
        url = _build_low_stock_docx(finished, raws)
    else:
        fmt = "pdf"
        url = _build_low_stock_pdf(finished, raws)

    return {
        "artifact_url": url,
        "summary": summary,
        "format": fmt,
        "verticale": "erp",
        "sources": sources,
        "counts": {"finished": len(finished), "raw": len(raws)},
    }


def _low_stock_columns() -> list[str]:
    return ["SKU", "Description", "On hand", "Min stock", "Shortfall", "Supplier"]


def _low_stock_values(row: dict[str, Any]) -> list[Any]:
    return [
        row.get("sku", "-"),
        row.get("description", "-"),
        row.get("on_hand", "-"),
        row.get("min_stock", "-"),
        int(_shortfall(row)),
        row.get("supplier_id", "-"),
    ]


def _build_low_stock_pdf(finished: list[dict], raws: list[dict]) -> str:
    from fpdf import FPDF

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()

    pdf.set_fill_color(*_BRAND_BLU)
    pdf.rect(0, 0, 210, 26, style="F")
    pdf.set_xy(12, 7)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 8, "Al Dente S.r.l.", ln=1)
    pdf.set_x(12)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(*_BRAND_GRANO)
    pdf.cell(0, 5, "Products below minimum stock", ln=1)

    pdf.ln(14)
    pdf.set_text_color(*_BRAND_INK)

    def section(title: str, rows: list[dict]) -> None:
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(*_BRAND_ROSSO)
        pdf.cell(0, 8, f"{title} ({len(rows)})", ln=1)
        pdf.set_text_color(*_BRAND_INK)
        widths = [26, 62, 22, 22, 24, 28]
        headers = _low_stock_columns()
        pdf.set_font("Helvetica", "B", 8)
        pdf.set_fill_color(*_BRAND_GRANO)
        for w, h in zip(widths, headers):
            pdf.cell(w, 7, str(h), border=1, fill=True)
        pdf.ln()
        pdf.set_font("Helvetica", "", 8)
        for r in rows:
            for w, v in zip(widths, _low_stock_values(r)):
                text = str(v)
                if len(text) > 34:
                    text = text[:31] + "..."
                pdf.cell(w, 6, text, border=1)
            pdf.ln()
        pdf.ln(4)

    section("Finished products", finished)
    section("Raw materials", raws)

    path, url = _new_artifact_path("low-stock-report", "pdf")
    pdf.output(str(path))
    return url


def _build_low_stock_xlsx(finished: list[dict], raws: list[dict]) -> str:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    wb = Workbook()
    header_fill = PatternFill("solid", fgColor="E0A526")
    header_font = Font(bold=True, color="13294B")

    def fill_sheet(ws, rows: list[dict]) -> None:
        ws.append(_low_stock_columns())
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center")
        for r in rows:
            ws.append(_low_stock_values(r))
        widths = [18, 40, 12, 12, 12, 14]
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[chr(64 + i)].width = w

    ws1 = wb.active
    ws1.title = "Finished goods"
    fill_sheet(ws1, finished)
    ws2 = wb.create_sheet("Raw materials")
    fill_sheet(ws2, raws)

    path, url = _new_artifact_path("low-stock-report", "xlsx")
    wb.save(str(path))
    return url


def _build_low_stock_docx(finished: list[dict], raws: list[dict]) -> str:
    from docx import Document as DocxDocument

    doc = DocxDocument()
    doc.add_heading("Al Dente S.r.l. - Products below minimum stock", level=0)

    def section(title: str, rows: list[dict]) -> None:
        doc.add_heading(f"{title} ({len(rows)})", level=1)
        if not rows:
            doc.add_paragraph("None.")
            return
        cols = _low_stock_columns()
        table = doc.add_table(rows=1, cols=len(cols))
        table.style = "Light Grid Accent 1"
        for i, c in enumerate(cols):
            table.rows[0].cells[i].text = c
        for r in rows:
            cells = table.add_row().cells
            for i, v in enumerate(_low_stock_values(r)):
                cells[i].text = str(v)

    section("Finished products", finished)
    section("Raw materials", raws)

    path, url = _new_artifact_path("low-stock-report", "docx")
    doc.save(str(path))
    return url


def generate_file_artifact(
    fmt: str,
    title: str,
    sections: list[dict[str, Any]] | None = None,
    subtitle: str | None = None,
    filename: str | None = None,
) -> dict[str, Any]:
    """Generic binary artifact builder for docx / pdf / pptx / xlsx requests.

    `sections` is a list of blocks; each may contain:
      - heading: str
      - paragraphs: list[str]
      - bullets: list[str]
      - table: {"columns": list[str], "rows": list[list]}

    The caller must inject REAL figures it already fetched via the other tools.
    """
    fmt = (fmt or "pdf").lower().lstrip(".")
    sections = sections or []
    prefix = filename or title or "artifact"

    if fmt in ("xlsx", "excel"):
        url = _generic_xlsx(prefix, title, sections)
        fmt = "xlsx"
    elif fmt in ("docx", "word"):
        url = _generic_docx(prefix, title, subtitle, sections)
        fmt = "docx"
    elif fmt in ("pptx", "ppt", "powerpoint"):
        url = _generic_pptx(prefix, title, subtitle, sections)
        fmt = "pptx"
    else:
        fmt = "pdf"
        url = _generic_pdf(prefix, title, subtitle, sections)

    return {"artifact_url": url, "format": fmt, "title": title}


def _generic_pdf(prefix: str, title: str, subtitle: str | None, sections: list[dict]) -> str:
    from fpdf import FPDF

    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=14)
    pdf.add_page()
    pdf.set_fill_color(*_BRAND_BLU)
    pdf.rect(0, 0, 210, 24, style="F")
    pdf.set_xy(12, 7)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 15)
    pdf.cell(0, 8, _ascii(title), ln=1)
    if subtitle:
        pdf.set_x(12)
        pdf.set_text_color(*_BRAND_GRANO)
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(0, 5, _ascii(subtitle), ln=1)
    pdf.ln(14)
    pdf.set_text_color(*_BRAND_INK)
    epw = pdf.w - pdf.l_margin - pdf.r_margin

    for sec in sections:
        if sec.get("heading"):
            pdf.set_font("Helvetica", "B", 12)
            pdf.set_text_color(*_BRAND_ROSSO)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(epw, 7, _ascii(sec["heading"]))
            pdf.set_text_color(*_BRAND_INK)
        pdf.set_font("Helvetica", "", 10)
        for para in sec.get("paragraphs", []) or []:
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(epw, 6, _ascii(para))
        for bullet in sec.get("bullets", []) or []:
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(epw, 6, _ascii(f"- {bullet}"))
        table = sec.get("table")
        if table and table.get("columns"):
            cols = table["columns"]
            w = max(190 // max(len(cols), 1), 20)
            pdf.set_font("Helvetica", "B", 8)
            pdf.set_fill_color(*_BRAND_GRANO)
            for c in cols:
                pdf.cell(w, 7, _ascii(str(c))[:28], border=1, fill=True)
            pdf.ln()
            pdf.set_font("Helvetica", "", 8)
            for row in table.get("rows", []) or []:
                for v in row:
                    pdf.cell(w, 6, _ascii(str(v))[:28], border=1)
                pdf.ln()
        pdf.ln(4)

    path, url = _new_artifact_path(prefix, "pdf")
    pdf.output(str(path))
    return url


def _ascii(text: str) -> str:
    """fpdf2 core fonts are latin-1 only; strip unsupported chars."""
    return str(text).encode("latin-1", "replace").decode("latin-1")


def _generic_docx(prefix: str, title: str, subtitle: str | None, sections: list[dict]) -> str:
    from docx import Document as DocxDocument

    doc = DocxDocument()
    doc.add_heading(title, level=0)
    if subtitle:
        doc.add_paragraph(subtitle)
    for sec in sections:
        if sec.get("heading"):
            doc.add_heading(sec["heading"], level=1)
        for para in sec.get("paragraphs", []) or []:
            doc.add_paragraph(para)
        for bullet in sec.get("bullets", []) or []:
            doc.add_paragraph(bullet, style="List Bullet")
        table = sec.get("table")
        if table and table.get("columns"):
            cols = table["columns"]
            t = doc.add_table(rows=1, cols=len(cols))
            t.style = "Light Grid Accent 1"
            for i, c in enumerate(cols):
                t.rows[0].cells[i].text = str(c)
            for row in table.get("rows", []) or []:
                cells = t.add_row().cells
                for i, v in enumerate(row):
                    if i < len(cells):
                        cells[i].text = str(v)
    path, url = _new_artifact_path(prefix, "docx")
    doc.save(str(path))
    return url


def _generic_xlsx(prefix: str, title: str, sections: list[dict]) -> str:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    header_fill = PatternFill("solid", fgColor="E0A526")
    header_font = Font(bold=True, color="13294B")
    used_default = False

    blocks = [s for s in sections if (s.get("table") or {}).get("columns")]
    if not blocks:
        ws = wb.active
        ws.title = "Summary"
        ws.append([title])
        for sec in sections:
            if sec.get("heading"):
                ws.append([sec["heading"]])
            for para in sec.get("paragraphs", []) or []:
                ws.append([para])
            for bullet in sec.get("bullets", []) or []:
                ws.append([f"- {bullet}"])
        path, url = _new_artifact_path(prefix, "xlsx")
        wb.save(str(path))
        return url

    for idx, sec in enumerate(blocks):
        sheet_name = (sec.get("heading") or f"Sheet{idx + 1}")[:31]
        if not used_default:
            ws = wb.active
            ws.title = sheet_name
            used_default = True
        else:
            ws = wb.create_sheet(sheet_name)
        table = sec["table"]
        ws.append([str(c) for c in table["columns"]])
        for cell in ws[1]:
            cell.fill = header_fill
            cell.font = header_font
        for row in table.get("rows", []) or []:
            ws.append(list(row))
    path, url = _new_artifact_path(prefix, "xlsx")
    wb.save(str(path))
    return url


def _generic_pptx(prefix: str, title: str, subtitle: str | None, sections: list[dict]) -> str:
    from pptx import Presentation
    from pptx.util import Inches, Pt

    prs = Presentation()
    title_slide = prs.slides.add_slide(prs.slide_layouts[0])
    title_slide.shapes.title.text = title
    if subtitle and title_slide.placeholders and len(title_slide.placeholders) > 1:
        title_slide.placeholders[1].text = subtitle

    for sec in sections:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        slide.shapes.title.text = sec.get("heading", title)
        body = slide.placeholders[1].text_frame
        body.clear()
        lines: list[str] = []
        lines.extend(sec.get("paragraphs", []) or [])
        lines.extend(sec.get("bullets", []) or [])
        table = sec.get("table")
        if table and table.get("columns"):
            lines.append(" | ".join(str(c) for c in table["columns"]))
            for row in table.get("rows", []) or []:
                lines.append(" | ".join(str(v) for v in row))
        if not lines:
            lines = [""]
        body.text = lines[0]
        for extra in lines[1:]:
            p = body.add_paragraph()
            p.text = extra
            p.font.size = Pt(14)

    path, url = _new_artifact_path(prefix, "pptx")
    prs.save(str(path))
    return url
