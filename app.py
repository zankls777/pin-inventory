"""PIN 针库存管理系统入口：Blueprint 组装 + 静态前端 + 统一错误处理 + 操作日志钩子。"""
import json
import sqlite3
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory
from werkzeug.exceptions import RequestEntityTooLarge

import config
from db import close_db, get_db, init_db

ROOT = Path(__file__).resolve().parent


def create_app():
    config.ensure_dirs()
    init_db()
    app = Flask(__name__, static_folder=str(ROOT / "static"), static_url_path="/static")
    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        MAX_CONTENT_LENGTH=(config.MAX_BODY_MB + 2) * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=config.SESSION_COOKIE_HTTPONLY,
        SESSION_COOKIE_SAMESITE=config.SESSION_COOKIE_SAMESITE,
        SESSION_COOKIE_SECURE=config.COOKIE_SECURE,
        PERMANENT_SESSION_LIFETIME=timedelta(seconds=config.PERMANENT_SESSION_LIFETIME),
        JSON_AS_ASCII=False,
    )
    app.json.ensure_ascii = False

    from api import (attachments, auth, configs, exports, inventory, logs, master, orders,
                     permissions, personnel, pins, reports, seals, updates)
    for mod in (auth, pins, personnel, inventory, orders, seals, reports, exports,
                attachments, logs, master, configs, permissions, updates):
        app.register_blueprint(mod.bp)

    app.teardown_appcontext(close_db)

    def prod_log(event, **fields):
        """生产模式结构化日志：一行一条 JSON，不落请求体、密码与令牌。"""
        rec = {"ts": datetime.now().isoformat(timespec="seconds"), "level": "INFO",
               "event": event, "service": "pin-inventory", "mode": "production"}
        rec.update(fields)
        print(json.dumps(rec, ensure_ascii=False), flush=True)

    @app.before_request
    def mark_request():
        # 请求 ID 贯穿日志与响应头，便于按一次请求串起排查链路
        g.request_id = uuid.uuid4().hex[:12] if config.PROD else ""
        g.t0 = time.perf_counter()

    @app.after_request
    def harden(response):
        """仅生产模式生效：安全头 + 访问日志。开发模式行为完全不变。"""
        if config.PROD:
            response.headers["X-Request-ID"] = g.get("request_id", "")
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "SAMEORIGIN"
            response.headers["Referrer-Policy"] = "same-origin"
            response.headers["X-XSS-Protection"] = "0"
            # 页面无内联脚本；内联 style 属性用于进度条宽度，故 style-src 放开 inline
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; "
                "frame-ancestors 'self'; base-uri 'self'; form-action 'self'")
            prod_log("http_request", request_id=g.get("request_id", ""),
                     method=request.method, path=request.path, status=response.status_code,
                     duration_ms=round((time.perf_counter() - g.get("t0", time.perf_counter())) * 1000, 1),
                     ip=request.remote_addr or "")
        return response

    @app.after_request
    def write_operation_log(response):
        """所有写操作自动落 operation_log：谁、何时、对哪个接口做了什么、结果状态码。
        4xx/5xx 也记录（含登录失败），便于审计异常尝试；只拦 API 路径。"""
        try:
            if request.path.startswith("/api/") and request.method in ("POST", "PUT", "DELETE", "PATCH"):
                from flask import session
                from services import log_service
                user = session.get("user") or {}
                path = request.path
                # 模块取 /api/<module> 第二段；动作按方法与路径特征归纳
                module = path.split("/")[2] if path.count("/") >= 2 else ""
                last = path.rstrip("/").split("/")[-1]
                action_map = {"login": "登录", "logout": "登出", "batch": "批量创建",
                              "batch-complete": "整批完成", "complete": "完成工单",
                              "close": "关闭", "rollover": "月结", "upload": "上传",
                              "dispatch": "分发通知", "backup": "备份恢复",
                              "ledger": "台账导入", "confirm": "核实新值",
                              "backfill": "历史回填", "check": "检查更新",
                              "pull": "拉取更新", "settings": "保存更新设置",
                              "import": "批量导入", "template": "下载模板"}
                detail = ""
                if request.mimetype == "application/json":
                    detail = request.get_json(silent=True) or {}
                    if isinstance(detail, dict):  # 密码类字段不落日志
                        detail = {k: v for k, v in detail.items() if "password" not in k.lower()}
                elif request.mimetype and request.mimetype.startswith("multipart/"):
                    # 文件上传：记录表单字段与文件名，不落文件内容
                    detail = dict(request.form)
                    fs = request.files.get("file")
                    if fs is not None:
                        detail["file"] = fs.filename
                operator = user.get("name", "")
                if not operator and module == "auth" and isinstance(detail, dict):
                    # 登录/登出请求：session 里还没有人，用提交的账号名留痕（失败尝试也可见）
                    operator = str(detail.get("username", ""))
                target = last if len(last) < 40 and last not in ("api", module) else ""
                log_service.write_log(
                    get_db(), operator=operator, operator_id=user.get("user_id"),
                    method=request.method, module=module, path=path,
                    target=target or action_map.get(last, ""),
                    detail=detail, status_code=response.status_code, ip=request.remote_addr or "")
        except Exception:
            pass  # 日志失败不影响业务响应
        return response

    @app.get("/")
    def index():
        resp = send_from_directory(str(ROOT / "static"), "index.html")
        # 入口页不缓存：改前端后刷新即生效，避免浏览器拿旧的 app.js 跑出旧菜单
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
        return resp

    @app.get("/favicon.ico")
    def favicon():
        return "", 204

    @app.get("/health")
    def health():
        from db import connect, scalar
        conn = connect()
        try:
            pins_count = scalar(conn, "SELECT COUNT(*) FROM pin_base_info WHERE is_deleted = 0")
        finally:
            conn.close()
        return jsonify({"status": "ok", "pins": pins_count, "db": str(config.DB_PATH)})

    @app.get("/ready")
    def ready():
        """就绪探针：DB 可连 + 核心表齐备才返回 200，供反向代理/编排摘挂流量。"""
        from db import connect
        try:
            conn = connect()
            try:
                names = {r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}
                missing = [t for t in ("pin_base_info", "personnel", "app_settings") if t not in names]
                assert not missing, f"缺表: {','.join(missing)}"
                conn.execute("SELECT 1 FROM pin_base_info LIMIT 1").fetchone()
            finally:
                conn.close()
        except Exception:
            if config.PROD:
                prod_log("readiness_failed", request_id=g.get("request_id", ""))
            return jsonify({"status": "not_ready", "name": "DB_UNAVAILABLE"}), 503
        return jsonify({"status": "ready", "db": str(config.DB_PATH)})

    @app.errorhandler(ValueError)
    def on_value_error(exc):
        return jsonify({"error": str(exc), "name": "BAD_REQUEST"}), 400

    @app.errorhandler(sqlite3.IntegrityError)
    def on_integrity_error(exc):
        return jsonify({"error": str(exc), "name": "CONFLICT"}), 409

    @app.errorhandler(RequestEntityTooLarge)
    def on_too_large(_exc):
        return jsonify({"error": f"文件超过 {config.MAX_BODY_MB} MB 限制", "name": "TOO_LARGE"}), 413

    @app.errorhandler(404)
    def on_404(_exc):
        if request.path.startswith("/api/"):
            return jsonify({"error": "接口不存在: " + request.path, "name": "NOT_FOUND"}), 404
        resp = send_from_directory(str(ROOT / "static"), "index.html")
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
        return resp

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host=config.HOST, port=config.PORT, debug=config.DEBUG, threaded=True)
