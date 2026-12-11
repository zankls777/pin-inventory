# -*- coding: utf-8 -*-
"""生产环境启动器：waitress WSGI + 启动预检 + 优雅停机 + 结构化日志。

用法：
    python serve.py --check                 # 只做启动预检，不监听端口
    python serve.py                        # 按环境变量启动（生产）
    python serve.py --port 5801 --insecure # 本机试跑，跳过密钥强度检查
预检失败直接退出码 2；Ctrl+C / SIGTERM 走优雅停机，等现有请求跑完再退出。
"""
import argparse
import json
import os
import signal
import sys
import threading
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
# 必须在导入 config/app 之前设置：config 模块在 import 时读取环境变量
os.environ["PIN_PROD"] = "1"

import config  # noqa: E402

DEV_SECRET = "pin-inventory-dev-secret-change-me"
MIN_SECRET_LEN = 24


def log(event, **fields):
    """一行一条 JSON，供日志采集/文件重定向使用；不记录密钥与请求体。"""
    rec = {"ts": datetime.now().isoformat(timespec="seconds"), "level": "INFO",
           "event": event, "service": "pin-inventory", "mode": "production"}
    rec.update(fields)
    print(json.dumps(rec, ensure_ascii=False), flush=True)


def preflight(allow_insecure=False):
    """集中校验生产配置，快速失败。返回诊断 dict，不产生副作用。"""
    problems, hints = [], []
    weak_secret = config.SECRET_KEY == DEV_SECRET or len(config.SECRET_KEY) < MIN_SECRET_LEN
    if weak_secret:
        if allow_insecure:
            hints.append("PIN_SECRET_KEY 处于开发默认值/过短，--insecure 已放行，仅可本机试跑")
        else:
            problems.append(f"PIN_SECRET_KEY 未设置或短于 {MIN_SECRET_LEN} 字符")
            hints.append("生成: python -c \"import secrets;print(secrets.token_urlsafe(48))\" 然后 set PIN_SECRET_KEY=...")
    if config.DEBUG:
        problems.append("PIN_DEBUG=1 不能用于生产")
        hints.append("set PIN_DEBUG=0")
    if config.PROD_THREADS < 2 or config.PROD_THREADS > 64:
        problems.append("PIN_PROD_THREADS 需在 2~64")
    if not 1 <= config.PROD_PORT <= 65535:
        problems.append("PIN_PROD_PORT 需在 1~65535")
    if not config.DB_PATH.parent.is_dir():
        problems.append(f"数据库目录不存在且不可创建: {config.DB_PATH.parent}")
    if config.PROD_HOST == "0.0.0.0":
        hints.append("监听全部网卡：确认已置于内网/反向代理之后，或改用 PIN_PROD_HOST=127.0.0.1")
    if not config.COOKIE_SECURE:
        hints.append("直连 HTTP 时保持 PIN_COOKIE_SECURE=0；前置 HTTPS 反向代理后设为 1")
    return {
        "ok": not problems,
        "listen": f"{config.PROD_HOST}:{config.PROD_PORT}",
        "threads": config.PROD_THREADS,
        "connection_limit": config.PROD_CONNECTION_LIMIT,
        "trusted_proxy": config.PROD_TRUSTED_PROXY or None,
        "cookie_secure": config.COOKIE_SECURE,
        "db": str(config.DB_PATH),
        "secret_source": "environment" if not weak_secret else "default/dev",
        "problems": problems,
        "hints": hints,
    }


def build_server():
    """create_server 而非 serve()：拿到 server 对象才能注册信号做优雅停机。"""
    from waitress import create_server
    from app import app

    kwargs = dict(
        host=config.PROD_HOST,
        port=config.PROD_PORT,
        threads=config.PROD_THREADS,
        connection_limit=config.PROD_CONNECTION_LIMIT,
        channel_timeout=config.PROD_CHANNEL_TIMEOUT,
        ident="PIN-Inventory",
        clear_untrusted_proxy_headers=True,
    )
    if config.PROD_TRUSTED_PROXY:
        kwargs["trusted_proxy"] = config.PROD_TRUSTED_PROXY
        kwargs["trusted_proxy_headers"] = "x-forwarded-for x-forwarded-proto x-forwarded-port x-forwarded-host"
    return create_server(app, **kwargs), app


def main():
    ap = argparse.ArgumentParser(description="PIN 针库存管理系统 - 生产环境启动器")
    ap.add_argument("--check", action="store_true", help="只做预检，不启动服务")
    ap.add_argument("--host", default=None, help="覆盖 PIN_PROD_HOST")
    ap.add_argument("--port", type=int, default=None, help="覆盖 PIN_PROD_PORT")
    ap.add_argument("--threads", type=int, default=None, help="覆盖 PIN_PROD_THREADS")
    ap.add_argument("--insecure", action="store_true", help="跳过密钥强度检查（仅本机试跑）")
    args = ap.parse_args()

    if args.host:
        os.environ["PIN_PROD_HOST"] = args.host
    if args.port:
        os.environ["PIN_PROD_PORT"] = str(args.port)
    if args.threads:
        os.environ["PIN_PROD_THREADS"] = str(args.threads)
    # 命令行覆盖发生在 config 已导入之后，这里同步到模块属性
    if args.host:
        config.PROD_HOST = args.host
    if args.port:
        config.PROD_PORT = args.port
    if args.threads:
        config.PROD_THREADS = args.threads

    report = preflight(allow_insecure=args.insecure)
    log("preflight", **report)
    if not report["ok"]:
        for p in report["problems"]:
            log("preflight_error", message=p)
        sys.exit(2)
    if args.check:
        print("PREFLIGHT_OK")
        return

    # 建目录 + 幂等建表/迁移，放启动阶段而非首个请求
    config.ensure_dirs()
    from db import init_db
    init_db()

    server, _ = build_server()
    stopping = threading.Event()

    def shutdown(signum, _frame):
        if stopping.is_set():
            return
        stopping.set()
        log("shutdown_signal", signal=signum)
        # server.close() 需从别的线程调用：信号处理器运行在 wasyncore 主循环线程上
        threading.Thread(target=server.close, name="pin-shutdown", daemon=True).start()

    for sig in (signal.SIGINT, signal.SIGTERM, getattr(signal, "SIGBREAK", signal.SIGTERM)):
        try:
            signal.signal(sig, shutdown)
        except (ValueError, OSError):
            pass  # 某些平台/线程环境不支持注册，忽略后仍可手动关闭

    log("server_start", listen=report["listen"], threads=report["threads"],
        db=report["db"], wsgi="waitress", cookie_secure=report["cookie_secure"])
    try:
        server.run()
    finally:
        log("server_stop", listen=report["listen"])


if __name__ == "__main__":
    main()
