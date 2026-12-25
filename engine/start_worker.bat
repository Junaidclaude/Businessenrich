@echo off
rem Starts the BusinessEnrich worker (it starts the email checker too) with the project's own Python (.venv).
rem Double-click it, or let Windows Task Scheduler run it at logon. Close the window (or Ctrl+C) to stop.
title BusinessEnrich worker
cd /d "%~dp0"
"%~dp0..\.venv\Scripts\python.exe" worker.py
echo.
echo The worker stopped. Press a key to close this window.
pause >nul
