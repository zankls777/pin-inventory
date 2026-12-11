@echo off
REM PIN Inventory - production launcher (Windows). Usage: deploy\start_prod.bat [--check]
setlocal
cd /d "%~dp0.."

if "%PIN_SECRET_KEY%"=="" (
  echo [ERROR] PIN_SECRET_KEY is not set.
  echo Fill deploy\env.example.bat, save as deploy\env.local.bat, then: call deploy\env.local.bat
  exit /b 2
)

set "PYTHON=C:\Users\zhu-10\AppData\Local\Programs\Python\Python312\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"

"%PYTHON%" serve.py %*
set "RC=%ERRORLEVEL%"
endlocal & exit /b %RC%
