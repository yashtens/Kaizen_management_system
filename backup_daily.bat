@echo off
REM ==================================================================
REM  AFPL Kaizen Portal - daily backup
REM  1. Database backup (kept 30 days) in the "backups" folder
REM  2. Photos folder mirrored to backups\uploads
REM  Schedule this file in Windows Task Scheduler (see docs\SETUP_GUIDE.md).
REM  TIP: also copy the "backups" folder to another PC / NAS / USB drive weekly.
REM ==================================================================
cd /d "%~dp0"
if not exist "%~dp0backups" mkdir "%~dp0backups"
"%~dp0venv\Scripts\python.exe" "%~dp0scripts\backup_db.py" >> "%~dp0backups\backup_log.txt" 2>&1
robocopy "%~dp0instance\uploads" "%~dp0backups\uploads" /MIR /NFL /NDL /NJH /NJS >> "%~dp0backups\backup_log.txt"
echo %date% %time% backup finished >> "%~dp0backups\backup_log.txt"
