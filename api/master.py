"""主数据维护接口：字典增删改查 + 表单新值批量核实。"""
from flask import Blueprint, request

from api.auth import admin_required, login_required, write_required
from api.common import actor, args_filter, ok, paging, payload
from db import get_db
from services import master_service

bp = Blueprint("master", __name__, url_prefix="/api/master")


@bp.get("")
@login_required
def list_master():
    page, size = paging()
    f = args_filter("dict_type", "keyword", "status")
    return ok(master_service.list_items(get_db(), f.get("dict_type", ""), f.get("keyword", ""),
                                        f.get("status", ""), page, size))


@bp.get("/types")
@login_required
def types():
    return ok({"types": master_service.type_list(),
               "status_label": master_service.STATUS_LABEL,
               "source_label": master_service.SOURCE_LABEL})


@bp.get("/pending")
@login_required
def pending():
    return ok(master_service.pending_list(get_db()))


@bp.post("")
@write_required
def create_master():
    return ok({"item": master_service.create_item(get_db(), payload(), actor())}, created=True)


@bp.post("/confirm")
@write_required
def confirm_master():
    """表单二次确认后登记新值：{items:[{dict_type,value}]} 或 {HOLDER_NO:[...]}. """
    data = payload() or {}
    items = data.get("items", data)
    return ok(master_service.confirm_items(get_db(), items, actor()))


@bp.post("/backfill")
@admin_required
def backfill():
    """从历史工单补齐维护数据（只补缺，不动已维护的记录）。"""
    return ok({"stats": master_service.backfill_from_history(get_db())})


@bp.put("/<int:item_id>")
@write_required
def update_master(item_id):
    return ok({"item": master_service.update_item(get_db(), item_id, payload(), actor())})


@bp.delete("/<int:item_id>")
@write_required
def archive_master(item_id):
    return ok(master_service.archive_item(get_db(), item_id, actor()))
