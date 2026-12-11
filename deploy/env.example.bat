@echo off
REM PIN Inventory production environment template (ASCII only, safe for cmd.exe)
REM Copy to env.local.bat, fill values, then run:  call deploy\env.local.bat
REM Generate a key:  python -c "import secrets;print(secrets.token_urlsafe(48))"

set "PIN_SECRET_KEY=REPLACE_WITH_RANDOM_SECRET_AT_LEAST_24_CHARS"
set "PIN_PROD_HOST=127.0.0.1"
set "PIN_PROD_PORT=5800"
set "PIN_PROD_THREADS=8"
set "PIN_PROD_CONNECTION_LIMIT=100"
set "PIN_PROD_CHANNEL_TIMEOUT=120"
REM Behind an HTTPS reverse proxy set both to 1 and the proxy IP
set "PIN_COOKIE_SECURE=0"
set "PIN_PROD_TRUSTED_PROXY="
set "PIN_DEBUG=0"
