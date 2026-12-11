"""关于页与 GitHub 更新接口：系统信息、设置、检查更新、拉取更新。"""
from flask import Blueprint

from api.auth import admin_required, login_required
from api.common import actor, ok, payload
from db import get_db
from services import update_service

bp = Blueprint("updates", __name__)


@bp.get("/api/about")
@login_required
def about():
    return ok({"info": update_service.about_info(get_db())})


@bp.get("/api/update/settings")
@admin_required
def settings():
    return ok({"settings": update_service.get_settings(get_db())})


@bp.put("/api/update/settings")
@admin_required
def save_settings():
    return ok({"settings": update_service.save_settings(get_db(), payload(), actor())})


@bp.get("/api/update/check")
@admin_required
def check_update():
    return ok(update_service.check_update(get_db(), actor()))


@bp.post("/api/update/pull")
@admin_required
def pull_update():
    return ok(update_service.pull_update(get_db(), actor()))
