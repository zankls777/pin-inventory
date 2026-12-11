"""模块A/F：从现有 Excel/CSV 台账提取 PIN NO 及规格，导入中央数据库。"""
import csv
import re
from pathlib import Path

from openpyxl import load_workbook

import config
from db import now, transaction
from services import inventory_service, pin_service

ALIASES = {
    "pin_no": ["pinno", "pin_no", "pin型号", "型号", "pin编号", "品番"],
    "spec": ["规格描述", "规格", "spec", "式样", "仕样"],
    "safety_stock": ["安全在库", "安全库存", "safetystock", "安全数"],
    "prev_month_qty": ["前月在库", "上月在库", "前月库存", "lastmonth"],
    "current_qty": ["现在库", "当前库存", "现在库存", "在库", "库存", "currentqty"],
    "supplier": ["供应商", "厂家", "supplier", "购入先"],
    "holder_no": ["holderno", "holder", "holderno.", "夹具号"],
    "category": ["分类", "类别", "category"],
    "remark": ["备注", "remark", "note"],
}


def _norm(s):
    return re.sub(r"[\s_\-()（）:：/\\.,]", "", str(s or "").strip().lower())


def _match_field(header):
    n = _norm(header)
    if not n:
        return None
    for field, aliases in ALIASES.items():
        for a in aliases:
            an = _norm(a)
            if n == an or (len(an) >= 3 and an in n):
                return field
    return None


def _int(v):
    if v is None or str(v).strip() in ("", "-", "—", "/"):
        return 0
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
    return int(float(m.group())) if m else 0


def read_ledger(path, sheet=None):
    """返回 (rows, used_sheet, header_index)。自动跳过标题/合并行，找含 PIN 列的表头。"""
    p = Path(path)
    if not p.is_file():
        raise ValueError("台账文件不存在: " + str(p))
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        wb = load_workbook(p, read_only=True, data_only=True)
        try:
            sheets = [wb[sheet]] if sheet else list(wb.worksheets)
            for ws in sheets:
                raw = [list(r) for r in ws.iter_rows(min_row=1, max_row=min(ws.max_row or 30, 5000), values_only=True)]
                parsed = _parse_rows(raw, ws.title)
                if parsed is not None:
                    return parsed
            raise ValueError("未找到含 PIN NO 列的表头行")
        finally:
            wb.close()
    table = _read_csv(p)
    parsed = _parse_rows(table, "CSV")
    if parsed is None:
        raise ValueError("未找到含 PIN NO 列的表头行")
    return parsed


def _read_csv(p):
    for enc in ("utf-8-sig", "gb18030", "utf-8"):
        try:
            with open(p, "r", encoding=enc, newline="") as fp:
                return [list(r) for r in csv.reader(fp)]
        except UnicodeDecodeError:
            continue
    raise ValueError("CSV 编码无法识别（支持 UTF-8/GB18030）")


def _parse_rows(raw, sheet_name):
    for idx, row in enumerate(raw[:30]):
        mapping = {}
        for i, v in enumerate(row):
            field = _match_field(v)
            if field and field not in mapping:
                mapping[field] = i
        # 台账常有大标题行：只认「至少两列能映射」的表头，避免单行标题被误判为表头
        if "pin_no" in mapping and len(mapping) >= 2:
            out = []
            for r in raw[idx + 1:]:
                def cell(field):
                    j = mapping.get(field)
                    return r[j] if j is not None and j < len(r) else None
                pin_no = str(cell("pin_no") or "").strip()
                if not pin_no or _norm(pin_no) in ("合计", "小计", "总计", "total"):
                    continue
                if _match_field(pin_no) == "pin_no":  # 重复表头
                    continue
                item = {"pin_no": pin_no}
                for f in ("spec", "supplier", "holder_no", "category", "remark"):
                    item[f] = str(cell(f) or "").strip()
                for f in ("safety_stock", "prev_month_qty", "current_qty"):
                    item[f] = _int(cell(f))
                out.append(item)
            return out, sheet_name, idx + 1
    return None


def import_ledger(conn, path, sheet=None, initial_tx=False, operator="import"):
    """导入并初始化库存；initial_tx=True 时按期初数量生成 IN 流水。"""
    rows, used_sheet, header_row = read_ledger(path, sheet)
    stats = {"file": str(path), "sheet": used_sheet, "header_row": header_row,
             "created": 0, "updated": 0, "failed": 0, "errors": []}
    with transaction(conn):
        for item in rows:
            try:
                created = pin_service.get_pin(conn, item["pin_no"], include_deleted=True) is None
                qty = int(item.get("current_qty") or 0)
                # 期初数量若通过 IN 流水体现，基础库存先置 0，避免重复计入
                to_write = dict(item)
                if initial_tx and created and qty > 0:
                    to_write["current_qty"] = 0
                action = pin_service.upsert_pin(conn, to_write)
                stats[action] += 1
                if initial_tx and created and qty > 0:
                    inventory_service.write_transaction(conn, {
                        "pin_no": item["pin_no"], "change_type": "IN",
                        "quantity": qty, "operator": operator,
                        "note": "台账期初导入",
                    })
            except Exception as exc:
                stats["failed"] += 1
                stats["errors"].append({"pin_no": item.get("pin_no"), "error": str(exc)})
    return stats
