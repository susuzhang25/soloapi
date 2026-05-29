@echo off
chcp 65001 >nul 2>&1
setlocal EnableDelayedExpansion
set PYTHONIOENCODING=utf-8
set PYTHONUTF8=1

:: -- Paths --
set "ROOT=%~dp0"
set "BACKEND=%ROOT%backend"
set "FRONTEND=%ROOT%frontend"
set "FRONTEND_PORT=15173"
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

:: -- 2. Django checks and database migration --
echo  [RUN] Django system check...
pushd "%BACKEND%"
"%PYTHON%" manage.py check
if errorlevel 1 (
    popd
    echo  [ERROR] Django system check failed
    pause
    exit /b 1
)
popd
echo  [OK] Django

echo  [RUN] Migrating...
pushd "%BACKEND%"
"%PYTHON%" manage.py migrate --run-syncdb 2>&1
if errorlevel 1 (
    popd
    echo  [ERROR] Database migration failed. Check PostgreSQL/WSL and .env DB_* settings.
    pause
    exit /b 1
)
popd
echo  [OK] Database

:: -- 3. Launch services --
echo.
echo  Launching...
echo.

set "TAB_DIR=%TEMP%\soloapi-dev-tabs"
if not exist "%TAB_DIR%" mkdir "%TAB_DIR%" >nul 2>&1

> "%TAB_DIR%\worker.cmd" (
    echo @echo off
    echo chcp 65001 ^>nul 2^>^&1
    echo set PYTHONIOENCODING=utf-8
    echo set PYTHONUTF8=1
    echo cd /d "%BACKEND%"
    echo echo  === SoloAPI Task Worker ===
    echo echo.
    echo "%PYTHON%" manage.py run_redis_tasks --continuous
)

> "%TAB_DIR%\probe.cmd" (
    echo @echo off
    echo chcp 65001 ^>nul 2^>^&1
    echo set PYTHONIOENCODING=utf-8
    echo set PYTHONUTF8=1
    echo cd /d "%BACKEND%"
    echo echo  === SoloAPI Health Probe ===
    echo echo.
    echo "%PYTHON%" manage.py probe_providers --interval 60
)

> "%TAB_DIR%\expire.cmd" (
    echo @echo off
    echo chcp 65001 ^>nul 2^>^&1
    echo set PYTHONIOENCODING=utf-8
    echo set PYTHONUTF8=1
    echo cd /d "%BACKEND%"
    echo echo  === SoloAPI Order Expiration ===
    echo echo.
    echo "%PYTHON%" manage.py expire_orders --interval 60
)

> "%TAB_DIR%\backup.cmd" (
    echo @echo off
    echo chcp 65001 ^>nul 2^>^&1
    echo set PYTHONIOENCODING=utf-8
    echo set PYTHONUTF8=1
    echo cd /d "%BACKEND%"
    echo echo  === SoloAPI Auto Backup ===
    echo echo.
    echo "%PYTHON%" manage.py run_auto_backups --continuous --interval 300
)

> "%TAB_DIR%\backend.cmd" (
    echo @echo off
    echo chcp 65001 ^>nul 2^>^&1
    echo set PYTHONIOENCODING=utf-8
    echo set PYTHONUTF8=1
    echo cd /d "%BACKEND%"
    echo echo  === SoloAPI Backend ===
    echo echo  http://localhost:8000
    echo echo.
    echo "%UVICORN%" soloapi.asgi:application --host 0.0.0.0 --port 8000 --reload --workers 1
)

> "%TAB_DIR%\frontend.cmd" (
    echo @echo off
    echo chcp 65001 ^>nul 2^>^&1
    echo set VITE_DEV_PORT=%FRONTEND_PORT%
    echo cd /d "%FRONTEND%"
    echo echo  === SoloAPI Frontend ===
    echo echo  http://localhost:%FRONTEND_PORT%
    echo echo.
    echo npx vite --host 0.0.0.0 --port %FRONTEND_PORT%
)

set "LAUNCH_MODE=one Windows Terminal window with six tabs"
where wt >nul 2>&1
if not errorlevel 1 (
    start "SoloAPI Dev" wt ^
        new-tab --title "Worker" cmd.exe /k call "%TAB_DIR%\worker.cmd" ^
        ; new-tab --title "Probe" cmd.exe /k call "%TAB_DIR%\probe.cmd" ^
        ; new-tab --title "Expire" cmd.exe /k call "%TAB_DIR%\expire.cmd" ^
        ; new-tab --title "Backup" cmd.exe /k call "%TAB_DIR%\backup.cmd" ^
        ; new-tab --title "Backend" cmd.exe /k call "%TAB_DIR%\backend.cmd" ^
        ; new-tab --title "Frontend" cmd.exe /k call "%TAB_DIR%\frontend.cmd"
) else (
    set "LAUNCH_MODE=six cmd windows"
    echo  [WARN] Windows Terminal wt.exe not found. Falling back to cmd windows.
    start "SoloAPI Worker (tasks)" cmd /k call "%TAB_DIR%\worker.cmd"
    start "SoloAPI Probe (health)" cmd /k call "%TAB_DIR%\probe.cmd"
    start "SoloAPI Order Expire" cmd /k call "%TAB_DIR%\expire.cmd"
    start "SoloAPI Auto Backup" cmd /k call "%TAB_DIR%\backup.cmd"
    start "SoloAPI Backend (8000)" cmd /k call "%TAB_DIR%\backend.cmd"
    start "SoloAPI Frontend (5173)" cmd /k call "%TAB_DIR%\frontend.cmd"
)

echo  Worker   : task-worker (requires Redis when TASK_BACKEND uses django_tasks_redis)
echo  Probe    : health check every 60s
echo  Expire   : order cleanup every 60s
echo  Backup   : auto backup scheduler every 300s
echo  Backend  : http://localhost:8000
echo  Frontend : http://localhost:%FRONTEND_PORT%
echo.
echo  Opened: !LAUNCH_MODE!. Close it to stop.
echo.
pause
