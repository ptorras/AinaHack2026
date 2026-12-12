"""FastAPI entry point. Run from src/backend: `uv run uvicorn app.main:app --reload`."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import cases, chat, dev, extension, forms, procedures, speech, vault
from app.config import get_settings
from app.db import init_db
from app.vault import session as vault_session
from app.vault.catalog import KeyCollision, KeyConflict, KeyNotFound, MetadataLeak
from app.vault.documents import DocumentInUse, DocumentNotFound, DuplicateDocument, InvalidDocument
from app.vault.service import EntryExists, EntryNotFound, InvalidEntry
from app.vault.session import VaultLocked


def configure_logging() -> None:
    """Print the app.* loggers on stderr next to uvicorn's: under uvicorn nothing below WARNING
    reached the console. Idempotent (reloads)."""
    logger = logging.getLogger("app")
    logger.setLevel(get_settings().log_level.upper())
    if not any(getattr(h, "_app_handler", False) for h in logger.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S"))
        handler._app_handler = True
        logger.addHandler(handler)


configure_logging()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield
    vault_session.lock()  # never keep the key past shutdown


app = FastAPI(title="Aina Hack backend", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_origin_regex=r"chrome-extension://.*",
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(NotImplementedError)
async def not_implemented(_: Request, exc: NotImplementedError):
    return JSONResponse(status_code=501, content={"detail": "Not implemented yet"})


@app.exception_handler(VaultLocked)
async def vault_locked(_: Request, exc: VaultLocked):
    return JSONResponse(status_code=423, content={"detail": "El dipòsit està bloquejat"})


@app.exception_handler(EntryNotFound)
async def entry_not_found(_: Request, exc: EntryNotFound):
    return JSONResponse(status_code=404, content={"detail": "No s'ha trobat la dada"})


@app.exception_handler(DocumentNotFound)
async def document_not_found(_: Request, exc: DocumentNotFound):
    return JSONResponse(status_code=404, content={"detail": "No s'ha trobat el document"})


@app.exception_handler(DuplicateDocument)
async def duplicate_document(_: Request, exc: DuplicateDocument):
    return JSONResponse(status_code=409, content={"detail": str(exc), "document": exc.existing.model_dump(mode="json")})


@app.exception_handler(DocumentInUse)
@app.exception_handler(EntryExists)
async def entry_exists(_: Request, exc: EntryExists):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(KeyNotFound)
async def key_not_found(_: Request, exc: KeyNotFound):
    return JSONResponse(status_code=404, content={"detail": f"No s'ha trobat la clau {exc}"})


@app.exception_handler(KeyCollision)
async def key_collision(_: Request, exc: KeyCollision):
    """Shown to the user as the "is it the same data?" question (vault-keys.md §5.3)."""
    return JSONResponse(status_code=409, content={"detail": str(exc), "candidates": exc.candidates})


@app.exception_handler(KeyConflict)
async def key_conflict(_: Request, exc: KeyConflict):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.exception_handler(MetadataLeak)
@app.exception_handler(InvalidEntry)
@app.exception_handler(InvalidDocument)
async def invalid_metadata(_: Request, exc: ValueError):
    return JSONResponse(status_code=422, content={"detail": str(exc)})


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


for module in (procedures, vault, cases, forms, chat, speech, extension, dev):
    app.include_router(module.router, prefix="/api")
