"""模块B 接口：库存看板 / 流水 / 预警 / 采购申请 / 月结。"""
from flask import Blueprint, request

from api.auth import login_required, write_required
from api.common import actor, actor_id, args_filter, ok, paging, payload
from db import all_rows, get_db
from services import alert_service, inventory_service

bp = Blueprint("inventory", __name__, url_prefix="/api/inventory")


@bp.get("/board")
@login_required
def board():
    page, size = paging()
    return ok(inventory_service.board(get_db(), request.args.get("keyword", ""),
                                     request.args.get("only_alert") == "1", page, size,
                                     request.args.get("ym")))


@bp.get("/stats")
@login_required
def stats():
    return ok(inventory_service.stats(get_db(), request.args.get("ym")))


@bp.get("/transactions")
@login_required
def list_transactions():
    page, size = paging()
    f = args_filter("pin_no", "change_type", "operator", "date_from", "date_to", "related_order_id")
    return ok(inventory_service.list_transactions(get_db(), f, page, size))


@bp.post("/transactions")
@write_required
def add_transaction():
    data = dict(payload())
    data["operator"] = actor()  # 操作人只认登录账号，前端传值一律覆盖
    data.setdefault("operator_id", actor_id())
    return ok(inventory_service.apply_transaction(get_db(), data), created=True)


@bp.get("/alerts")
@login_required
def list_alerts():
    return ok({"items": alert_service.list_alerts(get_db(), request.args.get("pin_no", ""),
                                                  int(request.args.get("limit", 100)))})


@bp.post("/alerts/dispatch")
@write_required
def dispatch_alerts():
    return ok(alert_service.dispatch_pending(get_db()))


@bp.get("/purchase-suggestions")
@login_required
def suggestions():
    return ok(alert_service.purchase_suggestions(get_db()))


@bp.get("/purchase-requests")
@login_required
def list_purchase_requests():
    page, size = paging()
    return ok(inventory_service.list_purchase_requests(get_db(), request.args.get("status", ""),
                                                      request.args.get("pin_no", ""), page, size))


@bp.post("/purchase-requests")
@write_required
def create_purchase_request():
    data = dict(payload())
    data["operator"] = actor()  # 操作人只认登录账号，前端传值一律覆盖
    return ok({"item": inventory_service.create_purchase_request(get_db(), data)}, created=True)


@bp.post("/purchase-requests/<int:request_id>/close")
@write_required
def close_purchase_request(request_id):
    data = payload()
    return ok(inventory_service.close_purchase_request(get_db(), request_id, actor(),
                                                       bool(data.get("receive"))))


@bp.post("/rollover")
@write_required
def rollover():
    data = payload()
    return ok(inventory_service.rollover(get_db(), data.get("ym"), actor()))


@bp.get("/month-snapshots")
@login_required
def month_snapshots():
    ym = request.args.get("ym") or ""
    return ok({"items": all_rows(get_db(), """SELECT s.*, b.spec FROM inventory_month_snapshot s
                                              LEFT JOIN pin_base_info b ON b.pin_no = s.pin_no
                                              WHERE (? = '' OR s.ym = ?) ORDER BY s.ym DESC, s.pin_no""",
                                 (ym, ym))})
