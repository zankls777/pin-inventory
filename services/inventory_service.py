"""模块B：实时库存看板、出入库流水、月度结转、采购申请。"""
import config
from db import now, today, all_rows, one_row, scalar, transaction
from services import alert_service

BOARD_SQL = """
SELECT b.pin_no, b.spec, b.safety_stock, b.supplier, b.unit,
       COALESCE(i.prev_month_qty,0) AS prev_month_qty,
       COALESCE(i.current_qty,0)  AS current_qty,
       i.updated_at AS updated_at,
       (SELECT COALESCE(SUM(t.quantity),0) FROM inventory_transaction t
         WHERE t.pin_no = b.pin_no AND t.change_type = 'IN'  AND substr(t.tx_date,1,7) = ?) AS in_qty,
       (SELECT COALESCE(SUM(t.quantity),0) FROM inventory_transaction t
         WHERE t.pin_no = b.pin_no AND t.change_type = 'OUT' AND substr(t.tx_date,1,7) = ?) AS out_qty,
       (SELECT COALESCE(SUM(t.quantity),0) FROM inventory_transaction t
         WHERE t.pin_no = b.pin_no AND t.change_type = 'ADJUST' AND substr(t.tx_date,1,7) = ?) AS adjust_qty,
       (SELECT COALESCE(SUM(p.qty),0) FROM purchase_request p
         WHERE p.pin_no = b.pin_no AND p.status = 'OPEN' AND substr(p.request_date,1,7) = ?) AS apply_qty
FROM pin_base_info b LEFT JOIN pin_inventory i ON i.pin_no = b.pin_no
"""


def board(conn, keyword="", only_alert=False, page=1, size=50, ym=None):
    """看板聚合：前月在库 / 现在库 / 安全在库 / 申请数量 / 入库量。
    复杂度 O(P * log T)，P=型号数，T=流水数；流水表按 (pin_no, tx_date) 建索引。"""
    ym = ym or today()[:7]
    where = ["b.is_deleted = 0"]
    args = []
    if keyword:
        where.append("(b.pin_no LIKE ? OR b.spec LIKE ? OR b.supplier LIKE ?)")
        args += ["%" + keyword + "%"] * 3
    if only_alert:
        where.append("COALESCE(i.current_qty,0) < b.safety_stock")
    clause = " AND ".join(where)
    total = scalar(conn, "SELECT COUNT(*) FROM pin_base_info b LEFT JOIN pin_inventory i ON i.pin_no = b.pin_no WHERE " + clause, args)
    sql = BOARD_SQL + f""" WHERE {clause}
        ORDER BY CASE WHEN COALESCE(i.current_qty,0) < b.safety_stock THEN 0 ELSE 1 END, b.pin_no
        LIMIT ? OFFSET ?"""
    items = all_rows(conn, sql, [ym, ym, ym, ym] + args + [size, (page - 1) * size])
    for r in items:
        r["gap"] = r["current_qty"] - r["safety_stock"]
        r["status"] = ("CRITICAL" if r["current_qty"] <= 0 else "LOW") if r["gap"] < 0 else "OK"
        r["alert"] = r["gap"] < 0
        r["suggest_qty"] = alert_service.suggest_qty(r["safety_stock"], r["current_qty"]) if r["alert"] else 0
    return {"total": total, "page": page, "size": size, "ym": ym, "items": items}


def stats(conn, ym=None):
    ym = ym or today()[:7]
    return {
        "pin_types": scalar(conn, "SELECT COUNT(*) FROM pin_base_info WHERE is_deleted = 0"),
        "low_stock": scalar(conn, """SELECT COUNT(*) FROM pin_base_info b LEFT JOIN pin_inventory i ON i.pin_no=b.pin_no
                                     WHERE b.is_deleted=0 AND COALESCE(i.current_qty,0) < b.safety_stock"""),
        "total_qty": scalar(conn, "SELECT COALESCE(SUM(current_qty),0) FROM pin_inventory"),
        "month_in": scalar(conn, "SELECT COALESCE(SUM(quantity),0) FROM inventory_transaction WHERE change_type='IN' AND substr(tx_date,1,7)=?", (ym,)),
        "month_out": scalar(conn, "SELECT COALESCE(SUM(quantity),0) FROM inventory_transaction WHERE change_type='OUT' AND substr(tx_date,1,7)=?", (ym,)),
        "open_requests": scalar(conn, "SELECT COUNT(*) FROM purchase_request WHERE status='OPEN'"),
        "ym": ym,
    }


def write_transaction(conn, data):
    """纯写入（不含事务边界），供独立 API 与工单联动共用同一 conn。"""
    pin_no = str(data.get("pin_no", "")).strip()
    change_type = str(data.get("change_type", "")).upper()
    if change_type not in config.CHANGE_TYPES:
        raise ValueError("change_type 必须是 IN/OUT/ADJUST")
    if change_type == "ADJUST":
        # 盘点是「把库存改成 quantity」：允许 0 与负数（账实差异为短少时账面记负）
        raw = data.get("quantity")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            raise ValueError("盘点调整必须填写盘点后库存（可为负数）")
        try:
            qty = int(raw)
        except (TypeError, ValueError):
            raise ValueError("盘点后库存必须是整数")
    else:
        qty = int(data.get("quantity") or 0)
        if qty <= 0:
            raise ValueError("入库/出库数量必须大于 0")
    row = one_row(conn, "SELECT current_qty FROM pin_inventory WHERE pin_no = ?", (pin_no,))
    if row is None:
        raise ValueError("PIN 型号不存在或尚未初始化库存: " + pin_no)
    current = row["current_qty"]
    if change_type == "IN":
        new_qty = current + qty
    elif change_type == "OUT":
        if current < qty:
            raise ValueError(f"库存不足: {pin_no} 现在库 {current}，申请出库 {qty}")
        new_qty = current - qty
    else:
        new_qty = qty
    tx_time = str(data.get("tx_time") or now())
    tx_date = tx_time[:10]
    note = data.get("note") or ("盘点调整" if change_type == "ADJUST" else "")
    conn.execute("UPDATE pin_inventory SET current_qty = ?, updated_at = ? WHERE pin_no = ?",
                 (new_qty, tx_time, pin_no))
    cur = conn.execute(
        """INSERT INTO inventory_transaction(pin_no,change_type,quantity,related_order_id,operator,operator_id,
                                             tx_time,tx_date,note,balance_after)
           VALUES(?,?,?,?,?,?,?,?,?,?)""",
        (pin_no, change_type, qty, data.get("related_order_id"), data.get("operator", ""),
         data.get("operator_id"), tx_time, tx_date, note, new_qty),
    )
    return {"tx_id": cur.lastrowid, "pin_no": pin_no, "change_type": change_type,
            "quantity": qty, "balance_before": current, "balance_after": new_qty,
            "tx_time": tx_time, "tx_date": tx_date, "note": note,
            "related_order_id": data.get("related_order_id"), "operator": data.get("operator", "")}


def apply_transaction(conn, data):
    with transaction(conn):
        tx = write_transaction(conn, data)
        alert = alert_service.evaluate(conn, tx["pin_no"], tx["operator"])
    return {"transaction": tx, "alert": alert}


def list_transactions(conn, filters=None, page=1, size=50):
    f = filters or {}
    where = ["1=1"]
    args = []
    for key, col, op in (("pin_no", "t.pin_no", "="), ("change_type", "t.change_type", "="),
                         ("operator", "t.operator", "LIKE")):
        if f.get(key):
            where.append(f"{col} {op} ?")
            args.append("%" + f[key] + "%" if op == "LIKE" else f[key])
    if f.get("date_from"):
        where.append("t.tx_date >= ?")
        args.append(f["date_from"])
    if f.get("date_to"):
        where.append("t.tx_date <= ?")
        args.append(f["date_to"])
    if f.get("related_order_id"):
        where.append("t.related_order_id = ?")
        args.append(f["related_order_id"])
    clause = " AND ".join(where)
    total = scalar(conn, "SELECT COUNT(*) FROM inventory_transaction t WHERE " + clause, args)
    items = all_rows(conn, """SELECT t.*, b.spec FROM inventory_transaction t
                              LEFT JOIN pin_base_info b ON b.pin_no = t.pin_no
                              WHERE """ + clause + " ORDER BY t.tx_id DESC LIMIT ? OFFSET ?",
                     args + [size, (page - 1) * size])
    return {"total": total, "page": page, "size": size, "items": items}


def create_purchase_request(conn, data):
    pin_no = str(data.get("pin_no", "")).strip()
    qty = int(data.get("qty") or 0)
    if not pin_no or qty <= 0:
        raise ValueError("pin_no 与 qty(>0) 必填")
    if not one_row(conn, "SELECT pin_no FROM pin_base_info WHERE pin_no = ? AND is_deleted = 0", (pin_no,)):
        raise ValueError("PIN 型号不存在: " + pin_no)
    with transaction(conn):
        cur = conn.execute(
            """INSERT INTO purchase_request(pin_no,request_date,qty,source,status,operator,note,created_at)
               VALUES(?,?,?,'MANUAL','OPEN',?,?,?)""",
            (pin_no, str(data.get("request_date") or today()), qty, data.get("operator", ""),
             data.get("note", ""), now()),
        )
    return one_row(conn, "SELECT * FROM purchase_request WHERE request_id = ?", (cur.lastrowid,))


def list_purchase_requests(conn, status="", pin_no="", page=1, size=50):
    where = ["1=1"]
    args = []
    if status:
        where.append("status = ?")
        args.append(status)
    if pin_no:
        where.append("pin_no = ?")
        args.append(pin_no)
    clause = " AND ".join(where)
    total = scalar(conn, "SELECT COUNT(*) FROM purchase_request WHERE " + clause, args)
    items = all_rows(conn, "SELECT * FROM purchase_request WHERE " + clause +
                     " ORDER BY request_id DESC LIMIT ? OFFSET ?", args + [size, (page - 1) * size])
    return {"total": total, "page": page, "size": size, "items": items}


def close_purchase_request(conn, request_id, operator="", receive=False):
    """关闭申请；receive=True 时同时生成一笔入库流水（采购到货）。"""
    req = one_row(conn, "SELECT * FROM purchase_request WHERE request_id = ?", (request_id,))
    if not req:
        raise ValueError("采购申请不存在: " + str(request_id))
    if req["status"] != "OPEN":
        raise ValueError("申请已关闭")
    with transaction(conn):
        conn.execute("UPDATE purchase_request SET status = 'CLOSED' WHERE request_id = ?", (request_id,))
        tx = None
        if receive:
            tx = write_transaction(conn, {"pin_no": req["pin_no"], "change_type": "IN",
                                          "quantity": req["qty"], "operator": operator,
                                          "note": f"采购到货 申请#{request_id}"})
            alert_service.evaluate(conn, req["pin_no"], operator)
    return {"request": one_row(conn, "SELECT * FROM purchase_request WHERE request_id = ?", (request_id,)),
            "transaction": tx}


def rollover(conn, ym=None, operator=""):
    """月结：生成本月快照，并把现在库结转为下月前月在库。"""
    ym = ym or today()[:7]
    ts = now()
    with transaction(conn):
        rows = all_rows(conn, BOARD_SQL + " WHERE b.is_deleted = 0", [ym, ym, ym, ym])
        for r in rows:
            conn.execute("""INSERT OR REPLACE INTO inventory_month_snapshot
                            (pin_no,ym,prev_month_qty,current_qty,in_qty,out_qty,apply_qty,created_at)
                            VALUES(?,?,?,?,?,?,?,?)""",
                         (r["pin_no"], ym, r["prev_month_qty"], r["current_qty"], r["in_qty"],
                          r["out_qty"], r["apply_qty"], ts))
        conn.execute("UPDATE pin_inventory SET prev_month_qty = current_qty, updated_at = ?", (ts,))
    return {"ym": ym, "snapshots": len(rows), "operator": operator}
