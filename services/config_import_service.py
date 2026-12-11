# -*- coding: utf-8 -*-
"""针配置清单 Excel/CSV 批量导入：表头识别 → 行校验 → 按组合 UPSERT。

列顺序/表头兼容：车种 | HOLDER NO | PIN NO | 使用数量 | 备注。
找不到表头时按固定列序读取（无表头台账），保证现场表格直接能灌。
复杂度 O(N)，N <= 5000 行；整个批次在一个 BEGIN IMMEDIATE 事务里。
"""
import csv
import re
from pathlib import Path

from openpyxl import load_workbook

from db import now, one_row, transaction

ALIASES = {
    "car_model": ["车种", "车型", "carmodel", "机种"],
    "holder_no": ["holderno", "holder no", "夹具号", "holder编号"],
    "pin_no": ["pinno", "pin no", "pin型号", "pin针型号", "型号", "品番", "pin编号"],
    "quantity": ["使用数量", "数量", "用量", "标准用量", "quantity", "qty"],
    "remark": ["备注", "说明", "remark", "note"],
}
HEADERS = ("车种", "HOLDER NO", "PIN NO", "使用数量", "备注")
MAX_ROWS = 5000
MASTER_TYPES = {"car_model": "CAR_MODEL", "holder_no": "HOLDER_NO"}


def _norm(s):
    return re.sub(r"[\s_\-()（）:：/\\.,]", "", str(s or "").strip().lower())


def _field(header):
    n = _norm(header)
    if not n:
        return None
    for key, aliases in ALIASES.items():
        for a in aliases:
            an = _norm(a)
            if n == an or (len(an) >= 3 and an in n):
                return key
    return None


def _int(v):
    if v is None or str(v).strip() in ("", "-", "—", "/"):
        return 0
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace(",", ""))
    return int(float(m.group())) if m else 0


def _read_csv(p):
    for enc in ("utf-8-sig", "gb18030", "utf-8"):
        try:
            with open(p, "r", encoding=enc, newline="") as fp:
                return [list(r) for r in csv.reader(fp)]
        except UnicodeDecodeError:
            continue
    raise ValueError("CSV 编码无法识别（支持 UTF-8/GB18030）")


def _parse(raw, sheet_name):
    """优先按表头定位列；退化为固定列序（兼容无表头台账）。"""
    mapping, header_idx = {}, None
    for idx, row in enumerate(raw[:30]):
        found = {}
        for i, v in enumerate(row):
            key = _field(v)
            if key and key not in found:
                found[key] = i
        # 至少能定位 车种/HOLDER/PIN/数量 四列才算表头，避免大标题行误判
        if all(k in found for k in ("car_model", "holder_no", "pin_no", "quantity")):
            mapping, header_idx = found, idx
            break
    has_header = header_idx is not None
    if not has_header:
        mapping = {"car_model": 0, "holder_no": 1, "pin_no": 2, "quantity": 3, "remark": 4}
        body = raw
    else:
        body = raw[header_idx + 1:]
    out = []
    for r in body[:MAX_ROWS]:
        def cell(key):
            j = mapping.get(key)
            return r[j] if j is not None and j < len(r) else None
        car_model = str(cell("car_model") or "").strip()
        holder_no = str(cell("holder_no") or "").strip()
        pin_no = str(cell("pin_no") or "").strip()
        if not car_model and not holder_no and not pin_no:
            continue
        # 合计/小计行：PIN NO 为空且首列是汇总字样，别当成一条配置
        if not pin_no and any(_norm(x) in ("合计", "小计", "总计", "total") for x in (car_model, holder_no)):
            continue
        if _field(car_model) == "car_model" and _field(pin_no) == "pin_no":
            continue  # 重复表头
        out.append({"car_model": car_model, "holder_no": holder_no, "pin_no": pin_no,
                    "quantity": _int(cell("quantity")),
                    "remark": str(cell("remark") or "").strip()})
    return out, sheet_name, (header_idx + 1 if has_header else 0), has_header


def read_rows(path, sheet=None):
    p = Path(path)
    if not p.is_file():
        raise ValueError("导入文件不存在: " + str(p))
    if p.suffix.lower() in (".xlsx", ".xlsm"):
        wb = load_workbook(p, read_only=True, data_only=True)
        try:
            sheets = [wb[sheet]] if sheet else list(wb.worksheets)
            for ws in sheets:
                raw = [list(r) for r in ws.iter_rows(
                    min_row=1, max_row=min(ws.max_row or 30, MAX_ROWS + 30), values_only=True)]
                rows, name, header_row, has_header = _parse(raw, ws.title)
                if rows:
                    return rows, name, header_row, has_header
            raise ValueError("未读取到有效数据行（表头需含 车种/HOLDER NO/PIN NO/使用数量）")
        finally:
            wb.close()
    if p.suffix.lower() != ".csv":
        raise ValueError("导入文件必须是 .xlsx/.xlsm/.csv")
    rows, name, header_row, has_header = _parse(_read_csv(p), "CSV")
    if not rows:
        raise ValueError("未读取到有效数据行")
    return rows, name, header_row, has_header


def import_configs(conn, rows, operator="", mode="upsert"):
    """按 (车种, HOLDER NO, PIN NO) UPSERT；未建档的 PIN 型号逐行报错不中断批次。"""
    if mode not in ("upsert", "skip"):
        raise ValueError("mode 必须是 upsert/skip")
    stats = {"total": len(rows), "created": 0, "updated": 0, "skipped": 0,
             "failed": 0, "errors": [], "pending_values": [], "mode": mode}
    # 已建档 PIN 集合：配置清单不凭空造型号，避免脏 PIN NO 进入统计
    built = {r["pin_no"] for r in conn.execute(
        "SELECT pin_no FROM pin_base_info WHERE is_deleted = 0")}
    stamp = now()
    ok_rows = []  # 只有真正落库的行才参与新值待核实登记
    with transaction(conn):
        for idx, item in enumerate(rows, 1):
            try:
                car_model, holder_no, pin_no = item["car_model"], item["holder_no"], item["pin_no"]
                qty = int(item["quantity"])
                if not car_model:
                    raise ValueError("车种为空")
                if not holder_no:
                    raise ValueError("HOLDER NO 为空")
                if not pin_no:
                    raise ValueError("PIN NO 为空")
                if qty <= 0:
                    raise ValueError("使用数量必须大于 0")
                if pin_no not in built:
                    raise ValueError("PIN 型号未建档，请先在基础数据管理中登记")
                cur = one_row(conn, """SELECT config_id, remark FROM holder_pin_config
                                      WHERE car_model=? AND holder_no=? AND pin_no=?""",
                              (car_model, holder_no, pin_no))
                if cur and mode == "skip":
                    stats["skipped"] += 1
                    continue
                remark = item["remark"] or (cur["remark"] if cur else "")
                conn.execute("""INSERT INTO holder_pin_config
                    (car_model,holder_no,pin_no,quantity,remark,created_by,created_at,updated_at)
                    VALUES(?,?,?,?,?,?,?,?)
                    ON CONFLICT(car_model,holder_no,pin_no) DO UPDATE SET
                        quantity = excluded.quantity,
                        remark = excluded.remark,
                        updated_at = excluded.updated_at""",
                    (car_model, holder_no, pin_no, qty, remark, operator, stamp, stamp))
                stats["updated" if cur else "created"] += 1
                ok_rows.append(item)
            except Exception as exc:
                stats["failed"] += 1
                if len(stats["errors"]) < 20:
                    stats["errors"].append({"row": idx, "pin_no": item.get("pin_no"), "error": str(exc)})
        # 新出现的车种 / HOLDER NO 走待核实：批量导入不自动把字典置为生效，
        # 由管理员在「主数据维护」二次确认后在下拉里可见。
        pending = []
        for field, dict_type in MASTER_TYPES.items():
            values = {r[field] for r in ok_rows if r.get(field)}
            for v in sorted(values):
                exists = one_row(conn, "SELECT id FROM master_data WHERE dict_type=? AND dict_value=?",
                                 (dict_type, v))
                if exists:
                    continue
                conn.execute("""INSERT INTO master_data
                    (dict_type,dict_value,remark,status,source,usage_count,created_by,created_at)
                    VALUES(?,?,'','PENDING','IMPORT',1,?,?)""", (dict_type, v, operator, stamp))
                pending.append({"dict_type": dict_type, "value": v})
        stats["pending_values"] = pending
    return stats
