@echo off
REM ============================================================
REM PIN Inventory - one-click production launcher (Windows)
REM   deploy\start_prod.bat [check|install|start|daemon|stop]
REM     check   - preflight only, does not bind a port
REM     install - install production dependencies only
REM     start   - preflight + foreground serve (default)
REM     daemon  - preflight + background serve, writes data\prod.log / data\prod.pid
REM     stop    - stop the daemon recorded in data\prod.pid
REM Optional: copy deploy\env.example.bat to deploy\env.local.bat and fill values.
REM           env.local.bat is loaded automatically and is git-ignored.
REM Optional: set PIN_PYTHON to override the interpreter.
REM ============================================================
setlocal EnableExtensions
cd /d "%~dp0.."

set "ACTION=%~1"
if "%ACTION%"=="" set "ACTION=start"

if exist "%~dp0env.local.bat" call "%~dp0env.local.bat"

set "PYTHON=%PIN_PYTHON%"
if "%PYTHON%"=="" set "PYTHON=C:\Users\zhu-10\AppData\Local\Programs\Python\Python312\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"

if /I "%ACTION%"=="check"   goto :check
if /I "%ACTION%"=="install" goto :install
if /I "%ACTION%"=="start"   goto :start
if /I "%ACTION%"=="daemon"  goto :daemon
if /I "%ACTION%"=="stop"    goto :stop
echo [ERROR] unknown action: %ACTION%
echo Usage: %~nx0 [check^|install^|start^|daemon^|stop]
exit /b 64

:install
echo [INFO] installing production dependencies...
"%PYTHON%" -m pip install -r requirements-prod.txt
exit /b %ERRORLEVEL%

:check
"%PYTHON%" serve.py --check
exit /b %ERRORLEVEL%

:start
"%PYTHON%" serve.py --check
if errorlevel 2 exit /b 2
"%PYTHON%" serve.py
exit /b %ERRORLEVEL%

:daemon
if not exist "data" mkdir "data"
"%PYTHON%" serve.py --check
if errorlevel 2 exit /b 2
if exist "data\prod.pid" (
  echo [WARN] data\prod.pid exists; remove it first if the old daemon is gone.
  exit /b 3
)
echo [INFO] starting background daemon...
for /f "delims=" %%e in ('"%PYTHON%" -c "import sys;print(sys.executable)" 2^>nul') do set "PY_EXE=%%e"
if "%PY_EXE%"=="" set "PY_EXE=%PYTHON%"
"%PY_EXE%" deploy\_spawn.py start "%PY_EXE%"
if errorlevel 1 exit /b %ERRORLEVEL%
echo [OK] daemon started  log=data\prod.log  pidfile=data\prod.pid
exit /b 0

:stop
"%PYTHON%" deploy\_spawn.py stop
exit /b %ERRORLEVEL%
