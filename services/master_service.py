"""主数据维护：HOLDER NO / 盒子名 / 车种 / 组别 / 更换原因。

设计要点：
- 表单字段既可选维护好的值，也可手录新值；新值不会静默入库，先以 PENDING 落库，
  由录入人在二次确认弹窗里确认（source=FORM）或由管理员在维护页确认后才转 ACTIVE。
- 业务写入（工单/流水）不受主数据约束：主数据是「便于复用与核对」的字典，不是外键，
  否则历史单据回灌和临时新规格都会被卡死。
- usage_count 只做参考热度，不做一致性保证，用 UPDATE ... +1 累加即可。
"""
from db import now, all_rows, one_row, scalar, transaction
import config

TYPES = config.MASTER_TYPES
STATUS_LABEL = {"ACTIVE": "已生效", "PENDING": "待核实", "ARCHIVED": "已停用"}
SOURCE_LABEL = {"MANUAL": "手工新增", "HISTORY": "历史回填", "FORM": "表单录入", "IMPORT": "批量导入"}


def type_list():
    return [{"value": k, "label": v} for k, v in TYPES.items()]


def _norm_type(dict_type):
    t = str(dict_type or "").strip().upper()
    if t not in TYPES:
        raise ValueError("dict_type 必须是 " + "/".join(TYPES))
    return t


def _norm_value(dict_value):
    v = str(dict_value or "").strip()
    if not v:
        raise ValueError("值不能为空")
    if len(v) > 120:
        raise ValueError("值过长（最多 120 字符）")
    return v


def _decorate(row):
    if not row:
        return row
    row["type_label"] = TYPES.get(row.get("dict_type"), row.get("dict_type"))
    row["status_label"] = STATUS_LABEL.get(row.get("status"), row.get("status"))
    row["source_label"] = SOURCE_LABEL.get(row.get("source"), row.get("source"))
    return row


def list_items(conn, dict_type="", keyword="", status="", page=1, size=200):
    where, args = ["1=1"], []
    if dict_type:
        where.append("dict_type = ?")
        args.append(_norm_type(dict_type))
    if status:
        st = str(status).upper()
        if st not in STATUS_LABEL:
            raise ValueError("status 必须是 ACTIVE/PENDING/ARCHIVED")
        where.append("status = ?")
        args.append(st)
    else:
        where.append("status <> 'ARCHIVED'")
    if keyword:
        where.append("(dict_value LIKE ? OR remark LIKE ?)")
        args += [f"%{keyword}%", f"%{keyword}%"]
    clause = " AND ".join(where)
    total = scalar(conn, "SELECT COUNT(*) FROM master_data WHERE " + clause, args)
    rows = all_rows(conn, "SELECT * FROM master_data WHERE " + clause +
                    " ORDER BY dict_type, status, dict_value LIMIT ? OFFSET ?",
                    args + [size, (page - 1) * size])
    return {"total": total, "page": page, "size": size,
            "items": [_decorate(r) for r in rows],
            "types": type_list(), "status_label": STATUS_LABEL, "source_label": SOURCE_LABEL}


def get_item(conn, item_id):
    return _decorate(one_row(conn, "SELECT * FROM master_data WHERE id = ?", (item_id,)))


def create_item(conn, data, operator=""):
    """新增维护数据；同类型同值已存在时：ACTIVE 直接返回、ARCHIVED 复活为 ACTIVE。"""
    dict_type = _norm_type(data.get("dict_type"))
    value = _norm_value(data.get("dict_value") or data.get("value"))
    status = str(data.get("status") or "ACTIVE").upper()
    if status not in ("ACTIVE", "PENDING"):
        raise ValueError("新增时 status 只能是 ACTIVE/PENDING")
    existing = one_row(conn, "SELECT * FROM master_data WHERE dict_type = ? AND dict_value = ?",
                       (dict_type, value))
    if existing:
        if existing["status"] == "ARCHIVED":
            with transaction(conn):
                conn.execute("""UPDATE master_data SET status = ?, remark = COALESCE(NULLIF(?,''), remark),
                                confirmed_by = ?, confirmed_at = ? WHERE id = ?""",
                             (status, data.get("remark", ""), operator, now(), existing["id"]))
        return get_item(conn, existing["id"])
    with transaction(conn):
        cur = conn.execute("""INSERT INTO master_data
            (dict_type,dict_value,remark,status,source,usage_count,created_by,created_at,
             confirmed_by,confirmed_at)
            VALUES(?,?,?,?,?,0,?,?,?,?)""",
            (dict_type, value, str(data.get("remark", "")), status,
             str(data.get("source") or "MANUAL").upper(), operator, now(),
             operator if status == "ACTIVE" else "", now() if status == "ACTIVE" else None))
    return get_item(conn, cur.lastrowid)


def update_item(conn, item_id, data, operator=""):
    row = one_row(conn, "SELECT * FROM master_data WHERE id = ?", (item_id,))
    if not row:
        raise ValueError("维护数据不存在")
    sets, args = [], []
    if "dict_value" in data:
        value = _norm_value(data["dict_value"])
        dup = one_row(conn, """SELECT id FROM master_data WHERE dict_type = ? AND dict_value = ?
                               AND id <> ?""", (row["dict_type"], value, item_id))
        if dup:
            raise ValueError("该类型下已存在同名值")
        sets.append("dict_value = ?")
        args.append(value)
    if "remark" in data:
        sets.append("remark = ?")
        args.append(str(data["remark"] or ""))
    if "status" in data:
        st = str(data["status"]).upper()
        if st not in STATUS_LABEL:
            raise ValueError("status 必须是 ACTIVE/PENDING/ARCHIVED")
        sets.append("status = ?")
        args.append(st)
        if st == "ACTIVE":
            sets += ["confirmed_by = ?", "confirmed_at = ?"]
            args += [operator, now()]
    if not sets:
        return get_item(conn, item_id)
    with transaction(conn):
        conn.execute(f"UPDATE master_data SET {', '.join(sets)} WHERE id = ?", args + [item_id])
    return get_item(conn, item_id)


def archive_item(conn, item_id, operator=""):
    """软停用：历史单据里的值仍保留，仅不再出现在下拉里。"""
    row = one_row(conn, "SELECT id FROM master_data WHERE id = ?", (item_id,))
    if not row:
        raise ValueError("维护数据不存在")
    with transaction(conn):
        conn.execute("UPDATE master_data SET status = 'ARCHIVED' WHERE id = ?", (item_id,))
    return {"id": item_id, "archived": True, "operator": operator}


def confirm_items(conn, items, operator=""):
    """二次确认后批量登记：新值转 ACTIVE，来源记 FORM，核对人取当前登录账号。

    items 支持两种写法：[{dict_type, value, remark}] 或 {dict_type: [values]}。
    返回 created/activated 两个计数，前端据此提示。
    """
    pairs = []
    if isinstance(items, dict):
        for k, vals in items.items():
            for v in (vals or []):
                pairs.append({"dict_type": k, "value": v})
    else:
        for it in (items or []):
            if isinstance(it, str):
                continue
            pairs.append({"dict_type": it.get("dict_type"), "value": it.get("value") or it.get("dict_value"),
                          "remark": it.get("remark", "")})
    created = activated = 0
    seen = set()
    with transaction(conn):
        for p in pairs:
            dict_type = _norm_type(p.get("dict_type"))
            value = _norm_value(p.get("value"))
            if (dict_type, value) in seen:
                continue
            seen.add((dict_type, value))
            row = one_row(conn, "SELECT id,status FROM master_data WHERE dict_type = ? AND dict_value = ?",
                          (dict_type, value))
            if row is None:
                conn.execute("""INSERT INTO master_data
                    (dict_type,dict_value,remark,status,source,usage_count,created_by,created_at,
                     confirmed_by,confirmed_at)
                    VALUES(?,?,?,'ACTIVE','FORM',1,?,?,?,?)""",
                    (dict_type, value, str(p.get("remark", "")), operator, now(), operator, now()))
                created += 1
            elif row["status"] == "PENDING":
                conn.execute("""UPDATE master_data SET status='ACTIVE', confirmed_by=?, confirmed_at=?,
                                usage_count = usage_count + 1 WHERE id = ?""",
                             (operator, now(), row["id"]))
                activated += 1
            else:
                conn.execute("UPDATE master_data SET usage_count = usage_count + 1 WHERE id = ?",
                             (row["id"],))
    return {"created": created, "activated": activated, "operator": operator}


def pending_from_form(conn, pairs, operator=""):
    """后端兜底：调用方没走二次确认时，新值以 PENDING 落库，等管理员在维护页核实。

    pairs 形如 {"HOLDER_NO": "H-99", "REASON": ["磨损", "接触不良"]}，值可以是单个或列表。
    已存在（无论状态）一律跳过，不覆盖任何人工维护结果。
    """
    flat = []
    for dict_type, value in (pairs or {}).items():
        for v in (value if isinstance(value, (list, tuple, set)) else [value]):
            flat.append((dict_type, v))
    recorded = []
    with transaction(conn):
        for dict_type, value in flat:
            try:
                t = _norm_type(dict_type)
                v = _norm_value(value)
            except ValueError:
                continue
            row = one_row(conn, "SELECT id FROM master_data WHERE dict_type = ? AND dict_value = ?", (t, v))
            if row:
                # 已维护（含刚在二次确认里登记过的）不做任何改动，避免覆盖率计数被重复累加
                continue
            conn.execute("""INSERT INTO master_data
                (dict_type,dict_value,remark,status,source,usage_count,created_by,created_at)
                VALUES(?,?,'','PENDING','FORM',1,?,?)""", (t, v, operator, now()))
            recorded.append({"dict_type": t, "value": v})
    return recorded


def options_map(conn):
    """表单下拉用：生效 + 待核实都返回，待核实的在页面上标出来，避免重复录入。"""
    rows = all_rows(conn, """SELECT dict_type, dict_value, status FROM master_data
                             WHERE status IN ('ACTIVE','PENDING') ORDER BY dict_type, dict_value""")
    out = {t: [] for t in TYPES}
    for r in rows:
        out.setdefault(r["dict_type"], []).append(r["dict_value"])
    return out


def pending_list(conn):
    rows = all_rows(conn, """SELECT * FROM master_data WHERE status = 'PENDING'
                             ORDER BY dict_type, created_at DESC""")
    return {"total": len(rows), "items": [_decorate(r) for r in rows]}


def backfill_from_history(conn):
    """首次升级时从历史工单回填已有值，保证维护页不是空白。

    只补 master_data 里还没有的组合，来源标 HISTORY，状态直接 ACTIVE（历史单据已在使用）。
    更换原因（REASON）不回填：取值开放，靠表单录入走二次确认流程维护。
    返回各类型新增条数。
    """
    # 回填排除项：这些字典不从历史单据回填，只靠手工维护/表单录入
    BACKFILL_EXCLUDE = {"REASON"}
    stats = {}
    with transaction(conn):
        for field, dict_type in config.ORDER_MASTER_FIELDS.items():
            if dict_type in BACKFILL_EXCLUDE:
                continue
            rows = all_rows(conn, f"SELECT DISTINCT {field} AS v FROM pin_replacement_order "
                                  f"WHERE {field} IS NOT NULL AND {field} <> ''")
            n = 0
            for r in rows:
                v = str(r["v"]).strip()
                if not v:
                    continue
                exists = one_row(conn, "SELECT id FROM master_data WHERE dict_type = ? AND dict_value = ?",
                                 (dict_type, v))
                if exists:
                    continue
                conn.execute("""INSERT INTO master_data
                    (dict_type,dict_value,remark,status,source,usage_count,created_by,created_at,
                     confirmed_by,confirmed_at)
                    VALUES(?,?,'','ACTIVE','HISTORY',0,'system',?,'system',?)""",
                    (dict_type, v, now(), now()))
                n += 1
            stats[dict_type] = n
    return stats
