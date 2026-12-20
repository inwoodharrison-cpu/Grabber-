# Grabber

One page to download YouTube, Instagram and TikTok videos in the best quality available (up to 4K/8K when the source has it), or just the audio (MP3, 320 kbps).

## Run it (your computer)
1. Install Python 3.9+ (python.org).
2. **Windows:** double-click `start.bat`. **Mac/Linux:** run `./start.sh`.
3. Your browser opens at http://localhost:5000. Paste a link, pick quality, download.

First launch installs everything (including ffmpeg via a Python package). Each launch updates yt-dlp, which matters because the sites change often.

## Notes
- "Best available" picks the highest resolution the source offers. Instagram and TikTok usually top out at 1080p or lower; YouTube can go to 4K+.
- Private/age-restricted/login-only posts: export your browser cookies to `cookies.txt` (Netscape format, e.g. with the "Get cookies.txt LOCALLY" extension) and put it in this folder, or set `COOKIES_FROM_BROWSER=chrome` before launching.
- Hosting online (Docker/Railway) works, but YouTube and Instagram often block datacenter IPs. Running locally is far more reliable.
- Only download content you own or have permission to use.
- Node.js (nodejs.org) is needed for YouTube 1080p+; if missing, YouTube may only show low qualities.
