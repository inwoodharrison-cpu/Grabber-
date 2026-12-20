"""Grabber - download YouTube, Instagram and TikTok videos/audio in the best quality.

Run:  python app.py   then open http://localhost:5000
"""
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from flask import Flask, abort, jsonify, request, send_file, send_from_directory
import yt_dlp

BASE = Path(__file__).parent.resolve()
DL_DIR = Path(os.environ.get("DOWNLOAD_DIR", BASE / "downloads")).resolve()
DL_DIR.mkdir(parents=True, exist_ok=True)
KEEP_SECONDS = 60 * 60  # delete finished files after 1 hour

# Only these sites are accepted (also stops the server being used to fetch arbitrary URLs).
ALLOWED_HOSTS = (
    "youtube.com", "youtu.be", "instagram.com", "tiktok.com",
)

app = Flask(__name__, static_folder=None)
JOBS: dict[str, dict] = {}
LOCK = threading.Lock()


# ---------------------------------------------------------------- helpers
def ffmpeg_path():
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def valid_url(url: str) -> bool:
    try:
        p = urlparse(url)
    except Exception:
        return False
    if p.scheme not in ("http", "https") or not p.hostname:
        return False
    host = p.hostname.lower()
    return any(host == h or host.endswith("." + h) for h in ALLOWED_HOSTS)


def base_opts() -> dict:
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "windowsfilenames": True,
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 4,
    }
    ff = ffmpeg_path()
    if ff:
        opts["ffmpeg_location"] = ff
    # YouTube needs a JavaScript runtime (Node.js or Deno) to unlock 1080p+ formats.
    runtimes = {}
    for name in ("deno", "node", "bun"):
        p = shutil.which(name)
        if p:
            runtimes[name] = {"path": p}
    if runtimes:
        opts["js_runtimes"] = runtimes
    # Optional login cookies (needed for some Instagram posts / age-gated videos).
    cookies_file = os.environ.get("COOKIES_FILE") or (str(BASE / "cookies.txt") if (BASE / "cookies.txt").exists() else None)
    if cookies_file:
        opts["cookiefile"] = cookies_file
    browser = os.environ.get("COOKIES_FROM_BROWSER")  # e.g. chrome, firefox, edge, safari
    if browser:
        opts["cookiesfrombrowser"] = (browser,)
    return opts


def clean_error(e: Exception) -> str:
    msg = str(e)
    for junk in ("\x1b[0;31mERROR:\x1b[0m", "ERROR:"):
        msg = msg.replace(junk, "")
    msg = msg.strip()
    low = msg.lower()
    if "login" in low or "cookies" in low or "sign in" in low:
        msg += "  (Tip: this one needs a login. See 'Cookies' in the README.)"
    return msg[:400]


def cleanup_loop():
    while True:
        time.sleep(300)
        now = time.time()
        with LOCK:
            old = [k for k, j in JOBS.items() if j["status"] in ("done", "error") and now - j["updated"] > KEEP_SECONDS]
            for k in old:
                shutil.rmtree(DL_DIR / k, ignore_errors=True)
                JOBS.pop(k, None)


threading.Thread(target=cleanup_loop, daemon=True).start()


# ---------------------------------------------------------------- formats
AUDIO_CODECS = {
    "mp3": ("mp3", "320"),
}


def build_opts(kind: str, quality: str) -> dict:
    opts = base_opts()
    if kind == "audio":
        codec, q = AUDIO_CODECS.get(quality, AUDIO_CODECS["mp3"])
        opts["format"] = "ba/b"
        pp = {"key": "FFmpegExtractAudio", "preferredcodec": codec}
        if q:
            pp["preferredquality"] = q
        opts["postprocessors"] = [pp]
        return opts

    # video: quality is "best" or a height like "2160", "1440", "1080"
    if quality == "best":
        fmt = "bv*+ba/b"
    else:
        h = int(quality)
        fmt = f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b"
    opts["format"] = fmt
    # Highest resolution first, then fps, then prefer widely-compatible codecs.
    opts["format_sort"] = ["res", "fps", "vcodec:h264", "acodec:aac"]
    opts["merge_output_format"] = "mp4"
    return opts


# ---------------------------------------------------------------- jobs
def run_job(job_id: str, url: str, kind: str, quality: str):
    job = JOBS[job_id]
    out_dir = DL_DIR / job_id
    out_dir.mkdir(parents=True, exist_ok=True)

    def hook(d):
        with LOCK:
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                done = d.get("downloaded_bytes") or 0
                job.update(
                    status="downloading",
                    stage=d.get("info_dict", {}).get("format_note") or "Downloading",
                    percent=round(done / total * 100, 1) if total else job.get("percent", 0),
                    speed=d.get("speed"),
                    eta=d.get("eta"),
                    updated=time.time(),
                )
            elif d["status"] == "finished":
                job.update(status="processing", percent=100, speed=None, eta=None, updated=time.time())

    try:
        opts = build_opts(kind, quality)
        opts["outtmpl"] = str(out_dir / "%(title).90B.%(ext)s")
        opts["progress_hooks"] = [hook]
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
        files = [p for p in out_dir.iterdir() if p.is_file() and p.suffix not in (".part", ".ytdl")]
        if not files:
            raise RuntimeError("Download finished but no file was produced.")
        f = max(files, key=lambda p: p.stat().st_size)
        with LOCK:
            job.update(
                status="done", percent=100, filename=f.name, size=f.stat().st_size,
                height=info.get("height"), updated=time.time(),
            )
    except Exception as e:  # noqa: BLE001
        with LOCK:
            job.update(status="error", error=clean_error(e), updated=time.time())


# ---------------------------------------------------------------- routes
@app.get("/")
def index():
    return send_from_directory(BASE / "static", "index.html")


@app.get("/api/health")
def health():
    return jsonify(ok=True, ffmpeg=bool(ffmpeg_path()), yt_dlp=yt_dlp.version.__version__)


@app.post("/api/info")
def info():
    url = (request.get_json(silent=True) or {}).get("url", "").strip()
    if not valid_url(url):
        return jsonify(error="Paste a YouTube, Instagram or TikTok link."), 400
    try:
        opts = base_opts()
        opts["skip_download"] = True
        with yt_dlp.YoutubeDL(opts) as ydl:
            i = ydl.extract_info(url, download=False)
        if i.get("entries"):  # playlist/carousel -> first item
            i = next(iter(i["entries"]))
        heights = sorted({f["height"] for f in i.get("formats", []) if f.get("height") and f.get("vcodec") not in (None, "none")}, reverse=True)
        return jsonify(
            js_runtime=bool(shutil.which("deno") or shutil.which("node") or shutil.which("bun")),
            title=i.get("title"),
            uploader=i.get("uploader") or i.get("channel"),
            duration=i.get("duration"),
            thumbnail=i.get("thumbnail"),
            heights=heights,
            site=(i.get("extractor_key") or "").lower(),
        )
    except Exception as e:  # noqa: BLE001
        return jsonify(error=clean_error(e)), 422


@app.post("/api/download")
def download():
    data = request.get_json(silent=True) or {}
    url = data.get("url", "").strip()
    kind = data.get("kind", "video")
    quality = str(data.get("quality", "best"))
    if not valid_url(url):
        return jsonify(error="Paste a YouTube, Instagram or TikTok link."), 400
    if kind not in ("video", "audio"):
        return jsonify(error="Bad kind."), 400
    if kind == "audio" and quality not in AUDIO_CODECS:
        quality = "mp3"
    if kind == "video" and quality != "best" and not quality.isdigit():
        quality = "best"
    job_id = uuid.uuid4().hex[:12]
    with LOCK:
        JOBS[job_id] = dict(id=job_id, status="starting", percent=0, updated=time.time())
    threading.Thread(target=run_job, args=(job_id, url, kind, quality), daemon=True).start()
    return jsonify(id=job_id)


@app.get("/api/job/<job_id>")
def job(job_id):
    j = JOBS.get(job_id)
    if not j:
        abort(404)
    return jsonify({k: v for k, v in j.items() if k != "updated"})


@app.get("/api/file/<job_id>")
def file(job_id):
    j = JOBS.get(job_id)
    if not j or j.get("status") != "done":
        abort(404)
    path = DL_DIR / job_id / j["filename"]
    if not path.is_file():
        abort(404)
    return send_file(path, as_attachment=True, download_name=j["filename"])


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    host = os.environ.get("HOST", "127.0.0.1")
    print(f"\n  Grabber running at http://localhost:{port}\n")
    app.run(host=host, port=port, threaded=True)
