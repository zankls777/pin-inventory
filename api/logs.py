"""模块G 接口：操作日志查询 / 清理 / 导出。"""
from flask import Blueprint, request

from api.auth import admin_required
from api.common import actor, actor_id, args_filter, ok, paging, payload
from db import get_db
from services import log_service

bp = Blueprint("logs", __name__, url_prefix="/api/logs")


@bp.get("")
@admin_required
def list_logs():
    page, size = paging()
    f = args_filter("operator", "module", "method", "date_from", "date_to", "keyword", "status_code")
    return ok(log_service.list_logs(get_db(), f, page, size))


@bp.delete("")
@admin_required
def clear_logs():
    data = payload() or {}
    return ok(log_service.clear_logs(get_db(), data.get("before", ""), data.get("operator", "")))
