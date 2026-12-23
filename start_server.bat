@echo off
REM ==================================================================
REM  AFPL Kaizen Portal - start the server
REM  Double-click this file. Keep the black window open (minimise it).
REM ==================================================================
cd /d "%~dp0"
title AFPL Kaizen Portal - do not close
"%~dp0venv\Scripts\python.exe" "%~dp0run.py"
pause
