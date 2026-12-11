"""模块B/D 接口：更换工单、完成联动、历史追溯。"""
from flask import Blueprint, request

import config
from api.auth import login_required, write_required
from api.common import actor, args_filter, fail, ok, paging, payload
from db import get_db
from services import master_service, order_service, personnel_service

bp = Blueprint("orders", __name__)


def _register_new_values(conn, data):
    """把工单里出现、但维护数据里没有的取值登记为「待核实」。

    前端正常流程会在提交前弹二次确认并调用 /api/master/confirm（直接转已生效）；
    这里的兜底覆盖脚本调用、旧客户端、以及确认后仍漏掉的字段，保证新规格不会丢失。
    """
    pairs = {}
    for field, dict_type in config.ORDER_MASTER_FIELDS.items():
        if field in ("reason", "team_group"):
            continue  # 原因允许每行不同，单独收集；组别归属人员档案，不进维护字典
        value = str(data.get(field) or "").strip()
        if value:
            pairs[dict_type] = value
    # 组别与「基础数据管理 → 人员与组别」同源：新组别直接补一条 role_type='GROUP' 档案
    personnel_service.ensure_group(conn, data.get("team_group"), actor())
    reasons = [str(data.get("reason") or "").strip()]
    reasons += [str(it.get("reason") or "").strip()
                for it in (data.get("items") or []) if isinstance(it, dict)]
    reasons = [r for r in reasons if r]
    if reasons:
        pairs["REASON"] = reasons
    return master_service.pending_from_form(conn, pairs, actor())


@bp.get("/api/orders")
@login_required
def list_orders():
    page, size = paging()
    f = args_filter("pin_no", "holder_no", "team_group", "car_model", "box_name", "status",
                    "date_from", "date_to", "person", "keyword", "batch_no")
    return ok(order_service.list_orders(get_db(), f, page, size))


@bp.post("/api/orders")
@write_required
def create_order():
    data = dict(payload())
    data.setdefault("tech_owner", actor())
    data["created_by"] = actor()  # 工单创建人按登录账号记录
    conn = get_db()
    item = order_service.create_order(conn, data)
    # 新 HOLDER NO / 盒子名 / 车种等先记「待核实」，维护页可一键转为已生效
    data["pending_master"] = _register_new_values(conn, data)
    return ok({"item": item, "pending_master": data["pending_master"]}, created=True)


@bp.post("/api/orders/batch")
@write_required
def create_batch():
    data = dict(payload())
    data.setdefault("tech_owner", actor())
    data["created_by"] = actor()  # 批次内每张工单的创建人都按登录账号记录
    conn = get_db()
    result = order_service.create_batch(conn, data)
    result["pending_master"] = _register_new_values(conn, data)
    return ok(result, created=True)


@bp.post("/api/orders/batch-complete")
@write_required
def complete_batch():
    data = dict(payload())
    data["operator"] = actor()  # 整批流水的操作人只认登录账号
    batch_no = str(data.get("batch_no") or "").strip()
    if not batch_no:
        raise ValueError("batch_no 必填")
    return ok(order_service.complete_batch(get_db(), batch_no, data))


@bp.get("/api/orders/<int:order_id>")
@login_required
def get_order(order_id):
    row = order_service.get_order(get_db(), order_id)
    return ok(row) if row else fail("工单不存在", 404, "NOT_FOUND")


@bp.put("/api/orders/<int:order_id>")
@write_required
def update_order(order_id):
    return ok({"item": order_service.update_order(get_db(), order_id, payload())})


@bp.post("/api/orders/<int:order_id>/complete")
@write_required
def complete_order(order_id):
    data = dict(payload())
    data["operator"] = actor()
    return ok(order_service.complete_order(get_db(), order_id, data))


@bp.get("/api/history")
@login_required
def history():
    page, size = paging()
    f = args_filter("pin_no", "holder_no", "team_group", "car_model", "date_from", "date_to",
                    "person", "source")
    return ok(order_service.history(get_db(), f, page, size))
