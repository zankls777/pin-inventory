"""权限管理接口：读取/保存「角色 -> 可见页签」矩阵。仅管理员可访问。"""
from flask import Blueprint

import config
from api.auth import admin_required, login_required
from api.common import actor, ok, payload
from db import get_db
from services import permission_service

bp = Blueprint("permissions", __name__, url_prefix="/api")


@bp.get("/permissions")
@admin_required
def get_permissions():
    conn = get_db()
    return ok({
        "matrix": permission_service.matrix(conn),
        "roles": [{"value": r, "label": config.ROLE_LABELS.get(r, r)} for r in config.ROLES],
        "tabs": [{"value": k, "label": v} for k, v in config.TAB_LABELS.items()],
        "locked": {r: list(t) for r, t in config.ROLE_TABS_LOCKED.items()},
    })


@bp.put("/permissions")
@admin_required
def save_permissions():
    matrix = permission_service.save_matrix(get_db(), payload(), actor())
    return ok({"matrix": matrix})


@bp.get("/permissions/me")
@login_required
def my_tabs():
    """登录后取自己角色的可见页签（前端导航按它渲染）。"""
    from flask import session
    role = (session.get("user") or {}).get("role", "")
    return ok({"role": role, "tabs": permission_service.tabs_for(get_db(), role)})
