"""登录 / 会话 / 权限。"""
from functools import wraps

from flask import Blueprint, jsonify, request, session

from api.common import ok, payload
from db import get_db
from services import personnel_service

bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user"):
            return jsonify({"error": "请先登录", "name": "AUTH_REQUIRED"}), 401
        return fn(*args, **kwargs)
    return wrapper


def write_required(fn):
    """QC 角色只读；admin / technician 可写。"""
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if session["user"].get("role") not in ("admin", "technician"):
            return jsonify({"error": "当前角色无写权限", "name": "FORBIDDEN"}), 403
        return fn(*args, **kwargs)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*args, **kwargs):
        if session["user"].get("role") != "admin":
            return jsonify({"error": "需要管理员权限", "name": "FORBIDDEN"}), 403
        return fn(*args, **kwargs)
    return wrapper


@bp.post("/login")
def login():
    data = payload()
    user = personnel_service.authenticate(get_db(), str(data.get("username", "")), str(data.get("password", "")))
    if not user:
        return jsonify({"error": "用户名或密码错误", "name": "AUTH_FAILED"}), 401
    session.clear()
    session["user"] = user
    session.permanent = True
    return ok({"user": user})


@bp.post("/logout")
def logout():
    session.clear()
    return ok({"logged_out": True})


@bp.get("/me")
def me():
    return ok({"user": session.get("user")})
