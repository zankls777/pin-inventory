"""模块B/D：PIN 更换工单、完成联动出库与封条记录、多维历史追溯。"""
from db import now, today, all_rows, one_row, scalar, transaction
from services import alert_service, inventory_service, seal_service


def list_orders(conn, filters=None, page=1, size=50):
    f = filters or {}
    where = ["1=1"]
    args = []
    for key in ("pin_no", "holder_no", "team_group", "car_model", "box_name", "status", "batch_no"):
        if f.get(key):
            where.append(f"o.{key} = ?")
            args.append(f[key])
    if f.get("date_from"):
        where.append("o.order_date >= ?")
        args.append(f["date_from"])
    if f.get("date_to"):
        where.append("o.order_date <= ?")
        args.append(f["date_to"])
    if f.get("person"):
        where.append("(o.tech_owner LIKE ? OR o.qc_owner LIKE ?)")
        args += ["%" + f["person"] + "%"] * 2
    if f.get("keyword"):
        where.append("(o.order_no LIKE ? OR o.reason LIKE ? OR o.pin_no LIKE ? OR o.pin_needle_no LIKE ?)")
        args += ["%" + f["keyword"] + "%"] * 4
    clause = " AND ".join(where)
    total = scalar(conn, "SELECT COUNT(*) FROM pin_replacement_order o WHERE " + clause, args)
    items = all_rows(conn, """SELECT o.*, b.spec, COALESCE(i.current_qty,0) AS current_qty
                              FROM pin_replacement_order o
                              LEFT JOIN pin_base_info b ON b.pin_no = o.pin_no
                              LEFT JOIN pin_inventory i ON i.pin_no = o.pin_no
                              WHERE """ + clause + " ORDER BY o.order_id DESC LIMIT ? OFFSET ?",
                     args + [size, (page - 1) * size])
    return {"total": total, "page": page, "size": size, "items": items}


def get_order(conn, order_id):
    return one_row(conn, """SELECT o.*, b.spec FROM pin_replacement_order o
                            LEFT JOIN pin_base_info b ON b.pin_no = o.pin_no WHERE o.order_id = ?""",
                   (order_id,))


def _validate_pin(conn, pin_no, qty):
    if not pin_no:
        raise ValueError("pin_no 必填")
    if not one_row(conn, "SELECT pin_no FROM pin_base_info WHERE pin_no = ? AND is_deleted = 0", (pin_no,)):
        raise ValueError("PIN 型号不存在: " + pin_no)
    if qty <= 0:
        raise ValueError("数量必须大于 0")


def _next_seq(conn, column, prefix):
    """编号在事务内取 MAX+1；column 只来自本模块常量，不拼接用户输入。"""
    last = scalar(conn, f"SELECT MAX({column}) FROM pin_replacement_order WHERE {column} LIKE ?",
                  (prefix + "%",), default="")
    return (int(str(last)[-4:]) + 1) if last else 1


def _insert_order(conn, data, pin_no, qty, order_no, batch_no=""):
    """单行工单插入；调用方持有事务。批次内每行仍是独立工单，报表/导出/追溯无需改结构。
    created_by 由 API 层用登录账号强制注入，与操作人规则一致。"""
    cur = conn.execute("""INSERT INTO pin_replacement_order
        (order_no,batch_no,order_date,team_group,car_model,holder_no,box_name,pin_no,pin_needle_no,
         quantity,reason,tech_owner,qc_owner,status,remark,created_by,created_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,'PENDING',?,?,?)""",
        (order_no, batch_no, str(data.get("order_date") or today()),
         data.get("team_group", ""), data.get("car_model", ""), data.get("holder_no", ""),
         data.get("box_name", ""), pin_no, str(data.get("pin_needle_no") or "").strip(),
         qty, data.get("reason", ""),
         data.get("tech_owner", ""), data.get("qc_owner", ""), data.get("remark", ""),
         data.get("created_by", ""), now()))
    return cur.lastrowid


def create_order(conn, data):
    pin_no = str(data.get("pin_no", "")).strip()
    qty = int(data.get("quantity") or 1)
    _validate_pin(conn, pin_no, qty)
    order_date = str(data.get("order_date") or today())
    prefix = "WO-" + order_date.replace("-", "") + "-"
    with transaction(conn):
        seq = _next_seq(conn, "order_no", prefix)
        oid = _insert_order(conn, data, pin_no, qty, prefix + f"{seq:04d}",
                            str(data.get("batch_no") or ""))
    return get_order(conn, oid)


def create_batch(conn, data):
    """同一 HOLDER NO 一次开盒换多个 PIN NO：按 PIN 拆行，共用 batch_no。
    复杂度 O(N)，N=本次 PIN 行数；编号在同一 BEGIN IMMEDIATE 事务内分配，避免并发出号重复。"""
    items = data.get("items") or []
    if not isinstance(items, list) or not items:
        raise ValueError("至少添加 1 个 PIN NO")
    normalized, seen = [], set()
    for it in items:
        pin_no = str(it.get("pin_no", "")).strip()
        qty = int(it.get("quantity") or 1)
        _validate_pin(conn, pin_no, qty)
        if pin_no in seen:
            raise ValueError("同一批次请勿重复添加 PIN NO: " + pin_no)
        seen.add(pin_no)
        normalized.append({"pin_no": pin_no, "pin_needle_no": str(it.get("pin_needle_no") or "").strip(),
                           "quantity": qty, "reason": str(it.get("reason") or "")})
    order_date = str(data.get("order_date") or today())
    wo_prefix = "WO-" + order_date.replace("-", "") + "-"
    bat_prefix = "BAT-" + order_date.replace("-", "") + "-"
    with transaction(conn):
        wo_seq = _next_seq(conn, "order_no", wo_prefix)
        bat_seq = _next_seq(conn, "batch_no", bat_prefix)
        batch_no = bat_prefix + f"{bat_seq:04d}"
        ids = [_insert_order(conn, {**data, "reason": it["reason"],
                                    "pin_needle_no": it["pin_needle_no"]},
                             it["pin_no"], it["quantity"],
                             wo_prefix + f"{wo_seq + i:04d}", batch_no)
               for i, it in enumerate(normalized)]
    return {"batch_no": batch_no, "count": len(ids),
            "items": [get_order(conn, oid) for oid in ids]}


def update_order(conn, order_id, data):
    o = get_order(conn, order_id)
    if not o:
        raise ValueError("工单不存在")
    if o["status"] != "PENDING":
        raise ValueError("仅待处理工单可修改")
    allowed = {k: data[k] for k in ("order_date", "team_group", "car_model", "holder_no", "box_name",
                                    "pin_no", "pin_needle_no", "quantity", "reason", "tech_owner",
                                    "qc_owner", "status", "remark") if k in data}
    if not allowed:
        return o
    if "status" in allowed and allowed["status"] not in ("PENDING", "CANCELLED"):
        raise ValueError("修改接口只允许 PENDING/CANCELLED，完成请调用 complete")
    sets = ", ".join(f"{k} = ?" for k in allowed)
    with transaction(conn):
        conn.execute(f"UPDATE pin_replacement_order SET {sets} WHERE order_id = ?",
                     list(allowed.values()) + [order_id])
    return get_order(conn, order_id)


def complete_order(conn, order_id, data=None):
    """完成工单 → 出库流水 → 自动生成封条使用记录 → 库存预警。全在一个事务里。"""
    data = data or {}
    with transaction(conn):
        o = get_order(conn, order_id)
        if not o:
            raise ValueError("工单不存在")
        if o["status"] != "PENDING":
            raise ValueError("工单状态不是 PENDING: " + o["status"])
        operator = data.get("operator") or o["tech_owner"] or ""
        qc_owner = data.get("qc_owner") or o["qc_owner"] or ""
        finish_date = str(data.get("finish_date") or today())
        conn.execute("""UPDATE pin_replacement_order
                        SET status='DONE', qc_owner=?, finished_at=?, remark=? WHERE order_id=?""",
                     (qc_owner, now(), data.get("remark") or o["remark"], order_id))
        o = get_order(conn, order_id)
        o["finish_date"] = finish_date
        # 历史补录工单时让出库流水落在工单完成日期，报表趋势才能还原真实月份
        tx_time = finish_date + " " + now()[11:]
        tx = inventory_service.write_transaction(conn, {
            "pin_no": o["pin_no"], "change_type": "OUT", "quantity": o["quantity"],
            "related_order_id": order_id, "operator": operator, "tx_time": tx_time,
            "note": f"更换领用 工单 {o['order_no']}",
        })
        seal = seal_service.auto_create_from_order(conn, o, int(data.get("seal_qty") or 1),
                                                   operator, qc_owner, tx_time)
        alert = alert_service.evaluate(conn, o["pin_no"], operator)
        seal_stock = seal_service.get_stock(conn)
    return {"order": o, "transaction": tx, "seal_record": seal["record"],
            "seal_transaction": seal["transaction"], "alert": alert,
            "seal_stock": seal_stock,
            "seal_low": seal_stock["current_qty"] < seal_stock["safety_stock"]}


def complete_batch(conn, batch_no, data=None):
    """整批完成：每个 PIN 各写一条出库流水，全批只生成 1 条封条记录并只扣 1 张封条。"""
    data = data or {}
    with transaction(conn):
        orders = all_rows(conn, """SELECT o.*, b.spec FROM pin_replacement_order o
                                   LEFT JOIN pin_base_info b ON b.pin_no = o.pin_no
                                   WHERE o.batch_no = ? ORDER BY o.order_id""", (batch_no,))
        if not orders:
            raise ValueError("批次不存在: " + str(batch_no))
        pending = [o for o in orders if o["status"] == "PENDING"]
        if not pending:
            raise ValueError("批次内没有待处理工单")
        operator = data.get("operator") or ""
        qc_owner = data.get("qc_owner") or ""
        finish_date = str(data.get("finish_date") or today())
        tx_time = finish_date + " " + now()[11:]
        txs, alerts, done = [], [], []
        for o in pending:
            conn.execute("""UPDATE pin_replacement_order
                            SET status='DONE', qc_owner=?, finished_at=?, remark=? WHERE order_id=?""",
                         (qc_owner or o["qc_owner"], now(), data.get("remark") or o["remark"], o["order_id"]))
            txs.append(inventory_service.write_transaction(conn, {
                "pin_no": o["pin_no"], "change_type": "OUT", "quantity": o["quantity"],
                "related_order_id": o["order_id"], "operator": operator, "tx_time": tx_time,
                "note": f"更换领用 工单 {o['order_no']} (批次 {batch_no})",
            }))
            alerts.append(alert_service.evaluate(conn, o["pin_no"], operator))
            done.append(get_order(conn, o["order_id"]))
        first = dict(pending[0])
        first["finish_date"] = finish_date
        first["reason"] = f"批次 {batch_no} 共 {len(pending)} 种 PIN 共用 1 张封条；" + (first.get("reason") or "")
        # 封条数固定 1：一次开盒只贴一张封条，忽略调用方传值
        seal = seal_service.auto_create_from_order(conn, first, 1, operator,
                                                   qc_owner or first["qc_owner"], tx_time)
        seal_stock = seal_service.get_stock(conn)
    return {"batch_no": batch_no, "orders": done, "transactions": txs,
            "seal_record": seal["record"], "seal_transaction": seal["transaction"],
            "alerts": alerts, "seal_stock": seal_stock,
            "seal_low": seal_stock["current_qty"] < seal_stock["safety_stock"]}


def history(conn, filters=None, page=1, size=50):
    """多维度组合追溯：工单 / 库存流水 / 封条记录统一成一张结果集。"""
    f = filters or {}
    branches = []
    params = []

    w, a = ["1=1"], []
    if f.get("pin_no"):
        w.append("o.pin_no = ?"); a.append(f["pin_no"])
    if f.get("holder_no"):
        w.append("o.holder_no LIKE ?"); a.append("%" + f["holder_no"] + "%")
    if f.get("team_group"):
        w.append("o.team_group = ?"); a.append(f["team_group"])
    if f.get("car_model"):
        w.append("o.car_model = ?"); a.append(f["car_model"])
    if f.get("date_from"):
        w.append("o.order_date >= ?"); a.append(f["date_from"])
    if f.get("date_to"):
        w.append("o.order_date <= ?"); a.append(f["date_to"])
    if f.get("person"):
        w.append("(o.tech_owner LIKE ? OR o.qc_owner LIKE ?)"); a += ["%" + f["person"] + "%"] * 2
    branches.append(("ORDER", """SELECT 'ORDER' AS record_type, o.order_date AS rec_date, o.pin_no, o.holder_no,
                        o.team_group, o.car_model, o.box_name, (o.tech_owner || ' / ' || o.qc_owner) AS person,
                        o.quantity AS qty, o.reason, o.order_id AS ref_id, o.status,
                        o.order_no AS detail FROM pin_replacement_order o WHERE """ + " AND ".join(w), a))

    w, a = ["1=1"], []
    if f.get("pin_no"):
        w.append("t.pin_no = ?"); a.append(f["pin_no"])
    if f.get("holder_no"):
        w.append("o2.holder_no LIKE ?"); a.append("%" + f["holder_no"] + "%")
    if f.get("team_group"):
        w.append("o2.team_group = ?"); a.append(f["team_group"])
    if f.get("car_model"):
        w.append("o2.car_model = ?"); a.append(f["car_model"])
    if f.get("date_from"):
        w.append("t.tx_date >= ?"); a.append(f["date_from"])
    if f.get("date_to"):
        w.append("t.tx_date <= ?"); a.append(f["date_to"])
    if f.get("person"):
        w.append("t.operator LIKE ?"); a.append("%" + f["person"] + "%")
    branches.append(("TX", """SELECT 'TX' AS record_type, t.tx_date AS rec_date, t.pin_no,
                        COALESCE(o2.holder_no,'') AS holder_no, COALESCE(o2.team_group,'') AS team_group,
                        COALESCE(o2.car_model,'') AS car_model, COALESCE(o2.box_name,'') AS box_name,
                        t.operator AS person, t.quantity AS qty, t.note AS reason, t.tx_id AS ref_id,
                        t.change_type AS status, ('流水#' || t.tx_id || ' 余额 ' || t.balance_after) AS detail
                        FROM inventory_transaction t
                        LEFT JOIN pin_replacement_order o2 ON o2.order_id = t.related_order_id
                        WHERE """ + " AND ".join(w), a))

    w, a = ["1=1"], []
    if f.get("pin_no"):
        w.append("o3.pin_no = ?"); a.append(f["pin_no"])
    if f.get("holder_no"):
        w.append("s.holder_no LIKE ?"); a.append("%" + f["holder_no"] + "%")
    if f.get("team_group"):
        w.append("s.team_group = ?"); a.append(f["team_group"])
    if f.get("car_model"):
        w.append("s.car_model = ?"); a.append(f["car_model"])
    if f.get("date_from"):
        w.append("s.use_date >= ?"); a.append(f["date_from"])
    if f.get("date_to"):
        w.append("s.use_date <= ?"); a.append(f["date_to"])
    if f.get("person"):
        w.append("(s.tech_owner LIKE ? OR s.qc_owner LIKE ?)"); a += ["%" + f["person"] + "%"] * 2
    branches.append(("SEAL", """SELECT 'SEAL' AS record_type, s.use_date AS rec_date,
                        COALESCE(o3.pin_no,'') AS pin_no, s.holder_no, s.team_group, s.car_model, s.box_name,
                        (s.tech_owner || ' / ' || s.qc_owner) AS person, s.seal_qty AS qty, s.reason,
                        s.record_id AS ref_id, s.source AS status, ('封条#' || s.record_id) AS detail
                        FROM seal_usage_record s
                        LEFT JOIN pin_replacement_order o3 ON o3.order_id = s.related_order_id
                        WHERE """ + " AND ".join(w), a))

    source = str(f.get("source") or "").upper()
    picked = [b for b in branches if not source or source == b[0]]
    if not picked:
        return {"total": 0, "page": page, "size": size, "items": []}
    union = " UNION ALL ".join(b[1] for b in picked)
    params = [x for b in picked for x in b[2]]
    total = scalar(conn, f"SELECT COUNT(*) FROM ({union})", params)
    items = all_rows(conn, f"SELECT * FROM ({union}) ORDER BY rec_date DESC, record_type, ref_id DESC LIMIT ? OFFSET ?",
                     params + [size, (page - 1) * size])
    return {"total": total, "page": page, "size": size, "items": items}
