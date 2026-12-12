#!/usr/bin/env bash
# ============================================================
# PIN Inventory - one-click production launcher (Linux / macOS / Git Bash)
#   ./deploy/start_prod.sh [check|install|start|daemon|stop]
#     check   - preflight only, does not bind a port
#     install - install production dependencies only
#     start   - preflight + foreground serve (default)
#     daemon  - preflight + background serve, writes data/prod.log / data/prod.pid
#     stop    - stop the daemon recorded in data/prod.pid
# Optional: copy deploy/env.example.sh to deploy/env.local.sh and fill values.
#           env.local.sh is loaded automatically and is git-ignored.
# Optional: set PIN_PYTHON to override the interpreter.
# ============================================================
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

ACTION="${1:-start}"

if [ -f deploy/env.local.sh ]; then
  # shellcheck disable=SC1091
  . deploy/env.local.sh
fi

CANDIDATES=(
  "${PIN_PYTHON:-}"
  "python3"
  "python"
  "py"
  "/c/Users/zhu-10/AppData/Local/Programs/Python/Python312/python.exe"
)

has_cmd() {
  [ -n "$1" ] || return 1
  if [ -x "$1" ] || command -v "$1" >/dev/null 2>&1; then return 0; fi
  return 1
}

# 选解释器：先挑已装 flask+waitress 的，退而求其次取第一个存在的
PICKED_PY=""
pick_python() {
  local c
  if [ -n "${PIN_PYTHON:-}" ]; then
    if has_cmd "$PIN_PYTHON"; then PICKED_PY="$PIN_PYTHON"; return 0; fi
    echo "[ERROR] PIN_PYTHON not found: $PIN_PYTHON" >&2
    return 3
  fi
  for c in "${CANDIDATES[@]}"; do
    if has_cmd "$c" && "$c" -c "import flask, waitress" >/dev/null 2>&1; then
      PICKED_PY="$c"; return 0
    fi
  done
  for c in "${CANDIDATES[@]}"; do
    if has_cmd "$c"; then PICKED_PY="$c"; return 0; fi
  done
  echo "[ERROR] no Python interpreter found; run 'install' first" >&2
  return 3
}

need_python() { pick_python || exit $?; }

case "$ACTION" in
  check)
    need_python
    "$PICKED_PY" serve.py --check
    ;;
  install)
    need_python
    echo "[INFO] installing production dependencies with $PICKED_PY..."
    "$PICKED_PY" -m pip install -r requirements-prod.txt
    ;;
  start)
    need_python
    "$PICKED_PY" serve.py --check
    rc=$?
    [ "$rc" -eq 2 ] && exit 2
    exec "$PICKED_PY" serve.py
    ;;
  daemon)
    need_python
    "$PICKED_PY" serve.py --check
    rc=$?
    [ "$rc" -eq 2 ] && exit 2
    # 解析成绝对 python.exe：py 启动器在 detached 子进程里会丢依赖上下文。
    PY_EXE="$("$PICKED_PY" -c 'import sys;print(sys.executable)' 2>/dev/null)"
    [ -z "$PY_EXE" ] && PY_EXE="$PICKED_PY"
    "$PICKED_PY" deploy/_spawn.py start "$PY_EXE"
    rc=$?
    [ "$rc" -ne 0 ] && exit "$rc"
    echo "[OK] daemon started  log=data/prod.log  pidfile=data/prod.pid"
    ;;
  stop)
    need_python
    "$PICKED_PY" deploy/_spawn.py stop
    exit $?
    ;;
  *)
    echo "[ERROR] unknown action: $ACTION"
    echo "Usage: $0 [check|install|start|daemon|stop]"
    exit 64
    ;;
esac
