"""FastAPI entrypoint serving REST API, SSE streams, and the local Web Studio UI."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.config import FRONTEND_DIR
from backend.database import init_db
from backend.routes import chapters, llm, memory, projects, rules


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Novel AI Toolkit Studio",
    description="Local Web GUI cho sáng tác tiểu thuyết với Unsloth Studio / LM Studio và Hệ thống Ký ức 4 Tầng.",
    version="2.0.0",
    lifespan=lifespan,
)

app.include_router(llm.router)
app.include_router(projects.router)
app.include_router(chapters.router)
app.include_router(memory.router)
app.include_router(rules.router)


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "version": "2.0.0"}


if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(str(FRONTEND_DIR / "index.html"))
