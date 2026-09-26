@echo off
setlocal

set "NEXXA=C:\Users\Admin\NEXXA"
set "BACKEND=%NEXXA%\backend"
set "FRONTEND=%NEXXA%\frontend"
set "PY=%BACKEND%\venv\Scripts\python.exe"

echo Starting NEXXA...

start "NEXXA Backend" powershell -NoExit -ExecutionPolicy Bypass -Command "Set-Location -LiteralPath '%BACKEND%'; & '%PY%' -m uvicorn app.main:app --host 127.0.0.1 --port 8000"

start "NEXXA Frontend" powershell -NoExit -ExecutionPolicy Bypass -Command "Set-Location -LiteralPath '%FRONTEND%'; & python -m http.server 5500"

timeout /t 3 /nobreak >nul

start "" "http://127.0.0.1:5500"

echo NEXXA started.
exit

