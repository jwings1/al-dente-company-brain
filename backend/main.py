"""Al Dente Company Brain - backend entry point.

Your job: implement the agent behind POST /ask. It orchestrates the Al Dente
mock APIs (CRM / ERP / call logs) and a knowledge base you build over data/kb/,
then answers with text or an artifact. Full spec and rules in AGENTS.md.

The /ask contract below is FROZEN - the automated evaluator depends on it.
"""

import os
from pathlib import Path

from dotenv import load_dotenv

# Load env BEFORE importing the agent so modules can read config safely.
load_dotenv()

from fastapi import FastAPI  # noqa: E402
from fastapi.responses import FileResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from agent import run_agent  # noqa: E402

app = FastAPI(title="Al Dente Company Brain")

_STATIC = Path(__file__).resolve().parent / "static"
_FILES = _STATIC / "files"
_FILES.mkdir(parents=True, exist_ok=True)

# Binary artifacts (docx / pptx / pdf / xlsx) you generate at request time go in
# static/files/ and are served from /files/<name> by this same backend.
# artifact_url must be ABSOLUTE: f"{os.environ['PUBLIC_BASE_URL']}/files/<name>"
app.mount("/files", StaticFiles(directory=_FILES), name="files")


@app.get("/", include_in_schema=False)
def ui() -> FileResponse:
    """Ask + knowledge-graph UI."""
    return FileResponse(_STATIC / "index.html")


@app.get("/brand.css", include_in_schema=False)
def brand_css() -> FileResponse:
    """Canonical Al Dente brand stylesheet shared by the UI and the deck."""
    return FileResponse(_STATIC / "brand.css", media_type="text/css")


@app.get("/pasta-texture.svg", include_in_schema=False)
def pasta_texture() -> FileResponse:
    """Subtle tiling pasta-shape texture for the mesh backdrop."""
    return FileResponse(_STATIC / "pasta-texture.svg", media_type="image/svg+xml")


@app.get("/presentation", include_in_schema=False)
@app.get("/presentation.html", include_in_schema=False)
def presentation() -> FileResponse:
    """Branded slide deck presenting the Company Brain project."""
    return FileResponse(_STATIC / "presentation.html")


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1)


class AskResponse(BaseModel):
    answer: str
    sources: list[str]
    verticale: str  # one of: "crm", "erp", "calls", "kb"
    artifact_url: str | None = None  # only for docx/pptx/pdf/xlsx questions


@app.get("/graph.json", include_in_schema=False)
def graph() -> FileResponse:
    """Pre-compiled company knowledge graph (nodes + edges) for the UI."""
    return FileResponse(_STATIC / "graph.json", media_type="application/json")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/ask", response_model=AskResponse)
def ask(request: AskRequest) -> AskResponse:
    try:
        result = run_agent(request.question)
        return AskResponse(
            answer=result["answer"],
            sources=result.get("sources") or [],
            verticale=result.get("verticale") or "crm",
            artifact_url=result.get("artifact_url"),
        )
    except Exception as exc:  # noqa: BLE001 - always HTTP 200 per contract
        return AskResponse(
            answer=f"I cannot answer right now: {exc}",
            sources=[],
            verticale="crm",
            artifact_url=None,
        )
