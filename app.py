
import os
import uuid
import time
import shutil
import threading

from pathlib import Path
from urllib.parse import urlparse
from concurrent.futures import ThreadPoolExecutor

from flask import Flask, request, jsonify, render_template, send_file
import yt_dlp


app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
DOWNLOAD_FOLDER = BASE_DIR / "downloads"
DOWNLOAD_FOLDER.mkdir(exist_ok=True)

# Initial prototype: maximum two simultaneous downloads.
executor = ThreadPoolExecutor(max_workers=2)

jobs = {}
jobs_lock = threading.Lock()

JOB_RETENTION_SECONDS = 2 * 60 * 60

ALLOWED_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be"
}

FORMATS = {
    "best": "bestvideo+bestaudio/best",
    "1080": "bestvideo[height<=1080]+bestaudio/best[height<=1080]",
    "720": "bestvideo[height<=720]+bestaudio/best[height<=720]",
    "480": "bestvideo[height<=480]+bestaudio/best[height<=480]",
    "360": "bestvideo[height<=360]+bestaudio/best[height<=360]"
}


def update_job(job_id, **values):
    with jobs_lock:
        if job_id in jobs:
            jobs[job_id].update(values)


def get_job(job_id):
    with jobs_lock:
        job = jobs.get(job_id)
        return job.copy() if job else None


def valid_youtube_url(url):
    try:
        parsed = urlparse(url)

        return (
            parsed.scheme == "https"
            and parsed.hostname in ALLOWED_HOSTS
            and parsed.username is None
            and parsed.password is None
        )

    except ValueError:
        return False


def cleanup_old_jobs():
    current_time = time.time()

    with jobs_lock:
        expired = [
            job_id
            for job_id, job in jobs.items()
            if (
    current_time - job["created_at"] > JOB_RETENTION_SECONDS
    and job["status"] in ("completed", "failed")
)
        ]

        for job_id in expired:
            shutil.rmtree(DOWNLOAD_FOLDER / job_id, ignore_errors=True)
            del jobs[job_id]


def run_download(job_id, url, quality):

    job_folder = DOWNLOAD_FOLDER / job_id
    job_folder.mkdir(parents=True, exist_ok=True)

    def progress_hook(data):

        if data["status"] == "downloading":

            downloaded = data.get("downloaded_bytes", 0)
            total = (
                data.get("total_bytes")
                or data.get("total_bytes_estimate")
            )

            percentage = (
                round(downloaded / total * 100, 1)
                if total else 0
            )

            update_job(
                job_id,
                status="downloading",
                progress=min(percentage, 99),
                speed=data.get("_speed_str", ""),
                eta=data.get("_eta_str", "")
            )

        elif data["status"] == "finished":

            update_job(
                job_id,
                status="processing",
                progress=99,
                message="Processing video and audio..."
            )

    options = {
        "format": FORMATS[quality],
        "outtmpl": str(job_folder / "%(title).120B [%(id)s].%(ext)s"),
        "noplaylist": True,
        "merge_output_format": "mp4",
        "progress_hooks": [progress_hook],
        "quiet": True,
        "no_warnings": True
    }

    try:
        update_job(
            job_id,
            status="downloading",
            message="Starting download..."
        )

        with yt_dlp.YoutubeDL(options) as ydl:
            result = ydl.download([url])

        if result != 0:
            raise RuntimeError("yt-dlp could not complete the download.")

        files = [
            file for file in job_folder.iterdir()
            if file.is_file()
            and not file.name.endswith((".part", ".ytdl"))
        ]

        if not files:
            raise RuntimeError("Downloaded file was not found.")

        # With keepvideo disabled, the merged file is normally
        # the only final media file in this job directory.
        final_file = max(files, key=lambda file: file.stat().st_size)

        update_job(
            job_id,
            status="completed",
            progress=100,
            message="Download completed!",
            filename=final_file.name
        )

    except Exception as error:

        update_job(
            job_id,
            status="failed",
            message="Download failed.",
            error=str(error)
        )


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/download", methods=["POST"])
def start_download():

    data = request.get_json(silent=True) or {}

    url = data.get("url", "").strip()
    quality = data.get("quality", "best")

    if not valid_youtube_url(url):
        return jsonify({
            "success": False,
            "message": "Please enter a valid HTTPS YouTube video URL."
        }), 400

    if quality not in FORMATS:
        return jsonify({
            "success": False,
            "message": "Invalid video quality."
        }), 400

    cleanup_old_jobs()

    with jobs_lock:

        active_jobs = sum(
            job["status"] in ("queued", "downloading", "processing")
            for job in jobs.values()
        )

        if active_jobs >= 4:
            return jsonify({
                "success": False,
                "message": "Download limit reached. Please try again later."
            }), 429

        job_id = uuid.uuid4().hex

        jobs[job_id] = {
            "status": "queued",
            "progress": 0,
            "message": "Your download is queued.",
            "created_at": time.time()
        }

    try:
        executor.submit(run_download, job_id, url, quality)
    except RuntimeError:
        update_job(job_id, status="failed", message="Server is shutting down.")
        return jsonify({
            "success": False,
            "message": "Unable to start download."
        }), 503

    return jsonify({
        "success": True,
        "job_id": job_id,
        "message": "Download job created."
    }), 202


@app.route("/status/<job_id>")
def download_status(job_id):

    job = get_job(job_id)

    if not job:
        return jsonify({
            "success": False,
            "message": "Download job not found or expired."
        }), 404

    return jsonify({
        "status": job["status"],
        "progress": job["progress"],
        "message": job["message"],
        "speed": job.get("speed", ""),
        "eta": job.get("eta", ""),
        "error": job.get("error", ""),
        "file_url": (
            f"/file/{job_id}"
            if job["status"] == "completed"
            else None
        )
    })


@app.route("/file/<job_id>")
def download_file(job_id):

    job = get_job(job_id)

    if not job or job["status"] != "completed":
        return jsonify({
            "success": False,
            "message": "File is not available."
        }), 404

    job_folder = DOWNLOAD_FOLDER / job_id
    file_path = job_folder / job["filename"]

    if not file_path.is_file():
        return jsonify({
            "success": False,
            "message": "Downloaded file no longer exists."
        }), 404

    return send_file(
        file_path,
        as_attachment=True,
        download_name=file_path.name
    )

@app.route("/debug-youtube")
def debug_youtube():
    import yt_dlp
    import subprocess
    import urllib.request
    import logging

    url = "https://www.youtube.com/watch?v=Yj18L9KNUCE"

    results = {
        "yt_dlp_version": yt_dlp.version.__version__,
        "deno": subprocess.run(
            ["deno", "--version"],
            capture_output=True,
            text=True
        ).stdout,
    }

    try:
        req = urllib.request.Request(
            "https://www.youtube.com/",
            headers={"User-Agent": "Mozilla/5.0"}
        )
        with urllib.request.urlopen(req, timeout=15) as response:
            results["youtube_http_status"] = response.status

    except Exception as e:
        results["youtube_network_error"] = str(e)

    options = {
        "verbose": True,
        "skip_download": True,
        "noplaylist": True,
        "logger": logging.getLogger("yt_dlp_debug"),
    }

    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)

        results["success"] = True
        results["title"] = info.get("title")

    except Exception as e:
        results["success"] = False
        results["extraction_error"] = str(e)
        app.logger.exception("YouTube extraction diagnostic failed")

    return results

if __name__ == "__main__":
    app.run(debug=False, threaded=True)
