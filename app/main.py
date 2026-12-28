import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes import export, generation
from app.api.routes.upload import router as upload_router
from app.core.auth import is_auth_required, verify_api_key
from app.core.config import CORS_ORIGINS, DATA_DIR, LLM_PROVIDER, MAX_UPLOAD_SIZE_MB
from app.core.middleware import RequestIDMiddleware
from app.core.models import HealthResponse
from app.services.llm.errors import LLMError
from app.services.pipeline.proposal_pipeline import NoProposalsError
from app.services.storage.cost_history import record_costs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"

auth_dep = [Depends(verify_api_key)]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    with record_costs(DATA_DIR):
        yield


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


# Only exceptions whose messages are written for users are returned verbatim.
# Anything else becomes a bare 500, so internal details never reach the client.
@app.exception_handler(NoProposalsError)
async def no_proposals_handler(request: Request, exc: NoProposalsError) -> JSONResponse:
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(LLMError)
async def llm_error_handler(request: Request, exc: LLMError) -> JSONResponse:
    logger.warning("LLM call failed on %s: %s", request.url.path, exc)
    return JSONResponse(status_code=502, content={"detail": str(exc)})


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    # auth_required lets the web UI know to ask for a key; it reveals nothing about the key.
    return HealthResponse(
        status="ok",
        llm_provider=LLM_PROVIDER,
        auth_required=is_auth_required(),
        max_upload_size_mb=MAX_UPLOAD_SIZE_MB,
    )


@app.get("/")
def root() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
