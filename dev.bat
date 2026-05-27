@echo off
chcp 65001 >nul 2>&1
setlocal EnableDelayedExpansion
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

:: -- Paths --
set "ROOT=%~dp0"
set "BACKEND=%ROOT%backend"
set "FRONTEND=%ROOT%frontend"
set "VENV=%BACKEND%\.venv\Scripts"
set "PYTHON=%VENV%\python.exe"
set "UVICORN=%VENV%\uvicorn.exe"

echo.
echo  SoloAPI Dev Launcher
echo.

:: -- 1. Check venv --
if not exist "%PYTHON%" (
    echo  [ERROR] Python venv not found: %PYTHON%
    echo  Run: cd backend ^&^& uv sync
    pause
    exit /b 1
)
echo  [OK] venv

:: -- 2. Check Docker --
docker info >nul 2>&1
if errorlevel 1 (
    echo  [WAIT] Starting Docker Desktop...
    start "" "C:\Program Files\Docker\Docker\Docker Desktop.exe" 2>nul
    set "READY=0"
    for /L %%i in (1,1,36) do (
        if !READY! equ 0 (
            timeout /t 5 /nobreak >nul
            docker info >nul 2>&1 && set "READY=1"
        )
    )
    if !READY! equ 0 (
        echo  [ERROR] Docker failed to start
        pause
        exit /b 1
    )
)
echo  [OK] Docker

:: -- 3. Verify 1Panel containers --
set "PG_OK=0"
for /f %%a in ('docker ps -q -f "name=1Panel-postgresql" 2^>nul') do set "PG_OK=1"
if !PG_OK! equ 0 (
    echo  [ERROR] 1Panel PostgreSQL not running. Start it in 1Panel first.
    pause
    exit /b 1
)
echo  [OK] PostgreSQL

set "RD_OK=0"
for /f %%a in ('docker ps -q -f "name=1Panel-redis" 2^>nul') do set "RD_OK=1"
if !RD_OK! equ 0 (
    echo  [ERROR] 1Panel Redis not running. Start it in 1Panel first.
    pause
    exit /b 1
)
echo  [OK] Redis

:: -- 4. Migrate --
echo  [RUN] Migrating...
pushd "%BACKEND%"
"%PYTHON%" manage.py migrate --run-syncdb 2>&1
popd

:: -- 5. Launch services in one terminal window when Windows Terminal is available --
echo.
echo  Launching...
echo.

set "LAUNCH_MODE=one Windows Terminal window with five tabs"
where wt >nul 2>&1
if not errorlevel 1 (
    start "SoloAPI Dev" wt ^
        new-tab --title "Worker" cmd /k "cd /d ""%BACKEND%"" && echo  === SoloAPI Task Worker === && echo. && ""%PYTHON%"" manage.py run_redis_tasks --continuous" ^
        ; new-tab --title "Probe" cmd /k "cd /d ""%BACKEND%"" && echo  === SoloAPI Health Probe === && echo. && ""%PYTHON%"" manage.py probe_providers --interval 60" ^
        ; new-tab --title "Expire" cmd /k "cd /d ""%BACKEND%"" && echo  === SoloAPI Order Expiration === && echo. && ""%PYTHON%"" manage.py expire_orders --interval 60" ^
        ; new-tab --title "Backend" cmd /k "cd /d ""%BACKEND%"" && echo  === SoloAPI Backend === && echo  http://localhost:8000 && echo. && ""%UVICORN%"" soloapi.asgi:application --host 0.0.0.0 --port 8000 --reload --workers 1" ^
        ; new-tab --title "Frontend" cmd /k "cd /d ""%FRONTEND%"" && echo  === SoloAPI Frontend === && echo  http://localhost:5173 && echo. && npx vite --host 0.0.0.0 --port 5173"
) else (
    set "LAUNCH_MODE=five cmd windows"
    echo  [WARN] Windows Terminal wt.exe not found. Falling back to cmd windows.
    start "SoloAPI Worker (tasks)" cmd /k "cd /d ""%BACKEND%"" && echo  === SoloAPI Task Worker === && echo. && ""%PYTHON%"" manage.py run_redis_tasks --continuous"
    start "SoloAPI Probe (health)" cmd /k "cd /d ""%BACKEND%"" && echo  === SoloAPI Health Probe === && echo. && ""%PYTHON%"" manage.py probe_providers --interval 60"
    start "SoloAPI Order Expire" cmd /k "cd /d ""%BACKEND%"" && echo  === SoloAPI Order Expiration === && echo. && ""%PYTHON%"" manage.py expire_orders --interval 60"
    start "SoloAPI Backend (8000)" cmd /k "cd /d ""%BACKEND%"" && echo  === SoloAPI Backend === && echo  http://localhost:8000 && echo. && ""%UVICORN%"" soloapi.asgi:application --host 0.0.0.0 --port 8000 --reload --workers 1"
    start "SoloAPI Frontend (5173)" cmd /k "cd /d ""%FRONTEND%"" && echo  === SoloAPI Frontend === && echo  http://localhost:5173 && echo. && npx vite --host 0.0.0.0 --port 5173"
)

echo  Worker   : task-worker
echo  Probe    : health check every 60s
echo  Expire   : order cleanup every 60s
echo  Backend  : http://localhost:8000
echo  Frontend : http://localhost:5173
echo.
echo  Opened: !LAUNCH_MODE!. Close it to stop.
echo.
pause
