@echo off
echo SoloAPI Django Development Server (ASGI / uvicorn)
echo ===================================================

if not exist "data" mkdir data
if not exist "data\backups" mkdir data\backups

python manage.py migrate --run-syncdb 2>nul

if "%PORT%"=="" set PORT=9090

echo Starting ASGI server on http://localhost:%PORT%
.venv\Scripts\uvicorn soloapi.asgi:application --host 0.0.0.0 --port %PORT% --reload --workers 1
