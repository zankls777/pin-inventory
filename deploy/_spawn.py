#!/usr/bin/env python3
"""后台守护辅助：被 start_prod.bat / start_prod.sh 调用，统一 spawn 与停机。

用法：
    python deploy/_spawn.py start   # 后台启动 serve.py，写 data/prod.pid，打印 pid
    python deploy/_spawn.py stop    # 读 pid，发优雅停机信号，等待后清理 pid 文件
用 Python 而非 PowerShell Start-Process，规避 Windows 上环境变量大小写重复键
（如 HTTPS_PROXY / https_proxy）导致的 Start-Process 参数异常。
"""
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
PID_FILE = DATA / "prod.pid"
LOG = DATA / "prod.log"
ERR = DATA / "prod.err.log"
IS_WIN = os.name == "nt"


def _alive(pid):
    if IS_WIN:
        # Windows 的 os.kill(pid, 0) 会转成 TerminateProcess，不能用；用 OpenProcess 探测。
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        ctypes.windll.kernel32.CloseHandle(h)
        return True
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def start(exe=None):
    if PID_FILE.exists():
        print("[ERROR] data/prod.pid exists; remove it first if the old daemon is gone.", file=sys.stderr)
        return 3
    DATA.mkdir(parents=True, exist_ok=True)
    out = open(LOG, "ab", buffering=0)
    err = open(ERR, "ab", buffering=0)
    # 优先用调用方显式传入的解释器绝对路径：py 这类启动器在 detached 子进程里
    # 会丢失 PATH 上下文，导致 serve.py 落到无依赖的 Python 上（flask 缺失）。
    interpreter = exe or sys.executable
    print("[INFO] daemon interpreter:", interpreter, flush=True)
    kwargs = dict(cwd=str(ROOT), stdin=subprocess.DEVNULL, stdout=out, stderr=err, close_fds=True)
    if IS_WIN:
        # 新进程组可接收 CTRL_BREAK_EVENT 做优雅停机；CREATE_NO_WINDOW 避免弹控制台。
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen([interpreter, str(ROOT / "serve.py")], **kwargs)
    PID_FILE.write_text(str(proc.pid), encoding="ascii")
    print(proc.pid)
    return 0


def stop():
    if not PID_FILE.exists():
        print("[ERROR] no daemon pid file: data/prod.pid", file=sys.stderr)
        return 3
    try:
        pid = int(PID_FILE.read_text(encoding="ascii").strip())
    except (ValueError, OSError):
        pid = 0
    if not pid:
        print("[ERROR] invalid pid file content", file=sys.stderr)
        PID_FILE.unlink(missing_ok=True)
        return 3
    print(f"[INFO] stopping daemon pid={pid}")
    if IS_WIN:
        # os.kill(pid, CTRL_BREAK_EVENT) 在无控制台的 detached 进程上会抛 SystemError；
        # 直接调 WinAPI 更稳，失败则退回强杀分支。
        try:
            import ctypes
            ctypes.windll.kernel32.GenerateConsoleCtrlEvent(1, pid)  # 1 = CTRL_BREAK_EVENT
        except Exception:
            pass
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    for _ in range(20):
        time.sleep(0.5)
        if not _alive(pid):
            break
    if _alive(pid):
        print("[WARN] graceful stop timed out, forcing kill")
        if IS_WIN:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
    PID_FILE.unlink(missing_ok=True)
    print("[OK] daemon stopped")
    return 0


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else ""
    exe = sys.argv[2] if len(sys.argv) > 2 else None
    if action == "start":
        sys.exit(start(exe))
    if action == "stop":
        sys.exit(stop())
    print("Usage: _spawn.py [start|stop] [interpreter_path]", file=sys.stderr)
    sys.exit(64)
