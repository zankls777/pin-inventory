"""模块A：PIN 型号库（CRUD）与安全库存阈值配置。"""
from db import now, all_rows, one_row, scalar, transaction

EDITABLE_FIELDS = ("spec", "safety_stock", "supplier", "unit", "category", "holder_no", "remark")


def get_pin(conn, pin_no, include_deleted=False):
    sql = """SELECT b.*, COALESCE(i.prev_month_qty,0) AS prev_month_qty,
                    COALESCE(i.current_qty,0) AS current_qty, i.updated_at AS inv_updated_at
             FROM pin_base_info b LEFT JOIN pin_inventory i ON i.pin_no = b.pin_no
             WHERE b.pin_no = ?"""
    if not include_deleted:
        sql += " AND b.is_deleted = 0"
    return one_row(conn, sql, (pin_no,))


def list_pins(conn, keyword="", include_deleted=False, page=1, size=50):
    where = ["1=1"]
    args = []
    if not include_deleted:
        where.append("b.is_deleted = 0")
    if keyword:
        where.append("(b.pin_no LIKE ? OR b.spec LIKE ? OR b.supplier LIKE ? OR b.holder_no LIKE ?)")
        args += ["%" + keyword + "%"] * 4
    clause = " AND ".join(where)
    total = scalar(conn, "SELECT COUNT(*) FROM pin_base_info b WHERE " + clause, args)
    sql = f"""SELECT b.*, COALESCE(i.prev_month_qty,0) AS prev_month_qty,
                     COALESCE(i.current_qty,0) AS current_qty, i.updated_at AS inv_updated_at
              FROM pin_base_info b LEFT JOIN pin_inventory i ON i.pin_no = b.pin_no
              WHERE {clause} ORDER BY b.pin_no LIMIT ? OFFSET ?"""
    items = all_rows(conn, sql, args + [size, (page - 1) * size])
    for it in items:
        it["alert"] = bool(it["current_qty"] < it["safety_stock"])
    return {"total": total, "page": page, "size": size, "items": items}


def _normalize(data, partial=False):
    out = {}
    for k in EDITABLE_FIELDS:
        if k in data:
            out[k] = data[k]
        elif not partial:
            out[k] = ""
    if "safety_stock" in out:
        out["safety_stock"] = int(out.get("safety_stock") or 0)
        if out["safety_stock"] < 0:
            raise ValueError("safety_stock 不能为负数")
    elif not partial:
        out["safety_stock"] = 0
    if not partial and not out.get("unit"):
        out["unit"] = "PCS"
    return out


def create_pin(conn, data):
    pin_no = str(data.get("pin_no", "")).strip()
    if not pin_no:
        raise ValueError("pin_no 不能为空")
    if get_pin(conn, pin_no, include_deleted=True):
        raise ValueError("PIN 型号已存在: " + pin_no)
    f = _normalize(data)
    ts = now()
    with transaction(conn):
        conn.execute(
            """INSERT INTO pin_base_info(pin_no,spec,safety_stock,supplier,unit,category,holder_no,remark,
                                         is_deleted,created_at,updated_at)
               VALUES(?,?,?,?,?,?,?,?,0,?,?)""",
            (pin_no, f["spec"], f["safety_stock"], f["supplier"], f["unit"], f["category"],
             f["holder_no"], f["remark"], ts, ts),
        )
        conn.execute(
            "INSERT INTO pin_inventory(pin_no,prev_month_qty,current_qty,updated_at) VALUES(?,?,?,?)",
            (pin_no, int(data.get("prev_month_qty") or 0), int(data.get("current_qty") or 0), ts),
        )
    return get_pin(conn, pin_no)


def update_pin(conn, pin_no, data):
    if not get_pin(conn, pin_no):
        raise ValueError("PIN 型号不存在: " + pin_no)
    f = _normalize(data, partial=True)
    if not f:
        return get_pin(conn, pin_no)
    sets = ", ".join(f"{k} = ?" for k in f)
    with transaction(conn):
        conn.execute(f"UPDATE pin_base_info SET {sets}, updated_at = ? WHERE pin_no = ?",
                     list(f.values()) + [now(), pin_no])
    return get_pin(conn, pin_no)


def delete_pin(conn, pin_no):
    """软删除；历史流水/工单要可追溯，不做物理删除。"""
    if not get_pin(conn, pin_no):
        raise ValueError("PIN 型号不存在: " + pin_no)
    with transaction(conn):
        conn.execute("UPDATE pin_base_info SET is_deleted = 1, updated_at = ? WHERE pin_no = ?",
                     (now(), pin_no))
    return {"pin_no": pin_no, "deleted": True}


def upsert_pin(conn, data):
    """台账导入用：调用方负责包事务，返回 created / updated。"""
    pin_no = str(data.get("pin_no", "")).strip()
    if not pin_no:
        raise ValueError("pin_no 不能为空")
    ts = now()
    f = _normalize(data, partial=True)
    exists = get_pin(conn, pin_no, include_deleted=True)
    if exists:
        sets = ", ".join(f"{k} = ?" for k in f) if f else ""
        if sets:
            conn.execute(f"UPDATE pin_base_info SET {sets}, updated_at = ?, is_deleted = 0 WHERE pin_no = ?",
                         list(f.values()) + [ts, pin_no])
        else:
            conn.execute("UPDATE pin_base_info SET is_deleted = 0, updated_at = ? WHERE pin_no = ?", (ts, pin_no))
        if "current_qty" in data:
            conn.execute("UPDATE pin_inventory SET current_qty = ?, updated_at = ? WHERE pin_no = ?",
                         (int(data["current_qty"] or 0), ts, pin_no))
        if "prev_month_qty" in data:
            conn.execute("UPDATE pin_inventory SET prev_month_qty = ? WHERE pin_no = ?",
                         (int(data["prev_month_qty"] or 0), pin_no))
        return "updated"
    cols = ["pin_no", "spec", "safety_stock", "supplier", "unit", "category", "holder_no", "remark",
            "is_deleted", "created_at", "updated_at"]
    vals = [pin_no, f.get("spec", ""), f.get("safety_stock", 0), f.get("supplier", ""),
            f.get("unit", "PCS"), f.get("category", ""), f.get("holder_no", ""), f.get("remark", ""),
            0, ts, ts]
    conn.execute(f"INSERT INTO pin_base_info({','.join(cols)}) VALUES({','.join('?' * len(cols))})", vals)
    conn.execute("INSERT INTO pin_inventory(pin_no,prev_month_qty,current_qty,updated_at) VALUES(?,?,?,?)",
                 (pin_no, int(data.get("prev_month_qty") or 0), int(data.get("current_qty") or 0), ts))
    return "created"
