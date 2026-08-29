from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from database import engine, init_db

# Create all tables & run migrations on startup (idempotent)
init_db()
import models  # noqa: F401 — ensure tables are registered
from routers import repos as repos_router
from routers import embeddings as embeddings_router
from routers import ask as ask_router
from routers.docs import repos_router as docs_repos_router
from routers.docs import symbols_router as docs_symbols_router
from routers.codefix import symbols_router as codefix_symbols_router
from routers.codefix import repos_router as codefix_repos_router
from routers.pipeline import router as pipeline_router
from routers.errors import router as errors_router
from voice.router import router as voice_router
from routers.gitops import router as gitops_router
from routers import auth as auth_router

from contextlib import asynccontextmanager

# Create all tables on startup (idempotent)
models.Base.metadata.create_all(bind=engine)


@asynccontextmanager
async def lifespan(app: FastAPI):
    from automation.auto_fix_pipeline import start_pr_polling_worker
    start_pr_polling_worker(interval_seconds=30)
    yield


app = FastAPI(
    title="AI-Powered Codebase Understanding & Documentation Assistant API",
    version="0.8.0",
    lifespan=lifespan,
)



# Configure CORS for Vite dev server
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from fastapi import Request
from fastapi.responses import JSONResponse
from ai.exceptions import AIProviderError, AllProvidersFailedError

@app.exception_handler(AllProvidersFailedError)
async def all_providers_failed_handler(request: Request, exc: AllProvidersFailedError):
    return JSONResponse(
        status_code=503,
        content={"detail": "Both free AI providers are temporarily unavailable. Please try again later."},
    )

@app.exception_handler(AIProviderError)
async def ai_provider_error_handler(request: Request, exc: AIProviderError):
    return JSONResponse(
        status_code=503,
        content={"detail": exc.message or "AI provider error occurred."},
    )

app.include_router(auth_router.router)
app.include_router(repos_router.router)
app.include_router(embeddings_router.router)
app.include_router(pipeline_router)
app.include_router(errors_router)
app.include_router(ask_router.router)
app.include_router(docs_repos_router)
app.include_router(docs_symbols_router)
app.include_router(codefix_symbols_router)
app.include_router(codefix_repos_router)
app.include_router(voice_router)
app.include_router(gitops_router)


@app.get("/")
def root():
    return {
        "name": app.title,
        "version": app.version,
        "docs_url": "/docs",
        "health_url": "/health",
        "status": "running"
    }


@app.get("/health")
def health_check():
    return {"status": "ok", "version": app.version}

