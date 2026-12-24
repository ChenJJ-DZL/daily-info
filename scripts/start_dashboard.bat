@echo off
cd /d "%~dp0\.."
python cli.py serve --open
pause
