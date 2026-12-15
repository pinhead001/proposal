import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from app.core.config import CORS_ORIGINS, LLM_PROVIDER
from app.core.auth import is_auth_required, verify_api_key
from app.core.middleware import RequestIDMiddleware
from app.core.models import HealthResponse
from app.api.routes import generation, export
from app.api.routes.upload import router as upload_router
from app.services.pipeline import proposal_pipeline

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

STATIC_DIR = Path(__file__).resolve().parent / "static"

auth_dep = [Depends(verify_api_key)]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    yield
    proposal_pipeline.shutdown()


app = FastAPI(title="Proposal AI", version="2.0.0", lifespan=lifespan)

app.add_middleware(RequestIDMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials="*" not in CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(generation.router, dependencies=auth_dep)
app.include_router(export.router, dependencies=auth_dep)
app.include_router(upload_router, dependencies=auth_dep)

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    # auth_required lets the web UI know to ask for a key; it reveals nothing about the key.
    return HealthResponse(
        status="ok", llm_provider=LLM_PROVIDER, auth_required=is_auth_required(),
    )


@app.get("/")
def root() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
