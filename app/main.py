import logging

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.api.jobs import router as jobs_router
from app.core.config import settings

logging.basicConfig(level=settings.log_level)

app = FastAPI(
    title="AI-Powered Transaction Processing Pipeline",
    description=(
        "Accepts a dirty transactions CSV, processes it asynchronously "
        "through a Celery/Redis job queue, cleans + flags anomalies + "
        "classifies via Gemini 1.5 Flash, and exposes results via a "
        "polling API."
    ),
    version="1.0.0",
)

app.include_router(jobs_router)


@app.get("/", tags=["health"])
def root():
    return {"service": "txn-pipeline", "status": "ok"}


@app.get("/health", tags=["health"])
def health():
    return JSONResponse({"status": "healthy"})
