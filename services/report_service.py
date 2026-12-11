"""模块E：日/周/月/年报表聚合、KPI 驾驶舱。报表对象同时供页面与 Excel 导出复用。"""
import calendar
from datetime import date, datetime, timedelta

from db import now, today, all_rows, scalar
from services import alert_service, inventory_service, order_service, seal_service

REPORT_TYPES = {
    "inventory_monthly": "PIN库存月报",
    "replacement_monthly": "PIN更换明细月报",
    "seal_monthly": "封条使用月报",
    "low_stock": "低库存预警报告",
    "high_frequency": "高频更换PIN型号分析报告",
    "dashboard": "数据驾驶舱",
}
PERIODS = {"day": "日报", "week": "周报", "month": "月报", "year": "年报"}


def _cols(spec):
    return [{"key": k, "label": label, "width": w} for k, label, w in spec]


COLS = {
    "inventory_monthly": _cols([
        ("pin_no", "PIN NO", 20), ("spec", "规格描述", 26), ("prev_month_qty", "前月在库", 12),
        ("current_qty", "现在库", 12), ("safety_stock", "安全在库", 12),
        ("apply_qty", "申请数量", 12), ("in_qty", "入库量", 12), ("out_qty", "出库量", 12),
        ("status", "状态", 12), ("suggest_qty", "建议采购量", 14),
        ("supplier", "供应商", 18), ("updated_at", "更新时间", 20),
    ]),
    "replacement_monthly": _cols([
        ("order_no", "工单编号", 22), ("batch_no", "批次号", 20), ("order_date", "日期", 12), ("team_group", "组别", 14),
        ("car_model", "车种", 14), ("holder_no", "HOLDER NO", 16), ("box_name", "盒子名", 16),
        ("pin_no", "PIN NO", 20), ("pin_needle_no", "PIN针 NO", 20),
        ("spec", "规格描述", 24), ("quantity", "数量", 10),
        ("reason", "更换原因", 26), ("tech_owner", "生产技术担当", 16), ("qc_owner", "QC担当者", 14),
        ("status", "状态", 12), ("created_by", "创建人", 14), ("created_at", "创建时间", 20), ("finished_at", "完成时间", 20),
    ]),
    "seal_monthly": _cols([
        ("record_id", "记录ID", 10), ("use_date", "日期", 12), ("team_group", "组别", 14),
        ("car_model", "车种", 14), ("holder_no", "HOLDER NO", 16), ("box_name", "盒子名", 16),
        ("pin_no", "PIN NO", 20), ("order_no", "关联工单", 22), ("reason", "使用原因", 26),
        ("tech_owner", "生产技术", 16), ("qc_owner", "QC担当者", 14), ("seal_qty", "封条数", 10),
        ("source", "来源", 10), ("operator", "操作人", 14), ("created_at", "记录时间", 20),
    ]),
    "low_stock": _cols([
        ("pin_no", "PIN NO", 20), ("spec", "规格描述", 26), ("supplier", "供应商", 18),
        ("current_qty", "现在库", 12), ("safety_stock", "安全在库", 12), ("gap", "缺口", 10),
        ("suggest_qty", "建议采购量", 14), ("level", "预警级别", 12),
    ]),
    "high_frequency": _cols([
        ("rank", "排名", 8), ("pin_no", "PIN NO", 20), ("spec", "规格描述", 26),
        ("order_count", "更换次数", 12), ("total_qty", "更换数量合计", 16),
        ("holder_count", "涉及HOLDER数", 14), ("last_date", "最近更换日期", 16),
        ("share", "数量占比", 12),
    ]),
    "dashboard": _cols([
        ("metric", "指标", 26), ("value", "数值", 18), ("unit", "单位", 12), ("note", "说明", 40),
    ]),
}


def period_bounds(period="month", date_str=None):
    if period not in PERIODS:
        raise ValueError("period 必须是 day/week/month/year")
    d = datetime.strptime(date_str, "%Y-%m-%d").date() if date_str else date.today()
    if period == "day":
        start = end = d
    elif period == "week":
        start = d - timedelta(days=d.weekday())
        end = start + timedelta(days=6)
    elif period == "month":
        start = d.replace(day=1)
        end = d.replace(day=calendar.monthrange(d.year, d.month)[1])
    else:
        start, end = date(d.year, 1, 1), date(d.year, 12, 31)
    return start.isoformat(), end.isoformat(), f"{start.isoformat()} ~ {end.isoformat()} ({PERIODS[period]})"


def _date_filter(start, end):
    return {"date_from": start, "date_to": end}


def kpi(conn, period="month", date_str=None):
    start, end, label = period_bounds(period, date_str)
    consume = scalar(conn, """SELECT COALESCE(SUM(quantity),0) FROM inventory_transaction
                              WHERE change_type='OUT' AND tx_date BETWEEN ? AND ?""", (start, end))
    inbound = scalar(conn, """SELECT COALESCE(SUM(quantity),0) FROM inventory_transaction
                              WHERE change_type='IN' AND tx_date BETWEEN ? AND ?""", (start, end))
    orders = scalar(conn, "SELECT COUNT(*) FROM pin_replacement_order WHERE order_date BETWEEN ? AND ?", (start, end))
    done = scalar(conn, """SELECT COUNT(*) FROM pin_replacement_order
                           WHERE status='DONE' AND order_date BETWEEN ? AND ?""", (start, end))
    seals = scalar(conn, "SELECT COALESCE(SUM(seal_qty),0) FROM seal_usage_record WHERE use_date BETWEEN ? AND ?", (start, end))
    low = alert_service.low_stock_rows(conn)
    top_pins = all_rows(conn, """SELECT o.pin_no, b.spec, SUM(o.quantity) AS qty, COUNT(*) AS cnt
                                 FROM pin_replacement_order o LEFT JOIN pin_base_info b ON b.pin_no=o.pin_no
                                 WHERE o.status='DONE' AND o.order_date BETWEEN ? AND ?
                                 GROUP BY o.pin_no ORDER BY qty DESC, o.pin_no LIMIT 10""", (start, end))
    teams = all_rows(conn, """SELECT COALESCE(NULLIF(team_group,''),'(未填)') AS team_group,
                                     COUNT(*) AS order_count, COALESCE(SUM(quantity),0) AS qty
                              FROM pin_replacement_order WHERE order_date BETWEEN ? AND ?
                              GROUP BY team_group ORDER BY order_count DESC, team_group""", (start, end))
    group_expr = "substr(tx_date,1,7)" if period == "year" else "tx_date"
    trend = all_rows(conn, f"""SELECT {group_expr} AS label, COALESCE(SUM(quantity),0) AS qty
                               FROM inventory_transaction
                               WHERE change_type='OUT' AND tx_date BETWEEN ? AND ?
                               GROUP BY {group_expr} ORDER BY {group_expr}""", (start, end))
    return {
        "period": period, "period_label": label, "start": start, "end": end,
        "cards": [
            {"key": "consume", "label": "PIN消耗总量", "value": consume, "unit": "PCS"},
            {"key": "inbound", "label": "入库总量", "value": inbound, "unit": "PCS"},
            {"key": "orders", "label": "更换工单", "value": orders, "unit": "单"},
            {"key": "done", "label": "已完成工单", "value": done, "unit": "单"},
            {"key": "seals", "label": "封条使用", "value": seals, "unit": "张"},
            {"key": "low", "label": "低库存型号", "value": len(low), "unit": "项"},
        ],
        "top_pins": top_pins, "teams": teams, "trend": trend,
        "low_stock": low[:10], "generated_at": now(),
    }


def build_report(conn, rtype="inventory_monthly", period="month", date_str=None, top_n=20):
    if rtype not in REPORT_TYPES:
        raise ValueError("未知报表类型: " + rtype)
    start, end, label = period_bounds(period, date_str)
    columns = COLS[rtype]
    rows, summary, sheets = [], [], []

    if rtype == "inventory_monthly":
        data = inventory_service.board(conn, size=10 ** 7)
        rows = data["items"]
        summary = [
            {"label": "型号总数", "value": data["total"]},
            {"label": "低库存型号数", "value": sum(1 for r in rows if r["alert"])},
            {"label": "库存合计", "value": sum(r["current_qty"] for r in rows)},
            {"label": "当月入库合计", "value": sum(r["in_qty"] for r in rows)},
            {"label": "当月出库合计", "value": sum(r["out_qty"] for r in rows)},
        ]
        sheets = [{"title": "低库存明细", "columns": COLS["low_stock"],
                   "rows": build_report(conn, "low_stock", period, date_str)["rows"]}]

    elif rtype == "replacement_monthly":
        data = order_service.list_orders(conn, _date_filter(start, end), size=10 ** 7)
        rows = data["items"]
        summary = [
            {"label": "工单总数", "value": data["total"]},
            {"label": "已完成", "value": sum(1 for r in rows if r["status"] == "DONE")},
            {"label": "更换数量合计", "value": sum(r["quantity"] for r in rows)},
            {"label": "涉及型号数", "value": len({r["pin_no"] for r in rows})},
        ]

    elif rtype == "seal_monthly":
        data = seal_service.list_records(conn, _date_filter(start, end), size=10 ** 7)
        rows = data["items"]
        summary = [
            {"label": "封条记录数", "value": data["total"]},
            {"label": "封条使用张数", "value": sum(r["seal_qty"] for r in rows)},
            {"label": "自动生成", "value": sum(1 for r in rows if r["source"] == "AUTO")},
        ]

    elif rtype == "low_stock":
        low = alert_service.low_stock_rows(conn)
        rows = []
        for r in low:
            q = alert_service.suggest_qty(r["safety_stock"], r["current_qty"])
            rows.append({**r, "suggest_qty": q,
                         "level": "CRITICAL" if r["current_qty"] <= 0 else "LOW"})
        summary = [{"label": "低库存型号数", "value": len(rows)},
                   {"label": "建议采购总量", "value": sum(r["suggest_qty"] for r in rows)},
                   {"label": "零库存型号数", "value": sum(1 for r in rows if r["current_qty"] <= 0)}]

    elif rtype == "high_frequency":
        raw = all_rows(conn, """SELECT o.pin_no, COALESCE(b.spec,'') AS spec,
                                      COUNT(*) AS order_count, COALESCE(SUM(o.quantity),0) AS total_qty,
                                      COUNT(DISTINCT o.holder_no) AS holder_count, MAX(o.order_date) AS last_date
                               FROM pin_replacement_order o LEFT JOIN pin_base_info b ON b.pin_no=o.pin_no
                               WHERE o.status='DONE' AND o.order_date BETWEEN ? AND ?
                               GROUP BY o.pin_no ORDER BY total_qty DESC, order_count DESC, o.pin_no
                               LIMIT ?""", (start, end, top_n))
        total_qty = sum(r["total_qty"] for r in raw) or 1
        rows = [{**r, "rank": i + 1, "share": f"{r['total_qty'] / total_qty * 100:.1f}%"}
                for i, r in enumerate(raw)]
        summary = [{"label": "统计型号数", "value": len(rows)},
                   {"label": "更换总量", "value": sum(r["total_qty"] for r in rows)},
                   {"label": "TOP1 型号", "value": rows[0]["pin_no"] if rows else "-"}]

    elif rtype == "dashboard":
        k = kpi(conn, period, date_str)
        rows = [{"metric": c["label"], "value": c["value"], "unit": c["unit"],
                 "note": f"统计区间 {start} ~ {end}"} for c in k["cards"]]
        sheets = [
            {"title": "TOP10更换型号", "columns": _cols([
                ("pin_no", "PIN NO", 20), ("spec", "规格描述", 26), ("qty", "更换数量", 14), ("cnt", "工单数", 12)]),
             "rows": k["top_pins"]},
            {"title": "班组更换频率", "columns": _cols([
                ("team_group", "组别", 18), ("order_count", "工单数", 12), ("qty", "更换数量", 14)]),
             "rows": k["teams"]},
            {"title": "消耗趋势", "columns": _cols([
                ("label", "日期", 16), ("qty", "出库数量", 14)]), "rows": k["trend"]},
            {"title": "低库存", "columns": COLS["low_stock"],
             "rows": [{**r,
                       "suggest_qty": alert_service.suggest_qty(r["safety_stock"], r["current_qty"]),
                       "level": "CRITICAL" if r["current_qty"] <= 0 else "LOW"}
                      for r in k["low_stock"]]},
        ]
        summary = [{"label": "生成时间", "value": k["generated_at"]}]

    return {"type": rtype, "title": REPORT_TYPES[rtype], "period": period,
            "period_label": label, "start": start, "end": end, "generated_at": now(),
            "columns": columns, "rows": rows, "summary": summary, "sheets": sheets}
