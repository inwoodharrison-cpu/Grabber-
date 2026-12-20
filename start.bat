@echo off
cd /d "%~dp0"
if not exist .venv (python -m venv .venv)
call .venv\Scripts\activate
pip install -q -U -r requirements.txt
start "" http://localhost:5000
python app.py
pause
