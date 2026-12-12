#!/usr/bin/env bash
# PIN Inventory production environment template (POSIX sh / bash)
# Copy to deploy/env.local.sh and fill real values. start_prod.sh loads it automatically.
# Generate a key:  python -c "import secrets;print(secrets.token_urlsafe(48))"

# Optional: absolute path to the interpreter that has Flask + waitress installed.
# export PIN_PYTHON="/usr/bin/python3"

export PIN_SECRET_KEY="REPLACE_WITH_RANDOM_SECRET_AT_LEAST_24_CHARS"
export PIN_PROD_HOST="127.0.0.1"
export PIN_PROD_PORT="5800"
export PIN_PROD_THREADS="8"
export PIN_PROD_CONNECTION_LIMIT="100"
export PIN_PROD_CHANNEL_TIMEOUT="120"
# Set both to 1 and the proxy IP behind an HTTPS reverse proxy.
export PIN_COOKIE_SECURE="0"
export PIN_PROD_TRUSTED_PROXY=""
export PIN_DEBUG="0"
