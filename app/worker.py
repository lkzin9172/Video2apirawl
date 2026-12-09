from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.video import probe_audio_peak, render_clip, resolve_stream_url, validate_media_url


async def run_job(
    job_id: str,
    stream_url: str,
    duration_minutes: int,
    min_clip_seconds: int,
    max_clip_seconds: int,
    threshold_db: float,
    output_dir: Path,
    jobs: dict[str, dict[str, Any]],
):
    job = jobs[job_id]
    try:
        job.update(status="resolving", progress=1, message="Reconhecendo o link da Kick e preparando a captura.")
        media_url = await asyncio.to_thread(resolve_stream_url, stream_url)
        validate_media_url(media_url)
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            raise RuntimeError("FFmpeg/FFprobe não encontrados no servidor.")

        job.update(status="capturing", progress=2,
                   message="Capturando a transmissão autorizada em segmentos temporários.")

        # Capture a finite observation window into short TS segments.
        # Files are kept only for this job and removed when processing ends.
        segment_pattern = str(output_dir / "segment_%05d.ts")
        command = [
            "ffmpeg", "-hide_banner", "-loglevel", "warning",
            "-rw_timeout", "15000000", "-i", media_url,
            "-t", str(duration_minutes * 60),
            "-map", "0:v:0?", "-map", "0:a:0?",
            "-c", "copy", "-f", "segment",
            "-segment_time", "5", "-reset_timestamps", "1",
            segment_pattern,
        ]
        proc = await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE
        )

        # Poll output while FFmpeg captures. This first worker version uses
        # audio peak as a conservative highlight signal, not semantic AI.
        checked: set[Path] = set()
        candidates: list[Path] = []
        started = time.monotonic()
        total_seconds = duration_minutes * 60

        while proc.returncode is None:
            await asyncio.sleep(5)
            segments = sorted(output_dir.glob("segment_*.ts"))
            for segment in segments:
                if segment in checked or segment.stat().st_size < 20_000:
                    continue
                checked.add(segment)
                peak = await asyncio.to_thread(probe_audio_peak, segment)
                if peak is not None and peak >= threshold_db:
                    candidates.append(segment)
            elapsed = min(time.monotonic() - started, total_seconds)
            job["progress"] = min(85, 5 + int(80 * elapsed / total_seconds))
            job["message"] = (
                f"Analisando áudio em tempo real. {len(candidates)} segmentos "
                "com possíveis momentos de destaque."
            )
            if elapsed >= total_seconds:
                break
            # Check process status without blocking the event loop.
            if proc.returncode is not None:
                break

        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=8)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        else:
            await proc.wait()

        # Include any final segments.
        for segment in sorted(output_dir.glob("segment_*.ts")):
            if segment not in checked and segment.stat().st_size >= 20_000:
                checked.add(segment)
                peak = await asyncio.to_thread(probe_audio_peak, segment)
                if peak is not None and peak >= threshold_db:
                    candidates.append(segment)

        job.update(status="rendering", progress=90,
                   message="Montando cortes dos segmentos com picos de áudio detectados.")

        # Join adjacent candidate segments to avoid tiny, disconnected clips.
        groups: list[list[Path]] = []
        for p in sorted(set(candidates)):
            if groups:
                prev_num = int(re.search(r"_(\d+)\.ts$", groups[-1][-1].name).group(1))
                this_num = int(re.search(r"_(\d+)\.ts$", p.name).group(1))
                if this_num <= prev_num + 1:
                    groups[-1].append(p)
                    continue
            groups.append([p])

        clips = []
        for index, group in enumerate(groups, start=1):
            duration = len(group) * 5
            if duration < min_clip_seconds:
                continue
            group = group[: max(1, max_clip_seconds // 5)]
            target = output_dir / f"clip_{index:03d}.mp4"
            await asyncio.to_thread(render_clip, group, target)
            if target.exists() and target.stat().st_size > 0:
                clips.append({
                    "filename": target.name,
                    "download_path": f"/api/jobs/{job_id}/clips/{target.name}",
                    "duration_seconds_approx": min(len(group) * 5, max_clip_seconds),
                    "selection_reason": "Pico de áudio acima do limite configurado; requer revisão humana.",
                })

        job.update(
            status="completed" if clips else "completed_no_highlights",
            progress=100,
            clips=clips,
            message=(
                f"{len(clips)} corte(s) candidato(s) criado(s)."
                if clips else
                "Nenhum pico de áudio suficiente foi detectado. Nenhum corte foi criado."
            ),
        )
    except asyncio.CancelledError:
        job.update(status="stopped", message="Processamento interrompido pelo usuário.")
        raise
    except Exception as exc:
        job.update(status="failed", message=str(exc), error=str(exc))
    finally:
        # Keep rendered MP4s. Remove temporary TS segments to save storage.
        for segment in output_dir.glob("segment_*.ts"):
            try:
                segment.unlink()
            except OSError:
                pass
