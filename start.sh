#!/usr/bin/env bash
# Mac / Linux launcher: sets itself up the first time, then starts Grabber.
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
source .venv/bin/activate
pip install -q -U -r requirements.txt   # keeps yt-dlp up to date (important!)
(sleep 2; command -v open >/dev/null && open http://localhost:5000 || xdg-open http://localhost:5000 2>/dev/null) &
python app.py
