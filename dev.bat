@echo off
:: SoloAPI — Windows one-click dev launcher
:: Opens backend and frontend in separate cmd windows.
:: Requirements: uv, node/npm

title SoloAPI Dev Launcher

echo.
echo  SoloAPI Dev Launcher
echo  ====================
echo  Backend  -^> http://localhost:8000
echo  Frontend -^> http://localhost:5173
echo  Admin UI -^> http://localhost:5173/admin/login
echo.

:: Check uv
where uv >nul 2>&1
if errorlevel 1 (
    echo [ERROR] uv not found. Install from https://docs.astral.sh/uv/
    pause
    exit /b 1
)

:: Check node
where node >nul 2>&1
if errorlevel 1 (
    echo [ERROR] node not found. Install from https://nodejs.org/
    pause
    exit /b 1
)

:: Install frontend deps if needed
if not exist "frontend\node_modules" (
    echo [setup] Installing frontend dependencies...
    cd frontend && npm install && cd ..
)

:: Install backend deps if needed
if not exist "backend\.venv" (
    echo [setup] Installing backend dependencies...
    cd backend && uv sync --all-groups && cd ..
)

:: Start backend in a new window
echo [start] Starting backend...
start "SoloAPI Backend" cmd /k "cd /d %~dp0backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"

:: Small delay so backend starts first
timeout /t 2 /nobreak >nul

:: Start frontend in a new window
echo [start] Starting frontend...
start "SoloAPI Frontend" cmd /k "cd /d %~dp0frontend && npm run dev"

echo.
echo  Both services are starting in separate windows.
echo  Press any key to close this launcher (services keep running).
echo.
pause >nul
