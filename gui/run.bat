@echo off
cd /d "%~dp0"
echo Installing dependencies (first run only)...
python -m pip install --quiet -r requirements.txt
echo.
echo Starting Lead Engine...
python app.py
pause
