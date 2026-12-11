"""模块D 接口：封条使用记录、封条库存与流水。"""
from flask import Blueprint, request

from api.auth import login_required, write_required
from api.common import actor, args_filter, ok, paging, payload
import config
from db import get_db
from services import master_service, personnel_service, seal_service

bp = Blueprint("seals", __name__, url_prefix="/api/seals")


@bp.get("/records")
@login_required
def list_records():
    page, size = paging()
    f = args_filter("holder_no", "team_group", "car_model", "qc_owner", "tech_owner",
                    "box_name", "date_from", "date_to", "related_order_id")
    return ok(seal_service.list_records(get_db(), f, page, size))


@bp.post("/records")
@write_required
def create_record():
    conn = get_db()
    data = payload()
    result = seal_service.create_record(conn, data, actor())
    # 补录时手录的新 HOLDER NO / 盒子名等同样进维护数据（待核实，等管理员确认）
    # 组别例外：它和「人员与组别」页同源，直接补人员档案，不写维护字典
    pairs = {k: v for k, v in config.ORDER_MASTER_FIELDS.items()
             if k != "team_group" and str(data.get(k) or "").strip()}
    personnel_service.ensure_group(conn, data.get("team_group"), actor())
    result["pending_master"] = master_service.pending_from_form(conn, pairs, actor())
    return ok(result, created=True)


@bp.get("/stock")
@login_required
def stock():
    return ok(seal_service.get_stock(get_db()))


@bp.put("/stock")
@write_required
def set_stock_safety():
    return ok(seal_service.set_safety(get_db(), payload().get("safety_stock", 0)))


@bp.get("/transactions")
@login_required
def list_transactions():
    page, size = paging()
    return ok(seal_service.list_transactions(get_db(), page, size))


@bp.post("/transactions")
@write_required
def add_transaction():
    data = dict(payload())
    data["operator"] = actor()  # 操作人只认登录账号
    return ok(seal_service.apply_transaction(get_db(), data), created=True)
