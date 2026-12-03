@echo off
REM ============================================================
REM  Cross-Device Autonomous Agent Swarm — One-Command Startup
REM ============================================================
setlocal

set ROOT=%~dp0
set BACKEND=%ROOT%backend
set FRONTEND=%ROOT%frontend
set VENV=%ROOT%.venv
set VENV_PY=%VENV%\Scripts\python.exe
set VENV_PIP=%VENV%\Scripts\pip.exe
set VENV_UV=%VENV%\Scripts\uvicorn.exe

echo.
echo =========================================
echo  Cross-Device Autonomous Agent Swarm
echo =========================================
echo.

REM --- Check Python ---------------------------------------------------------
python --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Python not found. Install Python 3.11+ and add it to PATH.
    exit /b 1
)

REM --- Check Node -----------------------------------------------------------
node --version >nul 2>&1
if %ERRORLEVEL% NEQ 0 (
    echo [ERROR] Node.js not found. Install Node.js 18+ and add it to PATH.
    exit /b 1
)

REM --- Create/verify venv ---------------------------------------------------
if not exist "%VENV_PY%" (
    echo [INFO] Creating Python virtual environment...
    python -m venv "%VENV%"
)

REM --- Install backend deps (only if needed) --------------------------------
echo [INFO] Checking backend dependencies...
"%VENV_PIP%" install -q --only-binary=:all: greenlet 2>nul
"%VENV_PIP%" install -q sqlalchemy==2.0.35 --no-deps 2>nul
"%VENV_PIP%" install -q -r "%BACKEND%\requirements.txt" --no-build-isolation 2>nul

REM --- Install frontend deps ------------------------------------------------
if not exist "%FRONTEND%\node_modules" (
    echo [INFO] Installing frontend dependencies...
    pushd "%FRONTEND%"
    npm install --silent
    popd
)

REM --- Check MQTT (Mosquitto optional) -------------------------------------
sc query mosquitto >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    echo [INFO] Mosquitto MQTT broker is running.
) else (
    echo [INFO] Mosquitto not detected — in-process MQTT fallback will be used.
)

REM --- Initialize database --------------------------------------------------
echo [INFO] Initializing database...
pushd "%BACKEND%"
"%VENV_PY%" -c "from app.database import init_db; init_db(); print('[INFO] Database ready.')"
popd

REM --- Start backend in new window ------------------------------------------
echo [INFO] Starting backend on http://localhost:8000 ...
start "AgentSwarm-Backend" cmd /k "cd /d %BACKEND% && set DEMO_MODE=true&& %VENV_UV% app.main:app --host 0.0.0.0 --port 8000"

REM --- Wait for backend to be ready -----------------------------------------
timeout /t 4 /nobreak >nul

REM --- Start frontend in new window -----------------------------------------
echo [INFO] Starting frontend on http://localhost:5173 ...
start "AgentSwarm-Frontend" cmd /k "cd /d %FRONTEND% && npm run dev"

echo.
echo =========================================
echo  Services started!
echo =========================================
echo  Frontend:    http://localhost:5173
echo  Backend:     http://localhost:8000
echo  API Docs:    http://localhost:8000/docs
echo  Health:      http://localhost:8000/health
echo =========================================
echo.
echo  Press any key to exit this launcher (services keep running).
pause >nul
