"""模块D：封条使用记录、封条库存与流水。"""
from db import now, today, all_rows, one_row, scalar, transaction


def get_stock(conn):
    return one_row(conn, "SELECT id,current_qty,safety_stock,updated_at FROM seal_stock WHERE id = 1")


def set_safety(conn, qty):
    qty = int(qty or 0)
    if qty < 0:
        raise ValueError("安全库存不能为负数")
    with transaction(conn):
        conn.execute("UPDATE seal_stock SET safety_stock = ?, updated_at = ? WHERE id = 1", (qty, now()))
    return get_stock(conn)


def write_transaction(conn, data):
    change_type = str(data.get("change_type", "")).upper()
    if change_type not in ("IN", "OUT", "ADJUST"):
        raise ValueError("change_type 必须是 IN/OUT/ADJUST")
    qty = int(data.get("quantity") or 0)
    if change_type in ("IN", "OUT") and qty <= 0:
        raise ValueError("领用/入库数量必须大于 0")
    stock = get_stock(conn)
    current = stock["current_qty"]
    if change_type == "IN":
        new_qty = current + qty
    elif change_type == "OUT":
        if current < qty:
            raise ValueError(f"封条库存不足: 当前 {current}，需使用 {qty}，请先做封条入库")
        new_qty = current - qty
    else:
        new_qty = qty
    tx_time = str(data.get("tx_time") or now())
    conn.execute("UPDATE seal_stock SET current_qty = ?, updated_at = ? WHERE id = 1", (new_qty, tx_time))
    cur = conn.execute("""INSERT INTO seal_transaction(change_type,quantity,related_order_id,operator,tx_time,tx_date,note,balance_after)
                          VALUES(?,?,?,?,?,?,?,?)""",
                       (change_type, qty, data.get("related_order_id"), data.get("operator", ""),
                        tx_time, tx_time[:10], data.get("note", ""), new_qty))
    return {"tx_id": cur.lastrowid, "change_type": change_type, "quantity": qty,
            "balance_after": new_qty, "tx_time": tx_time}


def apply_transaction(conn, data):
    with transaction(conn):
        tx = write_transaction(conn, data)
        stock = get_stock(conn)
    return {"transaction": tx, "stock": stock,
            "low": stock["current_qty"] < stock["safety_stock"]}


def auto_create_from_order(conn, order, seal_qty=1, operator="", qc_owner="", tx_time=None):
    """工单完成联动：写封条使用记录 + 扣封条库存。调用方已持有事务。"""
    cur = conn.execute("""INSERT INTO seal_usage_record
        (related_order_id,use_date,team_group,car_model,holder_no,box_name,reason,tech_owner,qc_owner,
         seal_qty,source,operator,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,'AUTO',?,?)""",
        (order["order_id"], str(order.get("finish_date") or today()), order["team_group"],
         order["car_model"], order["holder_no"], order["box_name"], order["reason"],
         order["tech_owner"], qc_owner or order["qc_owner"], seal_qty, operator, now()))
    tx = write_transaction(conn, {"change_type": "OUT", "quantity": seal_qty,
                                  "related_order_id": order["order_id"], "operator": operator,
                                  "tx_time": tx_time, "note": f"工单 {order['order_no']} 封条使用"})
    return {"record": one_row(conn, "SELECT * FROM seal_usage_record WHERE record_id = ?", (cur.lastrowid,)),
            "transaction": tx}


def create_record(conn, data, operator=""):
    """半自动补录：允许不关联工单；默认同时扣封条库存。"""
    seal_qty = int(data.get("seal_qty") or 1)
    if seal_qty <= 0:
        raise ValueError("seal_qty 必须大于 0")
    with transaction(conn):
        cur = conn.execute("""INSERT INTO seal_usage_record
            (related_order_id,use_date,team_group,car_model,holder_no,box_name,reason,tech_owner,qc_owner,
             seal_qty,source,operator,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,'MANUAL',?,?)""",
            (data.get("related_order_id"), str(data.get("use_date") or today()),
             data.get("team_group", ""), data.get("car_model", ""), data.get("holder_no", ""),
             data.get("box_name", ""), data.get("reason", ""), data.get("tech_owner", ""),
             data.get("qc_owner", ""), seal_qty, operator, now()))
        tx = None
        # 前端 FormData / JSON 都可能传字符串，统一解析布尔
        deduct = str(data.get("deduct_stock", "1")).strip().lower() in ("1", "true", "yes", "on")
        if deduct:
            tx = write_transaction(conn, {"change_type": "OUT", "quantity": seal_qty,
                                          "related_order_id": data.get("related_order_id"),
                                          "operator": operator, "note": "封条补录"})
    return {"record": one_row(conn, "SELECT * FROM seal_usage_record WHERE record_id = ?", (cur.lastrowid,)),
            "transaction": tx, "stock": get_stock(conn)}


def list_records(conn, filters=None, page=1, size=50):
    f = filters or {}
    where = ["1=1"]
    args = []
    for key in ("holder_no", "team_group", "car_model", "qc_owner", "tech_owner", "box_name"):
        if f.get(key):
            where.append(f"s.{key} LIKE ?")
            args.append("%" + f[key] + "%")
    if f.get("date_from"):
        where.append("s.use_date >= ?")
        args.append(f["date_from"])
    if f.get("date_to"):
        where.append("s.use_date <= ?")
        args.append(f["date_to"])
    if f.get("related_order_id"):
        where.append("s.related_order_id = ?")
        args.append(f["related_order_id"])
    clause = " AND ".join(where)
    total = scalar(conn, "SELECT COUNT(*) FROM seal_usage_record s WHERE " + clause, args)
    items = all_rows(conn, """SELECT s.*, o.order_no, o.pin_no FROM seal_usage_record s
                              LEFT JOIN pin_replacement_order o ON o.order_id = s.related_order_id
                              WHERE """ + clause + " ORDER BY s.record_id DESC LIMIT ? OFFSET ?",
                     args + [size, (page - 1) * size])
    return {"total": total, "page": page, "size": size, "items": items}


def list_transactions(conn, page=1, size=50):
    total = scalar(conn, "SELECT COUNT(*) FROM seal_transaction")
    items = all_rows(conn, "SELECT * FROM seal_transaction ORDER BY tx_id DESC LIMIT ? OFFSET ?",
                     (size, (page - 1) * size))
    return {"total": total, "page": page, "size": size, "items": items}
