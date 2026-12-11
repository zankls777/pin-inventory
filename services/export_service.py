"""模块F：Excel/CSV 导出、原始数据备份(JSON/SQL)、自定义查询结果集导出。"""
import csv
import io
import json
import re
from datetime import datetime

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

import config
from db import now, transaction, all_rows, one_row
from services import (alert_service, config_service, inventory_service, log_service,
                      order_service, pin_service, report_service, seal_service)
from services.labels import display_value, label

HEADER_FILL = PatternFill("solid", fgColor="4472C4")
TITLE_FILL = PatternFill("solid", fgColor="D9E2F3")
ALERT_FILL = PatternFill("solid", fgColor="FFC7CE")
SUMMARY_FILL = PatternFill("solid", fgColor="FFF2CC")
THIN = Side(style="thin", color="B4C6E7")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

# 备份时每张表的时间列；None 表示全量导出（配置类小表）
TABLE_DATE_COL = {
    "pin_base_info": "created_at",
    "pin_inventory": "updated_at",
    "inventory_transaction": "tx_time",
    "inventory_month_snapshot": "created_at",
    "purchase_request": "created_at",
    "pin_replacement_order": "created_at",
    "seal_usage_record": "created_at",
    "seal_stock": None,
    "seal_transaction": "tx_time",
    "personnel": "created_at",
    "system_user": "created_at",
    "alert_log": "created_at",
    "attachment": "uploaded_at",
    # 主数据维护属于配置类：始终全量导出，导入时随备份回灌
    "master_data": None,
    # 页签权限属于配置类：全量导出并随备份回灌，重灌后权限矩阵不丢
    "role_permission": None,
    # 针配置清单属于配置类：始终全量导出，导入时随备份回灌
    "holder_pin_config": None,
    # 系统设置（代理/加速/仓库参数、更新状态）属于配置类：全量导出并随备份回灌
    "app_settings": None,
    # 日志只导出不回灌：恢复备份不会覆盖/清空操作日志（导入时落进 skipped_tables）
    "operation_log": "created_at",
}

ENTITY_COLUMNS = {
    "pins": [("pin_no", "PIN NO", 20), ("spec", "规格描述", 26), ("safety_stock", "安全在库", 12),
             ("supplier", "供应商", 18), ("unit", "单位", 10), ("category", "分类", 14),
             ("holder_no", "HOLDER NO", 16), ("prev_month_qty", "前月在库", 12),
             ("current_qty", "现在库", 12), ("remark", "备注", 24), ("updated_at", "更新时间", 20)],
    "inventory": [(c["key"], c["label"], c["width"]) for c in report_service.COLS["inventory_monthly"]],
    "transactions": [("tx_id", "流水ID", 10), ("tx_date", "日期", 12), ("tx_time", "操作时间", 20),
                     ("pin_no", "PIN NO", 20), ("spec", "规格描述", 24), ("change_type", "变动类型", 12),
                     ("quantity", "变动数量", 12), ("balance_after", "变动后库存", 14),
                     ("related_order_id", "关联工单ID", 14), ("operator", "操作人", 16), ("note", "备注", 24)],
    "orders": [(c["key"], c["label"], c["width"]) for c in report_service.COLS["replacement_monthly"]],
    "configs": [("car_model", "车种", 16), ("holder_no", "HOLDER NO", 16),
                ("pin_no", "PIN NO", 20), ("quantity", "使用数量", 12),
                ("remark", "备注", 24), ("created_by", "录入人", 14), ("updated_at", "更新时间", 20)],
    "history": [("record_type", "记录类型", 12), ("rec_date", "日期", 12), ("pin_no", "PIN NO", 20),
                ("holder_no", "HOLDER NO", 16), ("team_group", "组别", 14), ("car_model", "车种", 14),
                ("box_name", "盒子名", 16), ("person", "担当者", 22), ("qty", "数量", 10),
                ("reason", "原因", 26), ("ref_id", "关联ID", 12), ("status", "状态", 12), ("detail", "明细", 26)],
    "seals": [(c["key"], c["label"], c["width"]) for c in report_service.COLS["seal_monthly"]],
    "purchase": [("request_id", "申请ID", 10), ("request_date", "申请日期", 12), ("pin_no", "PIN NO", 20),
                 ("qty", "数量", 10), ("source", "来源", 12), ("status", "状态", 12),
                 ("operator", "操作人", 16), ("note", "备注", 24)],
    "alerts": [("alert_id", "预警ID", 10), ("created_at", "时间", 20), ("pin_no", "PIN NO", 20),
               ("current_qty", "现在库", 12), ("safety_stock", "安全在库", 12), ("level", "级别", 12),
               ("channel", "通道", 12), ("target", "接收人", 24), ("status", "状态", 12), ("message", "内容", 40)],
    "personnel": [("person_id", "ID", 8), ("name", "姓名", 16), ("role_type", "类别", 12),
                  ("team_group", "组别", 16), ("active", "启用", 8)],
    "logs": [("log_id", "日志ID", 10), ("created_at", "时间", 20), ("operator", "操作人", 16),
             ("module", "模块", 14), ("method", "动作", 10), ("path", "接口", 40),
             ("target", "对象", 20), ("status_code", "状态码", 10), ("ip", "IP", 16),
             ("detail", "明细", 46)],
}


def _safe_filename(name):
    return re.sub(r'[\\/:*?"<>|\r\n]', "_", str(name))[:120]


def _safe_title(name, used):
    title = re.sub(r"[\\/*?:\[\]]", "_", str(name))[:31] or "Sheet"
    base, i = title, 1
    while title in used:
        i += 1
        suffix = f"_{i}"
        title = base[:31 - len(suffix)] + suffix
    used.add(title)
    return title


def _write_grid(ws, columns, rows, title=None, meta=None, summary=None, header_row=1):
    """统一表格样式：标题行 / 元信息 / 表头 / 数据 / 合计。"""
    keys = [c["key"] for c in columns]
    labels = [c["label"] for c in columns]
    r = header_row
    if title:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=max(1, len(columns)))
        cell = ws.cell(row=r, column=1, value=title)
        cell.font = Font(bold=True, size=14, color="1F3864")
        cell.fill = TITLE_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.row_dimensions[r].height = 28
        r += 1
    if meta:
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=max(1, len(columns)))
        c = ws.cell(row=r, column=1, value=meta)
        c.font = Font(size=10, color="404040")
        c.alignment = Alignment(horizontal="left")
        r += 1
    head = r
    for j, label in enumerate(labels, 1):
        c = ws.cell(row=head, column=j, value=label)
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = HEADER_FILL
        c.alignment = Alignment(horizontal="center", vertical="center")
        c.border = BORDER
    ws.row_dimensions[head].height = 22
    for i, item in enumerate(rows):
        low = str(item.get("status", "")).upper() in ("LOW", "CRITICAL") or item.get("alert") is True
        for j, key in enumerate(keys, 1):
            # 枚举列写成中文记录，其余列保持原始值
            v = display_value(key, item.get(key, ""))
            if isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False)
            c = ws.cell(row=head + 1 + i, column=j, value=v)
            c.border = BORDER
            c.alignment = Alignment(horizontal="right" if isinstance(v, (int, float)) else "left",
                                    vertical="center", wrap_text=False)
            if low:
                c.fill = ALERT_FILL
    for j, c in enumerate(columns, 1):
        ws.column_dimensions[get_column_letter(j)].width = max(8, min(50, c["width"]))
    last = head + len(rows)
    ws.freeze_panes = ws.cell(row=head + 1, column=1)
    if rows:
        ws.auto_filter.ref = f"A{head}:{get_column_letter(len(columns))}{last}"
    if summary:
        for k, s in enumerate(summary, 1):
            rr = last + 1 + k
            ws.cell(row=rr, column=1, value=s["label"]).font = Font(bold=True)
            ws.cell(row=rr, column=2, value=s["value"]).font = Font(bold=True)
            ws.cell(row=rr, column=1).fill = SUMMARY_FILL
            ws.cell(row=rr, column=2).fill = SUMMARY_FILL
    return ws


def make_xlsx(title, columns, rows, meta=None, summary=None, sheets=None):
    wb = Workbook()
    used = set()
    ws = wb.active
    ws.title = _safe_title(title, used)
    _write_grid(ws, columns, rows, title=title, meta=meta, summary=summary)
    for sh in sheets or []:
        sws = wb.create_sheet(_safe_title(sh["title"], used))
        _write_grid(sws, sh["columns"], sh["rows"], title=sh["title"], header_row=1)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def make_csv(columns, rows):
    buf = io.StringIO(newline="")
    w = csv.writer(buf)
    w.writerow([c["label"] for c in columns])
    for item in rows:
        line = []
        for c in columns:
            v = display_value(c["key"], item.get(c["key"], ""))
            if v is None:
                v = ""
            elif isinstance(v, (dict, list)):
                v = json.dumps(v, ensure_ascii=False)
            line.append(v)
        w.writerow(line)
    return b"\xef\xbb\xbf" + buf.getvalue().encode("utf-8")


def report_bytes(report, fmt="xlsx"):
    columns = report["columns"]
    rows = report["rows"]
    meta = f"统计区间: {report['period_label']}    生成时间: {report['generated_at']}"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = _safe_filename(f"{report['title']}_{report['start']}_{report['end']}_{stamp}")
    if fmt == "csv":
        return make_csv(columns, rows), base + ".csv", "text/csv; charset=utf-8"
    data = make_xlsx(report["title"], columns, rows, meta=meta,
                     summary=report["summary"], sheets=report["sheets"])
    return data, base + ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _filtered_tables(conn, start, end):
    out = {}
    for table, col in TABLE_DATE_COL.items():
        if start and end and col:
            sql = f'SELECT * FROM "{table}" WHERE substr("{col}",1,10) BETWEEN ? AND ? ORDER BY 1'
            out[table] = all_rows(conn, sql, (start, end))
        elif start and col:
            out[table] = all_rows(conn, f'SELECT * FROM "{table}" WHERE substr("{col}",1,10) >= ? ORDER BY 1', (start,))
        elif end and col:
            out[table] = all_rows(conn, f'SELECT * FROM "{table}" WHERE substr("{col}",1,10) <= ? ORDER BY 1', (end,))
        else:
            out[table] = all_rows(conn, f'SELECT * FROM "{table}" ORDER BY 1')
    # 代理密码不进 JSON/SQL 备份文件；整库 .sqlite3 备份仍保留原值（文件本身就是全量）
    for row in out.get("app_settings", []):
        if row.get("key") == "proxy_password" and row.get("value"):
            row["value"] = "******"
    return out


def backup_json(conn, start="", end=""):
    payload = {"format": "pin-inventory-backup", "version": 1, "generated_at": now(),
               "range": {"from": start, "to": end}, "tables": _filtered_tables(conn, start, end)}
    data = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    return data, f"pin_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json", "application/json; charset=utf-8"


def _sql_literal(v):
    if v is None:
        return "NULL"
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, bytes):
        return "X'" + v.hex() + "'"
    return "'" + str(v).replace("'", "''") + "'"


def backup_sql(conn, start="", end=""):
    lines = ["-- PIN inventory SQL backup", f"-- generated_at: {now()}",
             f"-- range: {start} ~ {end}", "PRAGMA foreign_keys = OFF;", "BEGIN TRANSACTION;"]
    for table, rows in _filtered_tables(conn, start, end).items():
        create = one_row(conn, "SELECT sql FROM sqlite_master WHERE type='table' AND name = ?", (table,))
        if create and create["sql"]:
            lines.append(create["sql"].replace("CREATE TABLE", "CREATE TABLE IF NOT EXISTS", 1) + ";")
        for row in rows:
            cols = ", ".join(f'"{k}"' for k in row)
            vals = ", ".join(_sql_literal(v) for v in row.values())
            lines.append(f'INSERT OR REPLACE INTO "{table}" ({cols}) VALUES ({vals});')
    for idx in all_rows(conn, "SELECT sql FROM sqlite_master WHERE type='index' AND sql IS NOT NULL"):
        lines.append(idx["sql"].replace("CREATE INDEX", "CREATE INDEX IF NOT EXISTS", 1) + ";")
    lines += ["COMMIT;", "PRAGMA foreign_keys = ON;"]
    data = ("\n".join(lines) + "\n").encode("utf-8")
    return data, f"pin_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sql", "text/plain; charset=utf-8"


# 备份恢复时的表顺序：先父表后子表（外键依赖）；DELETE 用它的逆序
RESTORE_ORDER = [
    "role_permission",
    "app_settings",
    "holder_pin_config",
    "master_data",
    "pin_base_info", "personnel", "system_user", "pin_inventory",
    "pin_replacement_order", "seal_stock", "inventory_transaction",
    "inventory_month_snapshot", "purchase_request", "seal_usage_record",
    "seal_transaction", "alert_log", "attachment",
]


def restore_json(conn, data, mode="merge", operator=""):
    """把 JSON 备份回灌到当前库。

    mode=merge   : INSERT OR REPLACE，按备份内容覆盖同主键行，保留备份之外的现有数据
    mode=replace : 先清空全部业务表再恢复——适合整机重灌，库内备份之外的数据会丢失
    备份里未知表 / 未知列一律跳过并计数，保证前向兼容。
    """
    if not isinstance(data, dict) or data.get("format") != "pin-inventory-backup" \
            or not isinstance(data.get("tables"), dict):
        raise ValueError("不是本系统导出的 JSON 备份文件（缺少 format=pin-inventory-backup / tables）")
    if mode not in ("merge", "replace"):
        raise ValueError("mode 必须是 merge/replace")
    tables = data["tables"]
    known = {t for t in RESTORE_ORDER if t in tables}
    skipped_tables = [t for t in tables if t not in RESTORE_ORDER]
    stats = {"inserted": 0, "skipped_columns": 0, "tables": {}}
    # 列名以当前库结构为准，防止老备份里的列名在迁移后不存在
    table_cols = {t: [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')] for t in known}
    with transaction(conn):
        if mode == "replace":
            # 逆序清空，避免外键顺序问题；SQLite 文件级别是全表 DELETE
            for t in reversed(RESTORE_ORDER):
                if t in known:
                    conn.execute(f'DELETE FROM "{t}"')
        for t in RESTORE_ORDER:
            if t not in known:
                continue
            cols = table_cols[t]
            n = 0
            for row in tables[t]:
                # 脱敏导出的代理密码跳过，保留当前库已配置的值
                if t == "app_settings" and row.get("key") == "proxy_password" \
                        and row.get("value") == "******":
                    continue
                use_cols = [c for c in row if c in cols]
                stats["skipped_columns"] += len(row) - len(use_cols)
                if not use_cols:
                    continue
                placeholders = ",".join("?" * len(use_cols))
                col_sql = ",".join(f'"{c}"' for c in use_cols)
                verb = "INSERT OR REPLACE" if mode == "merge" or t == "seal_stock" else "INSERT"
                try:
                    conn.execute(f'{verb} INTO "{t}" ({col_sql}) VALUES ({placeholders})',
                                 [row[c] for c in use_cols])
                    n += 1
                except Exception:
                    # merge 模式下个别行冲突可跳过；replace 模式主键已清空，异常即数据问题，整批回滚
                    if mode == "replace":
                        raise
            stats["tables"][t] = n
            stats["inserted"] += n
    stats["mode"] = mode
    stats["skipped_tables"] = skipped_tables
    stats["operator"] = operator
    stats["restored_at"] = now()
    return stats


def query_rows(conn, entity, filters=None):
    """自定义查询：entity -> 结果集，列定义固定，便于 Excel/CSV 一致。"""
    f = filters or {}
    page = int(f.get("page") or 1)
    size = int(f.get("size") or config.MAX_PAGE_SIZE)
    size = min(max(size, 1), config.MAX_PAGE_SIZE)
    fetchers = {
        "pins": lambda: pin_service.list_pins(conn, f.get("keyword", ""), page=page, size=size)["items"],
        "inventory": lambda: inventory_service.board(conn, f.get("keyword", ""),
                                                     bool(f.get("only_alert")), page, size)["items"],
        "transactions": lambda: inventory_service.list_transactions(conn, f, page, size)["items"],
        "orders": lambda: order_service.list_orders(conn, f, page, size)["items"],
        "configs": lambda: config_service.list_configs(conn, f, page, size)["items"],
        "history": lambda: order_service.history(conn, f, page, size)["items"],
        "seals": lambda: seal_service.list_records(conn, f, page, size)["items"],
        "purchase": lambda: inventory_service.list_purchase_requests(conn, f.get("status", ""),
                                                                     f.get("pin_no", ""), page, size)["items"],
        "alerts": lambda: alert_service.list_alerts(conn, f.get("pin_no", ""), size),
        "personnel": lambda: all_rows(conn, "SELECT * FROM personnel ORDER BY person_id"),
        "logs": lambda: log_service.list_logs(conn, f, page, size)["items"],
    }
    if entity not in fetchers:
        raise ValueError("不支持的导出实体: " + str(entity))
    return fetchers[entity]()


def query_export(conn, entity, fmt="xlsx", filters=None):
    rows = query_rows(conn, entity, filters)
    columns = [{"key": k, "label": label, "width": w} for k, label, w in ENTITY_COLUMNS[entity]]
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = _safe_filename(f"custom_{entity}_{stamp}")
    meta = f"导出时间: {now()}    实体: {label(entity)}    行数: {len(rows)}    筛选: {json.dumps(filters or {}, ensure_ascii=False)}"
    if fmt == "csv":
        return make_csv(columns, rows), base + ".csv", "text/csv; charset=utf-8"
    data = make_xlsx(f"{label(entity)} 自定义数据导出", columns, rows, meta=meta)
    return data, base + ".xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
