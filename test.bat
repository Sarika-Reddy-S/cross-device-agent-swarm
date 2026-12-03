@echo off
REM ============================================================
REM  Cross-Device Autonomous Agent Swarm — Test Runner
REM ============================================================
setlocal

set ROOT=%~dp0
set BACKEND=%ROOT%backend
set VENV=%ROOT%.venv
set VENV_PY=%VENV%\Scripts\python.exe

echo.
echo =========================================
echo  Running Cross-Device Agent Swarm Tests
echo =========================================
echo.

REM --- Verify env -----------------------------------------------------------
if not exist "%VENV_PY%" (
    echo [ERROR] Virtual environment not found. Run start.bat first.
    exit /b 1
)

REM --- Set test database to isolated file -----------------------------------
set DATABASE_URL=sqlite:///./test_agent_swarm.db
set DEMO_MODE=true

REM --- Run all tests --------------------------------------------------------
pushd "%BACKEND%"
"%VENV_PY%" -m pytest tests/ -v --tb=short
set EXIT_CODE=%ERRORLEVEL%
popd

echo.
if %EXIT_CODE% EQU 0 (
    echo [PASS] All tests passed.
) else (
    echo [FAIL] Some tests failed. See output above.
)

exit /b %EXIT_CODE%
