"""模块A 接口：PIN 型号库 / 安全库存配置。"""
from flask import Blueprint, request

from api.auth import login_required, write_required
from api.common import actor, ok, paging, payload
from db import get_db, transaction
from services import alert_service, pin_service

bp = Blueprint("pins", __name__, url_prefix="/api/pins")


@bp.get("")
@login_required
def list_pins():
    page, size = paging()
    return ok(pin_service.list_pins(get_db(), request.args.get("keyword", ""),
                                   request.args.get("include_deleted") == "1", page, size))


@bp.post("")
@write_required
def create_pin():
    row = pin_service.create_pin(get_db(), payload())
    conn = get_db()
    with transaction(conn):
        alert = alert_service.evaluate(conn, row["pin_no"], actor())
    return ok({"item": row, "alert": alert}, created=True)


@bp.get("/<pin_no>")
@login_required
def get_pin(pin_no):
    row = pin_service.get_pin(get_db(), pin_no)
    if not row:
        from api.common import fail
        return fail("PIN 型号不存在: " + pin_no, 404, "NOT_FOUND")
    return ok(row)


@bp.put("/<pin_no>")
@write_required
def update_pin(pin_no):
    row = pin_service.update_pin(get_db(), pin_no, payload())
    conn = get_db()
    with transaction(conn):
        alert = alert_service.evaluate(conn, pin_no, actor())
    return ok({"item": row, "alert": alert})


@bp.delete("/<pin_no>")
@write_required
def delete_pin(pin_no):
    return ok(pin_service.delete_pin(get_db(), pin_no))
