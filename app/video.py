from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import urlparse


def resolve_stream_url(url: str) -> str:
    """Resolve a public Kick live-page URL (or accept a direct HLS URL).

    Uses Streamlink's maintained Kick plugin. It does not bypass logins,
    DRM, private streams, or access controls. Some Kick sessions may require
    browser-based verification; those cases return a clear error.
    """
    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise ValueError("Informe um link HTTPS válido da live.")

    host = (parsed.hostname or "").lower()
    if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"} or host.endswith(".local"):
        raise ValueError("Endereço local não permitido.")

    is_kick = host == "kick.com" or host.endswith(".kick.com")
    is_hls = parsed.path.lower().endswith(".m3u8")
    if not is_kick and not is_hls:
        raise ValueError("Use o link normal da Kick ou uma URL HLS autorizada (.m3u8).")

    if is_hls:
        return url

    command = ["streamlink", "--stream-url", url, "best"]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=90)
    except FileNotFoundError as exc:
        raise RuntimeError("Streamlink não está instalado no worker. Faça o novo deploy.") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("A Kick demorou para liberar a transmissão. Tente novamente em instantes.") from exc

    resolved = result.stdout.strip().splitlines()
    resolved = resolved[-1].strip() if resolved else ""
    if result.returncode != 0 or not resolved.startswith(("https://", "http://")):
        detail = (result.stderr or result.stdout or "Sem detalhes").strip()[-1200:]
        raise RuntimeError(
            "Não foi possível obter a mídia da live pela integração Streamlink. "
            "A Kick pode estar exigindo verificação por navegador, a live pode estar offline "
            "ou o acesso pode não estar disponível. Nenhuma proteção foi contornada. "
            f"Detalhe: {detail}"
        )
    return resolved


def validate_media_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme not in {"https", "http"} or not parsed.netloc:
        raise ValueError("URL de mídia inválida.")
    host = (parsed.hostname or "").lower()
    if host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"} or host.endswith(".local"):
        raise ValueError("Endereço local não permitido.")


def probe_audio_peak(path: Path) -> float | None:
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "volumedetect", "-f", "null", "-"]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    match = re.search(r"max_volume:\s*(-?\d+(?:\.\d+)?)\s*dB", result.stderr)
    return float(match.group(1)) if match else None


def render_clip(segments: list[Path], target: Path) -> None:
    concat_file = target.with_suffix(".txt")
    with concat_file.open("w", encoding="utf-8") as f:
        for segment in segments:
            f.write(f"file '{segment.as_posix()}'\n")
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1",
        "-c:v", "libx264", "-preset", os.getenv("FFMPEG_PRESET", "veryfast"),
        "-crf", "24", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(target),
    ]
    try:
        subprocess.run(cmd, check=True, timeout=180)
    finally:
        try:
            concat_file.unlink()
        except OSError:
            pass
