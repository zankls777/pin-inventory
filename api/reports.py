"""模块E 接口：报表 / KPI 驾驶舱。"""
from flask import Blueprint, request

from api.auth import login_required
from api.common import ok
from db import get_db
from services import report_service

bp = Blueprint("reports", __name__, url_prefix="/api/reports")


@bp.get("/types")
@login_required
def types():
    return ok({"types": report_service.REPORT_TYPES, "periods": report_service.PERIODS})


@bp.get("")
@login_required
def report():
    rtype = request.args.get("type", "inventory_monthly")
    period = request.args.get("period", "month")
    date_str = request.args.get("date") or None
    top_n = int(request.args.get("top_n", 20))
    return ok(report_service.build_report(get_db(), rtype, period, date_str, top_n))


@bp.get("/kpi")
@login_required
def kpi():
    return ok(report_service.kpi(get_db(), request.args.get("period", "month"),
                                 request.args.get("date") or None))
