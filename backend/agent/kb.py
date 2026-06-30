"""Knowledge base retrieval over backend/data/kb/.

The corpus is tiny (35 small, near-identical markdown docs), so we favour
deterministic, whole-document retrieval over keyword scoring:
  - a manifest (doc_id, title, type, skus) lets the agent see what exists;
  - SKU-aware resolution returns the right spec sheet (not the price list) for
    a product code, plus the price list when the question is about pricing.
"""

from __future__ import annotations

import re
from pathlib import Path

KB_DIR = Path(__file__).resolve().parent.parent / "data" / "kb"

_DOC_ID_RE = re.compile(r"DOC-\d{3}", re.IGNORECASE)
_SKU_RE = re.compile(r"\b(?:PAS|RAW)-[A-Z]+-[A-Z0-9]+\b", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
_TYPE_RE = re.compile(r"Document type:\*\*\s*(.+)", re.IGNORECASE)

PRICE_LIST_ID = "DOC-015"
_PRICE_INTENT = re.compile(
    r"\b(price|prices|pricing|listino|wholesale|list price|cost per|eur per|"
    r"per carton|tariff|quotation)\b",
    re.IGNORECASE,
)

# Generic tokens that should not drive retrieval (they appear in every spec).
_STOPWORDS = {
    "the", "and", "for", "what", "which", "does", "with", "box", "500g", "500",
    "250g", "product", "sku", "give", "are", "its", "their", "that", "this",
    "from", "have", "has", "list", "company", "dente", "pasta",
}


class Document:
    __slots__ = ("doc_id", "title", "doc_type", "skus", "content", "is_spec")

    def __init__(self, doc_id: str, title: str, doc_type: str, skus: list[str], content: str) -> None:
        self.doc_id = doc_id
        self.title = title
        self.doc_type = doc_type
        self.skus = skus
        self.content = content
        self.is_spec = "specification" in doc_type.lower() or "spec sheet" in title.lower()


class KnowledgeBase:
    def __init__(self, kb_dir: Path = KB_DIR) -> None:
        self.documents: list[Document] = []
        for path in sorted(kb_dir.glob("DOC-*.md")):
            text = path.read_text(encoding="utf-8")
            doc_id = path.stem.upper()
            match = _DOC_ID_RE.search(text)
            if match:
                doc_id = match.group(0).upper()
            first_line = text.lstrip().split("\n", 1)[0].strip("# ").strip()
            type_match = _TYPE_RE.search(text)
            doc_type = type_match.group(1).strip() if type_match else ""
            skus = sorted({s.upper() for s in _SKU_RE.findall(text)})
            self.documents.append(Document(doc_id, first_line, doc_type, skus, text))

    def manifest(self) -> list[dict]:
        return [
            {
                "doc_id": d.doc_id,
                "title": d.title,
                "type": d.doc_type or ("policy/procedure" if not d.skus else ""),
                "skus": d.skus,
            }
            for d in self.documents
        ]

    def _keyword_score(self, query: str, doc: Document) -> float:
        tokens = {
            t.lower()
            for t in _TOKEN_RE.findall(query)
            if len(t) >= 3 and t.lower() not in _STOPWORDS
        }
        if not tokens:
            return 0.0
        text = doc.content.lower()
        title = doc.title.lower()
        score = 0.0
        for tok in tokens:
            if tok in title:
                score += 8.0
            score += min(text.count(tok), 5) * 1.0
        return score

    def search(self, query: str, max_results: int = 4) -> list[dict]:
        """Return whole documents most relevant to the query.

        Strategy: SKUs in the query resolve to their spec sheet(s); pricing
        intent adds the price list; the rest is filled by keyword scoring.
        """
        ordered: list[Document] = []
        seen: set[str] = set()

        def add(doc: Document) -> None:
            if doc.doc_id not in seen:
                seen.add(doc.doc_id)
                ordered.append(doc)

        skus = {s.upper() for s in _SKU_RE.findall(query)}
        price_intent = bool(_PRICE_INTENT.search(query))

        if skus:
            # Exact spec sheets for the requested SKUs (one SKU each -> precise).
            for doc in self.documents:
                if doc.is_spec and skus & set(doc.skus):
                    add(doc)
            if price_intent:
                price = self.get_by_id(PRICE_LIST_ID)
                if price:
                    add(self._doc_obj(PRICE_LIST_ID))
            # Any other doc that explicitly references the SKU (e.g. capitolato).
            for doc in self.documents:
                if skus & set(doc.skus):
                    add(doc)

        scored = sorted(
            self.documents, key=lambda d: self._keyword_score(query, d), reverse=True
        )
        for doc in scored:
            if len(ordered) >= max_results:
                break
            if self._keyword_score(query, doc) > 0:
                add(doc)

        if not ordered and scored:
            add(scored[0])

        return [
            {"doc_id": d.doc_id, "title": d.title, "content": d.content}
            for d in ordered[:max_results]
        ]

    def _doc_obj(self, doc_id: str) -> Document:
        for d in self.documents:
            if d.doc_id == doc_id.upper():
                return d
        raise KeyError(doc_id)

    def get_by_id(self, doc_id: str) -> dict | None:
        doc_id = doc_id.upper()
        for doc in self.documents:
            if doc.doc_id == doc_id:
                return {"doc_id": doc.doc_id, "title": doc.title, "content": doc.content}
        return None


_kb: KnowledgeBase | None = None


def get_kb() -> KnowledgeBase:
    global _kb
    if _kb is None:
        _kb = KnowledgeBase()
    return _kb
