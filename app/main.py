from __future__ import annotations

import asyncio
import os
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, HttpUrl

from app.worker import run_job

DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="KICK CLIPPER Worker", version="0.1.0")

origins = os.getenv("ALLOWED_ORIGINS", "*").split(",")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if origins == ["*"] else [x.strip() for x in origins],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

JOBS: dict[str, dict[str, Any]] = {}
TASKS: dict[str, asyncio.Task] = {}


class CreateJob(BaseModel):
    # Accepts a public Kick live-page URL or an authorized direct HLS URL.
    stream_url: HttpUrl
    duration_minutes: int = Field(default=30, ge=1, le=180)
    min_clip_seconds: int = Field(default=15, ge=5, le=90)
    max_clip_seconds: int = Field(default=60, ge=10, le=180)
    audio_peak_threshold_db: float = Field(default=-18.0, ge=-60, le=0)


@app.get("/")
def root():
    return {"service": "kick-clipper-worker", "status": "ready", "docs": "/docs"}


@app.get("/health")
def health():
    return {"ok": True, "service": "kick-clipper-worker"}


@app.post("/api/jobs", status_code=202)
async def create_job(body: CreateJob):
    job_id = str(uuid.uuid4())
    output_dir = DATA_DIR / job_id
    output_dir.mkdir(parents=True, exist_ok=True)

    JOBS[job_id] = {
        "id": job_id,
        "status": "queued",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "progress": 0,
        "clips": [],
        "message": "Job recebido. Preparando captura autorizada.",
    }
    TASKS[job_id] = asyncio.create_task(
        run_job(
            job_id=job_id,
            stream_url=str(body.stream_url),
            duration_minutes=body.duration_minutes,
            min_clip_seconds=body.min_clip_seconds,
            max_clip_seconds=body.max_clip_seconds,
            threshold_db=body.audio_peak_threshold_db,
            output_dir=output_dir,
            jobs=JOBS,
        )
    )
    return {"job_id": job_id, "status": "queued", "status_url": f"/api/jobs/{job_id}"}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job não encontrado.")
    return job


@app.get("/api/jobs")
def list_jobs():
    return list(JOBS.values())


@app.post("/api/jobs/{job_id}/stop")
async def stop_job(job_id: str):
    task = TASKS.get(job_id)
    if not task:
        raise HTTPException(status_code=404, detail="Job não encontrado.")
    task.cancel()
    JOBS[job_id]["status"] = "stopping"
    return {"job_id": job_id, "status": "stopping"}


@app.get("/api/jobs/{job_id}/clips/{filename}")
def download_clip(job_id: str, filename: str):
    if not re.fullmatch(r"clip_\d{3}\.mp4", filename):
        raise HTTPException(status_code=400, detail="Nome de arquivo inválido.")
    job_dir = DATA_DIR / job_id
    if not job_dir.is_dir():
        raise HTTPException(status_code=404, detail="Job não encontrado.")
    file_path = job_dir / filename
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Corte ainda não está disponível.")
    return FileResponse(file_path, media_type="video/mp4", filename=filename)
