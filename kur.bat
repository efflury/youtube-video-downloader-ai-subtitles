@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo YouTube Video Downloader kurulumu basliyor...
where py >nul 2>nul
if %ERRORLEVEL% NEQ 0 (
  echo Python Launcher bulunamadi. Python 3.12 veya daha yenisini yukleyin.
  pause
  exit /b 1
)
py -3.12 -m venv .venv
if %ERRORLEVEL% NEQ 0 (
  echo Python 3.12 bulunamadi. Gerekirse py --list ile surumleri kontrol et.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if %ERRORLEVEL% NEQ 0 (
  echo Paket kurulumu basarisiz.
  pause
  exit /b 1
)
echo.
echo Kurulum bitti. FFmpeg ve FFprobe icin README.md dosyasini kontrol edin.
echo Programi baslat.bat ile acabilirsiniz.
pause
