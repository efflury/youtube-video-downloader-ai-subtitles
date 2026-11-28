@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Once kur.bat dosyasini calistirin.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install -U pyinstaller
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name YouTubeVideoDownloader --collect-all yt_dlp app.py
if %ERRORLEVEL% EQU 0 echo EXE dosyasi dist\YouTubeVideoDownloader.exe konumunda.
echo Not: FFmpeg ve FFprobe sistemde ayrica kurulu olmali.
pause
