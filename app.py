import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import yt_dlp
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DOWNLOAD_ROOT = Path(tempfile.gettempdir()) / "yt2mp3_jobs"
DOWNLOAD_ROOT.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="YouTube to MP3 Converter")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

JOBS: Dict[str, Dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()
JOB_TTL_SECONDS = 3600  # 1 hour


class InfoRequest(BaseModel):
    url: str = Field(..., min_length=5)


class ConvertRequest(BaseModel):
    url: str = Field(..., min_length=5)
    quality: str = Field(default="192", pattern="^(128|192|256|320)$")
    allow_playlist: bool = False


def sanitize_filename(name: str, max_len: int = 120) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]+', "_", name).strip().strip(".")
    if not cleaned:
        cleaned = "audio"
    return cleaned[:max_len]


def cleanup_old_jobs() -> None:
    now = time.time()
    expired_ids: List[str] = []
    with JOBS_LOCK:
        for jid, job in list(JOBS.items()):
            if now - job.get("created_at", now) > JOB_TTL_SECONDS:
                expired_ids.append(jid)
        for jid in expired_ids:
            job = JOBS.pop(jid, None)
            if job and job.get("job_dir"):
                shutil.rmtree(job["job_dir"], ignore_errors=True)


def update_job(job_id: str, **kwargs: Any) -> None:
    with JOBS_LOCK:
        if job_id in JOBS:
            JOBS[job_id].update(kwargs)


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="UI not found")
    return HTMLResponse(content=index_file.read_text(encoding="utf-8"))


@app.post("/api/info")
def get_video_info(req: InfoRequest) -> Dict[str, Any]:
    url = req.url.strip()
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": "in_playlist",
        "skip_download": True,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"تعذّر قراءة الرابط: {exc}")

    if not info:
        raise HTTPException(status_code=400, detail="لم يتم العثور على بيانات للرابط.")

    is_playlist = info.get("_type") == "playlist" or "entries" in info
    if is_playlist:
        raw_entries = [e for e in (info.get("entries") or []) if e]
        entries = [
            {
                "title": e.get("title") or "بدون عنوان",
                "duration": e.get("duration"),
            }
            for e in raw_entries[:50]
        ]
        thumb = info.get("thumbnail")
        if not thumb and raw_entries:
            thumbs = raw_entries[0].get("thumbnails") or []
            thumb = raw_entries[0].get("thumbnail") or (thumbs[-1].get("url") if thumbs else None)
        return {
            "is_playlist": True,
            "title": info.get("title") or "قائمة تشغيل",
            "channel": info.get("uploader") or info.get("channel") or "",
            "thumbnail": thumb,
            "count": len(raw_entries),
            "entries": entries,
        }

    return {
        "is_playlist": False,
        "title": info.get("title") or "فيديو يوتيوب",
        "channel": info.get("uploader") or info.get("channel") or "",
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
        "count": 1,
        "entries": [],
    }


def run_conversion_job(job_id: str, req: ConvertRequest, job_dir: Path) -> None:
    try:
        update_job(job_id, status="downloading", progress=5, message="جاري تجهيز التحميل...")

        state = {"current_item": 1, "total_items": 1}

        def progress_hook(d: Dict[str, Any]) -> None:
            info = d.get("info_dict") or {}
            if info.get("playlist_index"):
                state["current_item"] = int(info["playlist_index"])
            if info.get("n_entries"):
                state["total_items"] = int(info["n_entries"])

            status = d.get("status")
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                downloaded = d.get("downloaded_bytes") or 0
                item_pct = (downloaded / total * 100.0) if total else 0.0
                overall = ((state["current_item"] - 1) + (item_pct / 100.0)) / max(state["total_items"], 1) * 85.0
                msg = (
                    f"جاري تحميل المقطع {state['current_item']} من {state['total_items']} ({item_pct:.0f}%)"
                    if state["total_items"] > 1
                    else f"جاري تحميل الصوت... ({item_pct:.0f}%)"
                )
                update_job(
                    job_id,
                    status="downloading",
                    progress=min(85, max(5, int(overall))),
                    current_item=state["current_item"],
                    total_items=state["total_items"],
                    message=msg,
                )
            elif status == "finished":
                update_job(
                    job_id,
                    status="converting",
                    progress=min(92, 85 + int(7 * state["current_item"] / max(state["total_items"], 1))),
                    message="جاري التحويل إلى MP3 وتضمين البيانات...",
                )

        postprocessors: List[Dict[str, Any]] = [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": req.quality,
            },
            {"key": "FFmpegMetadata", "add_metadata": True},
        ]

        ffmpeg_path = shutil.which("ffmpeg")
        if not ffmpeg_path:
            try:
                import imageio_ffmpeg
                ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()
            except Exception:
                ffmpeg_path = None

        ydl_opts: Dict[str, Any] = {
            "format": "bestaudio/best",
            "outtmpl": str(job_dir / "%(title).120B.%(ext)s"),
            "noplaylist": not req.allow_playlist,
            "writethumbnail": False,
            "postprocessors": postprocessors,
            "progress_hooks": [progress_hook],
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": req.allow_playlist,
        }
        if ffmpeg_path:
            ydl_opts["ffmpeg_location"] = ffmpeg_path

        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(req.url.strip(), download=True)

        mp3_files = sorted(job_dir.glob("*.mp3"))
        if not mp3_files:
            raise RuntimeError("لم يتم إنتاج أي ملف MP3. تأكد من صحة الرابط.")

        if len(mp3_files) == 1:
            final_path = mp3_files[0]
            final_name = final_path.name
        else:
            update_job(job_id, status="zipping", progress=95, message="جاري ضغط ملفات القائمة في ملف ZIP...")
            playlist_title = sanitize_filename((info or {}).get("title") or "playlist")
            final_name = f"{playlist_title}.zip"
            final_path = job_dir / final_name
            with zipfile.ZipFile(final_path, "w", zipfile.ZIP_DEFLATED) as zf:
                for f in mp3_files:
                    zf.write(f, arcname=f.name)

        update_job(
            job_id,
            status="done",
            progress=100,
            message=f"تم التحويل بنجاح! ({len(mp3_files)} {'ملف' if len(mp3_files) == 1 else 'ملفات'})",
            filename=final_name,
            filepath=str(final_path),
            file_count=len(mp3_files),
        )
    except Exception as exc:
        update_job(
            job_id,
            status="error",
            progress=0,
            message="حدث خطأ أثناء التحويل",
            error=str(exc),
        )


@app.post("/api/convert")
def start_convert(req: ConvertRequest) -> Dict[str, str]:
    cleanup_old_jobs()
    job_id = uuid.uuid4().hex
    job_dir = DOWNLOAD_ROOT / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    with JOBS_LOCK:
        JOBS[job_id] = {
            "job_id": job_id,
            "status": "queued",
            "progress": 0,
            "message": "في قائمة الانتظار...",
            "current_item": 1,
            "total_items": 1,
            "filename": None,
            "filepath": None,
            "file_count": 0,
            "error": None,
            "job_dir": str(job_dir),
            "created_at": time.time(),
        }

    thread = threading.Thread(target=run_conversion_job, args=(job_id, req, job_dir), daemon=True)
    thread.start()
    return {"job_id": job_id}


@app.get("/api/status/{job_id}")
def get_status(job_id: str) -> Dict[str, Any]:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="المهمة غير موجودة أو انتهت صلاحيتها.")
        return {
            "job_id": job["job_id"],
            "status": job["status"],
            "progress": job["progress"],
            "message": job["message"],
            "current_item": job["current_item"],
            "total_items": job["total_items"],
            "filename": job["filename"],
            "file_count": job["file_count"],
            "error": job["error"],
        }


@app.get("/api/download/{job_id}")
def download_file(job_id: str) -> FileResponse:
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job or job["status"] != "done" or not job["filepath"]:
            raise HTTPException(status_code=404, detail="الملف غير جاهز للتحميل.")
        filepath = Path(job["filepath"])
        filename = job["filename"] or filepath.name

    if not filepath.exists():
        raise HTTPException(status_code=404, detail="الملف غير موجود على القرص.")

    media_type = "application/zip" if filename.endswith(".zip") else "audio/mpeg"
    encoded_name = quote(filename)
    headers = {
        "Content-Disposition": f"attachment; filename=\"download{filepath.suffix}\"; filename*=UTF-8''{encoded_name}"
    }
    return FileResponse(path=str(filepath), media_type=media_type, headers=headers)
