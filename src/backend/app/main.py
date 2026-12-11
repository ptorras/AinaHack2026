"""FastAPI entry point. Run from src/backend: `uv run uvicorn app.main:app --reload`."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import cases, chat, dev, extension, forms, procedures, vault
from app.config import get_settings
from app.db import init_db
from app.vault import session as vault_session
from app.vault.service import EntryExists, EntryNotFound
from app.vault.session import VaultLocked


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


@app.exception_handler(EntryExists)
async def entry_exists(_: Request, exc: EntryExists):
    return JSONResponse(status_code=409, content={"detail": str(exc)})


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


for module in (procedures, vault, cases, forms, chat, extension, dev):
    app.include_router(module.router, prefix="/api")
