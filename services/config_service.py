# -*- coding: utf-8 -*-
"""针配置清单：车种 -> HOLDER NO -> 使用的 PIN 型号与数量。

一个 (car_model, holder_no, pin_no) 组合唯一；重复登记按数量覆盖（UPSERT），
避免同一组合出现多行导致统计重复。配置清单只描述「标准用量」，不扣库存、不生成工单。
"""
from db import all_rows, now, one_row, scalar, transaction


def _norm_group(data):
    car_model = str(data.get("car_model") or "").strip()
    holder_no = str(data.get("holder_no") or "").strip()
    if not car_model:
        raise ValueError("车种必填")
    if not holder_no:
        raise ValueError("HOLDER NO 必填")
    return car_model, holder_no


def list_configs(conn, filters=None, page=1, size=50):
    f = filters or {}
    where, args = ["1=1"], []
    for key in ("car_model", "holder_no", "pin_no"):
        if f.get(key):
            where.append(f"c.{key} = ?")
            args.append(f[key])
    if f.get("keyword"):
        where.append("(c.car_model LIKE ? OR c.holder_no LIKE ? OR c.pin_no LIKE ? OR c.remark LIKE ?)")
        args += ["%" + f["keyword"] + "%"] * 4
    clause = " AND ".join(where)
    total = scalar(conn, "SELECT COUNT(*) FROM holder_pin_config c WHERE " + clause, args)
    items = all_rows(conn, """SELECT c.*, COALESCE(b.spec, '') AS spec,
                                     COALESCE(i.current_qty, 0) AS current_qty
                              FROM holder_pin_config c
                              LEFT JOIN pin_base_info b ON b.pin_no = c.pin_no
                              LEFT JOIN pin_inventory i ON i.pin_no = c.pin_no
                              WHERE """ + clause +
                     " ORDER BY c.car_model, c.holder_no, c.pin_no, c.config_id LIMIT ? OFFSET ?",
                     args + [size, (page - 1) * size])
    # 汇总不受分页影响，但跟随当前筛选，页面上的统计卡与列表一致
    stats = one_row(conn, """SELECT COUNT(DISTINCT c.car_model || '|' || c.holder_no) AS groups,
                                    COUNT(DISTINCT c.pin_no) AS pins,
                                    COALESCE(SUM(c.quantity), 0) AS total_qty
                             FROM holder_pin_config c WHERE """ + clause, args)
    return {"total": total, "page": page, "size": size, "items": items,
            "stats": {"groups": stats["groups"], "pins": stats["pins"], "total_qty": stats["total_qty"]}}


def options(conn):
    """筛选下拉与登记页的已有组合，避免手输重复车种/HOLDER 组合。"""
    car_models = [r["v"] for r in all_rows(
        conn, "SELECT DISTINCT car_model AS v FROM holder_pin_config WHERE car_model <> '' ORDER BY car_model")]
    holders = [r["v"] for r in all_rows(
        conn, "SELECT DISTINCT holder_no AS v FROM holder_pin_config WHERE holder_no <> '' ORDER BY holder_no")]
    groups = all_rows(conn, """SELECT car_model, holder_no, COUNT(*) AS pin_count,
                                     SUM(quantity) AS qty_sum
                              FROM holder_pin_config GROUP BY car_model, holder_no
                              ORDER BY car_model, holder_no""")
    return {"car_models": car_models, "holders": holders, "groups": groups}


def save_batch(conn, data, operator=""):
    """一次登记一个 (车种, HOLDER NO) 下的多个 PIN 型号与数量。

    也兼容单条提交 {pin_no, quantity}；同组合重复登记按数量覆盖，不新增行。
    复杂度 O(N)，N=明细行数，单行 UPSERT，整个批次在一个事务里。
    """
    car_model, holder_no = _norm_group(data)
    items = data.get("items")
    if not isinstance(items, list) or not items:
        items = [{"pin_no": data.get("pin_no"), "quantity": data.get("quantity")}]
    normalized, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            raise ValueError("明细行格式不正确")
        pin_no = str(it.get("pin_no") or "").strip()
        if not pin_no:
            raise ValueError("每行 PIN 型号必填")
        try:
            qty = int(it.get("quantity") or 0)
        except (TypeError, ValueError):
            raise ValueError("数量必须是整数")
        if qty <= 0:
            raise ValueError(f"数量必须大于 0: {pin_no}")
        if pin_no in seen:
            raise ValueError("同一组合请勿重复添加 PIN 型号: " + pin_no)
        seen.add(pin_no)
        normalized.append((pin_no, qty))
    remark = str(data.get("remark") or "").strip()
    stamp = now()
    saved = []
    with transaction(conn):
        for pin_no, qty in normalized:
            conn.execute("""INSERT INTO holder_pin_config
                (car_model,holder_no,pin_no,quantity,remark,created_by,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?)
                ON CONFLICT(car_model,holder_no,pin_no) DO UPDATE SET
                    quantity = excluded.quantity,
                    -- 覆盖数量时备注没填就保留原备注，避免二次登记把说明冲掉
                    remark = CASE WHEN excluded.remark <> '' THEN excluded.remark
                                  ELSE holder_pin_config.remark END,
                    updated_at = excluded.updated_at""",
                (car_model, holder_no, pin_no, qty, remark, operator, stamp, stamp))
            row = one_row(conn, """SELECT * FROM holder_pin_config
                                  WHERE car_model=? AND holder_no=? AND pin_no=?""",
                          (car_model, holder_no, pin_no))
            saved.append(row)
    return {"car_model": car_model, "holder_no": holder_no, "count": len(saved), "items": saved}


def update_config(conn, config_id, data, operator=""):
    cur = one_row(conn, "SELECT * FROM holder_pin_config WHERE config_id = ?", (config_id,))
    if not cur:
        raise ValueError("配置不存在")
    allowed = {k: data[k] for k in ("car_model", "holder_no", "pin_no", "quantity", "remark") if k in data}
    if "quantity" in allowed:
        try:
            allowed["quantity"] = int(allowed["quantity"])
        except (TypeError, ValueError):
            raise ValueError("数量必须是整数")
        if allowed["quantity"] <= 0:
            raise ValueError("数量必须大于 0")
    for k in ("car_model", "holder_no", "pin_no"):
        if k in allowed:
            allowed[k] = str(allowed[k]).strip()
            if not allowed[k]:
                raise ValueError(f"{k} 不能为空")
    if not allowed:
        return cur
    allowed["updated_at"] = now()
    sets = ", ".join(f"{k} = ?" for k in allowed)
    with transaction(conn):
        conn.execute(f"UPDATE holder_pin_config SET {sets} WHERE config_id = ?",
                     list(allowed.values()) + [config_id])
    return one_row(conn, "SELECT * FROM holder_pin_config WHERE config_id = ?", (config_id,))


def delete_config(conn, config_id):
    with transaction(conn):
        conn.execute("DELETE FROM holder_pin_config WHERE config_id = ?", (config_id,))
    return {"config_id": config_id, "deleted": True}


def delete_group(conn, car_model, holder_no):
    """整组删除：某个车种下一个 HOLDER NO 的全部型号配置。"""
    with transaction(conn):
        cur = conn.execute("DELETE FROM holder_pin_config WHERE car_model = ? AND holder_no = ?",
                           (car_model, holder_no))
    return {"car_model": car_model, "holder_no": holder_no, "deleted": cur.rowcount}
