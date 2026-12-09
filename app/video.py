from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse


def validate_media_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise ValueError("URL de mídia inválida.")
    # Basic SSRF guard: reject local/private literal hosts.
    host = (parsed.hostname or "").lower()
    if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}:
        raise ValueError("Endereço local não permitido.")
    if host.endswith(".local"):
        raise ValueError("Endereço local não permitido.")
    if "kick.com/" in url.lower():
        raise ValueError(
            "Você enviou o link da página do canal. Este worker precisa de uma "
            "URL de mídia/HLS autorizada; a URL pública do canal não é o vídeo."
        )


def probe_audio_peak(path: Path) -> float | None:
    cmd = [
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
        "-vn", "-af", "volumedetect", "-f", "null", "-"
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    match = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", result.stderr)
    return float(match.group(1)) if match else None


def render_clip(segments: list[Path], target: Path) -> None:
    concat_file = target.with_suffix(".txt")
    with concat_file.open("w", encoding="utf-8") as f:
        for segment in segments:
            f.write(f"file '{segment.as_posix()}'\n")

    # Creates a vertical 9:16 export from the supplied combined stream.
    # Separate webcam/gameplay composition requires separate source feeds.
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,"
               "crop=1080:1920,setsar=1",
        "-c:v", "libx264", "-preset", os.getenv("FFMPEG_PRESET", "veryfast"),
        "-crf", "24", "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart", str(target),
    ]
    try:
        subprocess.run(cmd, check=True, timeout=180)
    finally:
        try:
            concat_file.unlink()
        except OSError:
            pass
